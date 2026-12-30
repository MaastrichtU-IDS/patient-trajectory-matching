'use strict';
/* W17: the trajectory page's census of documented absences, "X documented absent", for `tools/w17_measure.py` (plan v2.3, 6 C).
   One definition of the page, its templates, their predicted refusals and the causes of a page/store difference: the ones
   `test_negatives_page.cjs` exports (team-lead's ruling), required here as a module (it runs nothing when required).

     node demos/mockups/w17_requests.cjs --cohort FILE --set census|parity|cells [--label NAME]

   - `census`: the cohort's negated concepts (every negative item's concept on the page, rule documented_v1) plus febrile_seizure
     and a medicine (valproate), by the 8 plan templates (the exported TEMPLATES less the extra "first statement" variant, which is
     kept as a ninth row), under stated findings ('present') and "Coded records only" ('off'); each case translated by the page's
     own translator (`storeRequest`) on each patient's own window (the harness's OWN, [birth, last contact]) or the event-placed
     window, or refused by it (a StoreRefusal's code), with its predicted refusal (the exported PREDICTED);
     prints {concepts, cases: [{name, template, concept, setting, freeText, query, conditions, windows, index, partial, refused,
     predicted, errors}]}.
   - `parity`: the exported `parity` on the cohort (the page's engine path and own search against the store, `negatives_parity.py`),
     every difference classified by the exported `causes`; prints its tally ({cases, refusedBoth, answered, patients, equal, causes,
     unexplained, ...}), or {failures: [[what, detail]]} when one of its checks fails, or when the engine or the store refuses
     what the page sent (both findings of the rule; a plant whose swap no longer matches fails by the preload's own error).
   A planted page comes in through node's --require (`tools/w17_measure.py`, PAGE_PRELOAD). Synthetic data only. */
const fs = require('node:fs');
const {execFileSync} = require('node:child_process');
const os = require('node:os');
const path = require('node:path');
const P = require('./test_negatives_page.cjs');

const EXTRA = ['febrile_seizure', 'valproate'];
const SETTINGS = [['stated findings', 'present'], ['coded only', 'off']];

function negatedConcepts(ctx) {
  return P.inPage(ctx, `(() => { const out = new Set(); for (const pid of state.patients.keys()) for (const x of evidenceFor(pid).negatives)
    out.add(x.concept); return [...out].sort(); })()`);
}

function census(cohortPath) {
  const ctx = P.load(cohortPath);
  const concepts = [...negatedConcepts(ctx).filter(c => !EXTRA.includes(c)), ...EXTRA];
  const cases = [];
  for (const x of concepts) for (const [template, make] of Object.entries(P.TEMPLATES)) for (const [setting, freeText] of SETTINGS) {
    const t = make(x);
    const c = {name: `${template} / ${x} / ${setting}`, template, concept: x, setting, freeText, partial: !!t.partial,
               def: {scope: 'any', window: t.window ? 'EVENT' : 'OWN', nodes: t.nodes, edges: t.edges}};
    const got = P.inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: __c.def.window === 'OWN' ? OWN : __w};
      let spec = null, code = null; try { spec = storeRequest(def, __c.freeText, [...state.patients.keys()]); }
      catch (e) { if (!(e instanceof StoreRefusal)) throw e; code = e.code; }
      return {spec, code, errors: analyse(def).errors}; })()`, {__c: c, __w: P.EVENT_WINDOW});
    const spec = got.spec || {};
    cases.push({name: c.name, template, concept: x, setting, freeText, query: spec.query || null, conditions: spec.conditions || null,
                windows: spec.windows || null, index: spec.index || null, partial: c.partial || undefined,
                refused: got.code, predicted: P.PREDICTED(template, x), errors: [...got.errors]});
  }
  return {concepts, cases};
}

// Each case the page answers itself (no translator or analyse refusal): its engine request (`engineSteps`' first body) answered by
// `api.match_events` one by one, so that a refusal is named per cell against its predicted code (team-lead's ruling: a refusal
// counts only as a mismatch against PREDICTED; the clean page must give none on every cohort).
const ENGINE_ASK = `import json, sys
from patterns import api
from patterns.trajectory_times import TrajectoryError
out = []
for b in json.load(open(sys.argv[1])):
    try:
        api.match_events(b['query'], b['patients']); out.append(None)
    except (TrajectoryError, ValueError) as e:
        out.append(str(e).split(':')[0].strip())
