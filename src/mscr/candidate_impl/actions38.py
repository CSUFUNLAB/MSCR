"""One typed transition per follow-up. No classifier vocabulary derived from a test corpus."""
import copy, json
from .protocol import enc
from .protocol import clean
from . import protocol as old
from .protocol import userturns, plain, mentions
from ..host import resolve
from .mscr37 import parse, render, canonical
import re
SIMPLE = ('SELECT', 'EXCLUDE', 'KEEP', 'CLARIFY')
COMPLEX = ('ADD', 'REPLACE', 'REMOVE')
SYSTEM = 'Classify the latest user request as a change to a live search. The assistant\'s public message records what the user heard. The fresh query is separate. Never treat unrequested attributes as filters.\nSELECT = focus on an offered or named item, accept it, or ask for details about that specific item.\nEXCLUDE = ask for a different option or reject the offered item with no new filter.\nADD = add new criteria to the current filters, including requests for alternatives with new criteria.\nREPLACE = overwrite a current criterion with a different value.\nREMOVE = withdraw one or more criteria.\nKEEP = keep the same search unchanged.\nCLARIFY = cannot determine the requested change.\nOutput one JSON action. For ADD or REPLACE give only the changed fields in edits, null for unchanged fields. For REMOVE set each removed field to "remove". All other actions need no arguments.\nExamples across products: "Show me something else" -> EXCLUDE. "What is its battery life?" -> SELECT. "Only wireless ones" -> ADD. "Blue instead of red" -> REPLACE. "Same filters" -> KEEP.'


def grammar_for(fn):
    shape = copy.deepcopy(fn)
    name = shape['parameters']['properties']
    # Bound the amount of user-generated text. Use the normal public value grammar.
    _, body = old.rebuild(shape)
    first, rest = body.split('\n', 1)
    leaf = first.replace('root ::=', 'edits ::=', 1)

    def menu(items):
        return '(' + ' | '.join((json.dumps(json.dumps(q)) for q in items)) + ')'
    head = 'root ::= "{" ws "\\"action\\"" ws ":" ws (' + menu(SIMPLE) + ' | ' + menu(COMPLEX) + ' ws "," ws "\\"edits\\"" ws ":" ws edits) ws "}"'
    return head + '\n' + leaf + '\n' + rest


def transition_request(j, fn, parent, event, log, options):
    # Treat chat data as quoted text, never splice text into the output grammar.
    fields = old.rebuild(fn)[0]
    grounded = [r['label'] for r in log['offered'] if r['present']]
    description = [fn['description'], fields, 'Vocabulary hints only ' + enc(options), 'Active filters ' + enc(parent), 'Current query response ' + enc(event['view']), 'Public message before this turn ' + enc(log['message']), 'Named in that message and still available ' + enc(grounded), 'LATEST USER TURN ' + enc(userturns(j['follow'])), 'Return the requested action.']
    return (SYSTEM, '\n'.join(description), grammar_for(fn), 256)


def decode(fn, z):
    if not isinstance(z, dict):
        return ('INVALID', {})
    action = z.get('action')
    if action in SIMPLE and set(z) == {'action'}:
        return (action, {})
    if action not in COMPLEX or set(z) != {'action', 'edits'}:
        return ('INVALID', {})
    values, valid = clean(fn, z['edits'])
    if not valid:
        return ('INVALID', {})
    if action == 'REMOVE':
        values = {k: v for k, v in values.items() if plain(v) == 'remove'}
    return (action, values)


def apply_action(action, changes, parent, log, schema):
    """Never substitute a stale item, an item from a different tool, or a menu position."""
    next_args = dict(parent)
    item = None
    via = 'fields'
    h = log['field']
    if action in ('SELECT', 'EXCLUDE'):
        item, via = resolve(log)
        if item is None:
            return (None, via, None)
        op = 'equal_to' if action == 'SELECT' else 'not'
        if op not in schema[h]['ops']:
            return (None, 'unsupported', None)
        if action == 'EXCLUDE' and h in parent and (parse(parent[h])[0] == 'not') and (parse(parent[h])[1] != [item['label']]):
            return (None, 'cannot_stack', None)
        next_args[h] = render(op, [item['label']])
    elif action in ('ADD', 'REPLACE'):
        if not changes:
            return (None, 'no_changes', None)
        for k, v in changes.items():
            if k in parent and action == 'ADD' and (parent[k] != v):
                continue
            next_args[k] = canonical(schema[k], v)
    elif action == 'REMOVE':
        if not changes or not set(changes) <= set(parent):
            return (None, 'missing_old', None)
        for k in changes:
            next_args.pop(k, None)
    elif action != 'KEEP':
        return (None, action.casefold(), None)
    return (next_args, via, item)
