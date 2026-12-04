/* E5b: the trajectory page's store requests in the three forms the measurement reports (decision log, E5b). A copy of
   `e3d_requests.cjs` (E3d), left untouched so the reports that bind it stay current, with `--form`:

   - `anchored` (the default): the page's own, the D52d index anchor. The ruled form; the request is `e3d_requests.cjs`'s.
   - `age`: the index period is "6 to 24 months of age", scope `within` (E5a's intended scope for a phenotype timer); reported.
   - `pinned`: D49's point windows (`indexAnchor: false`), E0b's request; reported.

   Only the five templates (Sequence, Tree, Graph, Event frequency, Blank) under stated findings and coded only, as E5a's set.
   Loads the page's own code (shared/core.js, trajectory/app.js, trajectory/store_request.js) into a node:vm context; the
   opt-in layer (`trajectory/premise.js`) is not loaded: the tool adds the request field itself.

     node demos/mockups/e5b_requests.cjs --cohort FILE [--form anchored|age|pinned]

   Prints {cases: [{name, setting, query, conditions, windows, index, index_anchor, anchor_mode}], refusals: {name: code}}.
   Synthetic data only. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const here = __dirname;
const FORM = process.argv.includes('--form') ? process.argv[process.argv.indexOf('--form') + 1] : 'anchored';

const DEFINITIONS = `
  var FORM = '${FORM}';
  var pageWindow = FORM === 'age' ? {start: {kind: 'age', amount: 6, unit: 'month'}, end: {kind: 'age', amount: 24, unit: 'month'}} : defaultDef().window;
  var shape = t => ({scope: FORM === 'age' ? 'within' : 'from_start', window: clone(pageWindow), nodes: clone(t.nodes), edges: clone(t.edges)});
  var TEMPLATE_DEFS = {'sequence': shape(TEMPLATES.sequence), 'tree': shape(TEMPLATES.tree), 'graph': shape(TEMPLATES.graph),
                       'event frequency': shape(TEMPLATES.frequency), 'blank': shape(BLANK)};
  var translateOne = (def, freeText, options) => {
    const before = state.freeText;
    state.freeText = freeText;
    try { return storeRequest({...defaultDef(), ...def}, freeText, [...state.patients.keys()], {...(FORM === 'pinned' ? {indexAnchor: false} : {}), ...options}); }
    catch (e) { if (e instanceof StoreRefusal) return {refused: e.code}; throw e; }
    finally { state.freeText = before; }
  };
`;

function pageContext(cohortText) {
  const stub = {addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }};
  const context = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, performance, DATA: cohortText,
                                    POST: () => { throw new Error('E5b never calls the page engine'); }});
  const app = fs.readFileSync(path.join(here, 'trajectory/app.js'), 'utf8').replace(/\nmain\(\);\s*$/, '\n');
  vm.runInContext(fs.readFileSync(path.join(here, 'shared/core.js'), 'utf8') + '\n' + app + '\n'
                  + fs.readFileSync(path.join(here, 'trajectory/store_request.js'), 'utf8') + `
    state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
    for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
    for (const p of state.data.patients) state.patients.set(p.patient_id, p);
    state.freeText = 'present';
  ` + DEFINITIONS, context);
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

module.exports = {requests};

if (require.main === module) {
  const i = process.argv.indexOf('--cohort');
  if (i < 0 || !['anchored', 'age', 'pinned'].includes(FORM)) {
    console.error('usage: node demos/mockups/e5b_requests.cjs --cohort FILE [--form anchored|age|pinned]');
    process.exit(2);
  }
  process.stdout.write(JSON.stringify(requests(fs.readFileSync(process.argv[i + 1], 'utf8'))) + '\n');
}
