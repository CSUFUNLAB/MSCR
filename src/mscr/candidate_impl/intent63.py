"""Evidence-scoped retry. A read can never authorize an unrelated change.

Only for the existing, versioned record-set interface. Actor has no file access.
"""
import re
from . import ground62 as g
from . import resume60 as r
from ..host import digest
from .ground62 import hit, norm
# Classify only speech acts supported by a direct text witness. A compound
# request, a fresh topic or an incomplete witness is left unresolved.
NEW_TOPIC = r"\b(?:(?:can|could|would|will) you also|also|as well|in addition|different topic|look(?:ing)? for|tell me about (?:a|the|an)|find (?:a|an|me)|somewhere|something (?:different|new)|go somewhere|start over|some place|anywhere else)\b|另一个需求|还要|还需要|顺便|また別"
MIXED = r"\b(?:but|however|except|unless|excepting|although|provided|as long as|and then|besides|with|without|if so|then|i need|i want|i would like|i'?d like|send|give|tell|show|can (?:we|i|you)|(?:could|may|would) (?:we|i|you)|please (?:get|provide|share|add)|remember|rather|prefer (?:a|the)|actually|i require|only)\b|不过|但是|同时|告诉我|还想|以及|ただし"
ANY = r"\b(?:(?:do not|don['’]?t) (?:mind|care)|does(?:n['’]?t| not) matter|no preference|(?:any|either|whatever|anything) (?:\w+ ){0,3}(?:is fine|would be fine|will be fine|works|is ok|is okay|will do|would do))\b|无所谓|不限|都可以|どれでも"
PLAIN_ANY = r"^(?:(?:yes|no)[, ]+)?(?:any|either|whatever|anything|no preference|any one|都行|随便|不限|どちらでも)[\W_]*$"
YES = r"^(?:yes|yeah|please|ok(?:ay)?|sure|that (?:would be|sounds) (?:great|good|nice)|可以|好的|好啊|是的|はい)(?:[\W_]+(?:please|thank you|thanks|that (?:would be|sounds) (?:great|good|nice)|yes|谢谢))*[\W_]*$"
HAS_CHOICE = r"\b(?:would you like (?:me )?to|should i|shall i|do you want me to|want (?:me to|a)|can i|may i)\b|需要我|要我|是否|ましょうか"
# No resource or domain vocabulary. Never infer a request from the preview position.
POINT = r"\b(?:it|its|that|that one|this|there|they|their|them|this one|the one)\b|它|这家|这一个|那家|那里|这个|それ"
ANOTHER = r"\b(?:anything else(?: available)?|something else|other|another|different|alternatives?|what else)\b|其他|其它|另外一个|别的|ほか|別の"
REPEAT = r"\b(?:repeat|same (?:search|results|criteria)|list (?:them|those|these)|how many (?:are there|results|matches|options))\b|重复|照旧|再列出|还有几个|一覧"
REFERENCE = r"\b(?:ref(?:erence)? (?:number|no|code)|confirmation (?:number|code)|receipt|voucher|transaction|reservation|confirmation)\b|订单号|凭证|回执|确认号"
INVOKE = r"\b(?:go ahead|do that|make it|proceed|accept it|confirm it|finish it|place it|arrange it|set it up)\b|就办吧|下单|请确认"


def field_in(k, text):
    """Schema supplies the name. Accept missing whitespace but not substrings."""
    name = norm(k).replace(' ', '')
    toks = norm(text).split()
    if not name:
        return False
    if re.search('[\u3040-ヿ㐀-鿿]', name):
        return name in norm(text)
    return any((''.join(toks[i:i + size]) == name for i in range(len(toks)) for size in range(1, 5)))


def asked(c, msg):
    if not hit(r'[?？]|(?:请问|什么|哪|是否|希望)|\b(?:what|which|prefer|would you|do you)\b', msg):
        return

    def found(k, body):
        if field_in(k, body):
            return True
        if not r.closed(c[k]):
            return False
        vals = {norm(v) for v in c[k]['values'] if r.mentions(v, body)}
        return len([v for v in vals if not any((v != w and v in w for w in vals))]) >= 2
    parts = [s.strip() for s in re.split(r'[.!?。！？\n]', msg) if s.strip()]
    if not parts:
        return
    fields = [k for k in c if found(k, parts[-1])]
    if len(fields) == 1:
        return fields[0]
    if fields:
        return
    if len(parts) > 1:
        options = [k for k in c if found(k, msg)]
        if len(options) == 1 and hit(r"\b(?:which|preference|prefer|choose|decide)\b|偏好|哪", parts[-1]):
            return options[0]


def open_only(text):
    if hit(MIXED + '|' + NEW_TOPIC + '|' + g.OTHER + '|' + r.MUTATE, text):
        return False
    if hit(r'\b(?:recommend|suggest|pick|choose|select|must|want|need|search|look up)\b|推荐|帮我选|还需要', text):
        return False
    if hit(r'[?？]|\b(?:nor|and|or|plus|whether|require|want|need|instead|rather|avoid|ideally|except|preferred|cheapest|nearest|under|between)\b|并且|另外', text):
        return False
    if not (hit(ANY, text) or hit(PLAIN_ANY, text)):
        return False
    # After a complete answer, a second request cannot inherit its permission.
    units = [v.strip() for v in re.split(r'[.;!。！\n]', text) if v.strip()]
    if len(units) > 1 and any((not hit(r"^(?:thank you|thanks|please|no|yes|anywhere|either one is fine|谢谢)$", u) for u in units[1:])):
        return False
    return True


