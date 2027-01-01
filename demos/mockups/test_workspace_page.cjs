/* W8: the trajectory workspace on the page (trajectory/workspace.js), against values fixed in advance in the W8 plan.

   Search bridge (T-N1 to T-N5, T-N16), pairwise view (T-N6 to T-N10, T-N15, T-N19, T-N20), evidence rows (T-N11 to
   T-N13, T-N18), no change to the page's own answers (T-N14, T-B2), and a static scan (T-N17). The page's own code
   (shared/core.js, trajectory/app.js, trajectory/store_request.js) runs in node:vm contexts with a stub DOM, with and
   without workspace.js; timers and fetch are fakes, so nothing leaves the process.

     node demos/mockups/test_workspace_page.cjs [--only NAME]

   Run after demos/mockups/synthetic/generate.py. Synthetic data only. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const here = __dirname;
const COHORT_FILE = path.join(here, 'data/synthetic-paediatric-rare.json');
const COHORT_TEXT = fs.readFileSync(COHORT_FILE, 'utf8');
const COHORT = JSON.parse(COHORT_TEXT);
const read = file => fs.readFileSync(path.join(here, file), 'utf8');
const CORE = read('shared/core.js'), APP = read('trajectory/app.js').replace(/\nmain\(\);\s*$/, '\n');
const TRANSLATOR = read('trajectory/store_request.js');
const WORKSPACE_FILE = process.env.WORKSPACE_JS || path.join(here, 'trajectory/workspace.js');
const WORKSPACE = fs.readFileSync(WORKSPACE_FILE, 'utf8');
const SIX = ['phenotype', 'diagnosis', 'medication', 'drug_class', 'gene', 'measurement'];
const BOUND = ['phenotype', 'diagnosis', 'medication', 'drug_class', 'gene', 'special'];
const ANTISEIZURE = ['cannabidiol', 'carbamazepine', 'clobazam', 'fenfluramine', 'lamotrigine', 'levetiracetam', 'oxcarbazepine',
                     'phenytoin', 'stiripentol', 'topiramate', 'valproate', 'vigabatrin'];
const SCN1A_FOUND = ['C001', 'C004', 'C015', 'C017', 'C020', 'C021', 'C023', 'C027', 'C036', 'C042', 'C044', 'C047'];
const SCN1A_NEGATIVE = ['C006', 'C019', 'C029'];
const flush = () => new Promise(resolve => setImmediate(resolve));

function fakeTimers() {
  let now = 0, seq = 0;
  const queue = new Map();
  return {
    setTimeout(fn, ms) { const id = ++seq; queue.set(id, {at: now + (ms || 0), fn}); return id; },
    clearTimeout(id) { queue.delete(id); },
    async advance(ms) {
      const end = now + ms;
      for (;;) {
        await flush();
        const due = [...queue.entries()].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at || a[0] - b[0])[0];
        if (!due) break;
        queue.delete(due[0]);
        now = due[1].at;
        due[1].fn();
      }
      now = end;
      await flush();
    },
  };
}

// A page context: the page's code over `data` (default: the served cohort), with or without workspace.js.
function page({data = COHORT_TEXT, workspace = true, store = null, fetchImpl = null, documentImpl = null} = {}) {
  const timers = fakeTimers(), fetches = [];
  const stub = documentImpl || {addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }};
  const context = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, performance,
                                    setTimeout: timers.setTimeout, clearTimeout: timers.clearTimeout, DATA: data,
                                    fetch: (url, options) => { fetches.push(url); return fetchImpl ? fetchImpl(url, options) : Promise.reject(new Error('offline')); }});
  vm.runInContext(CORE + '\n' + APP + '\n' + TRANSLATOR + `
    state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
    for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
    for (const p of state.data.patients) state.patients.set(p.patient_id, p);
    state.freeText = 'present';
  `, context);
  if (store) context.STORE = store, vm.runInContext('state.store = STORE;', context);
  if (workspace) vm.runInContext(WORKSPACE, context, {filename: 'workspace.js'});
  const run = code => vm.runInContext(code, context);
  const json = code => JSON.parse(run(`JSON.stringify(${code})`));
  return {context, run, json, timers, fetches};
}

/* Fixtures in the cohort's record shape, with the cohort's own concepts. */
const C = COHORT.concepts;
const at = (date, time = '00:00') => `${date}T${time}`;
const written = date => date.split('-').reverse().join('-');
function record(pid, n, kind, cid, date, extra = {}) {
  const coding = cid ? C[cid].codings[0] : undefined;
  return {record_id: `${pid}-R${String(n).padStart(4, '0')}`, source: 'ehr', kind, ...(coding ? {coding} : {}),
          label_as_recorded: cid ? C[cid].label : kind,
          occurred: {earliest: at(date), latest: at(date, '23:59'), precision: 'day', as_written: written(date)},
          recorded_at: at(date, '12:00'), available_at: at(date, '12:30'), status: 'final', ...extra};
}
const condition = (pid, n, cid, date, extra) => record(pid, n, 'condition', cid, date, extra);
const order = (pid, n, cid, date, extra) => record(pid, n, 'medication_order', cid, date, {status: 'active', ...extra});
const geneTest = (pid, n, date) => record(pid, n, 'test_order', null, date, {source: 'genetics', status: 'ordered',
  coding: {system: 'local', code: 'LAB-GEN', display: 'Genetic test'}, label_as_recorded: 'Single-gene test', attributes: {gene_requested: 'SCN1A'}});
