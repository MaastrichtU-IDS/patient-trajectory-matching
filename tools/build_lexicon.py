#!/usr/bin/env python3
"""E1b: build the extractor's derived lexicon from pinned external releases and the cohort's concept catalogue.

    python tools/build_lexicon.py pin SOURCE --releases ~/ptm-local/lexicons       # write tools/extraction/pins/SOURCE.json
    python tools/build_lexicon.py fetch-wikidata --releases ~/ptm-local/lexicons   # the ATC-name query, saved as a release
    python tools/build_lexicon.py build --releases ~/ptm-local/lexicons [--cohort PATH] [--output PATH]
    python tools/build_lexicon.py verify                                          # committed lexicon vs pins and catalogue

Sources (licences as obtained; full releases stay OUTSIDE the repository, in `--releases`):
- `hgnc`: HGNC complete set, CC0 1.0: gene symbols (case-sensitive), approved names, previous and alias symbols of the
  catalogue's genes;
- `orphadata`: Orphadata product 1 (nomenclature), en, nl, fr, CC BY 4.0: names and synonyms of the catalogue's ORPHA codes;
- `mondo`: Mondo 2026-11-03, CC BY 4.0: labels and exact synonyms of the nodes that cross-reference the catalogue's OMIM
  and Orphanet codes;
- `wikidata`: a SPARQL snapshot, CC0 1.0: en, nl and fr labels and aliases of the items carrying the catalogue's ATC codes;
- `medspacy`: medspaCy 1.3.1's ConText and section data (MIT), copied into `tools/extraction/data/medspacy/` and pinned
  there; it holds rules, not lexicon terms;
- HPO is excluded until the owner rules on its licence (`HPO_SLOT`: no release is read).

Each source has a pin file, `tools/extraction/pins/<source>.json` (`version`, `retrieved_from`, `retrieved_date`,
`license`, `attribution`, `files`: name to {sha256, bytes}). The build refuses a release whose digest differs
(`LEXICON_PIN_MISMATCH`). The cohort's catalogue is the other allowed source: its labels and coding displays (not
ICD-10's or OMIM's, which are formal names), read from the cohort's `concepts` only, pinned by the catalogue's digest.

The lexicon's provenance lists only these sources and the catalogue. Nothing here opens or imports the generator (a test
checks the source). The project's own additions are not here: they are `tools/extraction/data/operational_additions.json` and `informed_additions.json`.
Only a small derived subset (the catalogue's concepts) is committed, with attribution (`tools/extraction/data/NOTICE.md`).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
EXTRACTION = ROOT / 'tools/extraction'
PINS = EXTRACTION / 'pins'
LEXICON = EXTRACTION / 'data/lexicon.json'
DEFAULT_COHORT = ROOT / 'demos/mockups/data/synthetic-paediatric-rare.json'
SCHEMA = 'e1b-lexicon-1'
HPO_SLOT = None  # an HPO release, when the owner permits a derived subset: no code path reads one in E1b
LANGS = ('en', 'nl', 'fr')
SKIP_KINDS = ('measurement', 'drug_class')
SKIP_SYSTEMS = ('ICD-10', 'OMIM')
RETRIEVED = '2026-11-30'
SOURCES = {
    'hgnc': {'files': ['hgnc/hgnc_complete_set.txt'], 'license': 'https://creativecommons.org/publicdomain/zero/1.0/',
             'retrieved_from': ['https://storage.googleapis.com/public-download-files/hgnc/tsv/tsv/hgnc_complete_set.txt'],
             'attribution': 'HGNC (HUGO Gene Nomenclature Committee), https://www.genenames.org, CC0 1.0'},
    'orphadata': {'files': [f'orphadata/{lang}_product1.xml' for lang in LANGS],
                  'license': 'https://creativecommons.org/licenses/by/4.0/',
                  'retrieved_from': [f'https://www.orphadata.com/data/xml/{lang}_product1.xml' for lang in LANGS],
                  'attribution': 'Orphadata: Free access data from Orphanet. (c) INSERM 1999. Available on '
                                 'http://www.orphadata.com. Data version 2026-06-23 (JDBOR). CC BY 4.0'},
    'mondo': {'files': ['mondo/mondo.json'], 'license': 'https://creativecommons.org/licenses/by/4.0/',
              'retrieved_from': ['https://purl.obolibrary.org/obo/mondo.json'],
              'attribution': 'Mondo Disease Ontology (Monarch Initiative), release 2026-11-03, CC BY 4.0'},
    'wikidata': {'files': ['wikidata/atc_names.json'], 'license': 'https://creativecommons.org/publicdomain/zero/1.0/',
                 'retrieved_from': ['https://query.wikidata.org/sparql (the query in tools/build_lexicon.py, atc_query)'],
                 'attribution': 'Wikidata, https://www.wikidata.org, CC0 1.0'},
}
ATTRIBUTION_ONLY = {'medspacy': {
    'files': ['tools/extraction/data/medspacy/en_context_rules.json', 'tools/extraction/data/medspacy/nl_context_rules.json',
              'tools/extraction/data/medspacy/en_section_patterns.json', 'tools/extraction/data/medspacy/LICENSE'],
    'license': 'https://opensource.org/license/mit',
    'retrieved_from': ['PyPI sdist medspacy-1.3.1 (sha256 976599d9446e98018b311951cfa926be5a59d0c140967b828fe98bc4bada40fe), '
                       'resources/en and resources/nl; the Dutch rules are from mi-erasmusmc/medspacy_dutch (MIT)'],
    'attribution': 'medspaCy (c) 2020 medspacy, MIT; Dutch ConText rules (c) 2024 Erasmus MC Department of Medical '
                   'Informatics, MIT. The French rules in medspaCy are not used: their upstream declares no licence.'}}


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')


class PinMismatch(Exception):
    code = 'LEXICON_PIN_MISMATCH'


def pin_path(source):
    return PINS / f'{source}.json'


def make_pin(source, base):
    spec = {**SOURCES, **ATTRIBUTION_ONLY}[source]
    files = {}
    for rel in spec['files']:
        path = (ROOT / rel) if source in ATTRIBUTION_ONLY else (Path(base) / rel)
        files[rel] = {'sha256': sha256_file(path), 'bytes': path.stat().st_size}
    pin = {'source': source, 'version': version_of(source, base), 'retrieved_from': spec['retrieved_from'],
           'retrieved_date': RETRIEVED, 'license': spec['license'], 'attribution': spec['attribution'], 'files': files}
    pin_path(source).write_text(json.dumps(pin, indent=1, sort_keys=True, ensure_ascii=False) + '\n', encoding='utf-8')
    return pin


def version_of(source, base):
    if source == 'orphadata':
        head = (Path(base) / 'orphadata/nl_product1.xml').read_text(encoding='utf-8')[:400]
        return 'JDBOR ' + head.split('date="')[1].split('"')[0]
    if source == 'mondo':
        return '2026-11-03'
    if source == 'hgnc':
        with open(Path(base) / 'hgnc/hgnc_complete_set.txt', encoding='utf-8') as f:
            return 'complete set, latest date_modified ' + max(r['date_modified'] for r in csv.DictReader(f, delimiter='\t'))
    if source == 'wikidata':
        return json.loads((Path(base) / 'wikidata/atc_names.json').read_text(encoding='utf-8'))['snapshot_date']
    return '1.3.1'


def load_pinned(source, base):
    """The release files of `source` under `base`, each checked against its pin; {relative name: Path}."""
    pin = json.loads(pin_path(source).read_text(encoding='utf-8'))
    out = {}
    for rel, meta in pin['files'].items():
        path = Path(base) / rel
        if not path.exists() or sha256_file(path) != meta['sha256']:
            raise PinMismatch(f'{source}:{rel}')
        out[rel] = path
    return pin, out


# The catalogue.

def catalogue_of(cohort_path):
    """The concept catalogue of a cohort file: its `concepts` and nothing else."""
    return json.loads(Path(cohort_path).read_text(encoding='utf-8'))['concepts']


def catalogue_sha256(concepts):
    return hashlib.sha256(canonical(concepts)).hexdigest()


def code_index(concepts, system):
    """{code: concept id} for a coding system of the catalogue."""
    return {c['code']: cid for cid, v in concepts.items() for c in v['codings'] if c['system'] == system}


def usable(surface):
    return len(surface.strip()) >= 4


def noisy(surface):
    """A chemical or code-like alias (digits, brackets, commas, more than four words): not a word a letter would use."""
    return any(c.isdigit() or c in '()[],®' for c in surface) or len(surface.split()) > 4


def term(surface, lang, concept, source, case_sensitive=False):
    """A term; an all-capitals surface is an abbreviation and matches only in capitals."""
    surface = surface.strip()
    case_sensitive = case_sensitive or surface.isupper()
    return {'surface': surface, 'lang': lang, 'concept': concept, 'source': source,
            **({'case_sensitive': True} if case_sensitive else {})}


def catalogue_terms(concepts):
    out = []
    for cid, v in concepts.items():
        if v['kind'] in SKIP_KINDS or cid.startswith('gene:'):
            continue
        displays = {c['display'] for c in v['codings'] if c['system'] not in SKIP_SYSTEMS}
        for s in sorted({v['label']} | displays):
            plain = s.split(' (')[0]
            for form in sorted({s, plain}):
                if usable(form):
                    # `role`: the concept's own label outranks another concept's coding display on a shared form
                    out.append({**term(form, 'en', cid, 'catalogue'), 'role': 'label' if s == v['label'] else 'display'})
    return out


# The pinned sources.

def hgnc_terms(path, concepts):
    genes = {cid[5:]: cid for cid in concepts if cid.startswith('gene:')}
    out = []
    with open(path, encoding='utf-8', newline='') as f:
        for row in csv.DictReader(f, delimiter='\t'):
            symbols = [row['symbol']] + [x for k in ('prev_symbol', 'alias_symbol') for x in row[k].split('|') if x]
            if row['symbol'] in genes:
                cid = genes[row['symbol']]
                for s in symbols:
                    if len(s) >= 4:
                        out.append(term(s, 'en', cid, 'hgnc', case_sensitive=True))
                out.append(term(row['name'], 'en', cid, 'hgnc'))
    return out


def orphadata_terms(paths, concepts):
    orpha = {c.split(':')[1]: cid for c, cid in code_index(concepts, 'ORPHA').items()}
    out = []
    for rel, path in sorted(paths.items()):
        lang = rel.split('/')[1][:2]
        for _, el in ET.iterparse(path):
            if el.tag != 'Disorder':
                continue
            code = el.findtext('OrphaCode')
            if code in orpha:
                names = [n.text for n in el.findall('Name') if n.text]
                names += [s.text for s in el.findall('SynonymList/Synonym') if s.text]
                out += [term(n, lang, orpha[code], 'orphadata') for n in names if usable(n)]
            el.clear()
    return out


def mondo_terms(path, concepts):
    wanted = {f'OMIM:{c}': cid for c, cid in code_index(concepts, 'OMIM').items()}
    wanted.update({f'Orphanet:{c.split(":")[1]}': cid for c, cid in code_index(concepts, 'ORPHA').items()})
    out = []
    graph = json.loads(Path(path).read_text(encoding='utf-8'))['graphs'][0]
    for node in graph['nodes']:
        meta = node.get('meta') or {}
        if meta.get('deprecated') or node.get('type') != 'CLASS':
            continue
        refs = [x['val'] for x in meta.get('xrefs', [])]
        hit = sorted({wanted[r] for r in refs if r in wanted})
        if len(hit) != 1:
            continue
        names = [node.get('lbl')] + [s['val'] for s in meta.get('synonyms', []) if s['pred'] == 'hasExactSynonym']
        out += [term(n, 'en', hit[0], 'mondo') for n in names if n and usable(n) and not noisy(n)]
    return out


def atc_query(codes):
    values = ' '.join(f'"{c}"' for c in sorted(codes))
    return ('SELECT ?code ?lang ?label WHERE { VALUES ?code { ' + values + ' } ?item wdt:P267 ?code . '
            '{ ?item rdfs:label ?label } UNION { ?item skos:altLabel ?label } BIND(LANG(?label) AS ?lang) '
            'FILTER(?lang IN ("en","nl","fr")) } ORDER BY ?code ?lang ?label')


def fetch_wikidata(base, cohort_path):
    concepts = catalogue_of(cohort_path)
    query = atc_query(code_index(concepts, 'ATC'))
    url = 'https://query.wikidata.org/sparql?' + urllib.parse.urlencode({'query': query, 'format': 'json'})
    request = urllib.request.Request(url, headers={'User-Agent': 'ptm-lexicon-builder/1.0 (research)'})
    rows = json.loads(urllib.request.urlopen(request, timeout=120).read())['results']['bindings']
    doc = {'snapshot_date': RETRIEVED, 'query': query,
           'rows': [{'code': r['code']['value'], 'lang': r['lang']['value'], 'label': r['label']['value']} for r in rows]}
    path = Path(base) / 'wikidata/atc_names.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical(doc))
    return len(doc['rows'])


def wikidata_terms(path, concepts):
    atc = code_index(concepts, 'ATC')
    rows = json.loads(Path(path).read_text(encoding='utf-8'))['rows']
    return [term(r['label'], r['lang'], atc[r['code']], 'wikidata') for r in rows if usable(r['label']) and not noisy(r['label'])]


# Build and verify.

def build(base, cohort_path):
    concepts = catalogue_of(cohort_path)
    sources, terms = [], []
    readers = {'hgnc': lambda p: hgnc_terms(next(iter(p.values())), concepts),
               'orphadata': lambda p: orphadata_terms(p, concepts),
               'mondo': lambda p: mondo_terms(next(iter(p.values())), concepts),
               'wikidata': lambda p: wikidata_terms(next(iter(p.values())), concepts)}
    for source in SOURCES:
        pin, files = load_pinned(source, base)
        found = readers[source](files)
        terms += found
        sources.append({'id': source, 'pin': f'tools/extraction/pins/{source}.json',
                        'pin_sha256': sha256_file(pin_path(source)), 'license': pin['license'], 'term_count': len(found)})
    found = catalogue_terms(concepts)
    terms += found
    sources.append({'id': 'catalogue', 'catalogue_sha256': catalogue_sha256(concepts), 'term_count': len(found),
                    'license': 'project (the cohort\'s own concept catalogue: labels and coding displays)'})
    unique = {}
    for t in terms:
        unique[(t['surface'], t['concept'], t['source'], t['lang'], t.get('case_sensitive', False), t.get('role', ''))] = t
    ordered = [unique[k] for k in sorted(unique, key=lambda k: tuple(str(x) for x in k))]
    return {'schema': SCHEMA, 'hpo': 'excluded until the owner rules on its licence', 'sources': sources, 'terms': ordered}


def verify(lexicon_path=LEXICON, cohort_path=DEFAULT_COHORT):
    """Problems of the committed lexicon: a source without a pin or with a changed pin, a provenance outside the pinned
    sources and the catalogue, a changed catalogue, a concept outside the catalogue; [] when sound."""
    lexicon = json.loads(Path(lexicon_path).read_text(encoding='utf-8'))
    concepts = catalogue_of(cohort_path)
    problems = []
    allowed = set(SOURCES) | {'catalogue'}
    for s in lexicon['sources']:
        if s['id'] not in allowed:
            problems.append(f"UNPINNED_SOURCE:{s['id']}")
        elif s['id'] == 'catalogue':
            if s['catalogue_sha256'] != catalogue_sha256(concepts):
                problems.append('CATALOGUE_CHANGED')
        elif not pin_path(s['id']).exists() or sha256_file(pin_path(s['id'])) != s['pin_sha256']:
            problems.append(f"PIN_CHANGED:{s['id']}")
    for t in lexicon['terms']:
        if t['source'] not in allowed:
            problems.append(f"TERM_SOURCE:{t['source']}")
        if t['concept'] not in concepts:
            problems.append(f"UNKNOWN_CONCEPT:{t['concept']}")
    for source, spec in ATTRIBUTION_ONLY.items():
        pin = json.loads(pin_path(source).read_text(encoding='utf-8'))
        for rel, meta in pin['files'].items():
            if sha256_file(ROOT / rel) != meta['sha256']:
                problems.append(f'DATA_CHANGED:{rel}')
    return sorted(set(problems))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('command', choices=('pin', 'fetch-wikidata', 'build', 'verify'))
    ap.add_argument('source', nargs='?')
    ap.add_argument('--releases', default=str(Path.home() / 'ptm-local/lexicons'))
    ap.add_argument('--cohort', default=str(DEFAULT_COHORT))
    ap.add_argument('--output', default=str(LEXICON))
    args = ap.parse_args(argv)
    if args.command == 'pin':
        print(json.dumps(make_pin(args.source, args.releases)['files'], indent=1))
    elif args.command == 'fetch-wikidata':
        print('rows', fetch_wikidata(args.releases, args.cohort))
    elif args.command == 'build':
        lexicon = build(args.releases, args.cohort)
        Path(args.output).write_text(json.dumps(lexicon, indent=1, sort_keys=True, ensure_ascii=False) + '\n', encoding='utf-8')
        print(json.dumps({s['id']: s['term_count'] for s in lexicon['sources']}), 'terms', len(lexicon['terms']))
    else:
        problems = verify(args.output, args.cohort)
        print(json.dumps(problems))
        return 1 if problems else 0
    return 0


if __name__ == '__main__':
    sys.exit(main())
