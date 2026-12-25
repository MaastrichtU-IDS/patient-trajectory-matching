/* W6: the trajectory page's store requests with an absence ("no X recorded between A and B"), as the page sends them, for
   `tools/w6_measure.py`. The page context is W5's (`w5_requests.cjs`'s `pageContext`: shared/core.js, trajectory/app.js without
   main(), store_request.js, option_sweep.js and endpoint_sweep.js, all read only) with absence_sweep.js added:

     node demos/mockups/w6_requests.cjs --cohort FILE --set census|hosted|slow|page

   - `census` (C1): every definition of `absenceSweepDefinitions()`, each translated by the page's own translator with no options
     under the three evidence settings, and the shapes `analyse` refuses (`absenceRejectedDefinitions()`), to show that none
     reaches the translator;
   - `hosted` (M1): four absence shapes inside the hosted caps, stated findings: a sequence with no rescue medicine between its
     steps, a tree with no status epilepticus between its first seizure and its blocker, a graph with two absences (asked with `partial: true` as well), and no seizure
     while taking a medicine;
   - `slow` (L2): two absences over the page cohort's densest concepts (seizure, valproate), with first and any, on the point window
     and the index window (a disclosure: timed, no L2 (a) bar), six with one absence between two `any` steps (L2's class
     "one absence on two steps") and twelve with two absences of one concept over a chain of three `any` steps (L2's class
     "two absences of one X"), which keep the bar.

   Prints {definitions, cases: [{name, setting, query, conditions, windows, index, index_anchor, anchor_mode}], refusals: {name: code},
   rejected: {name: [analyse errors]}}. Synthetic data only. */
const fs = require('node:fs');
const path = require('node:path');
const {pageContext, inContext, translate, SETTINGS} = require('./w5_requests.cjs');

const RULE_DEFINITIONS = `
  function w6Must(name, def) {
    const errors = analyse({...defaultDef(), ...def}).errors;
    if (errors.length) throw new Error('w6_requests: ' + name + ' refused by analyse: ' + errors.join('; '));
    return {name, def};
  }
  function w6HostedDefinitions() {
    const seq = clone(TEMPLATES.sequence), tree = clone(TEMPLATES.tree), graph = clone(TEMPLATES.graph);
    seq.edges.push(absenceEdge('A', 'B', 'midazolam'));
    tree.edges.push(absenceEdge('A', 'C', 'status_epilepticus'));
    graph.edges.push(absenceEdge('A', 'B', 'status_epilepticus'), absenceEdge('B', 'D', 'midazolam'));
    return [
      w6Must('hosted: sequence, no rescue medicine between', {...defaultDef(), nodes: seq.nodes, edges: seq.edges}),
      w6Must('hosted: tree, no status epilepticus between', {...defaultDef(), nodes: tree.nodes, edges: tree.edges}),
      w6Must('hosted: graph with two absences', {...defaultDef(), nodes: graph.nodes, edges: graph.edges}),
      w6Must('hosted: no seizure while taking', {...defaultDef(), window: clone(ABSENCE_POINT_WINDOW), scope: 'any',
        nodes: [{id: 'A', concept: 'valproate', occ: 'first'}, {id: 'B', concept: 'febrile_seizure', occ: 'any'}],
        edges: [{from: 'A', to: 'B', rel: 'after', min: 0, unit: 'day', fromPoint: 'end'}, absenceEdge('A', 'B', 'seizure')]}),
    ];
  }
  function w6SlowDefinitions() {
    const out = [];
    for (const occ of ['first', 'any']) for (const windowed of [false, true]) {
      const def = {...defaultDef(), scope: 'any',
        nodes: [{id: 'A', concept: 'valproate', occ}, {id: 'B', concept: 'seizure', occ: 'any'}, {id: 'C', concept: 'valproate', occ: 'any'}],
        edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 365, unit: 'day'}, {from: 'B', to: 'C', rel: 'after', min: 0, max: 365, unit: 'day'},
                absenceEdge('A', 'B', 'seizure'), absenceEdge('B', 'C', ['seizure', 'status_epilepticus'])]};
      if (!windowed) def.window = clone(ABSENCE_POINT_WINDOW);
      out.push(w6Must('l2 slow: two absences over seizure and valproate, A ' + occ + (windowed ? ', index window' : ''), def));
    }
    // L2's class "one absence on two steps" (the coordinator's STOP 5 ruling: at least 12 members): one absence between two
    // \`any\` steps, one concept, no end point, on the point window; ordinary shapes, so they keep L2 (a)'s bar
    for (const [a, b, x] of [['valproate', 'febrile_seizure', 'status_epilepticus'], ['seizure', 'valproate', 'midazolam'],
                             ['febrile_seizure', 'seizure', 'valproate'], ['levetiracetam', 'febrile_seizure', 'status_epilepticus'],
                             ['febrile_seizure', 'levetiracetam', 'clobazam'], ['valproate', 'levetiracetam', 'febrile_seizure']]) {
      out.push(w6Must('l2 one absence: no ' + x + ' between ' + a + ' and ' + b, {...defaultDef(), scope: 'any',
        window: clone(ABSENCE_POINT_WINDOW), nodes: [{id: 'A', concept: a, occ: 'any'}, {id: 'B', concept: b, occ: 'any'}],
        edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 365, unit: 'day'}, absenceEdge('A', 'B', x)]}));
    }
    // L2's class "two absences of one X" (the coordinator, on core 0289f4e: two absences of the same X now branch near their
    // shared end, so L2 times them): three \`any\` steps in a chain on the point window, two absences of one concept, either on the
    // two adjacent periods (A to B, B to C) or on overlapping ones (A to C, B to C); ordinary shapes, so they keep L2 (a)'s bar
    const within = (days, from, to) => ({from, to, rel: 'after', min: 0, max: days, unit: 'day'});
    for (const [a, b, c, x] of [['valproate', 'febrile_seizure', 'levetiracetam', 'status_epilepticus'],
                                ['seizure', 'valproate', 'seizure', 'midazolam'],
                                ['febrile_seizure', 'levetiracetam', 'valproate', 'seizure'],
                                ['levetiracetam', 'seizure', 'clobazam', 'status_epilepticus'],
                                ['valproate', 'seizure', 'levetiracetam', 'febrile_seizure'],
                                ['seizure', 'clobazam', 'seizure', 'valproate']]) {
      for (const overlap of [false, true]) {
        out.push(w6Must('l2 same X: no ' + x + ' between ' + a + ', ' + b + ' and ' + c + (overlap ? ', overlapping' : ', adjacent'),
          {...defaultDef(), scope: 'any', window: clone(ABSENCE_POINT_WINDOW),
           nodes: [{id: 'A', concept: a, occ: 'any'}, {id: 'B', concept: b, occ: 'any'}, {id: 'C', concept: c, occ: 'any'}],
           edges: [within(365, 'A', 'B'), within(365, 'B', 'C'), absenceEdge('A', overlap ? 'C' : 'B', x), absenceEdge('B', 'C', x)]}));
      }
    }
    return out;
  }
`;

