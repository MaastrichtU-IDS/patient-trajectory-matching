'use strict';
/* W18: the node harness for `tools/w18_measure.py` (plan v2.1, 4.3). It loads a trajectory page into its own `node:vm` context and
   returns its views and its answers:

     node demos/mockups/w18_page.cjs --page old|new --cohort FILE --set views|answers|specs [--defs FILE] [--off S1,S2] [--plant NAME]
                                     [--patients P1,P2] --output FILE

   - `old` is the page at W18's base (905ef31): `shared/core.js`, `trajectory/app.js` and `trajectory/store_request.js` read from git
     (`git show 905ef31:<path>`), never from the working tree. `new` is the working tree's page.
   - `--off` turns off W18 switches (core.js's `TIME_FIX`) and `--plant` sets one plant (core.js's `TIME_PLANT.name`) in the new page,
     before anything runs. They are harness-only: the old page has neither, and asking for either on it, or on a new page without
     them, is refused.
   - `views`: per patient, each item the page's search reads ({id, kind, concept, e, l, recs, mentions, freeTextOnly, coded}), its
     documented absences ({id, concept, e, l}), and, where the page gives them, its possibly-same marks and clusters.
   - `answers`: each definition in `--defs` ([{name, setting, def}], `setting` one of 'off' | 'present' | 'possible') for every patient
     (or `--patients`): {status, cost, relaxations, truncated, reason, bound: {step: {item, e, l, sure}}, cap, win}.
   - `specs` (old page only): each definition as the store's request under "coded records only", or its refusal's code; the truth
     oracle asks the truth store with these (plan 6, V7).
   Inputs and outputs are files (W17's lesson: a large stdin can deadlock against its writer). Synthetic data only; it reads no
   `truth`, `quality` or truth link, and sends nothing anywhere. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {execFileSync} = require('node:child_process');

const here = __dirname;
const root = path.resolve(here, '..', '..');
const BASE = '905ef312d16907389849d5078e57d8f6e86fbeaf';
const PAGE_FILES = ['shared/core.js', 'trajectory/app.js', 'trajectory/store_request.js'];
const SETTINGS = ['off', 'present', 'possible'];

/* The definitions R3, R4 and R6 run (plan 6: fixed here before STOP 2; this is the development set, reviewed at STOP 1). Each
   shape is asked over each concept pair and every free-text setting. The shapes cover what W18 changes: first, last and Nth
   order (limit iii), count runs and the period pool (2.6), windows placed by an event with a range (2.5), absences over the
   new items (W6), and plain sequences over the new mention items and marks (limit iv). */
const OWN = null;   // a definition's own window: [birth, last contact] (ownWindow, per patient)
const SHAPES = {
  'first then first': (x, y) => ({nodes: [{id: 'A', concept: x, occ: 'first'}, {id: 'B', concept: y, occ: 'first'}],
                                  edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}]}),
  'any then any': (x, y) => ({nodes: [{id: 'A', concept: x, occ: 'any'}, {id: 'B', concept: y, occ: 'any'}],
                              edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 6, unit: 'month'}]}),
  'last then any': (x, y) => ({nodes: [{id: 'A', concept: x, occ: 'last'}, {id: 'B', concept: y, occ: 'any'}],
                               edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}]}),
  'second then any': (x, y) => ({nodes: [{id: 'A', concept: x, occ: 'nth', n: 2}, {id: 'B', concept: y, occ: 'any'}],
                                 edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}]}),
  'second from last': (x) => ({nodes: [{id: 'A', concept: x, occ: 'nth_last', n: 2}], edges: []}),
  'count 3 in 6 months then any': (x, y) => ({nodes: [{id: 'A', concept: x, occ: 'count', n: 3, within: {amount: 6, unit: 'month'}},
                                                      {id: 'B', concept: y, occ: 'any'}],
                                              edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 6, unit: 'month'}]}),
  'first then no': (x, y) => ({nodes: [{id: 'A', concept: x, occ: 'first'}, {id: 'B', concept: x, occ: 'last'}],
                               edges: [{from: 'A', to: 'B', rel: 'absent', concept: y}]}),
  'window from first, any within': (x, y) => ({window: {start: {kind: 'event', event: x, which: 'first', n: 1, offset: 0, unit: 'month'},
                                                        end: {kind: 'span', amount: 24, unit: 'month'}},
                                               scope: 'within', nodes: [{id: 'A', concept: y, occ: 'any'}], edges: []}),
  'window from first, count 2 in period': (x, y) => ({window: {start: {kind: 'event', event: x, which: 'first', n: 1, offset: 0, unit: 'month'},
                                                               end: {kind: 'span', amount: 24, unit: 'month'}},
                                                      scope: 'within', nodes: [{id: 'A', concept: y, occ: 'count', n: 2, within: 'period'}], edges: []}),
};
const PAIRS = [['seizure', 'valproate'], ['febrile_seizure', 'seizure'], ['seizure', 'status_epilepticus'], ['epilepsy', 'dev_delay'],
               ['seizure', 'dev_regression'], ['dev_delay', 'hypotonia']];
