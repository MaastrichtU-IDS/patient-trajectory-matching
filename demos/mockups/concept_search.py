"""Terminology search over a served store's concept closure (W8): an index built once per snapshot, and a search that
ranks exactly as the trajectory page's own `searchConcepts` (shared/core.js) does.

Standard library only; no HTTP here (`workspace_server.py` serves it) and no DuckDB (the caller reads the rows).

**The index** (`build_index`) holds the concepts of the store's closure that the cohort's concept table labels and that
are of the page's six searchable kinds. For each it keeps the label, kind and codings from the cohort file, and
`narrower`, the concepts below it in the **store's** closure. The closure puts each medicine under its classes, which
the page's own `parents` do not.

**Profile `ptm-concept-search-1.0`** (one answer):
`{"profile", "dataset", "snapshot_id", "query", "kinds", "limit", "results": [{"id", "label", "kind", "score", "hit",
"narrower", "patients"?}], "truncated"}`.

- `patients` is the number of patients with a record of the concept in this dataset, from any source, letter mentions
  included.
- It is present only for the synthetic cohort (kind `synthetic-trajectory`, manifest `dataset_id`
  `synthetic-paediatric-rare-v0`, and the cohort's bytes equal to the committed generator's output). It is never present
  for gene concepts, where a test or report is not a finding.
- The count is synthetic-only and not disclosure-controlled.
- SR6: putting any non-synthetic dataset on this route needs a D50-style disclosure review first, and its default is no
  counts at all. Counts there are allowed only under a closure-wide rule (a minimum cell of at least 10, plus hiding
  related counts or rounding, tested against parent-minus-children differencing and zero counts), a rate-limit and log
  review, a disclosure review naming the dataset's data-use terms, and the owner's OK.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import threading
from urllib.parse import parse_qsl

HERE = Path(__file__).resolve().parent
PROFILE = 'ptm-concept-search-1.0'
SYNTHETIC_DATASET = 'synthetic-paediatric-rare-v0'   # store_trajectory.SYNTHETIC_DATASET (checked equal in the tests)
SEARCH_KINDS = ('phenotype', 'diagnosis', 'medication', 'drug_class', 'gene', 'measurement')
MAX_INDEX_CONCEPTS = 20_000
MAX_TARGET = 512          # bytes of the request target (path and query)
MAX_QUERY = 64            # characters of `q` after trimming
MAX_LIMIT, DEFAULT_LIMIT = 25, 10
MAX_FIELDS = 4
SEARCH_CONCURRENCY = 8
PARAMETERS = ('q', 'kinds', 'limit')
GENERATOR = HERE / 'synthetic' / 'generate.py'


class SearchError(ValueError):
    """A refused search, as its HTTP status and code."""

    def __init__(self, code, status=400):
        super().__init__(code)
        self.code, self.status = code, status


# ------------------------------------------------------------------ counts: off unless the data are the synthetic cohort

_GENERATED = {}
_GENERATED_LOCK = threading.Lock()


def generator_text(path=None):
    """The committed generator's fresh output as UTF-8 bytes: the text `generate.py --check` compares. Memoised per
    process. None if the generator cannot be loaded or run (then no counts, never an error)."""
    key = str(path or GENERATOR)
    with _GENERATED_LOCK:
        if key not in _GENERATED:
            try:
                spec = importlib.util.spec_from_file_location('_w8_synthetic_generate', key)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                data = module.serialise(module.build(module.SEED), module.SEED)
                _GENERATED[key] = (json.dumps(data, indent=1, ensure_ascii=False, sort_keys=False) + '\n').encode('utf-8')
            except Exception:  # noqa: BLE001 - no generator, no counts
                _GENERATED[key] = None
        return _GENERATED[key]


def counts_allowed(kind, manifest_dataset_id, cohort_bytes):
    """Whether `patients` may be given: only for kind `synthetic-trajectory`, a snapshot whose manifest names the
    synthetic id, and a cohort whose bytes equal the committed generator's output. False otherwise (the default)."""
    if kind != 'synthetic-trajectory' or manifest_dataset_id != SYNTHETIC_DATASET or not isinstance(cohort_bytes, bytes):
        return False
    expected = generator_text()
    return expected is not None and cohort_bytes == expected


# ------------------------------------------------------------------ the index

class Index:
    """An immutable search index: entries in the cohort table's order, and whether counts are given."""

    def __init__(self, entries, counts, unlabelled):
        self.entries = tuple(entries)
        self.counts = counts
        self.unlabelled = unlabelled
        self.by_id = {e['id']: e for e in self.entries}


