/* W4: the trajectory page's store requests that use "or" within a step, as the page sends them: the C1 census of alternatives. A
   sibling of `e3d_requests.cjs` (untouched, so the 994 census requests do not move): the same page code in a node:vm context, the
   definitions from `alternatives_sweep.js` (every shape `analyse` accepts, each translated by the page's own translator with no
   options, under the three evidence settings), and the shapes `analyse` refuses, to show that none reaches the translator.

     node demos/mockups/w4_requests.cjs --cohort FILE

   Prints {definitions, cases: [{name, setting, query, conditions, windows, index, index_anchor, anchor_mode}], refusals: {name: code},
   rejected: {name: [analyse errors]}}. Each definition is translated once per evidence setting, so no request appears twice. Synthetic
   data only. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const here = __dirname;

function pageContext(cohortText) {
  const stub = {addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }};
  const context = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, performance, DATA: cohortText,
                                    POST: () => { throw new Error('W4 never calls the page engine'); }});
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
  vm.runInContext(fs.readFileSync(path.join(here, 'option_sweep.js'), 'utf8'), context);   // read only: the source of the sibling variants
  vm.runInContext(fs.readFileSync(path.join(here, 'alternatives_sweep.js'), 'utf8'), context);
  return context;
}
const inContext = (context, code) => JSON.parse(vm.runInContext(`JSON.stringify(${code})`, context));

const caseOf = (name, q, setting) => ({name, setting, query: q.query, conditions: q.conditions, windows: q.windows, index: q.index,
  index_anchor: q.index_anchor, anchor_mode: q.index ? 'index' : q.index_anchor ? 'point' : 'none'});

function census(cohortText) {
  const context = pageContext(cohortText);
  const defs = inContext(context, '[...alternativesSweepDefinitions(), ...alternativesSiblingDefinitions()]');
  const cases = [], refusals = {};
  for (const {name, def} of defs) {
    for (const [setting, freeText] of [['coded only', 'off'], ['stated findings', 'present'], ['uncertain findings', 'possible']]) {
      const key = `${name} | ${setting}`;
      const q = inContext(context, `translateOne(${JSON.stringify(def)}, ${JSON.stringify(freeText)}, {})`);
      if (q.refused) { refusals[key] = q.refused; continue; }
      cases.push(caseOf(key, q, setting));
    }
  }
  const rejected = Object.fromEntries(inContext(context, 'alternativesRejectedDefinitions()').map(r => [r.name, r.errors]));
  return {definitions: defs.length, cases, refusals, rejected};
}

module.exports = {census};

if (require.main === module) {
  const i = process.argv.indexOf('--cohort');
  if (i < 0) {
    console.error('usage: node demos/mockups/w4_requests.cjs --cohort FILE');
    process.exit(2);
  }
  process.stdout.write(JSON.stringify(census(fs.readFileSync(process.argv[i + 1], 'utf8'))) + '\n');
}