const geneResult = (pid, n, specimen, recorded, classification) => ({...record(pid, n, 'genetic_result', 'gene:SCN1A', specimen, {source: 'genetics'}),
  coding: {system: 'HGNC', code: 'SCN1A', display: 'SCN1A'}, recorded_at: at(recorded, '09:00'), available_at: at(recorded, '10:00'),
  attributes: {gene: 'SCN1A', hgvs: 'c.1A>G', classification, method: 'Single-gene test', specimen_collected: specimen}});
const note = (pid, n, date, mentions) => ({...record(pid, n, 'note', null, date, {source: 'letters', label_as_recorded: 'Clinic letter'}),
  text: mentions.map(m => m.text).join('. '), language: 'en',
  mentions: mentions.map((m, k) => ({span: [k * 10, k * 10 + m.text.length], assertion: 'present', experiencer: 'patient', ...m}))});
const patient = (pid, records) => ({patient_id: pid, sex: 'F', birth_date: '2020-01-01', records, quality: [],
  follow_up: {last_contact: '2026-01-01', snapshot: '2026-06-30', gap: null}, truth: {condition_group: 'febrile_only', events: []}});
function cohortWith(patients) {
  return JSON.stringify({...COHORT, patients: [...COHORT.patients, ...patients]});
}
const X = (more = []) => patient('X', [condition('X', 1, 'seizure', '2021-01-01'), order('X', 2, 'valproate', '2021-07-01'), ...more]);
const Y = (more = [], febrile = null) => patient('Y', [febrile || condition('Y', 1, 'febrile_seizure', '2022-01-01'),
                                                       order('Y', 2, 'levetiracetam', '2021-01-01'), ...more]);
const WINDOW = {start: {kind: 'birth'}, end: {kind: 'date', date: '2025-12-01'}};
const DEF = (window = WINDOW) => ({window, scope: 'any', nodes: [], edges: []});
const compareIn = (p, a, b, freeText = 'present', window = WINDOW) =>
  p.json(`(() => { const c = ptmWorkspace.compare(${JSON.stringify(a)}, ${JSON.stringify(b)}, ${JSON.stringify(DEF(window))}, ${JSON.stringify(freeText)});
    const side = s => s.reason ? {reason: s.reason} : {first: Object.fromEntries(s.first), tests: s.tests};
    return {...c, a: side(c.a), b: side(c.b)}; })()`);

/* A fake concept server: the page's own local results (non-special), as the server would rank them. */
function serverAnswer(p, url, narrower = {antiseizure: ANTISEIZURE}) {
  const u = new URL(url, 'http://x/trajectory/');
  const q = u.searchParams.get('q'), kinds = u.searchParams.get('kinds').split(',');
  const results = p.json(`ptmWorkspace.localSearch(${JSON.stringify(q)}, ${JSON.stringify(kinds)}).map(r => ({id: r.e.id, label: r.e.label, kind: r.e.kind, score: r.score, hit: r.hit, narrower: r.e.narrower}))`);
  for (const r of results) if (narrower[r.id]) r.narrower = narrower[r.id];
  return {profile: 'ptm-concept-search-1.0', results};
}
const ok = value => Promise.resolve({ok: true, status: 200, json: async () => value});

function corpus(p) {
  const entries = p.json('searchIndex().filter(e => e.kind !== "special").map(e => [e.label, e.codings.map(c => c.code)])');
  const out = new Set(['gen', 'dia', 'sei', 'epilep', 'G40', 'any', 'zzz']);
  for (const [labelText, codes] of entries) {
    const l = labelText.toLowerCase();
    [1, 2, 3, 5].forEach(n => out.add(l.slice(0, n)));
    for (const c of codes) { out.add(c.toLowerCase()); out.add(c.slice(0, 3)); }
  }
  return [...out].filter(q => q.trim() && /^[\x20-\x7e]+$/.test(q));
}

/* Tests */
const TESTS = [];
const test = (name, fn) => TESTS.push([name, fn]);

