'use strict';
/* W17: documented absences, "X documented absent", on the trajectory page (plan v2.3, 2.5, 4.3 and 6 C; rows T6 to T12, T23).

   Part A, the page alone (no Python): negative items (rule documented_v1, core.js `negativeItems`) on the page cohort and on hand
   fixtures; the matcher (a negative step binds only negative items, of its concept or an ancestor; "Coded records only" leaves
   letters out; first and last); the page's gene rule (D-W17-4); the refusals, on the page and in the translator, by code and in
   order; the translated body (`polarity` only on a negative step, never "present"; no gene condition on a negative gene step; no
   widening of a negative step); the engine request; the workspace's three items; the partial wording; the step's words.

   Part B, parity (Python and DuckDB): every case below, on the page cohort and on the crafted cohort (plan 6.2, built by
   `tools/w17_measure.py craft` when the tool is on the branch), under stated findings and "Coded records only", is answered by
   the page (its engine path, answered by `api.match_events` as the server's engine route answers it, and its own search) and by
   the store (`negatives_parity.py`: the served store, its sidecar and the dispatcher, as the server answers the page). Each
   request is answered, or refused by the code predicted from the request alone. Where both answer, a patient's results must be
   equal, or differ by a named cause (plan 6 C, R2, V1, T14):
   - coverage: the store's not comparable (no source documenting absences of the step's event covers the period) against the
     page's none (the page has no coverage rule);
   - excluded-records: the store's excluded-records rule (an unclassified genetic record of a negative gene step's gene; D18's
     records for positive steps), a pair in test_store_parity.cjs's EXCLUSION map;
   - order-uncertain: the store leaves a first or last undecided when the order is uncertain (D30), and two negatives of one
     step on one day (two letters on a day, or "no developmental concerns" beside "no regression") leave the page's pick open;
   - the positive steps' own causes: the same request without the negative step already differs (positive-steps), or the
     answers' bound events explain it: a positive step's event that one side binds and the other does not hold at that
     time, or a record of X only one side holds inside an absence's period (letter-mentions, record-reconciliation,
     medication-records: test_store_parity.cjs's names); never an unrelated candidate difference (w17-reviewer).
     W17_DETAILS=FILE writes each such cell with both sides' bound events.
   Each bound negative record's description (id, concept, time, classification, method, report) is the page's own item.
   Anything else is UNEXPLAINED and fails. The partial template compares the store's per-step count of each negative step with
   the page's own (patients with a negative item of the step in the period).

     node demos/mockups/test_negatives_page.cjs           (needs PYTHON with DuckDB for part B; NODE is this node)
   Without Python and DuckDB, part B is skipped and says so; with CI set, that fails. Required as a module (the W17 census,
   w17_requests.cjs), it runs nothing and exports the loader, the templates and `causes` (see module.exports). */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const {execFileSync} = require('node:child_process');

const here = __dirname, root = path.resolve(here, '../..');
const python = process.env.PYTHON || 'python';
const PAGE_COHORT = path.join(here, 'data/synthetic-paediatric-rare.json');
const started = Date.now();
let scratch = null;   // main()'s temporary directory (a census caller has none)
let passed = 0;
const test = (name, fn) => {
  try { fn(); passed += 1; console.log(`ok - ${name}`); } catch (error) { console.log(`not ok - ${name}`); throw error; }
};
// A Python helper. Its input goes in a temporary file whose path is the last argument, never through stdin: a large `input`
// to execFileSync can deadlock against the child's read of stdin (w6-tool's 15-hour hang, about 4.8 MB). stdin is ignored;
// after 30 minutes the child is killed (SIGKILL), and the temporary directory is removed either way.
const runPy = (args, input) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'w17-negatives-'));
  try {
    const file = path.join(dir, 'input.json');
    if (input !== undefined) fs.writeFileSync(file, input);
    return execFileSync(python, input === undefined ? args : [...args, file], {cwd: root, encoding: 'utf8', maxBuffer: 1 << 30,
      stdio: ['ignore', 'pipe', 'inherit'], timeout: 30 * 60 * 1000, killSignal: 'SIGKILL'});
  } finally { fs.rmSync(dir, {recursive: true, force: true}); }
};

// The page in a stub DOM, on a cohort: core.js, app.js and the translator, as test_store_parity.cjs loads them. The harness adds
// one window the page does not offer, each patient's own [birth, last contact] (`OWN`, plan 6.2), placed for every patient.
function load(cohortPath, extra = '') {
  const stub = {addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }};
  const context = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, DATA: fs.readFileSync(cohortPath, 'utf8')});
  const page = fs.readFileSync(path.join(here, 'trajectory/app.js'), 'utf8').replace(/\nmain\(\);\s*$/, '\n');
  vm.runInContext(fs.readFileSync(path.join(here, 'shared/core.js'), 'utf8') + '\n' + page + '\n'
    + fs.readFileSync(path.join(here, 'trajectory/store_request.js'), 'utf8') + `
    state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
    for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
    for (const p of state.data.patients) state.patients.set(p.patient_id, p);
    state.freeText = 'present';
    const pageWindowFor = windowFor;
    windowFor = (view, q) => q.window && q.window.end && q.window.end.kind === 'last_contact' ? {start: 0, end: view.lastContact} : pageWindowFor(view, q);
    var OWN = {start: {kind: 'birth'}, end: {kind: 'last_contact'}};
    // ledger #104: an item a negative step binds must be a negative item: one of the patient's own (view.negatives), or a letter
    // negation's id (<source>/<record_id>#n<i>). Read from the page's view, never from a flag the matcher sets.
    var negativeItemOf = (view, x) => !!(x && x.item && ((view.negatives || []).includes(x.item) || /#n\d+$/.test(x.item.id || '')));
    ${extra}`, context);
  return context;
}
const inPage = (ctx, code, vars = {}) => { Object.assign(ctx, vars); return vm.runInContext(code, ctx); };

const W6_ABSENT = 'absent';
// A negative step (shared by the cases below and the census).
const neg = (id, concept, occ = 'any') => ({id, concept, polarity: 'absent', occ});

// The cases: each negated concept (and febrile_seizure, no source documents it absent; and a medicine) by 8 templates (plan 6 C).
const SEIZ = {id: 'P', concept: 'seizure', occ: 'any'};
const after = (from, to) => ({from, to, rel: 'after', min: 0, unit: 'day'});
const EVENT_WINDOW = {start: {kind: 'event', event: 'seizure', which: 'first', n: 1, offset: 0, unit: 'month'}, end: {kind: 'span', amount: 24, unit: 'month'}};
const TEMPLATES = {
  'negative before a positive': x => ({nodes: [neg('N', x), SEIZ], edges: [after('N', 'P')]}),
  'negative after a positive': x => ({nodes: [SEIZ, neg('N', x)], edges: [after('P', 'N')]}),
  'the bracket (absent, then recorded)': x => ({nodes: [neg('N', x), {id: 'Q', concept: x, occ: 'any'}], edges: [after('N', 'Q')]}),
  'first negative': x => ({nodes: [neg('N', x, 'first')], edges: []}),
  'last negative': x => ({nodes: [neg('N', x, 'last')], edges: []}),
  // T23, T24 (5): X is the negative step's own concept; for a gene, seizure
  'a negative endpoint of an absence': x => ({nodes: [neg('N', x)], edges: [{from: 'N', to: 'END', rel: 'absent', concept: x.startsWith('gene:') ? 'seizure' : x}]}),
  // with the first statement, later negatives of X lie inside the period (with any statement the last can be bound)
  'the first statement as an endpoint of an absence': x => ({nodes: [neg('N', x, 'first')], edges: [{from: 'N', to: 'END', rel: 'absent', concept: x.startsWith('gene:') ? 'seizure' : x}]}),
  'partial on, with a negative step': x => ({nodes: [neg('N', x), SEIZ], edges: [after('N', 'P')], partial: true}),
  'an event-placed window': x => ({nodes: [neg('N', x)], edges: [], window: EVENT_WINDOW}),
};
const PREDICTED = (template, x) => template === 'an event-placed window' ? 'INDEX_WINDOW_NEGATIVE_UNSUPPORTED'
  : template === 'the bracket (absent, then recorded)' && x.startsWith('gene:') ? 'NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED' : null;
