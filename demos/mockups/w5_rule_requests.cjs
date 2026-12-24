/* W5's rule requests beyond the C1 census (`tools/w5_measure.py`), through the page's own code exactly as `w5_requests.cjs` builds its
   page context (shared/core.js, trajectory/app.js without main(), store_request.js, option_sweep.js and endpoint_sweep.js, all read
   only):

     node demos/mockups/w5_rule_requests.cjs --cohort FILE --set point|hosted|slow

   - `point`: every definition of the census's `endpointSweepDefinitions()` under a window from birth to 2 years of age, so with no
     index block (`anchor_mode` none), under the three evidence settings. Every patient of the page cohort is followed to 2 years (a
     window to 18 years left every window null, review-rules 4). The seeds take it beside the census; L2 samples it per class.
   - `hosted`: M1's four W5 shapes (W5 plan 5 M1), stated findings: Sequence "after it stops" (the template with an end point on its
     medicine step), Tree with a duration (its blocker lasting at least 30 days), Graph with an end point (asked with
     `partial: true` as well), and the switch between two different medicines (the second starts the day the first stops).
   - `slow`: L2's slow set, stated findings: "while taking" chains via ends (the seizure after the medicine's start and before its
     stop) of 3 and 5 steps, with first and any, and their index-window forms (the others on the point set's window).

   Prints {definitions, cases, refusals, rejected: {}} as `w5_requests.cjs` does. Each definition goes through `analyse`, and only
   those it accepts are translated. Synthetic data only. */
const fs = require('node:fs');
const {pageContext, inContext, translate, SETTINGS} = require('./w5_requests.cjs');

const RULE_DEFINITIONS = `
  var w5Point = {start: {kind: 'birth'}, end: {kind: 'age', amount: 2, unit: 'year'}};
  function w5PointDefinitions() {
    return endpointSweepDefinitions().map(({name, def}) => ({name: 'from birth to 2 years: ' + name, def: {...clone(def), window: clone(w5Point)}}))
      .filter(({def}) => !analyse({...defaultDef(), ...def}).errors.length);
  }
  function w5Must(name, def) {
    const errors = analyse({...defaultDef(), ...def}).errors;
    if (errors.length) throw new Error('w5_rule_requests: ' + name + ' refused by analyse: ' + errors.join('; '));
    return {name, def};
  }
  function w5HostedDefinitions() {
    const templates = Object.fromEntries(endpointTemplates().map(({name, def}) => [name.split(' ')[0], def]));
    const tree = clone(TEMPLATES.tree);
    tree.nodes.find(n => n.id === 'C').lasts = {min: 30, unit: 'day'};
    return [
      w5Must('hosted: sequence after it stops', templates.sequence),
      w5Must('hosted: tree with a duration', {...defaultDef(), nodes: tree.nodes, edges: tree.edges}),
      w5Must('hosted: graph with an end point', templates.graph),
      w5Must('hosted: switch between two medicines', {...defaultDef(),
        nodes: [{id: 'A', concept: 'carbamazepine', occ: 'first'}, {id: 'B', concept: 'lamotrigine', occ: 'first'}],
        edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 0, unit: 'day', fromPoint: 'end'}]}),
    ];
  }
  function w5SlowDefinitions() {
    const out = [];
    const findings = ['seizure', 'febrile_seizure', 'status_epilepticus'];
    for (const k of [3, 5]) for (const occ of ['first', 'any']) for (const windowed of [false, true]) {
      const nodes = [], edges = [];
      for (let i = 0; i < k; i++) {
        const id = 'ABCDE'[i], isMedicine = i % 2 === 0;
        nodes.push({id, concept: isMedicine ? ENDPOINT_STOPPED[(i >> 1) % ENDPOINT_STOPPED.length] : findings[(i >> 1) % 3], occ: i ? 'any' : occ});
        if (!i) continue;
        const prev = 'ABCDE'[i - 1];
        if (!isMedicine) {
          edges.push({from: prev, to: id, rel: 'after', min: 0, unit: 'day'});
          edges.push({from: prev, to: id, rel: 'after', max: 0, unit: 'day', fromPoint: 'end'});
        } else edges.push({from: prev, to: id, rel: 'after', min: 0, max: 24, unit: 'month'});
      }
      const def = {...defaultDef(), scope: 'any', nodes, edges};
      if (!windowed) def.window = clone(w5Point);
      out.push(w5Must('l2 slow: while taking via ends, ' + k + ' steps, A ' + occ + (windowed ? ', index window' : ''), def));
    }
    return out;
  }
`;

function ruleRequests(cohortText, which) {
  const context = pageContext(cohortText, RULE_DEFINITIONS);
  const defs = inContext(context, {hosted: 'w5HostedDefinitions()', slow: 'w5SlowDefinitions()', point: 'w5PointDefinitions()'}[which]);
  const settings = which === 'point' ? SETTINGS : [['stated findings', 'present']];
  const {cases, refusals} = translate(context, defs, settings);
  return {definitions: defs.length, cases, refusals, rejected: {}};
}

module.exports = {ruleRequests};

if (require.main === module) {
  const i = process.argv.indexOf('--cohort'), j = process.argv.indexOf('--set');
  const which = j < 0 ? null : process.argv[j + 1];
  if (i < 0 || !['point', 'hosted', 'slow'].includes(which)) {
    console.error('usage: node demos/mockups/w5_rule_requests.cjs --cohort FILE --set point|hosted|slow');
    process.exit(2);
  }
  process.stdout.write(JSON.stringify(ruleRequests(fs.readFileSync(process.argv[i + 1], 'utf8'), which)) + '\n');
}