print(json.dumps(out))`;
const ENGINE_ASK_TIMEOUT_MS = 600000;
function engineRefusals(ctx, concepts) {
  const asked = [];
  for (const x of concepts) for (const [template, make] of Object.entries(P.TEMPLATES)) for (const [setting, freeText] of SETTINGS) {
    const t = make(x);
    const c = {def: {scope: 'any', window: t.window ? 'EVENT' : 'OWN', nodes: t.nodes, edges: t.edges}, freeText};
    const body = P.inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: __c.def.window === 'OWN' ? OWN : __w};
      if (analyse(def).errors.length) return null; return engineSteps(def).next().value; })()`, {__c: c, __w: P.EVENT_WINDOW});
    if (body) asked.push({name: `${template} / ${x} / ${setting}`, predicted: P.PREDICTED(template, x), body});
  }
  const root = path.resolve(__dirname, '../..');
  // the bodies (about 5 MB on the crafted pass) go through a file, never stdin: a 4.8 MB spawnSync `input` once left the child
  // reading stdin forever (2026-12-29); the timeout makes any other hang fail loudly (ETIMEDOUT) instead of waiting
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'w17-engine-ask-'));
  let got;
  try {
    const file = path.join(dir, 'bodies.json');
    fs.writeFileSync(file, JSON.stringify(asked.map(a => a.body)));
    got = JSON.parse(execFileSync(process.env.PYTHON || 'python', ['-c', ENGINE_ASK, file], {cwd: root, encoding: 'utf8',
      maxBuffer: 1 << 30, stdio: ['ignore', 'pipe', 'pipe'], timeout: ENGINE_ASK_TIMEOUT_MS, killSignal: 'SIGKILL'}));
  } finally {
    fs.rmSync(dir, {recursive: true, force: true});
  }
  return {asked: asked.length, refused: asked.map((a, k) => ({name: a.name, predicted: a.predicted, code: got[k]}))
    .filter(r => r.code !== null && r.code !== r.predicted)};
}

function parity(cohortPath, label) {
  const ctx = P.load(cohortPath);
  const concepts = [...negatedConcepts(ctx).filter(c => !EXTRA.includes(c)), ...EXTRA];
  const engine = engineRefusals(ctx, concepts);
  if (engine.refused.length)       // the page sent requests the engine refuses: findings per cell (the whole comparison would stop)
    return {concepts, engineAsked: engine.asked, engineRefused: engine.refused, failures: []};
  try {
    const t = P.parity(label, cohortPath, concepts);
    return {...t, concepts, engineAsked: engine.asked, engineRefused: [], failures: []};
  } catch (error) {
    if (error && error.code === 'ERR_ASSERTION') return {concepts, failures: [['a page check failed', String(error.message).slice(0, 400)]]};
    // the page's engine request or the store refused what the page sent (a Python child exited 1, its traceback on stderr):
    // the page sent an invalid request, a finding; any other error is a crash and is thrown
    if (error && typeof error.status === 'number' && /^Command failed/.test(String(error.message)))
      return {concepts, failures: [['the page\'s request was refused by the engine or the store', String(error.message).split('\n')[0].slice(0, 200)]]};
    throw error;
  }
}

