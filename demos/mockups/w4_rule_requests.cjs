/* W4's rule requests beyond the C1 census (P7, `tools/w4_measure.py`), through the page's own code exactly as `w4_requests.cjs`
   builds its page context (shared/core.js, trajectory/app.js without main(), store_request.js, option_sweep.js and
   alternatives_sweep.js, all read only):

     node demos/mockups/w4_rule_requests.cjs --cohort FILE --set point|hosted|slow

   - `point`: every definition of the census's `alternativesSweepDefinitions()` (alternative sets, the templates with an "or" step,
     the templates with 2, 4 and 8 alternatives and the 1-6-step Blank chains) under a window from birth to 18 years of age, so
     with no index block (`anchor_mode` none), under the three evidence settings. The generated seeds take it beside the census.
   - `hosted`: L2, L3 and M1's shapes, stated findings: Sequence (B), Tree (C) and Graph (B) with 2 alternatives on the medicine
     step (the census's own 2-alternative template definitions), and I2's Graph with a sixth user step (valproate, 0-12 months
     after D) and an end placed by an event (seizure first to seizure last; 6 user steps and 2 hidden).
   - `slow`: L2's second group (amended at STOP 7), stated findings: the old census's Blank chains whose single-alternative
     forms were slow without any "or" (seizure, valproate, febrile seizure, sodium-channel blocker, Dravet, each after the one
     before within 24 months, the occurrences in turn): 5 steps with A any or first and A's next sibling as a second
     alternative, and 3 and 5 steps "while taking" (A valproate or levetiracetam, B during A), so that L2's bar relative to the
     single forms is exercised and its planted miss can be caught there.

   Prints {definitions, cases: [{name, setting, query, conditions, windows, index, index_anchor, anchor_mode}], refusals: {name: code},
   rejected: {}}, as `w4_requests.cjs` does. Each definition goes through `analyse`, and only those it accepts are translated.
   Synthetic data only. */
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
  vm.runInContext(fs.readFileSync(path.join(here, 'option_sweep.js'), 'utf8'), context);
  vm.runInContext(fs.readFileSync(path.join(here, 'alternatives_sweep.js'), 'utf8'), context);
  vm.runInContext(RULE_DEFINITIONS, context);
  return context;
}
const inContext = (context, code) => JSON.parse(vm.runInContext(`JSON.stringify(${code})`, context));

const caseOf = (name, q, setting) => ({name, setting, query: q.query, conditions: q.conditions, windows: q.windows, index: q.index,
  index_anchor: q.index_anchor, anchor_mode: q.index ? 'index' : q.index_anchor ? 'point' : 'none'});

const RULE_DEFINITIONS = `
  var w4Point = {start: {kind: 'birth'}, end: {kind: 'age', amount: 18, unit: 'year'}};
  function w4PointDefinitions() {
    return alternativesSweepDefinitions().map(({name, def}) => ({name: 'from birth to 18 years: ' + name, def: {...clone(def), window: clone(w4Point)}}))
      .filter(({def}) => !analyse({...defaultDef(), ...def}).errors.length);
  }
  function w4SlowDefinitions() {
    // The old census's chains (P7's 8cc6997, dropped in the rebase) whose single forms were slow without any "or": 5 steps with
    // A any or first, and 3 and 5 steps "while taking" (A valproate or levetiracetam, B during A within 30 days).
    const out = [], concepts = ['seizure', 'valproate', 'febrile_seizure', 'sodium_channel_blocker', 'dravet'], occs = ['any', 'first', 'last'];
    for (const [k, occ, during] of [[5, 'any', false], [5, 'first', false], [3, 'any', true], [5, 'any', true]]) {
      const nodes = [], edges = [];
      for (let i = 0; i < k; i++) {
        const concept = during && i === 0 ? 'valproate' : concepts[i];
        nodes.push({id: 'ABCDE'[i], concept, occ: i === 0 ? occ : occs[(i + k) % 3]});
        if (i > 0) edges.push(during && i === 1 ? {from: 'A', to: 'B', rel: 'during', grace: 30, unit: 'day'}
                                                : {from: 'ABCDE'[i - 1], to: 'ABCDE'[i], rel: 'after', min: 0, max: 24, unit: 'month'});
      }
      nodes[0].or = [during ? 'levetiracetam' : alternativesSibling('seizure')];
      const def = {...defaultDef(), scope: 'from_start', nodes, edges};
      if (analyse(def).errors.length) throw new Error('w4_rule_requests: a slow chain refused by analyse: ' + analyse(def).errors.join('; '));
      out.push({name: 'l2 slow: chain of ' + k + ' steps, A ' + occ + (during ? ', while taking' : '') + ', with a second alternative', def});
    }
    return out;
  }
  function w4HostedDefinitions() {
    const want = {'sequence template with B as 2 alternatives': 'hosted: sequence with B as 2 alternatives',
                  'tree template with C as 2 alternatives': 'hosted: tree with C as 2 alternatives',
                  'graph template with B as 2 alternatives': 'hosted: graph with B as 2 alternatives'};
    const out = alternativesTemplateSizes().filter(({name}) => want[name]).map(({name, def}) => ({name: want[name], def}));
    if (out.length !== 3) throw new Error('w4_rule_requests: the census no longer holds ' + Object.keys(want).join(', '));
    const graph = clone(TEMPLATES.graph);
    const def = {...defaultDef(), nodes: graph.nodes, edges: graph.edges,
                 window: {start: {kind: 'event', event: 'seizure', which: 'first', n: 1, offset: 0, unit: 'month'},
                          end: {kind: 'event', event: 'seizure', which: 'last', n: 1, offset: 0, unit: 'month'}}};
    def.nodes.push({id: 'F', concept: 'valproate', occ: 'any'});
    def.edges.push({from: 'D', to: 'F', rel: 'after', min: 0, max: 12, unit: 'month'});
    if (analyse(def).errors.length) throw new Error('w4_rule_requests: I2 Graph refused by analyse: ' + analyse(def).errors.join('; '));
    out.push({name: 'hosted: graph plus a sixth step, end placed by an event', def});
    return out;
  }
`;

function ruleRequests(cohortText, which) {
  const context = pageContext(cohortText);
  const defs = inContext(context, {hosted: 'w4HostedDefinitions()', slow: 'w4SlowDefinitions()', point: 'w4PointDefinitions()'}[which]);
  const settings = which !== 'point' ? [['stated findings', 'present']]
    : [['coded only', 'off'], ['stated findings', 'present'], ['uncertain findings', 'possible']];
  const cases = [], refusals = {};
  for (const {name, def} of defs) {
    for (const [setting, freeText] of settings) {
      const key = `${name} | ${setting}`;
      const q = inContext(context, `translateOne(${JSON.stringify(def)}, ${JSON.stringify(freeText)}, {})`);
      if (q.refused) { refusals[key] = q.refused; continue; }
      cases.push(caseOf(key, q, setting));
    }
  }
  return {definitions: defs.length, cases, refusals, rejected: {}};
}

module.exports = {ruleRequests};

if (require.main === module) {
  const i = process.argv.indexOf('--cohort'), j = process.argv.indexOf('--set');
  const which = j < 0 ? null : process.argv[j + 1];
  if (i < 0 || !['point', 'hosted', 'slow'].includes(which)) {
    console.error('usage: node demos/mockups/w4_rule_requests.cjs --cohort FILE --set point|hosted|slow');
    process.exit(2);
  }
  process.stdout.write(JSON.stringify(ruleRequests(fs.readFileSync(process.argv[i + 1], 'utf8'), which)) + '\n');
}