test('T-N1 without the store: local results, no fetch', async () => {
  const p = page();
  const queries = corpus(p);
  for (const kinds of [SIX, BOUND]) for (const q of queries) {
    assert.deepEqual(p.json(`searchConcepts(${JSON.stringify(q)}, ${JSON.stringify(kinds)}).map(r => [r.e.id, r.score])`),
                     p.json(`ptmWorkspace.localSearch(${JSON.stringify(q)}, ${JSON.stringify(kinds)}).map(r => [r.e.id, r.score])`), q);
  }
  await p.timers.advance(5000);
  assert.equal(p.fetches.length, 0);
});

test('T-N2 with the store: local first, one fetch per burst, then the server list', async () => {
  let p;
  p = page({store: {available: true}, fetchImpl: url => ok(serverAnswer(p, url))});
  const call = () => p.json(`searchConcepts('anti', ${JSON.stringify(SIX)}).map(r => [r.e.id, r.e.narrower.length])`);
  const local = p.json(`ptmWorkspace.localSearch('anti', ${JSON.stringify(SIX)}).map(r => [r.e.id, r.e.narrower.length])`);
  for (let k = 0; k < 5; k++) { assert.deepEqual(call(), local); await p.timers.advance(30); }
  assert.equal(p.fetches.length, 0);
  await p.timers.advance(200);
  assert.equal(p.fetches.length, 1);
  assert.match(p.fetches[0], /^\.\.\/api\/trajectory-store\/concepts\?q=anti&kinds=phenotype,diagnosis,medication,drug_class,gene,measurement&limit=10$/);
  const bridged = call();
  assert.deepEqual(bridged.map(x => x[0]), local.map(x => x[0]));
  assert.deepEqual(bridged.find(x => x[0] === 'antiseizure'), ['antiseizure', 12]);
  await p.timers.advance(1000);
  assert.equal(p.fetches.length, 1);  // cached
});

test('T-N3 any failure: local results, and local stays on', async () => {
  const failures = {
    'HTTP 400': () => Promise.resolve({ok: false, status: 400, json: async () => ({error: 'QUERY_REQUIRED'})}),
    'HTTP 404 (no route)': () => Promise.resolve({ok: false, status: 404, json: async () => ({error: 'NOT_FOUND'})}),
    'network error': () => Promise.reject(new TypeError('network')),
    'timeout': () => new Promise(() => {}),
    'malformed': () => ok({results: 'not a list'}),
    'malformed entry': () => ok({results: [{id: 'seizure', score: 'high', narrower: [], hit: null}]}),
  };
  for (const [name, impl] of Object.entries(failures)) {
    const p = page({store: {available: true}, fetchImpl: impl});
    const local = p.json(`ptmWorkspace.localSearch('sei', ${JSON.stringify(SIX)}).map(r => r.e.id)`);
    assert.deepEqual(p.json(`searchConcepts('sei', ${JSON.stringify(SIX)}).map(r => r.e.id)`), local, name);
    await p.timers.advance(250);
    await p.timers.advance(2100);
    assert.equal(p.json('ptmWorkspace.ws.searchFailed'), true, name);
    assert.deepEqual(p.json(`searchConcepts('epilep', ${JSON.stringify(SIX)}).map(r => r.e.id)`),
                     p.json(`ptmWorkspace.localSearch('epilep', ${JSON.stringify(SIX)}).map(r => r.e.id)`), name);
    await p.timers.advance(5000);
    assert.equal(p.fetches.length, 1, name);
  }
});

test('T-N3b a 503 is transient: local for that search, the server again on the next', async () => {
  for (const code of ['INDEX_BUILDING', 'STORE_BUILDING', 'BUSY']) {
    let p, calls = 0;
    p = page({store: {available: true}, fetchImpl: url => ++calls === 1
      ? Promise.resolve({ok: false, status: 503, json: async () => ({error: code})}) : ok(serverAnswer(p, url))});
    const local = p.json(`ptmWorkspace.localSearch('anti', ${JSON.stringify(SIX)}).map(r => [r.e.id, r.e.narrower.length])`);
    assert.deepEqual(p.json(`searchConcepts('anti', ${JSON.stringify(SIX)}).map(r => [r.e.id, r.e.narrower.length])`), local, code);
    await p.timers.advance(250);
    assert.equal(p.json('ptmWorkspace.ws.searchFailed'), false, code);
    assert.equal(p.json('ptmWorkspace.ws.transient'), 1, code);
    assert.deepEqual(p.json(`searchConcepts('anti', ${JSON.stringify(SIX)}).map(r => [r.e.id, r.e.narrower.length])`), local, code);
    await p.timers.advance(250);
    assert.equal(p.fetches.length, 2, code);
    const bridged = p.json(`searchConcepts('anti', ${JSON.stringify(SIX)}).map(r => [r.e.id, r.e.narrower.length])`);
    assert.deepEqual(bridged.find(x => x[0] === 'antiseizure'), ['antiseizure', 12], code);
  }
});