const COVERAGE = ['NO_SOURCE_COVERAGE', 'NO_SOURCE_RECORDS_CONCEPT'];
const EXCLUSION = {none: ['not_comparable'], relaxed: ['unresolved', 'not_comparable'], exact: ['not_comparable'],
                   possible: ['possible', 'not_comparable'], unresolved: ['not_comparable']};
const STATUS = {incomparable: 'not_comparable'};
const pageKey = r => [STATUS[r.status] || r.status, r.certainty || '', r.relaxKeys ? [...r.relaxKeys].sort().join('+') : ''].join(' ').trim();
const storeKey = r => [r.status, r.certainty || '', r.relaxations ? r.relaxations.flatMap(x => x.split('+')).sort().join('+') : ''].join(' ').trim();

function parity(label, cohortPath, concepts) {
  const ctx = load(cohortPath);
  const cases = [];
  for (const x of concepts) for (const [template, make] of Object.entries(TEMPLATES)) for (const freeText of ['present', 'off']) {
    const t = make(x);
    cases.push({name: `${x} · ${template} · ${freeText}`, x, template, freeText, partial: !!t.partial,
                def: {scope: 'any', window: t.window ? 'EVENT' : 'OWN', nodes: t.nodes, edges: t.edges}});
  }
  // translated requests, the page's refusals, and the page's engine requests (one per case: no measurement step)
  const specs = [], bodies = [];
  for (const c of cases) {
    const got = inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: __c.def.window === 'OWN' ? OWN : __w};
      let spec = null, code = null; try { spec = storeRequest(def, __c.freeText, [...state.patients.keys()]); } catch (e) { if (!(e instanceof StoreRefusal)) throw e; code = e.code; }
      const errors = analyse(def).errors; const g = engineSteps(def); const body = errors.length ? null : g.next().value; globalThis.__gens = globalThis.__gens || {}; __gens[__c.name] = g;
      return {spec, code, errors, body}; })()`, {__c: c, __w: EVENT_WINDOW});
    c.code = got.code; c.errors = [...got.errors];
    assert.equal(c.code, PREDICTED(c.template, c.x), `${label} ${c.name}: refused ${c.code}, predicted ${PREDICTED(c.template, c.x)}`);
    if (got.spec) specs.push({name: c.name, spec: got.spec, candidates: wantedOf(ctx, c), left_out: c.freeText === 'off' ? ['mention'] : []}, ...(c.partial ? [{name: c.name + ' #partial', spec: {...got.spec, partial: true}}] : []));
    // without the negative step: the positive steps' own differences (the same request less N)
    const minus = withoutN(c.def);
    if (got.spec && minus) {
      const m = inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__m, window: OWN}; return storeRequest(def, __c.freeText, [...state.patients.keys()]); })()`, {__c: c, __m: minus});
      specs.push({name: c.name + ' #minus', spec: m});
    }
    if (got.body) bodies.push({name: c.name, body: got.body});
  }
  const engine = JSON.parse(runPy(['-c', "import json,sys; from patterns import api; d=json.load(open(sys.argv[1])); print(json.dumps([api.match_events(b['query'], b['patients']) for b in d]))"],
                                  JSON.stringify(bodies.map(b => b.body))));
  const store = JSON.parse(runPy([path.join(here, 'negatives_parity.py'), 'match', cohortPath], JSON.stringify({requests: specs})));
  assert.ok(store['#status'].negatives_id, `${label}: the store holds a sidecar`);
  const engineOf = Object.fromEntries(bodies.map((b, k) => [b.name, engine[k]]));
  const tally = {cases: cases.length, refusedBoth: 0, answered: 0, patients: 0, equal: 0, causes: {}, unexplained: [], bindingFailures: [], browserDiffs: [], partialSteps: 0, matched: 0, described: 0, descriptionDiffs: [], details: []};
  for (const c of cases) {
    if (c.code) {
      // refused by the translator: the page names it too, or answers itself (the three-places rule)
      const onPage = c.errors.some(e => e.includes(`(${c.code})`));
      assert.ok(onPage || c.code === 'NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED', `${label} ${c.name}: the page does not name ${c.code}`);
      tally.refusedBoth += 1;
      continue;
    }
    const answer = store[c.name];
    assert.ok(answer && !answer.error, `${label} ${c.name}: the store refused (${answer && answer.error})`);
    tally.answered += 1;
    const results = inPage(ctx, `(() => { state.freeText = __c.freeText; const g = __gens[__c.name]; const v = g.next(__a); return v.done ? v.value : null; })()`, {__c: c, __a: engineOf[c.name]});
    assert.ok(results, `${label} ${c.name}: the engine path asked twice`);
    const cell = cellCheck(ctx, c, results, store);
    assert.deepEqual(cell.checks, [], `${label} ${c.name}: the cell's checks`);
    for (const k of ['patients', 'equal', 'matched', 'described']) tally[k] += cell[k];
    for (const [w, n] of Object.entries(cell.causes)) tally.causes[w] = (tally.causes[w] || 0) + n;
    for (const k of ['unexplained', 'bindingFailures', 'browserDiffs', 'descriptionDiffs']) tally[k].push(...cell[k].map(x => `${c.name} ${x}`));
    tally.details.push(...cell.details);
    if (cell.partialCompared) tally.partialSteps += 1;
  }
  if (scratch) fs.writeFileSync(path.join(scratch, `${label}.json`), JSON.stringify(tally, null, 1));
  return tally;
}
const coverageGap = answer => answer.results.filter(r => COVERAGE.includes(r.reason)).length;

/* One answered cell's judgment (exported: the census walks cells with it, ledger #104, so the judgment has one definition).
   cellCheck(ctx, c, results, store): ctx from `load`; c a case {name, x, template, freeText, def, partial}; results the page's
   engine-path results for the cell (one per patient, with pid); store the negatives_parity.py answer map holding c.name and,
   when asked, `<name> #minus`, `<name>#candidates` and `<name> #partial`. Returns {patients, equal, matched, described, causes,
   unexplained, bindingFailures, browserDiffs, descriptionDiffs, details, partialCompared, checks}: lists name the patient (and
   step); `checks` holds the failed assertions (a partial count or step outside its bounds), never thrown. A cell is clean when
   unexplained, bindingFailures, browserDiffs, descriptionDiffs and checks are all empty. */
