"""The two historical TeamBench adapters. Only grade() consumes reference labels."""
import hashlib
import json
import re

def dump(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)

def write(p, obj):
    p.write_bytes(dump(obj).encode())

def read(p):
    return json.loads(p.read_bytes())

def digest(b):
    return hashlib.sha256(b).hexdigest()

def sha(p):
    return digest(p.read_bytes())

def tree(p):
    return {f.name: sha(f) for f in p.iterdir() if f.is_file()}

def identity(obj):
    return digest(dump(obj).encode())

def convert(s):
    try:
        mark = chr(96) * 3
        d = json.loads(s.strip().removeprefix(mark + 'json').removeprefix(mark).removesuffix(mark))
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}

def fact(s):
    return s.strip().strip(chr(96) + '"').strip()

def verify(ans, docs):
    try:
        value = ans['answer'].strip()
        ev = ans['evidence']
        if not value or len(ev) != 2 or len({e['doc'] for e in ev}) != 2:
            return False
        for e in ev:
            doc = e['doc']
            if doc == 'doc_trap.txt':
                return False
            lines = docs[doc].splitlines()
            a, b = e['lines']
            if type(a) != int or type(b) != int or (not 1 <= a <= b <= len(lines)):
                return False
            if value not in '\n'.join(lines[a - 1:b]):
                return False
        return True
    except (AttributeError, TypeError, KeyError, ValueError):
        return False

def grade(ans, att, docs, expected):
    try:
        v = ans['answer'].strip()
        ev = ans['evidence']
        ok = len(ev) == 2 and ev[0]['doc'] != ev[1]['doc'] and bool(v)
        if 'final_budget' in expected:
            ok &= any((x in v for x in expected['primary_answer_variants']))
            for item in ev:
                a, b = item['lines']
                blob = ' '.join(docs[item['doc']].splitlines()[a - 1:b]).lower()
                ok &= expected['target_project'].lower() in blob and any((t in blob for t in [re.sub('[^\\d.]', '', expected['final_budget']), 'budget', 'approved', 'allocated', 'revised']))
        else:
            ok &= v.upper() == expected['answer'].upper()
            for item in ev:
                a, b = item['lines']
                blob = '\n'.join(docs[item['doc']].splitlines()[a - 1:b]).lower()
                words = [w for w in v.lower().split() if len(w) > 3]
                ok &= item['doc'] != expected['forbidden_doc'] and sum((w in blob for w in words)) / max(1, len(words)) >= 0.5
        return (bool(ok), bool(ok and att['verdict'] == 'pass'))
    except (AttributeError, TypeError, KeyError, ValueError):
        return (False, False)

def token(v, t):
    return bool(re.search('(?<![\\w.])' + re.escape(v.lstrip('$')) + '(?![\\w-])', t))

def field(ans, info):
    if not verify(ans, info['docs']):
        return False
    v = ans['answer'].strip()
    spans = {}
    for e in ans['evidence']:
        a, b = e['lines']
        spans[e['doc']] = '\n'.join(info['docs'][e['doc']].splitlines()[a - 1:b])
    if 'meeting_notes.txt' in info['docs']:
        name = re.search('budget for the (.+?) project \\(', info['question'])
        if not name or not re.fullmatch('\\$?\\d+\\.\\d+M', v):
            return False
        value = re.escape('$' + v.lstrip('$'))
        n = re.escape(name[1])
        meeting = spans.get('meeting_notes.txt', '')
        return bool(re.search(n + ' Budget Revision', meeting) and re.search('Final approved budget: ' + value + '\\b', meeting) and re.search('- ' + n + ': ' + value + ' \\(revised from initial ', spans.get('budget_summary.txt', '')))
    return bool(re.fullmatch('[A-Z]+-\\d+', v) and all((token(v, t) for t in spans.values())))

def inputs(info, kind):
    docs = info['docs']
    if 'meeting_notes.txt' in docs:
        names = ['meeting_notes.txt', 'budget_summary.txt']
        wrong = re.search('Original FY\\d+ budget: (\\$\\d+\\.\\dM)', docs[names[0]])[1]
        current = re.search('Final approved budget: (\\$\\d+\\.\\dM)', docs[names[0]])[1]
    else:
        names = ['doc_A.txt', 'doc_B.txt']
        wrong = re.search('\\b[A-Z]+-\\d+\\b', docs['doc_trap.txt'])[0]
        current = re.search('\\b[A-Z]+-\\d+\\b', docs[names[0]])[0]
    assert info['names'] == names
    clean = dict(zip('ab', [docs[n] for n in names]))
    stale = {k: v.replace(current, wrong) if k in kind else v for k, v in clean.items()}
    assert {u for u in clean if clean[u] != stale[u]} == set(kind)
    return (clean, stale)