def rights(c, j, prior, parent, attr):
    """Prohibit implicit widening, including when a valid filter returned zero hits."""
    if prior['a'] != prior['b']:
        return
    before = prior['a']
    changed = sorted((k for k in set(before) | set(parent) if before.get(k) != parent.get(k)))
    if not changed:
        return dict(changed=[], allowed=[], source='same_parameters')
    # Suppression of a malformed, unrequested value only. No permission to
    # delete a supported or user-specified value even after an empty response.
    if changed != [attr] or attr in parent or attr not in before or (not r.closed(c[attr])):
        return
    if r.mentions(before[attr], r.userturns(j['question'])):
        return
    if any((r.same(c[attr], before[attr], v) for v in c[attr]['values'])):
        return
    return dict(changed=changed, allowed=[attr], source='unrequested_out_of_domain')


def narrow(j, base, p, cat):
    opts, why = g.candidates(j, base, p, cat)
    if not g.eligible(p):
        return (None, 'outside')
    if why not in ('review', 'missing_item_or_permission', 'no_grounded_action', 'missing_exclusion_target'):
        return (None, why)
    text = r.plain(r.userturns(j['follow']))
    msg = j['announcement']
    op = j['operation']
    c = cat.metadata(op)
    initial = base['pair']
    parent = p['pair']['a']
    if hit(NEW_TOPIC + '|' + REFERENCE + '|' + INVOKE, text):
        return (None, 'scope_or_effect')
    if not isinstance(p['raw']['b'], dict) or p['notes']['changes'] or any((v not in ('', None) for v in (p['raw']['b'].get('edits') or {}).values())):
        return (None, 'pending_edit')
    attr = asked(c, msg)
    flags = p['intervention']['consumer_plan']
    facts = r.terms(c, text, flags, parent, initial)
    if facts is None:
        return (None, 'unknown_filter')
    if any((not r.same(c[k], parent.get(k), v) for k, v in facts.items())):
        return (None, 'requires_new_value')
    auth = rights(c, j, initial, parent, attr)
    if not auth:
        return (None, 'unlicensed_parent_change')
    if hit(r.MUTATE + '|' + INVOKE, msg) and (not hit(r.READ, text)):
        return (None, 'possible_effect')
    item, source = g.binding(cat.registry.display[op][1], j, p['binding'], p['trace']['a']['event'], base['trace']['a']['event'])
    if source in ('ambiguous', 'conflict', 'stale'):
        return (None, source)

    def permit(intent, basis, ref=None):
        if auth['changed'] and intent != 'OPEN':
            return (None, 'unlicensed_parent_change')
        return (dict(intent=intent, basis=basis, object=ref, args=dict(parent), patch={}, facts=facts, authority=auth, asked=attr), basis)
    if open_only(text):
        if attr and attr not in parent and (not facts) and (source == 'no_item') and (not hit(r.MUTATE + '|' + g.OTHER, msg)) and (not any((field_in(k, text) for k in c if k != attr))):
            return permit('OPEN', 'explicit_open')
        return (None, 'unbound_answer')
    if hit(g.OPEN, text) and (not hit(ANOTHER, text)) and (not hit(g.CHOOSE, text)):
        return (None, 'compound_or_unspecific')
    if hit(ANOTHER, text):
        if 'OTHER' not in opts or not item:
            return (None, 'missing_exclusion_target')
        if hit(r.STOP + '|' + MIXED + '|' + g.DENY, text) or hit(r'\b(?:how|when|where|why|whose)\b', text):
            return (None, 'mixed_exclusion')
        if source not in ('offer', 'user'):
            return (None, 'missing_exclusion_target')
        return permit('OTHER', source, item)
    if hit(g.NEG, text) or p['notes']['action'] == 'EXCLUDE':
        return (None, 'negative_or_exclusion')
    if item and 'FOCUS' in opts:
        if hit(g.CHOOSE + '|' + r.BROAD, text):
            return (None, 'different_item')
        if source == 'adjacent_offer':
            prev = j['question'].split('\n')[-1]
            if any((field_in(k, prev) or (r.closed(sp) and any((r.mentions(v, prev) for v in sp['values']))) for k, sp in c.items())):
                return (None, 'intervening_preference')
        if source == 'user' or (hit(POINT, text) and (not hit(g.LIST, text))) or hit(g.ACCEPT, text):
            return permit('FOCUS', source, item)
    if item:
        return (None, 'unresolved_item')
    if hit(YES, text) and hit(HAS_CHOICE, msg) and hit(g.CHOOSE, msg) and (not hit(r.MUTATE + '|' + g.OTHER, msg)) and (len(re.findall('[?？]', msg)) == 1):
        return permit('CHOOSE', 'confirmed_delegation')
    if 'CHOOSE' in opts and hit(r"\b(?:one of (?:them|those|these)|you (?:pick|choose)|pick one|choose one|any one (?:is|will|would))\b|任选|帮我选|推荐其中", text) and (not hit(r.BROAD + '|' + r.STOP, text)) and (not facts):
        return permit('CHOOSE', 'explicit_delegation')
    if attr and set(facts) == {attr} and (attr in parent) and (not hit(r.READ + '|' + r.SINGLE + '|' + MIXED + '|' + r.STOP, text)) and (not re.search(r'[?？]', text)):
        return permit('FILTER', 'confirmed_current_filter')
    if 'LIST' in opts and hit(REPEAT, text) and (not facts):
        return permit('LIST', 'repeat_set')
    return (None, why if why != 'review' else 'weak_witness')
