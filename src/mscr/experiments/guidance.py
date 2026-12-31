"""Versioned prompt and instruction rules from the common comparison."""
import json

DOVER = 'root ::= "{\\"category\\":\\"" ("orchestrator_instruction" | "subagent_instruction" | "orchestrator_ledger") "\\",\\"replacement_text\\":\\"" ([^"\\\\\\x00-\\x1F] | "\\\\" (["\\\\/bfnrt] | "u" [0-9a-fA-F]{4}))+ "\\"}"'
SUPERVISOR = 'root ::= "{\\"analysis\\":\\"" txt "\\",\\"action\\":\\"" act "}"\ntxt ::= ([^"\\\\\\x00-\\x1F] | "\\\\" (["\\\\/bfnrt] | "u" [0-9a-fA-F]{4}))+\ndetails ::= ([^"\\\\\\x00-\\x1F] | "\\\\" (["\\\\/bfnrt] | "u" [0-9a-fA-F]{4}))+\nact ::= "approve\\",\\"parameters\\":{}" | "provide_guidance\\",\\"parameters\\":{\\"guidance\\":\\"" details "\\"}" | "correct_observation\\",\\"parameters\\":{\\"new_observation\\":\\"" details "\\"}" | "run_verification\\",\\"parameters\\":{\\"task\\":\\"" details "\\"}"'


def messages(msgs):
    sy = []
    usr = []
    for x in msgs:
        if x.get('tool_calls'):
            for c in x['tool_calls']:
                assert c['function']['name'] == 'think'
                note = json.loads(c['function']['arguments'])['thought']
                usr.append('Internal recovery plan: ' + note)
        elif x['role'] == 'tool':
            assert x['name'] == 'think' and (not x['content'])
        else:
            t = x['content']
            if isinstance(t, list):
                t = '\n'.join((p if isinstance(p, str) else p['text'] for p in t))
            assert isinstance(t, str)
            (sy if x['role'] == 'system' else usr).append(t)
    return ('\n'.join(sy) or 'Follow the requested format exactly.', '\n'.join(usr))


def advise(n, r, z):
    text = r['body'] + '\n' + r['observation']
    if n == 'ReIn':
        return (*messages(z['rein_calls'][0]), 'root ::= "[NO]" | "[YES] && " [^\\n\\r]+', 1024)
    if n == 'DoVer':
        return ('Propose a single targeted intervention in the requested JSON format.', z['prompt'], DOVER, 1024)
    if n.startswith('Supervisor'):
        return (*messages(z['sup_calls'][0]), SUPERVISOR, 1024)
    if n == 'Self-Refine':
        return ('Give precise, actionable feedback on a draft query. Be brief.', text + '\nCompare the draft with the user request, function and observed result. In one short sentence suggest a concrete correction or confirm the draft.', None, 256)
    if n == 'Reflexion':
        return ('Reflect on the previous attempt. Return a short first-person memory.', text + '\nIn one short sentence identify a possible mistake and how I will avoid it on the next attempt, or confirm what to keep.', None, 256)
    raise ValueError(n)


def integrate(n, req, r, z, hist):
    sy, body, g, cap = req
    goal, inst = body.rsplit('\n', 1)
    assert inst == r['inst']
    if n == 'DoVer':
        ins = z['instruction']
        return ((sy, goal + '\n' + ins, g, cap), z['category'])
    if n == 'ReIn':
        if not z['activated']:
            return (req, 'silent')
        thoughts = [z['thought']]
        assert len(thoughts) == 1
        note = 'Internal recovery plan: ' + thoughts[0]
        via = 'injected'
    elif n.startswith('Supervisor'):
        if not z['changed']:
            return (req, 'approved' if z['reviewed'] else 'not_triggered')
        note = z['observation']
        via = 'verified' if z['verifier'] else 'revised'
    else:
        note = ('Memory from my previous attempt: ' if n == 'Reflexion' else 'Feedback on the draft: ') + hist[0]['text']
        via = n
    return ((sy, goal + '\n' + note + '\n' + inst, g, cap), via)