test('T-N4 no fetch for an empty, non-ASCII or long query, or for special only', async () => {
  const p = page({store: {available: true}, fetchImpl: () => ok({results: []})});
  for (const [q, kinds] of [['', SIX], ['   ', SIX], ['é', SIX], ['sé', SIX], ['a'.repeat(65), SIX], ['any', ['special']]]) {
    p.run(`searchConcepts(${JSON.stringify(q)}, ${JSON.stringify(kinds)})`);
    await p.timers.advance(500);
  }
  assert.equal(p.fetches.length, 0);
});

test('T-N5 an unknown id is dropped; a label from the answer is never shown', async () => {
  let p;
  p = page({store: {available: true}, fetchImpl: url => {
    const answer = serverAnswer(p, url);
    answer.results.unshift({id: 'not_a_concept', label: '<img src=x onerror=alert(1)>', kind: 'phenotype', score: 100, hit: null, narrower: []});
    answer.results[1].label = '<img src=x>';
    return ok(answer);
  }});
  p.run(`searchConcepts('sei', ${JSON.stringify(SIX)})`);
  await p.timers.advance(250);
  const out = p.json(`searchConcepts('sei', ${JSON.stringify(SIX)}).map(r => [r.e.id, r.e.label])`);
  assert.ok(!out.some(([id]) => id === 'not_a_concept'));
  assert.ok(!JSON.stringify(out).includes('<img'));
  assert.equal(out[0][1], C.seizure.label);
  assert.ok(p.json('ptmWorkspace.ws.dropped') >= 1);
});

test('T-N16 the bridged list equals the page list, specials included', async () => {
  let p;
  p = page({store: {available: true}, fetchImpl: url => ok(serverAnswer(p, url, {}))});
  const queries = corpus(p);
  for (const q of queries) {
    p.run(`searchConcepts(${JSON.stringify(q)}, ${JSON.stringify(BOUND)})`);
    await p.timers.advance(250);
    const bridged = p.json(`searchConcepts(${JSON.stringify(q)}, ${JSON.stringify(BOUND)}).map(r => r.e.id)`);
    const local = p.json(`ptmWorkspace.localSearch(${JSON.stringify(q)}, ${JSON.stringify(BOUND)}).map(r => r.e.id)`);
    assert.deepEqual(bridged, local, q);
    assert.ok(bridged.length <= 10);
  }
  assert.equal(p.json(`searchConcepts('gen', ${JSON.stringify(BOUND)}).map(r => r.e.id)`)[2], '@any_genetic');
  assert.equal(p.json(`searchConcepts('dia', ${JSON.stringify(BOUND)}).map(r => r.e.id)`)[0], '@any_diagnosis');
  assert.ok(p.fetches.length > 0);
});

test('T-N6 shared, only one, and opposite orders', () => {
  const p = page({data: cohortWith([X(), Y()])});
  const c = compareIn(p, 'X', 'Y');
  assert.deepEqual(c.shared, ['antiseizure', 'seizure']);
  assert.deepEqual(c.onlyA, ['valproate']);
  assert.deepEqual(c.onlyB, ['febrile_seizure', 'levetiracetam']);
  assert.deepEqual(c.pairs.map(x => [x.x, x.y, x.verdict]), [['antiseizure', 'seizure', 'opposite']]);
});

test('T-N7 overlapping first times: undecided', () => {
  const wide = {...condition('Y', 1, 'febrile_seizure', '2020-07-01'),
                occurred: {earliest: at('2020-07-01'), latest: at('2022-01-01', '23:59'), precision: 'month', as_written: '2020-2021'}};
  const p = page({data: cohortWith([X(), Y([], wide)])});
  assert.deepEqual(compareIn(p, 'X', 'Y').pairs.map(x => x.verdict), ['undecided']);
});

test('T-N8 a letter mention counts only under free text', () => {
  const mention = note('X', 9, '2021-09-01', [{text: 'status epilepticus', concept: 'status_epilepticus', time_expression: '20-07-2021'}]);
  const p = page({data: cohortWith([X([mention]), Y()])});
  const coded = compareIn(p, 'X', 'Y', 'off'), free = compareIn(p, 'X', 'Y', 'present');
  assert.deepEqual([coded.shared, coded.onlyA, coded.onlyB], [['antiseizure', 'seizure'], ['valproate'], ['febrile_seizure', 'levetiracetam']]);
  assert.deepEqual(free.onlyA, ['status_epilepticus', 'valproate']);
  assert.deepEqual(free.shared, ['antiseizure', 'seizure']);
  assert.deepEqual(free.onlyB, coded.onlyB);
});