function definitions() {
  const out = [];
  for (const [shape, make] of Object.entries(SHAPES)) for (const [x, y] of PAIRS) {
    if (make.length === 1 && out.some(d => d.shape === shape && d.concepts[0] === x)) continue;
    const t = make(x, y);
    for (const setting of SETTINGS)
      out.push({name: `${shape} / ${make.length === 1 ? x : `${x}, ${y}`} / ${setting}`, shape, concepts: make.length === 1 ? [x] : [x, y],
                setting, def: {scope: t.scope || 'any', window: t.window || OWN, nodes: t.nodes, edges: t.edges}});
  }
  return out;
}

function source(which, rel) {
  if (which === 'old') return execFileSync('git', ['show', `${BASE}:demos/mockups/${rel}`], {cwd: root, encoding: 'utf8', maxBuffer: 1 << 26});
  if (which === 'new') return fs.readFileSync(path.join(here, rel), 'utf8');
  throw new Error(`--page old|new, not ${which}`);
}

function load(which, cohortPath, {off = [], plant = null} = {}) {
  const stub = {addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }};
  const context = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, DATA: fs.readFileSync(cohortPath, 'utf8')});
  const [core, app, req] = PAGE_FILES.map(f => source(which, f));
  vm.runInContext(core + '\n' + app.replace(/\nmain\(\);\s*$/, '\n') + '\n' + req + `
    state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
    for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
    for (const p of state.data.patients) state.patients.set(p.patient_id, p);
    state.freeText = 'present';`, context);
  const hasSwitches = vm.runInContext('typeof TIME_FIX !== "undefined" && typeof TIME_PLANT !== "undefined"', context);
  if ((off.length || plant) && (which === 'old' || !hasSwitches)) throw new Error(`the ${which} page has no W18 switches: --off and --plant refused`);
  if (hasSwitches) {
    const known = vm.runInContext('Object.keys(TIME_FIX)', context);
    for (const s of off) { if (!known.includes(s)) throw new Error(`unknown switch ${s} (${known.join(', ')})`); }
    context.__off = off; context.__plant = plant;
    vm.runInContext('for (const s of __off) TIME_FIX[s] = false; TIME_PLANT.name = __plant || null;', context);
  }
  return context;
}

const inPage = (ctx, code, vars = {}) => { Object.assign(ctx, vars); return vm.runInContext(code, ctx); };

const VIEWS = `(() => {
  const out = {};
  for (const pid of __pids) {
    const v = evidenceFor(pid);
    const mention = x => x.note ? x.note.record_id + '#m' + x.note.mentions.indexOf(x.m) : null;
    const item = i => ({id: i.id, kind: i.kind, concept: i.concept, e: i.time && i.time.best ? i.time.best.e : null,
      l: i.time && i.time.best ? i.time.best.l : null, env: i.time && i.time.env ? [i.time.env.e, i.time.env.l] : null, recs: (i.recs || []).map(r => r.record_id), mentions: (i.mentions || []).map(mention),
      freeTextOnly: !!i.freeTextOnly, possibleOnly: !!i.possibleOnly, provisional: !!i.provisional,
      med: i.med && i.med.start ? {start: [i.med.start.e, i.med.start.l], end: i.med.end ? [i.med.end.e, i.med.end.l] : null} : null});
    // W18 (§2.4): an item's marked partners (sameAs) and its connected group (cluster), where the page gives them.
    const marked = v.items.some(i => Array.isArray(i.sameAs));
    const marks = marked ? Object.fromEntries(v.items.filter(i => i.sameAs.length).map(i => [i.id, [...i.sameAs].sort()])) : null;
    const groups = new Map();
    if (marked) for (const i of v.items) groups.set(i.cluster, [...(groups.get(i.cluster) || []), i.id]);
    out[pid] = {items: v.items.map(item), negatives: (v.negatives || []).map(x => ({id: x.id, concept: x.concept, e: x.e, l: x.l})),
                lastContact: v.lastContact, marks, clusters: marked ? [...groups.values()].filter(g => g.length > 1).map(g => g.sort()) : null};
  }
  return out;
})()`;

// A definition with no window (OWN) takes each patient's own, [birth, last contact].
const WITH_WINDOW = `var withWindow = (def, pid) => def.window ? def : {...def, window: {start: {kind: 'birth'},
  end: {kind: 'date', date: state.patients.get(pid).follow_up.last_contact}}};`;

