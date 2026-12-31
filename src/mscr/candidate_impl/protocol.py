"""Original request grammar, prompt helpers and output validation."""
import itertools
import json
import re
import unicodedata
from ..host import declaration, plain, mentions, digest


def enc(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def userturns(s):
    return '\n'.join((x.split(':', 1)[1].strip() for x in s.splitlines() if x.startswith('User:')))


def visible_choices(values, dialogue):
    t = plain(dialogue)
    hits = []
    for v in values:
        if len(v) > 75 or not plain(v) or plain(v) not in t:
            continue
        if mentions(v, t):
            hits.append(v)
    # Prefer sufficiently informative values to short substrings at the same position.
    chosen = []
    for v in sorted(hits, key=lambda x: (-len(plain(x)), x)):
        if not any((plain(v) in plain(u) for u in chosen)):
            chosen.append(v)
    return sorted(chosen, key=lambda v: -t.rfind(plain(v)))[:6]


def stage(spec, s, contract, receipt=None):
    assert set(spec) == {'question', 'follow', 'operation'}
    assert (s == 'a') == (receipt is None)
    name = spec['operation']
    fn = declaration(name, contract)
    follow = spec['follow'] if s == 'b' else ''
    text = spec['question'] + '\n' + follow
    shown = '\n'.join(receipt['shown']) if receipt else ''
    hits = {}
    options = {}
    for k, attr in contract.items():
        values = attr['values']
        selected = visible_choices(values, text + '\n' + shown)
        if selected:
            hits[k] = selected
        if values and len(values) <= 12:
            options[k] = values
        elif selected:
            options[k] = selected
    summary = 'Current filters only. Preserve earlier constraints unless changed. Use canonical values when appropriate. '
    if options:
        summary += 'Public vocabulary (partial, not requirements) ' + enc(options)
    context = summary + '\n'
    return (dict(a=fn, b=fn, context=context, question=spec['question'], follow=follow, same_turn=False), hits, options)


def unicode_form(j, s, req):
    prompt, text, g, n = req
    for k in j[s]['parameters']['properties']:
        g = g.replace(json.dumps(json.dumps(k)), json.dumps(json.dumps(k, ensure_ascii=False), ensure_ascii=False))
    return (prompt, text, g, n)


def grammar(fn, review=False):
    spec = fn['parameters']
    props = spec['properties']
    r = spec['required']
    opt = sorted(set(props) - set(r))
    assert all((p['type'] == 'string' for p in props.values()))
    line = lambda k: json.dumps(json.dumps(k)) + ' ws ":" ws ' + ('(str | "null")' if review and k in opt else 'str')
    sep = ' ws "," ws '
    suffix = 'ws ::= [ \\t\\n\\r]{0,2}\nstr ::= "\\"" ([^"\\\\\\x00-\\x1F] | "\\\\" (["\\\\/bfnrt] | "u" [0-9a-fA-F]{4}))* "\\""\nint ::= "-"? ("0" | [1-9] [0-9]*)\nnum ::= int ("." [0-9]+)? ([eE] [+-]? [0-9]+)?\nbool ::= "true" | "false"\nobj ::= "{" ws (pair ("," ws pair)*)? "}"\npair ::= str ws ":" ws val ws\nval ::= obj | arr | str | num | bool | "null"\narr ::= "[" ws (val ws ("," ws val ws)*)? "]"'
    if review:
        return 'root ::= "{" ws ' + sep.join((line(k) for k in r + opt)) + ' ws "}"\n' + suffix
    rules = []
    for i, h in enumerate(opt):
        tail = ' tail' + str(i + 1) if i + 1 < len(opt) else ''
        rules.append('tail' + str(i) + ' ::= (' + sep + line(h) + ')?' + tail)
    if r:
        body = sep.join((line(k) for k in r)) + (' tail0' if opt else '')
    else:
        body = '(' + ' | '.join((line(k) + (' tail' + str(i + 1) if i + 1 < len(opt) else '') for i, k in enumerate(opt))) + ')?'
    return 'root ::= "{" ws ' + body + ' ws "}"\n' + '\n'.join(rules) + '\n' + suffix


def rebuild(fn):
    p = fn['parameters']
    items = p['properties']
    r = p['required']
    seq = r + sorted(items.keys() - set(r))
    spec = []
    rules = []
    for k in seq:
        d = items[k]
        terms = d.get('enum', [])
        kinds = ['str'] if not terms else [json.dumps(json.dumps(v, ensure_ascii=False), ensure_ascii=False) for v in terms]
        if k not in r:
            kinds.append('"null"')
        descr = k + ' (' + ('required' if k in r else 'optional') + '): ' + d.get('description', '')
        if terms:
            descr += ' Allowed strings ' + enc(terms)
        spec.append(descr)
        rules.append(json.dumps(json.dumps(k)) + ' ws ":" ws (' + ' | '.join(kinds) + ')')
    return ('\n'.join(spec), 'root ::= "{" ws ' + ' ws "," ws '.join(rules) + ' ws "}"\n' + grammar(fn, True).split('\n', 1)[1])


def words(v):
    return re.findall(r'[^\W_]+', unicodedata.normalize('NFKC', v or '').casefold())


def text(v):
    return ' '.join(words(v))
EMPTY = {'', 'null', 'unknown', 'undefined', 'not specified', 'unspecified', 'n a', 'not provided', 'none', 'string'}


def valid(v, p):
    if v is None:
        return True
    return isinstance(v, str) and text(v) not in EMPTY and (not p.get('enum') or v in p['enum'])


def compact_values(fn, out):
    if not isinstance(out, dict):
        return out
    p = fn['parameters']
    result = {}
    for k, v in out.items():
        if v is None:
            continue
        if k not in p['properties'] or not isinstance(v, str):
            return None
        v = v.strip()
        definition = p['properties'][k]
        if k not in p['required'] and (not definition.get('enum')) and (not valid(v, definition)):
            continue
        result[k] = v
    return result


def valid_args(f, a):
    p = f['parameters']
    return isinstance(a, dict) and set(p['required']) <= set(a) <= set(p['properties']) and all((isinstance(v, list if p['properties'][k]['type'] == 'array' else str) for k, v in a.items()))


def clean(fn, z):
    clean = compact_values(fn, z)
    if not valid_args(fn, clean):
        return ({}, False)
    return (clean, True)


def attach(pkt, bills, reg, sp, vis=True):
    if [z['role'] for z in bills] != ['a', 'b']:
        raise ValueError('Expected two model invocations')
    if pkt['trace']['b']['parent'] != pkt['trace']['a']['event']['version']:
        raise ValueError('Parent version mismatch')
    return dict(pkt, bills=bills, binding=reg.capture(sp, pkt['trace']['a']['event'], vis), visible=vis)