// Per cell (plan 6 C and 6.1: the census plants are unit-like PER CELL; team-lead's ruling #101): the same comparison as the
// exported `parity`, made cell by cell so that one cell's failed check never hides another's. Each cell records its translator
// refusal (and whether the page names it, the three-places rule), its engine refusal (asked body by body), the store's refusal,
// the page's own checks that fail (the exported parity's assertions, as messages), its UNEXPLAINED patients and its description
// differences; the totals of the cells that pass are the exported parity's tally (w17_measure.py compares them, unplanted).
// The causes are the exported `causes`; nothing here classifies a difference itself.
const PY_TIMEOUT_MS = 1800000;
function pyFile(args, input) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'w17-cells-'));
  try {
    const file = path.join(dir, 'input.json');
    fs.writeFileSync(file, input);
    return execFileSync(process.env.PYTHON || 'python', [...args, file], {cwd: path.resolve(__dirname, '../..'), encoding: 'utf8',
      maxBuffer: 1 << 30, stdio: ['ignore', 'pipe', 'pipe'], timeout: PY_TIMEOUT_MS, killSignal: 'SIGKILL'});
  } finally { fs.rmSync(dir, {recursive: true, force: true}); }
}
// An answer as compared: every field but timings (the same request answers the same; elapsed and deadline figures do not).
const TIMING = new Set(['elapsed_ms', 'partial_ms', 'seconds', 'deadline_ms', 'timings']);
const wholeOf = o => JSON.parse(JSON.stringify(o === undefined ? null : o, (k, v) => (TIMING.has(k) ? undefined : v instanceof Set ? [...v].sort() : v)));
const ENGINE_EACH = `import json, sys
from patterns import api
from patterns.trajectory_times import TrajectoryError
out = []
for b in json.load(open(sys.argv[1])):
    try:
        out.append({'ok': api.match_events(b['query'], b['patients'])})
    except (TrajectoryError, ValueError) as e:
        out.append({'refused': str(e).split(':')[0].strip()})
print(json.dumps(out))`;
function cells(cohortPath, label) {
  const assert = require('node:assert/strict');
  const ctx = P.load(cohortPath);
  const concepts = [...negatedConcepts(ctx).filter(c => !EXTRA.includes(c)), ...EXTRA];
  const cases = [];
  for (const x of concepts) for (const [template, make] of Object.entries(P.TEMPLATES)) for (const [setting, freeText] of SETTINGS) {
    const t = make(x);
    cases.push({name: `${x} · ${template} · ${freeText}`, cell: `${template} / ${x} / ${setting}`, template, concept: x, setting, x, freeText,
                partial: !!t.partial, def: {scope: 'any', window: t.window ? 'EVENT' : 'OWN', nodes: t.nodes, edges: t.edges},
                predicted: P.PREDICTED(template, x), checks: [], unexplained: [], descriptionDiffs: [], causes: {}, patients: 0, equal: 0,
                matched: 0, described: 0, doubles: [], keys: [], bindingFailures: []});
  }
  const check = (c, fn) => { try { fn(); return true; } catch (e) { if (e && e.code === 'ERR_ASSERTION') { c.checks.push(String(e.message).slice(0, 300)); return false; } throw e; } };
  const specs = [], bodies = [];
  for (const c of cases) {
    const got = P.inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: __c.def.window === 'OWN' ? OWN : __w};
      let spec = null, code = null; try { spec = storeRequest(def, __c.freeText, [...state.patients.keys()]); } catch (e) { if (!(e instanceof StoreRefusal)) throw e; code = e.code; }
      const errors = analyse(def).errors; const g = engineSteps(def); const body = errors.length ? null : g.next().value; globalThis.__gens2 = globalThis.__gens2 || {}; __gens2[__c.name] = g;
      return {spec, code, errors, body}; })()`, {__c: c, __w: P.EVENT_WINDOW});
    c.refused = got.code; c.errors = [...got.errors];
    check(c, () => assert.equal(c.code = got.code, c.predicted, `${label} ${c.name}: refused ${got.code}, predicted ${c.predicted}`));
    // the mirror of S5 (i)'s translator check (ruling #103 A): each negative step of the request carries polarity "absent" in the
    // translated body
    if (got.spec) for (const n of c.def.nodes.filter(n => n.polarity === 'absent')) {
      const step = ((got.spec.query || {}).steps || []).find(st => st.id === n.id);
      check(c, () => assert.ok(step && step.polarity === 'absent', `${label} ${c.name}: the translated body's step ${n.id} does not carry polarity "absent"`));
    }
    if (got.spec) specs.push({name: c.name, spec: got.spec, candidates: P.wantedOf(ctx, c), left_out: c.freeText === 'off' ? ['mention'] : []}, ...(c.partial ? [{name: c.name + ' #partial', spec: {...got.spec, partial: true}}] : []));
    const minus = P.withoutN(c.def);
    if (got.spec && minus) {
      const m = P.inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__m, window: OWN}; return storeRequest(def, __c.freeText, [...state.patients.keys()]); })()`, {__c: c, __m: minus});
      specs.push({name: c.name + ' #minus', spec: m});
    }
    if (got.body) bodies.push({name: c.name, body: got.body});
  }
  const engine = JSON.parse(pyFile(['-c', ENGINE_EACH], JSON.stringify(bodies.map(b => b.body))));
  const engineOf = Object.fromEntries(bodies.map((b, k) => [b.name, engine[k]]));
  const store = JSON.parse(pyFile([path.join(__dirname, 'negatives_parity.py'), 'match', cohortPath], JSON.stringify({requests: specs})));
  const sidecar = !!(store['#status'] || {}).negatives_id;
  for (const c of cases) {
    if (c.refused) {
      const onPage = c.errors.some(e => e.includes(`(${c.refused})`));
      check(c, () => assert.ok(onPage || c.refused === 'NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED', `${label} ${c.name}: the page does not name ${c.refused}`));
      c.outcome = 'refused by the translator';
      continue;
    }
    const e = engineOf[c.name];
    if (e && e.refused) { c.engineRefused = e.refused; if (e.refused !== c.predicted) { c.outcome = 'engine refused'; continue; } }
    const answer = store[c.name];
    if (!check(c, () => assert.ok(answer && !answer.error, `${label} ${c.name}: the store refused (${answer && answer.error})`))) { c.outcome = 'store refused'; continue; }
    c.outcome = 'answered';
    const results = e && e.ok ? P.inPage(ctx, `(() => { state.freeText = __c.freeText; const g = __gens2[__c.name]; const v = g.next(__a); return v.done ? v.value : null; })()`, {__c: c, __a: e.ok}) : null;
    if (!check(c, () => assert.ok(results, `${label} ${c.name}: the engine path asked twice`))) continue;
    const byPid = Object.fromEntries(answer.results.map(r => [r.patient_id, r]));
    const minus = store[c.name + ' #minus'] ? Object.fromEntries(store[c.name + ' #minus'].results.map(r => [r.patient_id, r])) : null;
    const minusPage = minus ? P.pageMinus(ctx, c) : null;
    for (const r of results) {
      const s = byPid[r.pid], a = P.pageKey(r), b = P.storeKey(s);
      c.patients += 1;
      c.keys.push([r.pid, a, b, wholeOf(s), wholeOf(r)]);
      // ledger #104 B, through the exported pageBound (its negativeItem flag, the page's negativeItemOf): a negative step the page
      // answers is bound to a negative item, whatever the store says
      const pb = P.pageBound(ctx, c, r.pid);
      for (const id of pb.negatives) if (pb.bind[id] && !pb.bind[id].negativeItem) c.bindingFailures.push(`${r.pid} ${id}`);
      const bound = s.binding && s.binding.N;
      if (bound && bound.polarity === 'absent') {
        const mine = P.describe(ctx, r.pid, bound.id), theirs = {id: bound.id, concept: bound.concept, start: bound.start, classification: bound.classification || null,
          method: bound.method || null, report: bound.report_record_id || null};
        c.described += 1;
        if (JSON.stringify(mine) !== JSON.stringify(theirs)) c.descriptionDiffs.push(`${r.pid}: page ${JSON.stringify(mine)}, store ${JSON.stringify(theirs)}`);
      }
      if (/^(exact|possible|relaxed)/.test(b)) c.matched += 1;
      if (a === b) { c.equal += 1; continue; }
      const why = P.causes(ctx, c, r, s, minus && minus[r.pid], minusPage && minusPage[r.pid], store[c.name + '#candidates'] || {});
      for (const w of why) c.causes[w] = (c.causes[w] || 0) + 1;
      if (why.length > 1) c.doubles.push({patient: r.pid, causes: why, page: a, store: b});
      if (why.includes('UNEXPLAINED')) c.unexplained.push(`${r.pid}: page ${a}, store ${b} (${s.reason || ''})`);
    }
    c.usable = P.inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: OWN}; const n = def.nodes.find(x => x.polarity === 'absent');
      return [...state.patients.keys()].filter(pid => { const view = evidenceFor(pid), win = windowFor(view, {freeText: state.freeText, knownByIndex: false, window: def.window});
        return !win.reason && candidates(view, n, new Set(), win).some(x => x.l >= win.start && x.e <= win.end); }).length; })()`, {__c: c});
    // patients with two usable negatives or more in their own window (a later negative of X inside the period: an equivalent
    // cell's data reason for page_negative_counted_as_x, #104)
    c.later = P.inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: OWN}; const n = def.nodes.find(x => x.polarity === 'absent');
      return [...state.patients.keys()].filter(pid => { const view = evidenceFor(pid), win = windowFor(view, {freeText: state.freeText, knownByIndex: false, window: def.window});
        return !win.reason && candidates(view, n, new Set(), win).filter(x => x.l >= win.start && x.e <= win.end).length >= 2; }).length; })()`, {__c: c});
    if (c.partial) {
      const p = store[c.name + ' #partial'];
      c.partialAnswer = p ? {step_counts: p.step_counts || null, step_counts_undecided: p.step_counts_undecided || null, error: p.error || null,
        results: (p.results || []).map(r => [r.patient_id, wholeOf(r)])} : null;
      if (!check(c, () => assert.ok(p && !p.error, `${label} ${c.name}: the partial request was refused (${p && p.error})`))) continue;
      const own = P.inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: OWN};
        return [...state.patients.keys()].filter(pid => { const view = evidenceFor(pid), win = windowFor(view, {freeText: state.freeText, knownByIndex: false, window: def.window});
          return !win.reason && candidates(view, def.nodes[0], new Set(), win).some(x => x.l >= win.start && x.e <= win.end); }).length; })()`, {__c: c});
      const counted = (p.step_counts || {}).N;
      if (counted !== undefined) {
        const undecided = (p.step_counts_undecided || {}).N || 0, gap = answer.results.filter(r => P.COVERAGE.includes(r.reason)).length;
        check(c, () => assert.ok(counted <= own && own <= counted + undecided + gap, `${label} ${c.name}: partial count ${counted} (+${undecided} undecided), page ${own}`));
        for (const r of p.results || []) if (r.partial && r.partial.steps && r.partial.steps.N)
          check(c, () => assert.ok(['found', 'absent', 'not_comparable', 'undecided', 'not_asked'].includes(r.partial.steps.N), `${label} ${c.name}: partial step ${r.partial.steps.N}`));
      }
    }
  }
  return {concepts, sidecar, cells: cases.map(c => ({cell: c.cell, template: c.template, concept: c.concept, setting: c.setting, predicted: c.predicted,
    outcome: c.outcome || 'unasked', refused: c.refused || null, engineRefused: c.engineRefused || null, checks: c.checks, unexplained: c.unexplained,
    descriptionDiffs: c.descriptionDiffs, bindingFailures: c.bindingFailures, causes: c.causes, doubles: c.doubles, patients: c.patients, equal: c.equal, matched: c.matched, described: c.described,
    // the cell's answers, page and store, per patient (or its refusal): equal digests planted and unplanted show a plant left the
    // cell unchanged (ruling #103's "equivalent" cell), by comparison, never by argument
    // the whole answer: each patient's store result (status, reason, binding with the bound negatives' descriptions, relaxations)
    // and page result, the partial request's step counts and results, the checks that failed and every refusal (ruling #103 B a)
    answers: require('node:crypto').createHash('sha256').update(JSON.stringify([c.refused || null, c.engineRefused || null, c.checks,
      c.keys.sort((x, y) => (x[0] < y[0] ? -1 : x[0] > y[0] ? 1 : 0)), c.partialAnswer || null])).digest('hex'),
    usable: c.usable === undefined ? null : c.usable, later: c.later === undefined ? null : c.later}))};
}

if (require.main === module) {
  const arg = k => { const i = process.argv.indexOf(k); return i < 0 ? null : process.argv[i + 1]; };
  const cohort = arg('--cohort'), which = arg('--set') || 'census';
  if (!cohort || !['census', 'parity', 'cells'].includes(which)) {
    console.error('usage: node demos/mockups/w17_requests.cjs --cohort FILE --set census|parity|cells [--label NAME]');
    process.exit(2);
  }
  if (!fs.existsSync(cohort)) { console.error(`w17_requests: no cohort ${cohort}`); process.exit(2); }
  const out = which === 'census' ? census(cohort) : which === 'cells' ? cells(cohort, arg('--label') || 'cohort') : parity(cohort, arg('--label') || 'cohort');
  process.stdout.write(JSON.stringify(out) + '\n');
}

module.exports = {census, parity, cells, negatedConcepts, EXTRA, SETTINGS};