function cellCheck(ctx, c, results, store) {
  const answer = store[c.name], out = {patients: 0, equal: 0, matched: 0, described: 0, causes: {}, unexplained: [], bindingFailures: [],
    browserDiffs: [], descriptionDiffs: [], details: [], partialCompared: false, checks: []};
  const check = (ok, message) => { if (!ok) out.checks.push(message); };
  const browser = inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: OWN}; const a = analyse(def);
    return [...state.patients.keys()].map(pid => matchPatient(pid, def, a)); })()`, {__c: c});
  // ledger #104 B: whenever the page answers a negative step, the item it binds is a negative item
  out.bindingFailures.push(...inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: OWN}, a = analyse(def), out = [];
    const ns = def.nodes.filter(n => n.polarity === 'absent');
    for (const pid of state.patients.keys()) { const r = matchPatient(pid, def, a); if (!r.best) continue; const view = evidenceFor(pid);
      for (const n of ns) { const x = r.best.bind.get(n.id); if (x && !negativeItemOf(view, x)) out.push(pid + ' ' + n.id + ' bound ' + ((x.item && x.item.id) || '?') + ' (' + r.status + ')'); } }
    return out; })()`, {__c: c}));
  const byPid = Object.fromEntries(answer.results.map(r => [r.patient_id, r]));
  const minus = store[c.name + ' #minus'] ? Object.fromEntries(store[c.name + ' #minus'].results.map(r => [r.patient_id, r])) : null;
  const minusPage = minus ? pageMinus(ctx, c) : null;
  results.forEach((r, k) => {
    const s = byPid[r.pid], a = pageKey(r), b = storeKey(s);
    out.patients += 1;
    // the store's description of a bound negative record is the page's own item (id, concept, time, classification, method)
    const bound = s.binding && s.binding.N;
    if (bound && bound.polarity === 'absent') {
      const mine = describe(ctx, r.pid, bound.id), theirs = {id: bound.id, concept: bound.concept, start: bound.start, classification: bound.classification || null,
        method: bound.method || null, report: bound.report_record_id || null};
      out.described += 1;
      if (JSON.stringify(mine) !== JSON.stringify(theirs)) out.descriptionDiffs.push(`${r.pid}: page ${JSON.stringify(mine)}, store ${JSON.stringify(theirs)}`);
    }
    if (/^(exact|possible|relaxed)/.test(b)) out.matched += 1;
    if (pageKey(browser[k]) !== a) out.browserDiffs.push(`${r.pid}: engine path ${a}, own search ${pageKey(browser[k])}`);
    if (a === b) { out.equal += 1; return; }
    const why = causes(ctx, c, r, s, minus && minus[r.pid], minusPage && minusPage[r.pid], store[c.name + '#candidates'] || {});
    for (const w of why) out.causes[w] = (out.causes[w] || 0) + 1;
    if (why.includes('UNEXPLAINED')) out.unexplained.push(`${r.pid}: page ${a}, store ${b} (${s.reason || ''})`);
    if (why.some(w => ['letter-mentions', 'record-reconciliation', 'medication-records'].includes(w)))
      out.details.push({cell: c.name, patient: r.pid, causes: why, page: a, pageBound: boundText(ctx, c, r.pid), store: b, reason: s.reason || null,
                        storeBound: Object.fromEntries(Object.entries(storeBinding(s)).map(([k, v]) => [k, `${v.id} ${JSON.stringify(v.start)}`]))});
  });
  if (c.partial) {
    // the store's count of patients with the negative step (its own conditions, in the period) against the page's own
    const p = store[c.name + ' #partial'];
    check(p && !p.error, `${c.name}: the partial request was refused (${p && p.error})`);
    if (p && !p.error) {
      const own = inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: OWN};
        return [...state.patients.keys()].filter(pid => { const view = evidenceFor(pid), win = windowFor(view, {freeText: state.freeText, knownByIndex: false, window: def.window});
          return !win.reason && candidates(view, def.nodes[0], new Set(), win).some(x => x.l >= win.start && x.e <= win.end); }).length; })()`, {__c: c});
      const counted = (p.step_counts || {}).N;
      if (counted !== undefined) {
        out.partialCompared = true;
        // coverage: the store counts a patient whose step is not comparable as undecided, never as having it
        const undecided = (p.step_counts_undecided || {}).N || 0;
        check(counted <= own && own <= counted + undecided + coverageGap(answer), `${c.name}: partial count ${counted} (+${undecided} undecided), page ${own}`);
        // a missing negative step in a part is "absent" in the store's JSON, which the page shows as "not found" (part A)
        for (const r of p.results || []) if (r.partial && r.partial.steps && r.partial.steps.N)
          check(['found', 'absent', 'not_comparable', 'undecided', 'not_asked'].includes(r.partial.steps.N), `${c.name}: partial step ${r.partial.steps.N}`);
      }
    }
  }
  return out;
}

// The positive steps' events and an absence's records of X, page and store, as [start lo, start hi, end lo, end hi] in minutes.
const storeT = e => ({t: [e[0], e[1], e[2] === null ? e[0] : e[2], e[2] === null ? e[1] : e[3]]});
function wantedOf(ctx, c) {
  return inPage(ctx, `(() => { const def = __c.def, out = {};
    for (const n of def.nodes) if (!isNegative(n)) out['step:' + n.id] = {concept: n.concept};
    for (const {e, k} of absenceEdges(def)) out['absent:edge:' + k] = {concept: e.concept};
    return out; })()`, {__c: c});
}
function pageEvents(ctx, c, pid) {
  return inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: OWN}, view = evidenceFor(__pid), out = {};
    const win = windowFor(view, {freeText: state.freeText, knownByIndex: false, window: def.window});
    if (win.reason) return out;
    const add = (key, n) => { out[key] = candidates(view, {...n, occ: 'any'}, new Set(), win).map(x => ({t: [toGrid(x.e), toGrid(x.l),
      toGrid(x.point ? x.e : x.fe), toGrid(x.point ? x.l : x.fl)], mention: !!(x.item && x.item.recs && !x.item.recs.length),
      negative: !!(x.item && x.item.negative)})); };
    for (const n of def.nodes) if (!isNegative(n)) add('step:' + n.id, n);
    for (const {e, k} of absenceEdges(def)) add('absent:edge:' + k, absenceItem(e));
    return out; })()`, {__c: c, __pid: pid});
}

// The page's own bound events (its search, which equals its engine path: part B checks it) for one patient, as page events,
// with the absences' ends; `at(id, point)` gives an end's [lo, hi] in minutes (an anchor: the window's edge).
function pageBound(ctx, c, pid) {
  const got = inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: OWN}, view = evidenceFor(__pid);
    const win = windowFor(view, {freeText: state.freeText, knownByIndex: false, window: def.window});
    const r = matchPatient(__pid, def, analyse(def)), bind = {};
    const ev = x => ({t: [toGrid(x.e), toGrid(x.l), toGrid(x.point ? x.e : x.fe), toGrid(x.point ? x.l : x.fl)],
      mention: !!(x.item && x.item.recs && !x.item.recs.length), negative: !!(x.item && x.item.negative), medicine: !!(x.item && x.item.kind === 'medication'),
      negativeItem: negativeItemOf(view, x)});
    if (r.best) for (const [id, x] of r.best.bind) bind[id] = ev(x);
    return {bind, win: win.reason ? null : [toGrid(win.start), toGrid(win.end)], positive: def.nodes.filter(n => !isNegative(n)).map(n => n.id),
      negatives: def.nodes.filter(n => n.polarity === 'absent').map(n => n.id),
      absences: absenceEdges(def).map(({e, k}) => ({k, from: {id: e.from, point: e.fromPoint}, to: {id: e.to, point: e.toPoint}}))}; })()`, {__c: c, __pid: pid});
  got.at = (id, point) => id === 'START' ? got.win && [got.win[0], got.win[0]] : id === 'END' ? got.win && [got.win[1], got.win[1]]
    : got.bind[id] ? (point === 'end' ? got.bind[id].t.slice(2) : got.bind[id].t.slice(0, 2)) : null;
  return got;
}
// The page's bound events in words, for the details of a named difference.
const boundText = (ctx, c, pid) => inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: OWN};
  const r = matchPatient(__pid, def, analyse(def)); return r.best ? Object.fromEntries([...r.best.bind].map(([id, x]) =>
  [id, (x.item ? x.item.id : '') + ' [' + toGrid(x.e) + ',' + toGrid(x.l) + '] ' + x.what])) : null; })()`, {__c: c, __pid: pid});
