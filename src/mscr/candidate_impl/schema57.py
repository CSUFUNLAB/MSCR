"""Map pairs of overlapping columns to semantic roles using both field orders."""
import itertools, json
from . import roles57 as roles
from ..host import digest


def signatures(c):
    pairs = []
    for a, b in itertools.combinations(sorted(c), 2):
        if not roles.closed(c[a]) or not roles.closed(c[b]):
            continue
        if not set(c[a]['values']).intersection(c[b]['values']):
            continue
        pairs.append(roles.public_pair(c, [a, b]))
    return pairs


def issue(fields, call):
    ident = digest(fields)
    # A minimal grammar with a symmetric choice and a non-directional alternative.
    # No indication of which tool, dataset, concrete values or user dialogue.
    sy = 'You map formal parameters to semantic roles. Answer with one JSON object. Infer meanings from the parameter names and descriptions. Ignore their order.'
    records = []
    for order in [fields, fields[::-1]]:
        choices = [[z[0] for z in order], [z[0] for z in order[::-1]], [None, None]]
        answers = [dict(source=a, goal=b) for a, b in choices]
        options = [json.dumps(t, ensure_ascii=False, separators=(',', ':')) for t in answers]
        g = 'root ::= (' + ' | '.join((json.dumps(z, ensure_ascii=False) for z in options)) + ')'
        txt = 'Parameter definitions ' + json.dumps(order, ensure_ascii=False) + '\nDoes this pair describe opposite ends of a directed relation? For "from X to Y", source is the field for X, goal is the field for Y. If they are unrelated return null for BOTH fields. Return the JSON mapping with keys source and goal.'
        rec = call('schema_' + ident[:16], sy, txt, 723519, 96, g, 0.0)
        obj = json.loads(rec['reply'])
        if obj not in answers:
            raise ValueError('Role assignment violates schema constraint')
        records.append(dict(reply=obj, id=rec['id'], tokens=rec['usage']['total_tokens']))
    consensus = records[0]['reply'] if records[0]['reply'] == records[1]['reply'] else None
    return dict(fields=fields, calls=records, consensus=consensus)