def build_index(cohort_concepts, closure_rows, postings_rows, counts):
    """The index (see the module docstring). `closure_rows` are (concept, ancestor) rows of `concept_closure`;
    `postings_rows` (concept, patients) rows, read only when `counts` is true (pass None otherwise). `counts` has no
    default: the caller passes `counts_allowed(...)`."""
    if type(counts) is not bool:
        raise TypeError('counts must be a bool')
    in_closure, narrower = set(), {}
    for concept, ancestor in closure_rows:
        in_closure.add(concept)
        in_closure.add(ancestor)
        if concept != ancestor:
            narrower.setdefault(ancestor, set()).add(concept)
    patients = dict(postings_rows) if counts else {}
    entries, unlabelled = [], sorted(c for c in in_closure if c not in cohort_concepts)
    for cid, c in cohort_concepts.items():
        if cid not in in_closure or c.get('kind') not in SEARCH_KINDS:
            continue
        entry = {'id': cid, 'label': c['label'], 'kind': c['kind'],
                 'codings': tuple({'system': k['system'], 'code': k['code'], 'display': k['display']} for k in c.get('codings', ())),
                 'narrower': sorted(narrower.get(cid, ()))}
        if counts and c['kind'] != 'gene':
            entry['patients'] = int(patients.get(cid, 0))
        entries.append(entry)
    if len(entries) > MAX_INDEX_CONCEPTS:
        raise SearchError('INDEX_TOO_LARGE', 503)
    return Index(entries, counts, unlabelled)


# ------------------------------------------------------------------ the search: core.js searchConcepts, ported

_SCHEME = re.compile(r'^[a-z]+:')
_WORDS = re.compile(r'[\s-]+')


def score_entry(entry, q):
    """(score, hit) of one entry for a non-empty lowercased query, by searchConcepts' rules and order."""
    score, hit = 0, None
    for c in entry['codings']:
        code = c['code'].lower()
        bare = _SCHEME.sub('', code, count=1)
        if code == q or bare == q:
            score, hit = 100, c
            break
        if (code.startswith(q) or bare.startswith(q)) and score < 80:
            score, hit = 80, c
        if q in c['display'].lower() and score < 40:
            score, hit = 40, c
    name = entry['label'].lower()
    if name.startswith(q):
        score = max(score, 70)
    elif any(w.startswith(q) for w in _WORDS.split(name)):
        score = max(score, 55)
    elif q in name:
        score = max(score, 35)
    return score, hit


def search(index, q, kinds, limit):
    """[(entry, score, hit)] for the lowercased, trimmed query `q`, best first, at most `limit` (None: all)."""
    scored = []
    for e in index.entries:
        if e['kind'] not in kinds:
            continue
        score, hit = score_entry(e, q)
        if score:
            scored.append((e, score, hit))
    scored.sort(key=lambda x: (-x[1], x[0]['label'].casefold(), x[0]['label']))
    return scored if limit is None else scored[:limit]


# ------------------------------------------------------------------ the request

def is_printable_ascii(text):
    return all(0x20 <= ord(ch) <= 0x7E for ch in text)


def normalise_query(raw):
    """`q` trimmed and lowercased, or SearchError."""
    if raw is None:
        raise SearchError('QUERY_REQUIRED')
    if not is_printable_ascii(raw):
        raise SearchError('QUERY_NOT_ASCII')
    q = raw.strip()
    if not q:
        raise SearchError('QUERY_REQUIRED')
    if len(q) > MAX_QUERY:
        raise SearchError('QUERY_TOO_LONG')
    return q.lower()


def parse_request(query):
    """(q, kinds, limit) from a raw query string, strictly parsed, or SearchError."""
    if query == '':
        fields = []
    else:
        try:
            fields = parse_qsl(query, keep_blank_values=True, strict_parsing=True, errors='strict',
                               max_num_fields=MAX_FIELDS)
        except (ValueError, UnicodeDecodeError):  # UnicodeDecodeError is a ValueError; named for the reader
            raise SearchError('MALFORMED_QUERY') from None
    seen = {}
    for name, value in fields:
        if name == '':
            raise SearchError('MALFORMED_QUERY')
        if name not in PARAMETERS:
            raise SearchError('UNKNOWN_PARAMETER')
        if name in seen:
            raise SearchError('DUPLICATE_PARAMETER')
        seen[name] = value
    q = normalise_query(seen.get('q'))
    kinds = SEARCH_KINDS
    if 'kinds' in seen:
        listed = seen['kinds'].split(',')
        if len(listed) > len(SEARCH_KINDS) or any(k not in SEARCH_KINDS for k in listed):
            raise SearchError('INVALID_KIND')
        if len(set(listed)) != len(listed):
            raise SearchError('DUPLICATE_KIND')
        kinds = tuple(listed)
    limit = DEFAULT_LIMIT
    if 'limit' in seen:
        raw = seen['limit']
        if not re.fullmatch(r'[0-9]{1,4}', raw) or not 1 <= int(raw) <= MAX_LIMIT:
            raise SearchError('INVALID_LIMIT')
        limit = int(raw)
    return q, kinds, limit


def answer(dataset_id, snapshot_id, index, q, kinds, limit):
    """The profile's answer for one search."""
    found = search(index, q, kinds, None)
    results = []
    for e, score, hit in found[:limit]:
        r = {'id': e['id'], 'label': e['label'], 'kind': e['kind'], 'score': score,
             'hit': dict(hit) if hit else None, 'narrower': list(e['narrower'])}
        if 'patients' in e:
            r['patients'] = e['patients']
        results.append(r)
    return {'profile': PROFILE, 'dataset': dataset_id, 'snapshot_id': snapshot_id, 'query': q, 'kinds': list(kinds),
            'limit': limit, 'results': results, 'truncated': len(found) > limit}