// The store's binding (or the match it reports beside an undecided or relaxed status), and an end's [lo, hi] from it.
const storeBinding = s => s.binding || (s.relaxed_match || {}).binding || (s.unverified_match || {}).binding || {};
function storeAt(sbind, page, id, point) {
  if (id === 'START' || id === 'END') return page.at(id, point);
  const b = sbind[id];
  if (!b) return null;
  return point === 'end' && b.end ? [b.end[0], b.end[1] === null ? Infinity : b.end[1]] : b.start;
}

function describe(ctx, pid, id) {
  return inPage(ctx, `(() => { const x = evidenceFor(__pid).negatives.find(x => x.id === __id); if (!x) return null;
    return {id: x.id, concept: x.concept, start: [toGrid(x.e), toGrid(x.l)], classification: x.classification || null, method: x.method || null,
            report: x.report ? x.report.record_id : null}; })()`, {__pid: pid, __id: id});
}

function withoutN(def) {
  const nodes = def.nodes.filter(n => n.polarity !== 'absent');
  if (!nodes.length) return null;
  return {...def, nodes, edges: def.edges.filter(e => e.from !== 'N' && e.to !== 'N')};
}
function pageMinus(ctx, c) {
  return Object.fromEntries(inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__m, window: OWN}; const a = analyse(def);
    return [...state.patients.keys()].map(pid => [pid, matchPatient(pid, def, a)]); })()`, {__c: c, __m: withoutN(c.def)}).map(([pid, r]) => [pid, pageKey(r)]));
}

// Why a patient's results differ (plan 6 C, T14): the two W17 causes, the order carve-out, then the positive steps' own.
function causes(ctx, c, r, s, minusStore, minusPage, storeCands) {
  const pageStatus = STATUS[r.status] || r.status;
  if (COVERAGE.includes(s.reason) && pageStatus === 'none') return ['coverage'];
  // ledger #104 (i): the store cannot compare (no source covers a step) while the page answers: no cause names that
  if (COVERAGE.includes(s.reason)) return ['UNEXPLAINED'];
  // ledger #104 (ii): a negative step the page bound to anything but a negative item (view.negatives, or a letter negation's
  // id) is the page's own error, whatever else differs; bound-event attribution applies only to negative items
  const page = pageBound(ctx, c, r.pid);
  if (page.negatives.some(id => page.bind[id] && !page.bind[id].negativeItem)) return ['UNEXPLAINED'];
  if (s.reason === 'ADMISSION_EXCLUDED_RECORDS' && (EXCLUSION[pageStatus] || []).includes(s.status)) return ['excluded-records'];
  if (s.reason === 'OCCURRENCE_ORDER_UNCERTAIN') return ['order-uncertain'];
  const sameDay = inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: OWN}, n = def.nodes.find(isNegative);
    if (!n || !['first', 'last'].includes(n.occ)) return false; const view = evidenceFor(__pid);
    const all = negativeCandidates(view, {...n, occ: 'any'}), days = all.map(x => Math.floor(x.e));
    const pick = n.occ === 'first' ? Math.min(...days) : Math.max(...days); return days.filter(x => x === pick).length > 1; })()`, {__c: c, __pid: r.pid});
  if (sameDay) return ['order-uncertain'];
  // the positive steps' own difference: the request without N already differs on this patient
  if (minusStore && minusPage && storeKey(minusStore) !== minusPage) return ['positive-steps'];
  // or a bound event explains it (w17-reviewer's should-fix: a cause is named from the events the answers bind, never from an
  // unrelated difference in the candidates): a positive step's event bound by the store that the page does not hold at that
  // time, or bound by the page that the store does not hold (a letter's mention: letter-mentions; a medicine's record:
  // medication-records; any other record: record-reconciliation, test_store_parity.cjs's names); or, for an absence, a
  // record of X that only one side holds, inside the period either side's binding places. Anything else is unexplained.
  const mine = pageEvents(ctx, c, r.pid), theirs = storeCands[r.pid] || {}, out = new Set();
  const sig = x => JSON.stringify(x.t);
  if (Object.values(mine).some(list => list.some(x => x.negative))) return ['UNEXPLAINED'];  // a negative item read as X
  const sbind = storeBinding(s);
  const storeKind = k => k === 'mention' ? 'letter-mentions' : /medication|dispensing|exposure/.test(k) ? 'medication-records' : 'record-reconciliation';
  const pageKind = x => x.mention ? 'letter-mentions' : x.medicine ? 'medication-records' : 'record-reconciliation';
  for (const id of page.positive) {
    const key = 'step:' + id, held = (mine[key] || []).map(sig), rows = theirs[key] || [];
    const b = sbind[id];
    if (b) {
      const row = rows.find(e => e[4] === b.id);
      if (!held.includes(sig(row ? storeT(row) : {t: [b.start[0], b.start[1], b.start[0], b.start[1]]}))) out.add(storeKind(row ? row[5] : b.kind));
    }
    const x = page.bind[id];
    if (x && !rows.map(e => sig(storeT(e))).includes(sig(x))) out.add(pageKind(x));
  }
  for (const {k, from, to} of page.absences) {
    const key = 'absent:edge:' + k, list = mine[key] || [], rows = theirs[key] || [];
    const a = list.map(sig), b = rows.map(e => sig(storeT(e)));
    const ends = (id, point) => [page.at(id, point), storeAt(sbind, page, id, point)].filter(Boolean);
    const lo = Math.min(...ends(from.id, from.point).map(t => t[0])), hi = Math.max(...ends(to.id, to.point).map(t => t[1]));
    if (!Number.isFinite(lo) || !Number.isFinite(hi)) continue;
    const inside = t => t[1] > lo && t[0] < hi;
    for (const e of rows) if (!a.includes(sig(storeT(e))) && inside(storeT(e).t)) out.add(storeKind(e[5]));
    for (const x of list) if (!b.includes(sig(x)) && inside(x.t)) out.add(pageKind(x));
  }
  if (out.size) return [...out].sort();
  return ['UNEXPLAINED'];
}


/* Exported for tools/w17_measure.py's census (w17_requests.cjs; one definition of the causes, team-lead's ruling): the page
   loader, the templates and their predicted refusals, the result keys, and the classification of a difference.
   `causes(ctx, c, r, s, minusStore, minusPage, storeCands)`: ctx a context from `load`; c a case {name, x, template,
   freeText, def} (def with window 'OWN' or 'EVENT'); r the page's result for one patient; s the store's result for it;
   minusStore and minusPage the same patient's results for the request without N (store result, page key; `withoutN`,
   `pageMinus`); storeCands the store's `<name>#candidates` (negatives_parity.py, keys from `wantedOf`). Returns the sorted
   cause names, or ['UNEXPLAINED']. `pageEvents(ctx, c, pid)` is the page side of the candidate comparison. `cellCheck(ctx, c,
   results, store)` is one answered cell's whole judgment (see its comment). */
module.exports = {load, inPage, neg, TEMPLATES, PREDICTED, EVENT_WINDOW, COVERAGE, EXCLUSION, STATUS, pageKey, storeKey, storeT,
                  wantedOf, pageEvents, pageBound, storeBinding, describe, withoutN, pageMinus, causes, cellCheck, parity};