function w6Context(cohortText) {
  return pageContext(cohortText, fs.readFileSync(path.join(__dirname, 'absence_sweep.js'), 'utf8') + '\n' + RULE_DEFINITIONS);
}

// `page`: what each census definition makes of the page, for counting the census requests a page plant changes (w6_measure's
// `pageplants`): per definition and setting, analyse's errors, the translated request (or its refusal) and the page's own
// matcher's answer for every patient, each as a digest. The rejected definitions are read the same way (a plant that lifts a
// refusal translates them).
const PAGE_READ = `(defs, settings) => {
  const out = {};
  for (const {name, def: d0} of defs) {
    const def = {...defaultDef(), ...d0}, errors = analyse(def).errors;
    for (const [setting, freeText] of settings) {
      const before = state.freeText;
      state.freeText = freeText;
      let request, page = null;
      try { request = storeRequest(def, freeText, [...state.patients.keys()], {}); }
      catch (e) { request = e instanceof StoreRefusal ? {refused: e.code} : {error: String(e && e.message || e).slice(0, 120)}; }
      try {
        if (!errors.length) { const a = analyse(def); page = [...state.patients.keys()].map(pid => { const r = matchPatient(pid, def, a);
          return pid + ':' + r.status + (r.certainty ? '/' + r.certainty : ''); }); }
      } catch (e) { page = ['error: ' + String(e && e.message || e).slice(0, 120)]; }
      finally { state.freeText = before; }
      out[name + ' | ' + setting] = {errors, request: JSON.stringify(request), page};
    }
  }
  return out;
}`;

function requests(cohortText, which) {
  const context = w6Context(cohortText);
  if (which === 'page') {
    const defs = [...inContext(context, 'absenceSweepDefinitions()'), ...inContext(context, 'absenceRejectedDefinitions()')];
    return inContext(context, `(${PAGE_READ})(${JSON.stringify(defs)}, ${JSON.stringify(SETTINGS)})`);
  }
  if (which === 'census') {
    const defs = inContext(context, 'absenceSweepDefinitions()');
    const {cases, refusals} = translate(context, defs);
    const rejected = Object.fromEntries(inContext(context, 'absenceRejectedDefinitions()').map(r => [r.name, r.errors]));
    for (const [name, errors] of Object.entries(rejected))
      if (!errors.length) throw new Error(`w6_requests: analyse accepts "${name}", which the page must refuse`);
    return {definitions: defs.length, cases, refusals, rejected};
  }
  const defs = inContext(context, {hosted: 'w6HostedDefinitions()', slow: 'w6SlowDefinitions()'}[which]);
  const {cases, refusals} = translate(context, defs, [['stated findings', 'present']]);
  return {definitions: defs.length, cases, refusals, rejected: {}};
}

module.exports = {requests, w6Context, SETTINGS};

if (require.main === module) {
  const i = process.argv.indexOf('--cohort'), j = process.argv.indexOf('--set');
  const which = j < 0 ? 'census' : process.argv[j + 1];
  if (i < 0 || !['census', 'hosted', 'slow', 'page'].includes(which)) {
    console.error('usage: node demos/mockups/w6_requests.cjs --cohort FILE --set census|hosted|slow|page');
    process.exit(2);
  }
  process.stdout.write(JSON.stringify(requests(fs.readFileSync(process.argv[i + 1], 'utf8'), which)) + '\n');
}