test('T-N9 the served cohort: a patient against itself, and swapped pairs', () => {
  const p = page();
  p.run('state.def = defaultDef();');
  const pids = p.json('[...state.patients.keys()]');
  const window = p.json('state.def.window');
  for (const pid of pids) {
    const c = compareIn(p, pid, pid, 'present', window);
    if (c.a.reason) continue;
    assert.deepEqual([c.onlyA, c.onlyB], [[], []], pid);
    assert.ok(!c.pairs.some(x => x.verdict === 'opposite'), pid);
  }
  for (let k = 0; k + 1 < pids.length; k++) {
    const ab = compareIn(p, pids[k], pids[k + 1], 'present', window), ba = compareIn(p, pids[k + 1], pids[k], 'present', window);
    if (ab.a.reason || ab.b.reason) { assert.deepEqual([ba.a, ba.b], [ab.b, ab.a]); continue; }
    assert.deepEqual([ba.shared, ba.onlyA, ba.onlyB], [ab.shared, ab.onlyB, ab.onlyA]);
    assert.deepEqual(ba.pairs.map(x => [x.x, x.y, x.a, x.b, x.verdict]), ab.pairs.map(x => [x.x, x.y, x.b, x.a, x.verdict]));
  }
});

test('T-N10 a window with a reason: the note and no lists', () => {
  const p = page({data: cohortWith([X(), Y()])});
  const late = {start: {kind: 'birth'}, end: {kind: 'date', date: '2026-03-01'}};
  const c = compareIn(p, 'X', 'Y', 'present', late);
  assert.ok(c.a.reason && c.b.reason);
  assert.equal(c.shared, undefined);
  const html = p.run(`ptmWorkspace.pairHTML('X', 'Y', ${JSON.stringify(DEF(late))}, 'present')`);
  assert.match(html, /no index period \(not followed to the end of the window/);
  assert.ok(!html.includes('Recorded for both'));
});

test('T-N15 a gene counts only with a finding', () => {
  const p = page({data: cohortWith([X([geneTest('X', 5, '2022-01-01'), geneResult('X', 6, '2022-01-01', '2022-01-01', 'pathogenic')]),
                                    Y([geneTest('Y', 5, '2022-01-01'), geneResult('Y', 6, '2022-01-01', '2022-01-01', 'no relevant variant')]),
                                    patient('Z', [condition('Z', 1, 'seizure', '2021-01-01'), geneTest('Z', 5, '2022-01-01')])])});
  const c = compareIn(p, 'X', 'Y');
  assert.ok(c.onlyA.includes('gene:SCN1A'));
  assert.ok(!c.shared.includes('gene:SCN1A'));
  assert.deepEqual(c.b.tests, ['SCN1A test (result: no relevant variant)']);
  assert.deepEqual(compareIn(p, 'Z', 'X').a.tests, ['SCN1A test (no result recorded)']);
  const named = note('W', 9, '2021-06-01', [{text: 'SCN1A variant', concept: 'gene:SCN1A', time_expression: '01-06-2021'}]);
  const q = page({data: cohortWith([patient('W', [condition('W', 1, 'seizure', '2021-01-01'), named]), X()])});
  assert.deepEqual(compareIn(q, 'W', 'X').a.tests, ['SCN1A: mentioned in a letter, no test result recorded']);
});

test('T-N15 the served cohort: negatives never shared, findings shared', () => {
  const p = page();
  const window = p.json('defaultDef().window');
  const sides = Object.fromEntries([...SCN1A_FOUND, ...SCN1A_NEGATIVE].map(pid => [pid, compareIn(p, pid, pid, 'present', window).a]));
  for (const pid of SCN1A_FOUND) assert.ok(!sides[pid].reason && 'gene:SCN1A' in sides[pid].first, pid);
  let negativePairs = 0, sharedPairs = 0, named = null;
  for (const n of SCN1A_NEGATIVE) for (const f of SCN1A_FOUND) {
    const c = compareIn(p, n, f, 'present', window);
    negativePairs++;
    assert.ok(!(c.shared || []).includes('gene:SCN1A'), `${n} ${f}`);
  }
  for (let i = 0; i < SCN1A_FOUND.length; i++) for (let j = i + 1; j < SCN1A_FOUND.length; j++) {
    const c = compareIn(p, SCN1A_FOUND[i], SCN1A_FOUND[j], 'present', window);
    assert.ok((c.shared || []).includes('gene:SCN1A'), `${SCN1A_FOUND[i]} ${SCN1A_FOUND[j]}`);
    sharedPairs++;
    if (!named) named = `${SCN1A_FOUND[i]} and ${SCN1A_FOUND[j]}`;
  }
  // The birth to 2026-07-01 window ends after every patient's last contact: a reason for all 48, so no lists.
  const late = {start: {kind: 'birth'}, end: {kind: 'date', date: '2026-07-01'}};
  const reasons = p.json(`[...state.patients.keys()].filter(pid => windowFor(evidenceFor(pid), {freeText: 'present', knownByIndex: false, window: ${JSON.stringify(late)}}).reason).length`);
  console.log(`  T-N15: ${negativePairs} negative pairs never shared; gene:SCN1A shared for ${sharedPairs} pairs of findings (first: ${named}); birth to 2026-07-01: ${reasons} of 48 with a reason`);
  assert.deepEqual([negativePairs, sharedPairs, reasons], [36, 66, 48]);
});

test('T-N19 a course taken during the period counts', () => {
  const p = page({data: cohortWith([patient('X', [condition('X', 1, 'seizure', '2021-01-01'), order('X', 2, 'valproate', '2020-07-01')]), Y()])});
  const window = {start: {kind: 'age', amount: 1, unit: 'year'}, end: {kind: 'date', date: '2025-12-01'}};
  assert.ok('valproate' in compareIn(p, 'X', 'Y', 'present', window).a.first);
});

test('T-N20 a finding counts from when it is recorded', () => {
  const p = page({data: cohortWith([X([geneTest('X', 5, '2021-12-01'), geneResult('X', 6, '2021-12-01', '2022-01-01', 'no relevant variant'),
                                       geneResult('X', 7, '2021-12-01', '2023-01-01', 'pathogenic')]), Y()])});
  const early = compareIn(p, 'X', 'Y', 'present', {start: {kind: 'birth'}, end: {kind: 'date', date: '2022-07-01'}});
  assert.ok(!('gene:SCN1A' in early.a.first));
  assert.deepEqual(early.a.tests, ['SCN1A test (result: no relevant variant)']);
  const late = compareIn(p, 'X', 'Y', 'present', {start: {kind: 'birth'}, end: {kind: 'date', date: '2024-01-01'}});
  const first = late.a.first['gene:SCN1A'];
  const third = p.json(`dayOf(state.patients.get('X'), '2023-01-01T09:00')`);
  assert.deepEqual([first.e, first.l], [third, third]);
});

const rowOf = (p, pid, pick, freeText = 'present') =>
  p.json(`(() => { const view = evidenceFor(${JSON.stringify(pid)}); const item = view.items.find(${pick});
    return ptmWorkspace.evidenceRow(${JSON.stringify(pid)}, {item: ${freeText === 'off' ? 'codedOf(item) || item' : 'item'}}, ${JSON.stringify(freeText)}); })()`);

test('T-N11 page-bound evidence rows', () => {
  const late = condition('E', 1, 'dravet', '2025-03-05', {recorded_at: at('2025-05-23'), available_at: at('2025-05-23', '01:00')});
  const a = {...condition('E', 2, 'seizure', '2021-01-01'), occurred: {earliest: at('2020-12-25'), latest: at('2021-01-10', '08:00'), precision: 'approximate', as_written: 'early January'}};
  const b = {...condition('E', 3, 'seizure', '2021-01-10'), source: 'registry'};
  const c = {...condition('E', 4, 'seizure', '2021-01-11'), occurred: {earliest: at('2021-01-10', '12:00'), latest: at('2021-01-25'), precision: 'approximate', as_written: 'mid January'}};
  const mention = note('E', 9, '2022-09-01', [{text: 'status epilepticus', concept: 'status_epilepticus', time_expression: '20-07-2022'}]);
  const p = page({data: cohortWith([patient('E', [late, a, b, c, mention])])});
  const row = rowOf(p, 'E', "i => i.concept === 'dravet'");
  assert.deepEqual([row.source, row.kinds, row.certainty, row.written, row.recorded],
                   ['Hospital EHR', 'condition', 'to the day, 1.0 days', '05-03-2025', 'recorded 78 days after its latest possible time']);
  assert.ok(rowOf(p, 'E', "i => i.concept === 'seizure'").notes.includes('sources disagree on the time'));
  assert.equal(rowOf(p, 'E', "i => i.concept === 'status_epilepticus'").certainty, "from a letter's wording");
  const amended = COHORT.patients.flatMap(x => x.records.map(r => [x.patient_id, r])).find(([, r]) => r.status === 'amended');
  const q = page();
  assert.match(rowOf(q, amended[0], `i => i.recs.some(r => r.record_id === ${JSON.stringify(amended[1].record_id)})`).status, /amended/);
});

test('T-N12 store-bound mention and derived rows', () => {
  const letter = note('E', 9, '2022-05-30', [{text: 'febrile seizure', concept: 'febrile_seizure', time_expression: 'about 3 weeks ago'}]);
  const p = page({data: cohortWith([patient('E', [letter])]), store: {available: true, mention_time: 'time_rule_x', mention_link: 'link_rule_y'}});
  const lo = p.json(`Math.round(dayOf(state.patients.get('E'), '2022-05-01T00:00') * GRID)`);
  const binding = {id: 'letters/E-R0009#m0', kind: 'mention', source: 'letters', record_id: 'E-R0009', record_kind: 'note',
                   display: 'febrile seizure', as_written: '30-05-2022', start: [lo, lo + 12 * 1440]};
  const row = p.json(`(() => { const b = storeBest(evidenceFor('E'), {S: ${JSON.stringify(binding)}}, null, 'exact'); return ptmWorkspace.evidenceRow('E', b.bind.get('S')); })()`);
  assert.equal(row.certainty, "placed by the store within 12.0 days (from the letter's wording or a linked record)");
  assert.ok(row.notes.includes('letter dated 30-05-2022'));
  assert.ok(row.notes.includes("the store placed this mention by its wording or a linked record (time_rule_x, link_rule_y, from the store's status)"));
  assert.equal(row.written, '');
  const derived = p.json(`(() => { const b = storeBest(evidenceFor('E'), {S: {id: 'derived-step:A', derived: true}}, {S: 1440}, 'exact'); return ptmWorkspace.evidenceRow('E', b.bind.get('S')); })()`);
  assert.equal(derived.certainty, 'the Nth occurrence: a point the store derives from the coded records');
});

test('T-N18 under coded records only no mention is evidence', () => {
  const coded = condition('E', 1, 'seizure', '2021-01-01');
  const letter = note('E', 9, '2021-01-15', [{text: 'seizure', concept: 'seizure', time_expression: '01-01-2021'},
                                             {text: 'a seizure', concept: 'seizure', time_expression: '01-01-2021'}]);
  const p = page({data: cohortWith([patient('E', [coded, letter])])});
  // W18 (plan §2.4, T2): a mention never joins a record; each is its own item, marked possibly the same as the record.
  const record = "i => i.concept === 'seizure' && i.recs.length", mention = "i => i.concept === 'seizure' && !i.recs.length";
  const off = rowOf(p, 'E', record, 'off'), on = rowOf(p, 'E', record, 'present'), said = rowOf(p, 'E', mention, 'present');
  assert.equal(off.source, 'Hospital EHR');
  assert.equal(on.source, 'Hospital EHR');
  assert.equal(said.source, 'clinic letter (mention)');
  assert.ok(!on.notes.some(n => n.includes('not read')) && !said.notes.some(n => n.includes('not read')));
  // under coded records only a mention's own item has no coded view, so it is no evidence at all
  assert.equal(p.json(`(() => { const v = evidenceFor('E'); return v.items.filter(${mention}).map(i => codedOf(i) || null); })()`).filter(Boolean).length, 0);
  assert.equal(p.json(`evidenceFor('E').items.filter(${mention}).length`), 2);
});

/* The page's own answers, with and without workspace.js (T-B2, T-N13, T-N14) */
const SETTINGS = ['present', 'off'];
function storeParityCases() {
  const text = read('test_store_parity.cjs');
  const start = text.indexOf('  const window = {start:'), open = text.indexOf('  var CASES = {', start);
  const end = text.indexOf('\n  };\n', open);
  assert.ok(start > 0 && open > start && end > open, 'test_store_parity.cjs CASES not found');
  return text.slice(start, end + 5);
}
const TEMPLATE_CODE = `({...Object.fromEntries(Object.entries(TEMPLATES).map(([k, t]) => [k, {...defaultDef(), nodes: clone(t.nodes), edges: clone(t.edges)}])),
                      blank: {...defaultDef(), nodes: clone(BLANK.nodes), edges: clone(BLANK.edges)}})`;
function results(p, def, freeText) {
  return p.json(`(() => {
    const def = ${JSON.stringify(def)}; state.freeText = ${JSON.stringify(freeText)}; state.def = def; state.matcher = 'browser';
    const a = analyse(def); state.analysis = a;
    if (a.errors.length || !def.nodes.length) return {errors: a.errors.length};
    state.results = sortResults([...state.patients.keys()].map(pid => matchPatient(pid, def, a)));
    return state.results.map(r => [r.pid, r.status, r.certainty || null, r.relaxKeys ? [...r.relaxKeys].sort() : null,
      r.best ? [...r.best.bind].map(([id, c]) => [id, c.item ? c.item.id : c.record_id ?? null]) : null]); })()`);
}

test('T-B2 the page answers and store requests are unchanged by workspace.js', () => {
  const plain = page({workspace: false}), withWs = page();
  for (const p of [plain, withWs]) p.run(storeParityCases() + `; var W8_DEFS = {...${TEMPLATE_CODE}, ...CASES};`);
  const names = plain.json('Object.keys(W8_DEFS)');
  let compared = 0;
  for (const name of names) for (const freeText of SETTINGS) {
    const def = plain.json(`W8_DEFS[${JSON.stringify(name)}]`);
    assert.deepEqual(results(withWs, def, freeText), results(plain, def, freeText), `${name}, ${freeText}`);
    const request = p => p.run(`(() => { try { return JSON.stringify(storeRequest(W8_DEFS[${JSON.stringify(name)}], ${JSON.stringify(freeText)}, [...state.patients.keys()])); }
      catch (e) { return 'refused ' + (e.code || e.message); } })()`);
    assert.equal(request(withWs), request(plain), `${name}, ${freeText}`);
    compared++;
  }
  console.log(`  T-B2: ${compared} definitions × settings, 48 patients each, page results and store requests equal`);
});

test('T-N13 and T-N14: no truth or quality read; the page state untouched', () => {
  const strippedText = (() => {
    const d = JSON.parse(COHORT_TEXT);
    for (const x of d.patients) {
      x.quality = [];
      delete x.truth;
      for (const r of x.records) { delete r.truth_event_id; for (const m of r.mentions || []) delete m.truth_event_id; }
    }
    return JSON.stringify(d);
  })();
  const full = page(), stripped = page({data: strippedText}), plain = page({workspace: false});
  const defs = full.json(TEMPLATE_CODE);
  let panels = 0, tables = 0;
  for (const [name, def] of Object.entries(defs)) for (const freeText of SETTINGS) {
    const out = [];
    for (const p of [full, stripped, plain]) results(p, def, freeText);
    const before = full.json('{def: state.def, results: state.results.map(r => ({...r, best: r.best ? [...r.best.bind.keys()] : null, relaxKeys: r.relaxKeys ? [...r.relaxKeys] : null}))}');
    for (const p of [full, stripped]) out.push(p.json(`(() => { const pids = state.results.map(r => r.pid), panels = [];
      for (let k = 0; k + 1 < pids.length; k++) panels.push(ptmWorkspace.pairHTML(pids[k], pids[k + 1]));
      state.filter = new Set(DEFAULT_FILTER); state.pending = false;
      return {panels, panel: ptmWorkspace.panelHTML(), tables: state.results.map(r => ptmWorkspace.evidenceHTML(r))}; })()`));
    assert.deepEqual(out[1], out[0], `${name}, ${freeText}`);
    const after = full.json('{def: state.def, results: state.results.map(r => ({...r, best: r.best ? [...r.best.bind.keys()] : null, relaxKeys: r.relaxKeys ? [...r.relaxKeys] : null}))}');
    const none = plain.json('{def: state.def, results: state.results.map(r => ({...r, best: r.best ? [...r.best.bind.keys()] : null, relaxKeys: r.relaxKeys ? [...r.relaxKeys] : null}))}');
    assert.deepEqual(after, before, `T-N14 ${name}, ${freeText}`);
    assert.deepEqual(after, none, `T-N14 ${name}, ${freeText}`);
    panels += out[0].panels.length;
    tables += out[0].tables.filter(Boolean).length;
  }
  console.log(`  T-N13: ${panels} panels and ${tables} evidence tables equal on the stripped cohort`);
});

test('T-N17 no token of the truth or the quality annotations in workspace.js', () => {
  const code = WORKSPACE.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/[^\n]*/g, '');
  for (const token of ['truth', 'quality', '.cases', 'unattached']) assert.ok(!code.includes(token), token);
});

