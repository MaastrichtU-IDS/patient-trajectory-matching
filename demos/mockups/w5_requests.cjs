/* W5: the trajectory page's store requests that time from a medicine's stop or ask how long it lasted, as the page sends them: the C1
   census of end points and durations. A sibling of `e3d_requests.cjs` and `w4_requests.cjs` (both untouched): the same page code in a
   node:vm context, the definitions from `endpoint_sweep.js` (every shape `analyse` accepts, each translated by the page's own
   translator with no options, under the three evidence settings), and the shapes `analyse` refuses, to show that none reaches the
   translator.

     node demos/mockups/w5_requests.cjs --cohort FILE

   Prints {definitions, cases: [{name, setting, query, conditions, windows, index, index_anchor, anchor_mode}], refusals: {name: code},
   rejected: {name: [analyse errors]}}. Each definition is translated once per evidence setting, so no request appears twice. Synthetic
   data only. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const here = __dirname;

function pageContext(cohortText, extra = '') {
  const stub = {addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }};
  const context = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, performance, DATA: cohortText,
                                    POST: () => { throw new Error('W5 never calls the page engine'); }});
  const app = fs.readFileSync(path.join(here, 'trajectory/app.js'), 'utf8').replace(/\nmain\(\);\s*$/, '\n');
  vm.runInContext(fs.readFileSync(path.join(here, 'shared/core.js'), 'utf8') + '\n' + app + '\n'
                  + fs.readFileSync(path.join(here, 'trajectory/store_request.js'), 'utf8') + `
    state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
    for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
    for (const p of state.data.patients) state.patients.set(p.patient_id, p);
    state.freeText = 'present';
    var translateOne = (def, freeText, options) => {
      const before = state.freeText;
      state.freeText = freeText;
      try { return storeRequest({...defaultDef(), ...def}, freeText, [...state.patients.keys()], options); }
      catch (e) { if (e instanceof StoreRefusal) return {refused: e.code}; throw e; }
      finally { state.freeText = before; }
    };
  `, context);
  vm.runInContext(fs.readFileSync(path.join(here, 'option_sweep.js'), 'utf8'), context);   // read only: the census definitions
  vm.runInContext(fs.readFileSync(path.join(here, 'endpoint_sweep.js'), 'utf8'), context);
  if (extra) vm.runInContext(extra, context);
  return context;
}
const inContext = (context, code) => JSON.parse(vm.runInContext(`JSON.stringify(${code})`, context));

const caseOf = (name, q, setting) => ({name, setting, query: q.query, conditions: q.conditions, windows: q.windows, index: q.index,
  index_anchor: q.index_anchor, anchor_mode: q.index ? 'index' : q.index_anchor ? 'point' : 'none'});

const SETTINGS = [['coded only', 'off'], ['stated findings', 'present'], ['uncertain findings', 'possible']];

function translate(context, defs, settings = SETTINGS) {
  const cases = [], refusals = {};
  for (const {name, def} of defs) {
    for (const [setting, freeText] of settings) {
      const key = `${name} | ${setting}`;
      const q = inContext(context, `translateOne(${JSON.stringify(def)}, ${JSON.stringify(freeText)}, {})`);
      if (q.refused) { refusals[key] = q.refused; continue; }
      cases.push(caseOf(key, q, setting));
    }
  }
  return {cases, refusals};
}

function census(cohortText) {
  const context = pageContext(cohortText);
  const defs = inContext(context, 'endpointSweepDefinitions()');
  const {cases, refusals} = translate(context, defs);
  const rejected = Object.fromEntries(inContext(context, 'endpointRejectedDefinitions()').map(r => [r.name, r.errors]));
  for (const [name, errors] of Object.entries(rejected))
    if (!errors.length) throw new Error(`w5_requests: analyse accepts "${name}", which the page must refuse`);
  return {definitions: defs.length, cases, refusals, rejected};
}

module.exports = {census, pageContext, inContext, translate, SETTINGS};

if (require.main === module) {
  const i = process.argv.indexOf('--cohort');
  if (i < 0) {
    console.error('usage: node demos/mockups/w5_requests.cjs --cohort FILE');
    process.exit(2);
  }
  process.stdout.write(JSON.stringify(census(fs.readFileSync(process.argv[i + 1], 'utf8'))) + '\n');
}
