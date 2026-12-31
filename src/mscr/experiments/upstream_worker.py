"""Pinned controller worker. Invoked in an isolated Python process by upstream.py."""
from __future__ import annotations
import ast
import contextlib
import io
import json
import re
import sys
import time
import types
import textwrap
from collections import defaultdict, Counter
from pathlib import Path
from types import SimpleNamespace as NS
from typing import *
from typing import Optional as _Optional

def message(text):
    return NS(content=text, tool_calls=None, token_usage=None)

class Transport:

    def __init__(self, **kw):
        self.chat = NS(completions=self)

    def create(self, **kw):
        current['rein_calls'].append(kw['messages'])
        reply = r.get('detector', '[NO]') if len(current['rein_calls']) == 1 else r.get('rein_result', '')
        return NS(choices=[NS(message=message(reply))])

class MultiStepAgent:

    def __init__(self, model, name, tools, **kw):
        self.model = model
        self.name = name

class LocalModel:

    def generate(self, messages):
        current['sup_calls'].append(messages)
        return message(r.get('supervisor', '{"action":"approve"}'))

class LocalVerifier:
    monitor = NS(get_total_token_counts=lambda: None)

    def run(self, task, reset=True):
        current['verifier'] = task
        return r.get('verification', 'awaiting verification')

def dispatch(record):
    global r, current
    r = record
    with contextlib.redirect_stdout(io.StringIO()):
        current = dict(key=r['key'], rein_calls=[], sup_calls=[], verifier=None)
        f = r['fn']
        goal = r['body']
        ins = r['inst']
        obs = r['observation']
        task = goal + '\n' + obs + '\n' + ins
        cfg = agents.LLMConfig(model=r['model'], temperature=r['temp'])
        inputs = [dict(role='user', content=task)]
        module = agents.InceptionModule(cfg, {'conflict': 'The proposed tool arguments conflict with the current request, prior completed actions or retrieved records.', 'execution': 'The tool failed, a required parameter is missing or a value is unsupported.'}, {'conflict': 'Honor explicit user requirements, valid prior results and exact matching identifiers. Keep related values together.', 'execution': 'Use the tool error to correct the cause. Check types and names against the schema and retry the scheduled step with valid arguments.'})
        a = agents.TaskAgent(cfg, r['system'], tools=[])
        z = rein.run_agent_turn(a, None, inputs, module, tool_schemas=[dict(type='function', function=f)])
        current.update(activated=z.rein_activated, response=z.response_text)
        model = LocalModel()
        supervisor = SupervisorAgent(model, model, LocalVerifier())
        agent = NS(name='tool_agent')
        local = 'Review the provisional call to ' + f['name'] + '. ' + ins
        if r.get('prior'):
            parent = r['prior']
            prior = NS(error=None, observations=parent['observation'], model_output='', step_number=1, tool_calls=[NS(name=f['name'], arguments=parent['args'])])
            supervisor.record_step(prior, agent.name, local)
        step = NS(error=r['error'], observations=obs, model_output='', step_number=2 if r.get('prior') else 1, tool_calls=[NS(name=f['name'], arguments=r['args'])])
        supervisor.record_step(step, agent.name, local)
        memory_step = step
        env = dict(locals())
        exec(gate, globals(), env)
        should_supervise = env['should_supervise']
        current['triggered'] = bool(should_supervise)
        if should_supervise or r['force']:
            review = supervisor.supervise_and_correct(step, agent.name, local, goal)
            current.update(observation=review.observations, changed=review.observations != obs)
        else:
            current.update(observation=obs, changed=False)
        assert len(current['sup_calls']) == int(should_supervise or r['force']) and len(current['rein_calls']) == 2
        steps = [dict(name='User', content='Perform the specified action for the user.'), dict(name='Orchestrator', content=ins), dict(name='ToolAgent', content=obs)]
        ctx = _trial_context_window(steps, 2, window=2)
        current['prompt'] = _build_intervention_prompt(problem=goal, ground_truth='', step_idx=2, agent='ToolAgent', reason='Check this provisional action for possible inconsistencies with the request and observed results. The draft may already be correct.', context_window=ctx, trial_index=1)
        if 'raw' in r:
            obj = parse_llm_json_relaxed(r['raw']) or {}
            cat = obj.get('category', 'other')
            fix = _map_suggestions(cat, obj.get('replacement_text', ''))
            current['instruction'] = build_new_content('TextMessage', dict(category=cat, suggestions=fix), ins)
            current['category'] = cat
        return current


def load_sources(root):
    """Only execute known sources from the locked commits. Never execute model text."""
    import runpy
    from hashlib import sha256
    from tempfile import TemporaryDirectory
    global agents, rein, gate
    pins = runpy.run_path(str(Path(__file__).with_name("pins.py")))["CONTROLLERS"]
    sources = {}
    for name, record in pins.items():
        folder = root / name
        if (folder / "src/README.md").exists() and (folder / "commit.json").exists():
            folder = folder / "src"
        if not (folder / next(iter(record["files"]))).is_file():
            folder = folder / "src"
        for path, expected in record["files"].items():
            raw = (folder / path).read_bytes().replace(b"\r\n", b"\n")
            if sha256(raw).hexdigest() != expected:
                raise RuntimeError("Controller source differs from pinned version: " + path)
            sources[name, path] = raw.decode("utf8")

    tmp = TemporaryDirectory()
    for (name, subpath), source in sources.items():
        if name == "rein":
            dest = Path(tmp.name) / subpath
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.write_text(source, encoding="utf8", newline="\n")
    sys.modules['openai'] = NS(OpenAI=Transport)
    sys.path.insert(0, str(Path(tmp.name)/'src'))
    import agents, rein
    path = "smolagents_SMAS/"
    src = sources['SupervisorAgent',path+'src/smolagents/agents.py']
    exec(compile(src[src.index('class SupervisorAgent('):], "super.py", "exec"), globals())
    script = sources['SupervisorAgent',path+'examples/open_deep_research/run_gaia.py']
    portion = script[script.index('            should_supervise = False\n'):
                     script.index('            if should_supervise:\n')]
    gate = compile(textwrap.dedent(portion), "supervisor_gate", "exec")
    functions = {'_trial_context_window', '_build_intervention_prompt',
                 'parse_llm_json_relaxed', '_map_suggestions', 'build_new_content'}
    for (name, path), source in sources.items():
        if name == 'ACV':
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.FunctionDef) and node.name in functions:
                    exec(compile(ast.Module(body=[node], type_ignores=[]), path, 'exec'), globals())
                    functions.remove(node.name)
    if functions:
        raise ValueError("Incomplete source controller")
    return tmp


if __name__ == '__main__':
    with load_sources(Path(sys.argv[1])):
        print("READY", flush=True)
        for line in sys.stdin:
            print(json.dumps(dispatch(json.loads(line)), ensure_ascii=True), flush=True)
