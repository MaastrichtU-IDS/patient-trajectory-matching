/* E3d: the trajectory page's store requests, as the page sends them (decision log, E3d). A copy of `e5_requests.cjs` (E5a), left
   untouched so the reports that bind it stay current, with the census's definitions added and no `--form`: every request is
   anchored, the page's default since D52d.

   `--set templates` (the default) writes E5a's cases: the five templates (Sequence, Tree, Graph, Event frequency, Blank) under
   stated findings ("Coded records + findings stated in clinical notes", `present`) and under coded only (`off`, with the parity
   test's explicit options: profile 1.3, the joint profile for Tree and Graph).

   `--set census` writes the census's definitions: the five templates, D39's two continuity shapes and every option-sweep
   definition (`option_sweep.js`), each under the page's three evidence settings ("Coded records only" `off`, "stated findings"
   `present`, "uncertain findings" `possible`), each translated by the page's own translator with NO options (since D49 `off` is
   a store request and `possible` is refused by the translator), so each request is what the page sends.

   Nothing here reads how letter mentions are timed in the store: the windows are the page's (reconcile_v2), the same for every
   store. Loads the page's own code (shared/core.js, trajectory/app.js, trajectory/store_request.js) into a node:vm context.

     node demos/mockups/e3d_requests.cjs --cohort FILE [--set templates|census]

   Prints {cases: [{name, setting, query, conditions, windows, index, index_anchor, anchor_mode}], refusals: {name: code}}, and
   for `census` also `definitions`. Synthetic data only. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const here = __dirname;
const SET = process.argv.includes('--set') ? process.argv[process.argv.indexOf('--set') + 1] : 'templates';

const DEFINITIONS = `
  var pageWindow = defaultDef().window;
  var shape = t => ({scope: 'from_start', window: clone(pageWindow), nodes: clone(t.nodes), edges: clone(t.edges)});
  var TEMPLATE_DEFS = {'sequence': shape(TEMPLATES.sequence), 'tree': shape(TEMPLATES.tree), 'graph': shape(TEMPLATES.graph),
                       'event frequency': shape(TEMPLATES.frequency), 'blank': shape(BLANK)};
  var CONTINUITY_DEFS = {'tree without its gene step': withoutNodes(shape(TEMPLATES.tree), new Set(['B'])),
                         'graph without its gene step': withoutNodes(shape(TEMPLATES.graph), new Set(['E']))};
  var translateOne = (def, freeText, options) => {
    const before = state.freeText;
    state.freeText = freeText;
    // The page's default (D52d, the index anchor), through the page's own translator.
    try { return storeRequest({...defaultDef(), ...def}, freeText, [...state.patients.keys()], options); }
    catch (e) { if (e instanceof StoreRefusal) return {refused: e.code}; throw e; }
    finally { state.freeText = before; }
  };
`;

function pageContext(cohortText) {
  const stub = {addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }};
  const context = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, performance, DATA: cohortText,
                                    POST: () => { throw new Error('E3d never calls the page engine'); }});
  const app = fs.readFileSync(path.join(here, 'trajectory/app.js'), 'utf8').replace(/\nmain\(\);\s*$/, '\n');
  vm.runInContext(fs.readFileSync(path.join(here, 'shared/core.js'), 'utf8') + '\n' + app + '\n'
                  + fs.readFileSync(path.join(here, 'trajectory/store_request.js'), 'utf8') + `
    state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
    for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
    for (const p of state.data.patients) state.patients.set(p.patient_id, p);
    state.freeText = 'present';
  ` + DEFINITIONS, context);
  vm.runInContext(fs.readFileSync(path.join(here, 'option_sweep.js'), 'utf8'), context);
  return context;
}
const inContext = (context, code) => JSON.parse(vm.runInContext(`JSON.stringify(${code})`, context));

const caseOf = (name, q, setting) => ({name, setting, query: q.query, conditions: q.conditions, windows: q.windows, index: q.index,
  index_anchor: q.index_anchor, anchor_mode: q.index ? 'index' : q.index_anchor ? 'point' : 'none'});

function requests(cohortText) {
  const context = pageContext(cohortText);
  const cases = [], refusals = {};
  for (const [t, def] of Object.entries(inContext(context, 'TEMPLATE_DEFS'))) {
    const joint = t === 'tree' || t === 'graph';
    for (const [setting, freeText, options] of [['stated findings', 'present', {}],
      [`coded only (${joint ? 'joint' : '1.3'})`, 'off', joint ? {codedOnly: 'store', geneCodedOnly: true} : {codedOnly: 'store'}]]) {
      const name = `${t}, ${setting}`;
      const q = inContext(context, `translateOne(${JSON.stringify(def)}, ${JSON.stringify(freeText)}, ${JSON.stringify(options)})`);
      if (q.refused) { refusals[name] = q.refused; continue; }
      cases.push(caseOf(name, q, setting));
    }
  }
  return {cases, refusals};
}

function census(cohortText) {
  const context = pageContext(cohortText);
  const defs = {...inContext(context, 'TEMPLATE_DEFS'), ...inContext(context, 'CONTINUITY_DEFS')};
  for (const {name, def} of inContext(context, 'optionSweepDefinitions()')) defs['sweep: ' + name] = def;
  const cases = [], refusals = {};
  for (const [name, def] of Object.entries(defs)) {
    for (const [setting, freeText] of [['coded only', 'off'], ['stated findings', 'present'], ['uncertain findings', 'possible']]) {
      const key = `${name} | ${setting}`;
      const q = inContext(context, `translateOne(${JSON.stringify(def)}, ${JSON.stringify(freeText)}, {})`);
      if (q.refused) { refusals[key] = q.refused; continue; }
      cases.push(caseOf(key, q, setting));
    }
  }
  return {definitions: Object.keys(defs).length, cases, refusals};
}

module.exports = {requests, census};

if (require.main === module) {
  const i = process.argv.indexOf('--cohort');
  if (i < 0 || !['templates', 'census'].includes(SET)) {
    console.error('usage: node demos/mockups/e3d_requests.cjs --cohort FILE [--set templates|census]');
    process.exit(2);
  }
  const text = fs.readFileSync(process.argv[i + 1], 'utf8');
  process.stdout.write(JSON.stringify(SET === 'census' ? census(text) : requests(text)) + '\n');
}