test('rendering: the panel after the list, the hint, and the evidence in the drawer', () => {
  const elements = new Map();
  const make = id => ({id, innerHTML: '', textContent: '', hidden: false, dataset: {}, listeners: [],
    insertAdjacentHTML(where, html) {
      if (where === 'beforeend') { this.innerHTML += html; return; }
      const m = html.match(/id="([^"]+)"/);
      elements.set(m[1], make(m[1]));
    },
    addEventListener(type, fn) { this.listeners.push([type, fn]); }, querySelectorAll() { return []; }});
  for (const id of ['reading', 'list', 'detail-body']) elements.set(id, make(id));
  const documentImpl = {addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; },
                        getElementById: id => elements.get(id) || null};
  const p = page({documentImpl, store: {available: true}});
  results(p, p.json('defaultDef()'), 'present');
  p.run(`state.filter = new Set(DEFAULT_FILTER); state.selected = state.results.find(r => r.best).pid; ptmWorkspace.afterRender();`);
  assert.match(elements.get('ws-compare').innerHTML, /<h3>Compare two patients<\/h3>/);
  assert.equal(elements.get('ws-search-hint').textContent, "Searched in the store's concept table; narrower concepts as the store matches them.");
  assert.equal(elements.get('ws-search-hint').hidden, false);
  assert.match(elements.get('detail-body').innerHTML, /<h3>Evidence for each bound event<\/h3>/);
});

(async () => {
  const only = process.argv.includes('--only') ? process.argv[process.argv.indexOf('--only') + 1] : null;
  let failed = 0, ran = 0;
  const started = Date.now();
  for (const [name, fn] of TESTS) {
    if (only && !name.includes(only)) continue;
    ran++;
    try {
      await fn();
      console.log(`ok - ${name}`);
    } catch (error) {
      failed++;
      console.log(`not ok - ${name}\n  ${String(error.stack || error).split('\n').slice(0, 6).join('\n  ')}`);
    }
  }
  console.log(`${ran - failed} of ${ran} passed in ${((Date.now() - started) / 1000).toFixed(1)} s`);
  process.exit(failed ? 1 : 0);
})();