function main() {
  /* ---------------------------------------------------------------- Part A: the page alone */

  const page = load(PAGE_COHORT);
  const P = id => inPage(page, `state.patients.get(${JSON.stringify(id)})`);

  test('negative items on the page cohort: the 515 letter negations and the 3 NRV reports, by the plan\'s counts', () => {
    const tally = inPage(page, `(() => { const t = {}; for (const pid of state.patients.keys()) for (const x of evidenceFor(pid).negatives)
      t[x.kind + ' ' + x.concept] = (t[x.kind + ' ' + x.concept] || 0) + 1; return t; })()`);
    assert.deepEqual({...tally}, {'mention dev_regression': 470, 'mention hypomelanotic_macule': 42, 'genetic_result gene:SCN1A': 3});
    // the 3 letter restatements of SCN1A are left out (a gene's letter negation), and no negative item is in view.items
    const leaks = inPage(page, `[...state.patients.keys()].filter(pid => evidenceFor(pid).items.some(i => i.negative)).length`);
    assert.equal(leaks, 0);
  });

  // A hand fixture: one patient, every branch of the rule (plan 2.1, 2.7).
  const birth = '2015-01-01';
  const note = (rid, date, mentions, more = {}) => ({record_id: rid, source: 'letters', kind: 'note', occurred: {earliest: `${date}T00:00`, latest: `${date}T23:59`, precision: 'day', as_written: date},
    recorded_at: `${date}T20:00`, available_at: `${date}T21:00`, text: mentions.map(m => m.text).join(' '), mentions: mentions.map(m => ({span: [0, 1], experiencer: 'patient', ...m})), ...more});
  const gene = (rid, g, date, recorded, classification, more = {}) => ({record_id: rid, source: 'genetics', kind: 'genetic_result', coding: {system: 'HGNC', code: g, display: g},
    occurred: {earliest: `${date}T00:00`, latest: `${date}T23:59`, precision: 'day', as_written: date}, recorded_at: `${recorded}T10:00`, available_at: `${recorded}T11:00`,
    status: 'final', attributes: {gene: g, classification, method: 'panel'}, ...more});
  const FIXTURE = {patient_id: 'X1', birth_date: birth, follow_up: {last_contact: '2024-01-01', snapshot: '2024-06-01'}, quality: [], truth: {events: []}, records: [
    note('L1', '2016-01-01', [{text: 'No regression of motor or language skills.', concept: 'dev_regression', assertion: 'absent'},
                              {text: 'No relevant variant in SCN1A.', concept: 'gene:SCN1A', assertion: 'absent'},
                              {text: 'Family: no regression.', concept: 'dev_regression', assertion: 'absent', experiencer: 'family'},
                              {text: 'Watch for regression.', concept: 'dev_regression', assertion: 'hypothetical'}]),
    note('L2', '2016-06-01', [{text: 'No regression.', concept: 'dev_regression', assertion: 'absent'}]),
    note('L3', '2016-06-03', [{text: 'Amended.', concept: 'seizure', assertion: 'present'}], {supersedes: 'L2', status: 'amended'}),
    note('L4', '2017-01-01', [{text: 'No regression.', concept: 'dev_regression', assertion: 'absent'}], {status: 'entered-in-error'}),
    // a chain NRV -> pathogenic -> NRV (only the first report is a negative), and benign, likely benign, VUS and unclassified results
    gene('G1', 'CDKL5', '2017-01-01', '2017-02-01', 'no relevant variant'),
    gene('G2', 'CDKL5', '2017-01-01', '2017-06-01', 'pathogenic', {supersedes: 'G1', status: 'amended'}),
    gene('G3', 'CDKL5', '2017-01-01', '2017-09-01', 'no relevant variant', {supersedes: 'G2', status: 'amended'}),
    gene('G4', 'SCN1A', '2018-01-01', '2018-02-01', 'benign'),
    gene('G5', 'SCN1A', '2018-03-01', '2018-04-01', 'likely benign'),
    gene('G6', 'SCN1A', '2018-05-01', '2018-06-01', 'uncertain significance'),
    gene('G7', 'SCN1A', '2018-07-01', '2018-08-01', null),
    // two NRV records of one gene with overlapping ranges: two negatives (the unit is the record, never the grouped test)
    gene('G8', 'SMN1', '2019-01-01', '2019-02-01', 'no relevant variant'),
    gene('G9', 'SMN1', '2019-01-01', '2019-02-05', 'no relevant variant'),
  ]};
  const withFixture = () => inPage(page, `(() => {
    for (const [c, x] of Object.entries({'gene:CDKL5': 'CDKL5', 'gene:SMN1': 'SMN1'})) if (!state.concepts[c])
      state.concepts[c] = {label: x, kind: 'gene', parents: [], classes: [], codings: [{system: 'HGNC', code: x, display: x}]};
    for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
    state.patients.set('X1', __fx); state.evidence.delete('X1'); state.indexViews.delete('X1'); return evidenceFor('X1').negatives.map(x => [x.id, x.concept, x.kind]); })()`,
    {__fx: JSON.parse(JSON.stringify(FIXTURE))});

  test('the rule on a hand fixture: patient letter negations only, not superseded, performed; per genetic record, per report before a finding', () => {
    const got = withFixture();
    assert.deepEqual(JSON.parse(JSON.stringify(got)), [
      ['letters/L1#n0', 'dev_regression', 'mention'],            // L1's gene restatement, family and hypothetical mentions are left out
      ['genetics/G3#g0', 'gene:CDKL5', 'genetic_result'],        // the chain's head (G1, G2 superseded): its first report only
      ['genetics/G4#g0', 'gene:SCN1A', 'genetic_result'],        // benign
      ['genetics/G5#g0', 'gene:SCN1A', 'genetic_result'],        // likely benign (VUS and unclassified are not negatives)
      ['genetics/G8#g0', 'gene:SMN1', 'genetic_result'],
      ['genetics/G9#g0', 'gene:SMN1', 'genetic_result']]);      // two records grouped in one test item: two negatives
    // L2 is superseded by L3, L4 is not performed: no negative from either
    const grouped = inPage(page, `evidenceFor('X1').items.filter(i => i.kind === 'genetic' && i.concept === 'gene:SMN1').length`);
    assert.equal(grouped, 1, 'the page groups the two SMN1 records into one test item; the negatives stay per record');
  });

  test('D-W17-4: the page\'s gene rule passes over no relevant variant, benign and likely benign (null stays a finding)', () => {
    const def = {scope: 'any', window: {start: {kind: 'birth'}, end: {kind: 'date', date: '2024-01-01'}}, nodes: [{id: 'A', concept: 'gene:SCN1A'}], edges: []};
    const pts = inPage(page, `candidates(evidenceFor('X1'), __d.nodes[0], new Set(), {start: 0, end: 1e9}).map(c => c.what)`, {__d: def});
    // G4 (benign) .. G7 (null) meet in one test item? each SCN1A record is its own item unless their ranges meet; the first report
    // that is not negative is the VUS of G6 for its item; the null of G7 is a finding (D-W8-8)
    assert.ok(pts.every(w => !/benign|no relevant variant/.test(w)), JSON.stringify(pts));
    assert.ok(pts.some(w => /uncertain significance/.test(w)) && pts.some(w => /null/.test(w)), JSON.stringify(pts));
    const ws = inPage(page, `GENE_NEGATIVE`);
    assert.deepEqual([...ws], ['no relevant variant', 'benign', 'likely benign']);
  });

  const W = {start: {kind: 'birth'}, end: {kind: 'date', date: '2024-01-01'}};

  test('the matcher: a negative step binds only negative items, of its concept or an ancestor; coded only leaves letters out', () => {
    const out = inPage(page, `(() => {
      state.concepts.dev_regression = {...state.concepts.dev_regression, parents: ['developmental_concern']};
      state.concepts.developmental_concern = {label: 'Developmental concern', kind: 'phenotype', parents: [], classes: [], codings: []};
      state.ancestry.clear();
      const fx = JSON.parse(JSON.stringify(__fx));
      fx.records.push(note2('L9', '2020-01-01', 'developmental_concern'));
      state.patients.set('X1', fx); state.evidence.delete('X1'); state.indexViews.delete('X1');
      const view = evidenceFor('X1'), c = n => candidates(view, n, new Set(), {start: 0, end: 1e9}).map(x => x.item.id);
      state.freeText = 'present';
      const r = {dev: c(__n('N', 'dev_regression')), parent: c(__n('N', 'developmental_concern')), first: c(__n('N', 'dev_regression', 'first')),
                 last: c(__n('N', 'dev_regression', 'last')), gene: c(__n('N', 'gene:SCN1A')), positive: c({id: 'P', concept: 'dev_regression', occ: 'any'})};
      state.freeText = 'off';
      r.off = c(__n('N', 'dev_regression')); r.offGene = c(__n('N', 'gene:SCN1A'));
      state.freeText = 'present';
      state.concepts.dev_regression = {...state.concepts.dev_regression, parents: []}; delete state.concepts.developmental_concern; state.ancestry.clear();
      state.patients.set('X1', JSON.parse(JSON.stringify(__fx))); state.evidence.delete('X1'); state.indexViews.delete('X1');
      return r; })()`, {__fx: FIXTURE, __n: neg, note2: (rid, date, concept) => note(rid, date, [{text: 'No developmental concerns.', concept, assertion: 'absent'}])});
    assert.deepEqual([...out.dev], ['letters/L1#n0', 'letters/L9#n0']);     // its own and its parent's negation (the closure runs down)
    assert.deepEqual([...out.parent], ['letters/L9#n0']);                   // never a child's negation
    assert.deepEqual([...out.first], ['letters/L1#n0']);
    assert.deepEqual([...out.last], ['letters/L9#n0']);
    assert.deepEqual([...out.gene], ['genetics/G4#g0', 'genetics/G5#g0']);
    assert.ok(out.positive.every(id => !id.includes('#')), 'a positive step never binds a negative item');
    assert.deepEqual([...out.off], []);
    assert.deepEqual([...out.offGene], ['genetics/G4#g0', 'genetics/G5#g0']);  // a genetic result is coded
  });

  // The refusals (plan 2.5, T6, T7, T11): on the page (`analyse`) and in the translator, by the same code, in the translator's order.
  const refusal = (def, freeText = 'present', options = {}) => inPage(page, `(() => { try { storeRequest(__d, __ft, [...state.patients.keys()], __o); return null; }
    catch (e) { if (!(e instanceof StoreRefusal)) throw e; return e.code; } })()`, {__d: def, __ft: freeText, __o: options});
  const pageErrors = def => [...inPage(page, `analyse(__d).errors`, {__d: def})].join(' | ');
  const d = (nodes, edges = [], window = W) => ({scope: 'any', window, nodes, edges});

  test('refusals: the page and the translator name the same code, the translator in its stated order', () => {
    const seiz = {id: 'P', concept: 'seizure', occ: 'any'};
    const cases = [
      ['alternatives', d([{...neg('N', 'dev_regression'), or: ['seizure']}]), 'NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED', true],
      ['a count', d([{...neg('N', 'dev_regression'), occ: 'count', n: 2, within: 'period'}]), 'NEGATIVE_STEP_CONDITIONED', true],
      ['an Nth beyond the first', d([{...neg('N', 'dev_regression'), occ: 'nth', n: 2}]), 'NEGATIVE_STEP_CONDITIONED', true],
      ['a measurement (its value condition)', d([{...neg('N', 'weight'), cond: 'above', param: 10}]), 'NEGATIVE_STEP_CONDITIONED', true],
      ['a duration', d([{...neg('N', 'valproate'), lasts: {min: 1, unit: 'day'}}]), 'NEGATIVE_STEP_HAS_NO_END', true],
      ['while taking from it', d([neg('N', 'valproate'), seiz], [{from: 'N', to: 'P', rel: 'during', grace: 0, unit: 'day'}]), 'NEGATIVE_STEP_HAS_NO_END', true],
      ['its stop', d([neg('N', 'valproate'), seiz], [{from: 'N', to: 'P', rel: 'after', fromPoint: 'end', min: 0, unit: 'day'}]), 'NEGATIVE_STEP_HAS_NO_END', true],
      ['an event-placed window', d([neg('N', 'dev_regression')], [], {start: {kind: 'event', event: 'seizure', which: 'first', n: 2, offset: 0, unit: 'month'}, end: {kind: 'span', amount: 24, unit: 'month'}}),
       'INDEX_WINDOW_NEGATIVE_UNSUPPORTED', true],
      // the page answers these itself (the three-places rule) and says the store refused
      ['a positive gene step beside it (the gene bracket)', d([neg('N', 'gene:SCN1A'), {id: 'P', concept: 'gene:SCN1A'}], [{from: 'N', to: 'P', rel: 'after', min: 0, unit: 'day'}]),
       'NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED', false],
      ['a measurement beside it', d([neg('N', 'dev_regression'), {id: 'M', concept: 'weight', cond: 'above', param: 10}]), 'NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED', false],
      ['a count beside it', d([neg('N', 'dev_regression'), {id: 'C', concept: 'seizure', occ: 'count', n: 2, within: 'period'}]), 'NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED', false, 'off'],
    ];
    for (const [what, def, code, onPage, ft] of cases) {
      assert.equal(refusal(def, ft || 'present'), code, what);
      if (onPage) assert.ok(pageErrors(def).includes(`(${code})`), `${what}: the page names ${code}: ${pageErrors(def)}`);
      else assert.equal(pageErrors(def), '', `${what}: the page answers it itself`);
    }
    // order: alternatives before a count before an end; an end before the window; the window before a condition elsewhere
    assert.equal(refusal(d([{...neg('N', 'valproate'), or: ['phenytoin'], occ: 'count', n: 2, within: 'period', lasts: {min: 1, unit: 'day'}}])), 'NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED');
    assert.equal(refusal(d([{...neg('N', 'valproate'), occ: 'count', n: 2, within: 'period', lasts: {min: 1, unit: 'day'}}])), 'NEGATIVE_STEP_CONDITIONED');
    const ev = {start: {kind: 'event', event: 'seizure', which: 'first', n: 1, offset: 0, unit: 'month'}, end: {kind: 'span', amount: 24, unit: 'month'}};
    assert.equal(refusal(d([{...neg('N', 'valproate'), lasts: {min: 1, unit: 'day'}}], [], ev)), 'NEGATIVE_STEP_HAS_NO_END');
    assert.equal(refusal(d([neg('N', 'gene:SCN1A'), {id: 'P', concept: 'gene:SCN1A'}], [], ev)), 'INDEX_WINDOW_NEGATIVE_UNSUPPORTED');
    // a negative gene step: first and last, coded only and an absence end are allowed (T6); refused only with gene steps off
    for (const occ of ['any', 'first', 'last']) for (const ft of ['present', 'off'])
      assert.equal(refusal(d([neg('N', 'gene:SCN1A', occ), {id: 'P', concept: 'seizure', occ: 'any'}]), ft), null, `gene ${occ} ${ft}`);
    assert.equal(refusal(d([neg('N', 'gene:SCN1A'), {id: 'P', concept: 'seizure'}], [{from: 'N', to: 'END', rel: 'absent', concept: 'seizure'}])), null);
    assert.equal(pageErrors(d([neg('N', 'gene:SCN1A'), {id: 'P', concept: 'seizure'}], [{from: 'N', to: 'END', rel: 'absent', concept: 'seizure'}])), '');
    assert.equal(refusal(d([neg('N', 'gene:SCN1A')]), 'present', {genes: false}), 'GENE_CLASSIFICATION_UNSUPPORTED');
  });

  test('the translated body: polarity only on a negative step, never "present"; no gene condition on a negative gene step; no widening', () => {
    const body = (def, ft = 'present') => inPage(page, `storeRequest(__d, __ft, [...state.patients.keys()])`, {__d: def, __ft: ft});
    const b1 = body(d([neg('N', 'dev_regression', 'first'), {id: 'P', concept: 'febrile_seizure', occ: 'any'}], [{from: 'N', to: 'P', rel: 'after', min: 0, max: 12, unit: 'month'}]));
    assert.deepEqual(JSON.parse(JSON.stringify(b1.query.steps)), [{id: 'N', concept: 'dev_regression', polarity: 'absent', occurrence: 'first'}, {id: 'P', concept: 'febrile_seizure', occurrence: 'any'}]);
    assert.equal(b1.conditions, null);
    // febrile_seizure has a parent (seizure): P is widened, N never; the relation's extension stays
    assert.deepEqual([...b1.query.relaxations.map(x => x.id)].sort(), ['edge:0', 'node:P']);
    const b2 = body(d([neg('N', 'gene:SCN1A', 'last'), {id: 'P', concept: 'seizure', occ: 'any'}]), 'off');
    assert.deepEqual(JSON.parse(JSON.stringify(b2.query.steps[0])), {id: 'N', concept: 'gene:SCN1A', polarity: 'absent', occurrence: 'last'});
    assert.deepEqual(JSON.parse(JSON.stringify(b2.conditions)), {profile: 'execution-store-conditions-1.3', steps: {}, exclude_kinds: ['mention']});
    // a request without a negative step carries no polarity at all (V2: the store's default is never written)
    const b3 = body(defaultDefLike());
    assert.ok(b3.query.steps.every(s => !('polarity' in s)));
    const opts = inPage(page, `relaxOptions(__d).map(o => o.key)`, {__d: d([neg('N', 'febrile_seizure'), {id: 'P', concept: 'febrile_seizure'}])});
    assert.deepEqual([...opts], ['node:P']);
  });
  function defaultDefLike() { return inPage(page, `defaultDef()`); }

  test('the engine request: a negative step and its items carry polarity "absent"; items are points', () => {
    const req = inPage(page, `(() => { const r = engineRequest(__d, ['C001']); return {steps: r.body.query.steps, events: r.body.patients[0].events}; })()`,
                       {__d: d([neg('N', 'dev_regression'), {id: 'P', concept: 'seizure', occ: 'any'}], [], {start: {kind: 'birth'}, end: {kind: 'age', amount: 4, unit: 'year'}})});
    assert.deepEqual(JSON.parse(JSON.stringify(req.steps)), [{id: 'N', concept: 'N', polarity: 'absent'}, {id: 'P', concept: 'P'}]);
    const negative = req.events.filter(e => e.concepts[0] === 'N'), positive = req.events.filter(e => e.concepts[0] === 'P');
    assert.ok(negative.length && negative.every(e => e.polarity === 'absent' && !('end' in e)));
    assert.ok(positive.length && positive.every(e => !('polarity' in e)));
  });

  test('the step\'s words (plan, section 10), and the partial answer\'s "not found" for a negative step (F13, T12)', () => {
    const t = n => inPage(page, `nodeText(__n)`, {__n: n});
    assert.equal(t(neg('N', 'dev_regression')), 'developmental regression documented absent');
    assert.equal(t(neg('N', 'dev_regression', 'first')), 'first statement: developmental regression documented absent');
    assert.equal(t(neg('N', 'gene:SCN1A')), 'no relevant SCN1A variant documented');
    assert.ok(!/absent/.test(t(neg('N', 'gene:SCN1A', 'last'))));
    const table = inPage(page, `(() => { state.def = __d; return partialTable({partial: {steps: {N: 'absent', P: 'found'}, anchor: [], not_comparable: {}, largest: {steps: ['P']}, relations: {}}}, __d); })()`,
                         {__d: d([neg('N', 'dev_regression'), {id: 'P', concept: 'seizure', occ: 'any'}])});
    assert.ok(table.includes('○ not found: no documented absence of developmental regression fits'), table);
    assert.ok(table.includes('● found'));
    // a store binding of a negative is described from the sidecar's fields, and found as this page's own item
    const bound = inPage(page, `(() => { const view = evidenceFor('C001'), x = view.negatives[0];
      const s = storeBest(view, {N: {id: x.id, polarity: 'absent', kind: x.kind, source: x.source, record_id: x.record_id, concept: x.concept,
                                     start: [Math.round(x.e * GRID), Math.round(x.l * GRID)], display: x.mention.text, as_written: x.as_written}}, null, 'exact');
      const c = s.bind.get('N'); return {same: c.item === x, what: c.what, measure: c.measure}; })()`);
    assert.ok(bound.same && bound.measure && /documented as absent on/.test(bound.what), JSON.stringify(bound));
  });

  test('the workspace: geneFinding passes over benign, the compare panel names a documented absence, the drawer describes it', () => {
    const ctx = load(PAGE_COHORT, fs.readFileSync(path.join(here, 'trajectory/workspace.js'), 'utf8'));
    const out = inPage(ctx, `(() => {
      for (const [c, x] of Object.entries({'gene:CDKL5': 'CDKL5', 'gene:SMN1': 'SMN1'})) if (!state.concepts[c])
        state.concepts[c] = {label: x, kind: 'gene', parents: [], classes: [], codings: [{system: 'HGNC', code: x, display: x}]};
      for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
      state.patients.set('X1', __fx);
      const def = __d; state.def = def; state.analysis = analyse(def); state.results = [];
      const side = ptmWorkspace.recordSide('X1', def, 'present');
      const view = evidenceFor('X1'), c = candidates(view, def.nodes[0], new Set(), {start: 0, end: 1e9})[0];
      const row = ptmWorkspace.evidenceRow('X1', c, 'present');
      const x = view.negatives.find(n => n.concept === 'gene:SCN1A');
      const store = ptmWorkspace.evidenceRow('X1', {store: {id: x.id, polarity: 'absent', kind: x.kind, source: x.source, record_id: x.record_id, concept: x.concept,
        start: [Math.round(x.e * GRID), Math.round(x.l * GRID)], classification: x.classification, report_record_id: x.report.record_id, method: 'gene panel'}});
      state.results = [{pid: 'X1', status: 'exact', best: {status: 'exact', bind: new Map([['N', c]])}}, {pid: 'C001', status: 'none'}];
      const pair = ptmWorkspace.pairHTML('X1', 'C001', def, 'present');
      return {scn1a: side.first.has('gene:SCN1A'), tests: side.tests, row, store, pair};
    })()`, {__fx: JSON.parse(JSON.stringify(FIXTURE)), __d: d([neg('N', 'dev_regression')], [], {start: {kind: 'birth'}, end: {kind: 'date', date: '2024-01-01'}})});
    // SCN1A: G6's VUS is a finding; benign G4 and likely benign G5 are not (in the test list: a result without a finding)
    assert.ok(out.scn1a);
    assert.equal(out.row.source, 'Clinic letter (documented absence)');
    assert.ok(/the letter's own date/.test(out.row.certainty) && out.row.notes.some(n => /stated: 'No regression/.test(n)), JSON.stringify(out.row));
    assert.equal(out.store.source, 'Genetics lab (documented absence)');
    assert.ok(out.store.notes.some(n => /G4 \(gene panel\): benign; no relevant SCN1A variant documented/.test(n)) && out.store.written === 'benign', JSON.stringify(out.store));
    assert.ok(out.pair.includes('only X1 (a documented absence: what was written, not that it never happened)'), out.pair);
  });

  test('the drawer\'s declared causes: a negative gene step\'s excluded records are its unclassified reports, not measurements', () => {
    const got = inPage(page, `(() => { const was = state.def; try {
      state.def = __d; const r = {store: {status: 'possible', excluded_steps: ['N'], note: 'EXCLUDED_RECORDS_MAY_MAKE_EXACT'}};
      const one = declaredCauses(r, {status: 'exact'});
      state.def = __m; const two = declaredCauses({store: {status: 'not_comparable', reason: 'ADMISSION_EXCLUDED_RECORDS', excluded_steps: ['M']}}, {status: 'exact'});
      return [one.join('; '), two.join('; ')]; } finally { state.def = was; } })()`,
      {__d: d([neg('N', 'gene:SCN1A')], [{from: 'N', to: 'END', rel: 'absent', concept: 'seizure'}]),
       __m: d([{id: 'A', concept: 'seizure', occ: 'any'}, {id: 'M', concept: 'weight', cond: 'above', param: 10}], [{from: 'A', to: 'M', rel: 'after', min: 0, unit: 'day'}])});
    assert.ok(/^excluded records/.test(got[0]) && !/measurement records/.test(got[0]), got[0]);
    assert.ok(/measurement records/.test(got[1]) && !/excluded records \(a report/.test(got[1]), got[1]);
  });

  // T29 (W6's page, live in 0.2.10 and 0.2.11): "no seizure from the first febrile seizure to the end" read exact although a
  // seizure lies inside the period (dev seed 5201's C020, by hand). Times are whole minutes held as fractions of a day; the
  // closure's rounding grew round every cycle until each seizure's placement inside the period read as impossible, so the
  // absence held. app.js `distances` and `feasibleWith` skip tightenings below ABS_TOL; with those two lines reverted this fails.
  test('T29: a W6 absence with a seizure inside its period is no match (the closure ignores rounding below ABS_TOL)', () => {
    const minute = (m) => { const d = new Date(Date.parse('2017-01-01T00:00Z') + m * 60000), z = n => String(n).padStart(2, '0');
      return `${d.getUTCFullYear()}-${z(d.getUTCMonth() + 1)}-${z(d.getUTCDate())}T${z(d.getUTCHours())}:${z(d.getUTCMinutes())}`; };
    const cond = (rid, code, display, m) => ({record_id: rid, source: 'ehr', kind: 'condition', coding: {system: 'ICD-10', code, display},
      label_as_recorded: display, occurred: {earliest: minute(m), latest: minute(m), precision: 'minute', as_written: minute(m).replace('T', ' ')},
      recorded_at: minute(m), available_at: minute(m), status: 'active'});
    // the first febrile seizure at day 382.8; seizures at days 440.9, 629.5, 679.2, 173.3 and 615.5 (the one inside the period)
    const T29 = {patient_id: 'T29', sex: 'F', birth_date: '2017-01-01', follow_up: {last_contact: '2019-06-01', snapshot: '2019-12-01', gap: null},
      quality: [], records: [cond('F1', 'R56.0', 'Febrile convulsions', 551232),
        ...[634866, 906548, 978007, 249550, 886342].map((m, k) => cond(`S${k}`, 'R56.8', 'Other and unspecified convulsions', m))]};
    const none = (from, to, concept) => ({from, to, rel: W6_ABSENT, concept});   // W6's absence edge (kept off the T28 pins)
    const def = {scope: 'any', window: {start: {kind: 'birth'}, end: {kind: 'age', amount: 2, unit: 'year'}},
      nodes: [{id: 'A', concept: 'febrile_seizure', occ: 'first'}], edges: [none('A', 'END', 'seizure')]};
    const got = inPage(page, `(() => { state.patients.set('T29', __p); state.evidence.delete('T29'); state.freeText = 'present';
      const view = evidenceFor('T29'), win = windowFor(view, {freeText: 'present', knownByIndex: false, window: __d.window});
      const a = candidates(view, __d.nodes[0], new Set(), win)[0], xs = candidates(view, absenceItem(__d.edges[0]), new Set(), win);
      const r = matchPatient('T29', __d, analyse(__d)); state.patients.delete('T29'); state.evidence.delete('T29');
      return {status: r.status, a: a.e, inside: xs.filter(x => x.e > a.l && x.l < win.end).map(x => +x.e.toFixed(2)), end: win.end}; })()`, {__p: T29, __d: def});
    assert.ok(Math.abs(got.a - 382.8) < 0.01 && got.inside.includes(615.52), JSON.stringify(got));
    assert.equal(got.status, 'none', `a seizure at day 615.52 lies inside (382.8, ${got.end}), so the absence fails: ${JSON.stringify(got)}`);
  });

  test('a definition without a negative step reads every step as present (old definitions unchanged)', () => {
    const t = inPage(page, `(() => { const def = defaultDef(); return [def.nodes.some(isNegative), JSON.stringify(storeRequest(def, 'present', [...state.patients.keys()]).query.steps).includes('polarity')]; })()`);
    assert.deepEqual([...t], [false, false]);
  });

  /* ---------------------------------------------------------------- Part B: parity with the store */

  const CI = !!process.env.CI;
  function pythonReady() {
    try { return runPy(['-c', 'import duckdb; from patterns import store_negatives; print("ok")']).trim() === 'ok'; } catch (error) { return false; }
  }
  if (!pythonReady()) {
    const why = `part B (parity with the store) SKIPPED: ${python} cannot import duckdb and patterns.store_negatives`;
    if (CI) throw new Error(why + ' (CI is set)');
    console.log(why);
    console.log(`${passed} checks passed in ${((Date.now() - started) / 1000).toFixed(1)} s`);
    return;
  }

  // The crafted cohort (plan 6.2): built by the rule tool when it is on the branch; otherwise said, and a failure under CI.
  scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'w17-page-'));
  let CRAFTED = null;
  if (process.env.W17_CRAFTED_COHORT) CRAFTED = path.resolve(process.env.W17_CRAFTED_COHORT);   // diagnostics: a cohort built elsewhere
  else if (fs.existsSync(path.join(root, 'tools/w17_measure.py'))) {
    CRAFTED = path.join(scratch, 'crafted.json');
    runPy([path.join(root, 'tools/w17_measure.py'), 'craft', '--output', CRAFTED, '--page', PAGE_COHORT]);
  } else {
    const why = 'the crafted cohort SKIPPED: tools/w17_measure.py (commit 6) is not on this branch';
    if (CI) throw new Error(why + ' (CI is set)');
    console.log(why);
  }

  const pageConcepts = ['dev_regression', 'hypomelanotic_macule', 'gene:SCN1A', 'febrile_seizure', 'valproate'];
  const results = {page: parity('page', PAGE_COHORT, pageConcepts)};
  if (CRAFTED) results.crafted = parity('crafted', CRAFTED, [...pageConcepts, 'developmental_concern']);

  for (const [label, t] of Object.entries(results)) {
    test(`parity on the ${label} cohort: ${t.answered} requests answered by both, ${t.refusedBoth} refused by the code predicted; every difference named`, () => {
      assert.deepEqual(t.unexplained, [], `${label}: differences with no named cause`);
      assert.ok(t.matched > 0, `${label}: nobody matched, the comparison would be vacuous`);
    });
    test(`the ${label} cohort: every negative step the page answers is bound to a negative item (ledger #104)`, () => {
      assert.deepEqual(t.bindingFailures, [], `${label}: a negative step bound to a positive event`);
    });
    test(`the ${label} cohort: the page's own search equals its engine path on every negative case`, () => {
      assert.deepEqual(t.browserDiffs, []);
    });
    test(`the ${label} cohort: the store describes each of ${t.described} bound negative records as the page's own item`, () => {
      assert.deepEqual(t.descriptionDiffs, []);
      assert.ok(t.described > 0);
    });
    console.log(`  ${label}: ${t.patients} patient results, ${t.equal} equal, ${t.matched} matched by the store; causes ${JSON.stringify(t.causes)}; `
                + `${t.partialSteps} partial step counts compared`);
    // the named record-level differences, cell by cell (w17-reviewer), with W17_DETAILS=FILE
    if (process.env.W17_DETAILS) fs.appendFileSync(process.env.W17_DETAILS, t.details.map(x => JSON.stringify({cohort: label, ...x})).join('\n') + (t.details.length ? '\n' : ''));
  }
  fs.rmSync(scratch, {recursive: true, force: true});
  console.log(`${passed} checks passed in ${((Date.now() - started) / 1000).toFixed(1)} s`);
}

if (require.main === module) main();
