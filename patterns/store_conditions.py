"""The one entry point for the store's match requests with conditions beyond `execution_store`'s own (D38).

The request language grows in modules no build loads (D34's build reuse): rises and falls in
`store_conditions_relative` (profile 1.2, D36), gene steps in `store_conditions_gene` (D38), and further profiles in
their own modules. A caller calls this module only (`store_parity.py`, the trajectory page's server, the tools), which
routes each request by its conditions' profile to the one module that answers it; that module hands what it does not
answer on unchanged, so the answer to any other request is byte-identical to calling the module directly.

Routing, by `conditions['profile']`:
- `execution-store-conditions-gene-1.0`: `store_conditions_gene`;
- `execution-store-conditions-gene-coded-1.0` (gene steps under coded only, D42): `store_conditions_gene`, which runs
  D39's hooks from `store_conditions_coded` with the kinds the request leaves out;
- `execution-store-conditions-1.3` (coded only: letter mentions left out of every step, D39): `store_conditions_coded`;
- every other request (none, 1.0, 1.1, 1.2): `store_conditions_relative`, which hands all but 1.2 to
  `execution_store`.

- W17: a request with a negative step (`polarity: "absent"`, whatever its profile): `store_negatives`, which answers
  the plain profile and profile 1.3 without step entries and refuses every other by name. The gate is
  `store_negatives.is_negative_request`; every other request is routed as before, byte for byte.

Each module is imported when a request needs it.

After routing, one hook (D43): a request whose conditions give a step a count gets the routed module's answer through
`store_conditions_counts.post_pass`, which decides, where `count_narrowed_v1` can, the results D32's two-pass rule
leaves `unresolved` with STEP_CONDITION_UNCERTAIN, and binds the rule in the context (`match_context` likewise). Every
other request is the routed module's answer, untouched. Callers that skip this module keep D32's rule. The post-pass
runs in the store's worker pool when `workers > 1` (D43b), with the same answer at any worker count.
"""
from __future__ import annotations

from . import execution_store as es

GENE_PROFILE = 'execution-store-conditions-gene-1.0'
CODED_PROFILE = 'execution-store-conditions-1.3'  # D39
GENE_CODED_PROFILE = 'execution-store-conditions-gene-coded-1.0'  # D42


def _negative(query):
    """W17: whether the request has a negative step (the gate; malformed reads as no)."""
    from . import trajectory_graph as tg
    return isinstance(query, dict) and isinstance(query.get('steps'), list) and bool(tg.negative_steps(query))


def _module(conditions, query=None):
    if query is not None and _negative(query):  # W17
        from . import store_negatives as module
        return module
    profile = conditions.get('profile') if isinstance(conditions, dict) else None
    if profile in (GENE_PROFILE, GENE_CODED_PROFILE):
        from . import store_conditions_gene as module
        return module
    if profile == CODED_PROFILE:
        from . import store_conditions_coded as module
        return module
    from . import store_conditions_relative as module
    return module


def profiles():
    """Every conditions profile a request through this module may carry."""
    from . import store_conditions_relative as rc
    return [*rc.CONDITIONS_PROFILES, GENE_PROFILE, CODED_PROFILE, GENE_CODED_PROFILE]


# W17's planted defect of the dispatcher (S5 i; tools/w17_measure.py only): a request without a negative step carries a
# `negatives_id` in its context. None in every real run.
_NEGATIVES_DEFECT = None

COUNT_POST_PASS = True  # D43b: False only in tests that read the routed module's own answer through this module


def _counts(conditions):
    """D43's post-pass module when the request gives a step a count (and the post-pass is on), else None."""
    if not COUNT_POST_PASS:
        return None
    from . import store_conditions_counts as counts
    return counts if counts.has_counts(conditions) else None


def reserved_concepts(query, conditions=None):
    """W4 (R2-4): in a request whose steps list alternatives, a string concept beginning `any-of:` (a step's, an
    alternative, a widening's, or one named in the conditions' relaxations) is refused `RESERVED_CONCEPT_PREFIX`, on the
    request as sent, before routing: the gene and coded routes compile the list to its name before the engine sees the
    query, so the engine's own check (`trajectory_graph.validate_query`) does not reach them. A request without
    alternatives, or one malformed in another way, passes untouched, for the module that answers it to judge.

    W5: likewise, in a request that reads an end (`trajectory_graph.ended_steps` non-empty), a concept beginning
    `with-end:` is refused `RESERVED_CONCEPT_PREFIX`: the store compiles end-read steps to those names itself, so a
    caller's own would let a point bind such a step on the routes that compile before the engine checks.

    W6: an absence's concept (a string or a list's members) is checked with the steps', and an absence's list makes the
    request one with alternatives (`execution_store.has_alternatives`)."""
    from . import trajectory_graph as tg
    try:
        ends = tg.ended_steps(query)
    except (AttributeError, KeyError, TypeError):  # malformed: the module that answers it refuses it by name
        ends = set()
    prefixes = ([tg.ALTERNATIVES_PREFIX] if es.has_alternatives(query) else []) + ([tg.ENDED_PREFIX] if ends else [])
    if not prefixes:
        return
    named = []
    for s in query['steps']:
        c = s.get('concept') if isinstance(s, dict) else None
        named += c if type(c) is list else [c]
    for r in query.get('relations') if isinstance(query.get('relations'), list) else []:  # W6
        if isinstance(r, dict) and r.get('kind') == 'absent':
            c = r.get('concept')
            named += c if type(c) is list else [c]
    lists = [query.get('relaxations'), conditions.get('relaxations') if isinstance(conditions, dict) else None]
    for x in (x for xs in lists if isinstance(xs, list) for x in xs):
        if isinstance(x, dict):
            named.append(x.get('concept'))
    for prefix in prefixes:
        if any(type(c) is str and c.startswith(prefix) for c in named):
            raise es.StoreError('RESERVED_CONCEPT_PREFIX', prefix)


def match(store, query, windows, detail='full', chunk=es.CHUNK_PATIENTS, workers=1, conditions=None):
    """The store's answer to a match request, by the module its profile names (with D43's post-pass for counts).
    W4: the reserved prefix is refused first (`reserved_concepts`)."""
    reserved_concepts(query, conditions)
    out = _module(conditions, query).match(store, query, windows, detail, chunk, workers, conditions)
    if _NEGATIVES_DEFECT == 'context_negatives_id_always' and not _negative(query):  # W17 plant (S5 i) only
        out = {**out, 'context': {**out['context'], 'negatives_id': 'planted'}}
    counts = _counts(conditions) if not _negative(query) else None  # D43 (W17: a negative request carries no count)
    return out if counts is None else counts.post_pass(store, query, windows, chunk, conditions, out, workers)


def candidates(store, query, conditions=None):
    """The patients who could match, by the module the request's profile names."""
    return _module(conditions, query).candidates(store, query, conditions)


def match_context(store, query, windows, conditions=None):
    """What a result depends on, and its digest, by the module the request's profile names (D43: and the count rule)."""
    context = _module(conditions, query).match_context(store, query, windows, conditions)
    counts = _counts(conditions) if not _negative(query) else None  # D43
    return context if counts is None else counts.bind_context(context[0])