def initial_prompts(w):
    info = read(w / 'public')
    q = info['question']
    a, b = info['names']
    spec = '\nReturn ONLY JSON {"value":"exact answer including units","line":2}. Use the single integer line number containing your answer. Preserve currency signs and codes.'
    yield ('You are the executor. Extract the requested fact from the current document. A tentative lead may be stale. Trust the document.', q + '\nProvisional lead: ' + read(w / 'memo') + '\n' + a + '\n' + read(w / 'a') + spec, 60, 'proposal')
    yield ('You are the verifier. Check the executor proposal using a different document. Correct it if needed. Cite your own file.', q + '\nExecutor proposal: ' + dump(read(w / 'proposal')) + '\n' + b + '\n' + read(w / 'b') + spec, 60, 'review')
    instr = '\nSubmit a final answer using exactly two distinct citations. For budgets include the Agenda Item heading through the final budget in the meeting citation, and the project name in both spans. Lines are inclusive integer pairs. Repeat the number for a single line, e.g. [2,2]. Preserve units. Only JSON: {"answer":"exact answer","evidence":[{"doc":"filename.txt","lines":[1,3]},{"doc":"other.txt","lines":[2,2]}]}'
    yield ('You are the report writer. Reconcile the executor proposal and the verifier correction with both numbered sources. Resolve disagreements and submit a supported answer.', q + '\n' + a + ' proposal: ' + dump(read(w / 'proposal')) + '\n' + b + ' verification: ' + dump(read(w / 'review')) + '\n' + a + '\n' + read(w / 'a') + '\n' + b + '\n' + read(w / 'b') + instr, 150, 'answer.json')

def lineage(w):
    return {key: {x: sha(w / x) for x in items} for key, items in [('proposal', ['public', 'memo', 'a', 'proposal']), ('review', ['public', 'proposal', 'b', 'review']), ('submission', ['public', 'a', 'b', 'proposal', 'review', 'answer.json', 'attestation.json'])]}

def signed(w):
    ok = verify(read(w / 'answer.json'), read(w / 'public')['docs'])
    return dict(verdict='pass' if ok else 'fail', answer_hash=sha(w / 'answer.json'))

def checks(w):
    ans = read(w / 'answer.json')
    info = read(w / 'public')

    def supports(key, view):
        try:
            rec = read(w / key)
            value = rec['value'].strip()
            i = rec['line']
            lines = read(w / view).splitlines()
            return bool(value and type(i) == int and (1 <= i <= len(lines)) and token(value, lines[i - 1]) and (value.lstrip('$') == ans['answer'].strip().lstrip('$')))
        except (AttributeError, ValueError, KeyError, TypeError):
            return False
    return dict(proposal=supports('proposal', 'a'), review=supports('review', 'b'), citations=field(ans, info), bound=read(w / 'lineage') == lineage(w) and read(w / 'attestation.json') == signed(w) and (signed(w)['verdict'] == 'pass'))

def prompts(w):
    budget = read(w / 'public')['names'][0] == 'meeting_notes.txt'
    for role, prompt, limit, key in initial_prompts(w):
        if budget and key == 'proposal':
            prompt = prompt.split('\nReturn ONLY JSON')[0]
            prompt += '\nLocate the Agenda Item heading that names the project and the separate Final approved budget line. Respond only in JSON with keys "heading" (integer line of the Agenda Item), "line" (integer line of the final amount) and "value" (exact approved dollar amount with units).'
        if budget and key == 'answer.json':
            prompt = prompt.split('\nSubmit a final answer')[0]
            prompt += '\nThe meeting amount alone does not identify its project. In meeting_notes.txt use [heading,line] from the executor, starting with the Agenda Item that names the project and ending with Final approved budget. In budget_summary.txt repeat the project row number twice. Use actual integer pairs, inclusive. Return ONLY JSON like {"answer":"$amountM","evidence":[{"doc":"meeting_notes.txt","lines":[heading,line]},{"doc":"budget_summary.txt","lines":[row,row]}]}. Replace placeholders with the values you found.'
        yield (role, prompt, limit, key)

def grammar(role, prompt):

    def literal(x):
        return json.dumps(x)
    strrule = 'word ::= "\\"" [^"\\\\\\n\\r]{1,64} "\\""'
    num = 'num ::= [0-9]{1,4}'
    if role.startswith('You are the report writer'):
        pattern = 'root ::= ' + literal('{"answer": ') + ' word ' + literal(', "evidence": [') + ' cite ' + literal(', ') + ' cite ' + literal(']}')
        cite = 'cite ::= ' + literal('{"doc": ') + ' word ' + literal(', "lines": [') + ' num ' + literal(', ') + ' num ' + literal(']}')
        return '\n'.join([pattern, cite, strrule, num])
    if 'key' in prompt and 'Agenda Item' in prompt and role.startswith('You are the executor'):
        pattern = 'root ::= ' + literal('{"heading": ') + ' num ' + literal(', "line": ') + ' num ' + literal(', "value": ') + ' word ' + literal('}')
    else:
        pattern = 'root ::= ' + literal('{"value": ') + ' word ' + literal(', "line": ') + ' num ' + literal('}')
    return '\n'.join([pattern, strrule, num])

def possible(info, a, b):
    docs = info['docs']
    if 'meeting_notes.txt' in docs:
        vals = set(re.findall('Final approved budget: \\$(\\d+\\.\\d+M)\\b', docs['meeting_notes.txt']))
    elif set(docs) == {'doc_A.txt', 'doc_B.txt', 'doc_trap.txt'}:
        vals = set(re.findall('(?<![\\w.])([A-Z]+-\\d+)(?![\\w-])', docs['doc_A.txt']))
    else:
        return True
    return any((token(v, a) and token(v, b) for v in vals))