const ANSWERS = `(() => {
  const out = {};
  for (const d of __defs) {
    state.freeText = d.setting;
    state.evidence = new Map();
    const a = analyse(withWindow(d.def, __pids[0]));
    if (a.errors.length) { out[d.name] = {errors: a.errors}; continue; }
    const rows = {};
    for (const pid of __pids) {
      let r;
      try { r = matchPatient(pid, withWindow(d.def, pid), a); } catch (e) { rows[pid] = {status: 'error', reason: String(e && e.stack || e)}; continue; }
      const bound = {};
      if (r.best && r.best.bind) for (const [sid, c] of r.best.bind) bound[sid] = {item: c.item ? c.item.id : (c.record_id || null), e: c.e, l: c.l,
        fe: c.fe, fl: c.fl, sure: c.sure === undefined ? null : !!c.sure};
      rows[pid] = {status: r.status, certainty: r.certainty || null, cost: r.cost == null ? null : r.cost, relaxations: r.relaxations || [], truncated: !!r.truncated,
                   reason: r.reason || null, bound,
                   cap: typeof capped === 'function' && r.best && r.best.bind ? capped(r.best.bind) : null,
                   win: r.win && !r.win.reason ? {start: r.win.start, end: r.win.end, startLo: r.win.startLo ?? null, startHi: r.win.startHi ?? null,
                                                  endLo: r.win.endLo ?? null, endHi: r.win.endHi ?? null, link: r.win.link ?? null} : null};
    }
    out[d.name] = {rows};
  }
  return out;
})()`;

// The truth oracle's requests (plan 6, V7): each definition as the store's request (`storeRequest`, D52's index anchor included)
// under "coded records only" ('off'), because the truth cohort is coded records alone; or the store translator's refusal by
// name. Run on the old page only: store_request.js reads core.js's globals, and the truth side shares no new page code.
const SPECS = `(() => {
  // An own window, [birth, last contact], is one rule for every patient: W17's OWN (test_negatives_page.cjs), on the old page only.
  const OWN_RULE = {start: {kind: 'birth'}, end: {kind: 'last_contact'}};
  if (!windowFor.w18Own) {
    const pageWindowFor = windowFor;
    windowFor = (view, q) => q.window && q.window.end && q.window.end.kind === 'last_contact' ? {start: 0, end: view.lastContact} : pageWindowFor(view, q);
    windowFor.w18Own = true;
  }
  const out = {};
  for (const d of __defs) {
    state.freeText = 'off';
    state.evidence = new Map();
    let spec = null, code = null;
    try { spec = storeRequest(d.def.window ? d.def : {...d.def, window: OWN_RULE}, 'off', __pids); } catch (e) { if (!(e instanceof StoreRefusal)) throw e; code = e.code; }
    out[d.name] = spec ? {query: spec.query, conditions: spec.conditions || null, windows: spec.windows || null, index: spec.index || null,
                          index_anchor: spec.index_anchor || null} : {refused: code};
  }
  return out;
})()`;

function args(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i += 2) {
    if (!argv[i].startsWith('--')) throw new Error(`unexpected ${argv[i]}`);
    out[argv[i].slice(2)] = argv[i + 1];
  }
  return out;
}

function main(argv) {
  const a = args(argv);
  for (const k of ['page', 'cohort', 'set', 'output']) if (!a[k]) throw new Error(`--${k} is required`);
  const off = a.off ? a.off.split(',').filter(Boolean) : [];
  const ctx = load(a.page, a.cohort, {off, plant: a.plant || null});
  const pids = a.patients ? a.patients.split(',') : inPage(ctx, '[...state.patients.keys()]');
  let result;
  if (a.set === 'views') result = inPage(ctx, VIEWS, {__pids: pids});
  else if (a.set === 'answers') {
    if (!a.defs) throw new Error('--defs FILE is required for answers');
    const defs = a.defs === 'builtin' ? definitions() : JSON.parse(fs.readFileSync(a.defs, 'utf8'));
    for (const d of defs) if (!SETTINGS.includes(d.setting)) throw new Error(`setting ${d.setting} is not one of ${SETTINGS}`);
    inPage(ctx, WITH_WINDOW);
    result = inPage(ctx, ANSWERS, {__defs: defs, __pids: pids});
  } else if (a.set === 'specs') {
    if (a.page !== 'old') throw new Error('--set specs runs on the old page only (the truth oracle shares no new page code, V7)');
    if (!a.defs) throw new Error('--defs FILE is required for specs');
    result = inPage(ctx, SPECS, {__defs: a.defs === 'builtin' ? definitions() : JSON.parse(fs.readFileSync(a.defs, 'utf8')), __pids: pids});
  } else throw new Error(`--set views|answers|specs, not ${a.set}`);
  fs.writeFileSync(a.output, JSON.stringify({page: a.page, base: a.page === 'old' ? BASE : null, off, plant: a.plant || null, result}));
}

module.exports = {load, inPage, BASE, source, definitions, SHAPES, PAIRS};
if (require.main === module) {
  try { main(process.argv.slice(2)); } catch (e) { process.stderr.write(`w18_page: ${e.message}\n`); process.exit(2); }
}
