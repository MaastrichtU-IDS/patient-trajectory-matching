/* E5a: the trajectory page's store requests for its five templates in the page's own default form, the D52d index anchor
   (decision log, E5a). A copy of `e0_requests.cjs` with one difference: the request is NOT pinned to D49's point windows
   (`indexAnchor: false`); the translator's own default applies, so a stated-findings request with an event-placed index
   period carries the hidden step (`index`) and a constant base window, which the server narrows (`index_hull.py`) and
   simplifies (`index_simplify.py`). `--form pinned` writes E0b's request instead (E5a's reported comparison and negative control).
   `e0_requests.cjs` stays untouched so the reports that bind it stay current.

     node demos/mockups/e5_requests.cjs --cohort FILE [--form anchored|pinned]

   Loads the page's own code (shared/core.js, trajectory/app.js, trajectory/store_request.js) into a node:vm context, as
   D46's and D47's tools do, and prints {cases: [{name, query, conditions, windows}], refusals: {name: code}}: each
   template (Sequence, Tree, Graph, Event frequency, Blank) with the page's own window and scope, under stated findings
   ("Coded records + findings stated in clinical notes", `present`, with no options; since D49 not the page's default)
   and under coded only (`off`, with the parity test's explicit options: profile 1.3, the joint profile for Tree and
   Graph), so that no request reads the translator's defaults. Times are the page's minutes from birth, as store_parity.py reads them. The request does not depend
   on how letter mentions are timed in the store: the windows are the page's (reconcile_v1), the same for every arm. Each case
   also carries `index` and `index_anchor` (the server's request fields) and `anchor_mode` ('index', 'point', or 'none' for a
   request with no event-placed period), so a structural check can see that no stated template fell back to point windows.
   Synthetic data only. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const here = __dirname;
const PINNED = process.argv.includes('--form') && process.argv[process.argv.indexOf('--form') + 1] === 'pinned';

const DEFINITIONS = `
  var PINNED = ${PINNED};
  var pageWindow = defaultDef().window;
  var shape = t => ({scope: 'from_start', window: clone(pageWindow), nodes: clone(t.nodes), edges: clone(t.edges)});
  var TEMPLATE_DEFS = {'sequence': shape(TEMPLATES.sequence), 'tree': shape(TEMPLATES.tree), 'graph': shape(TEMPLATES.graph),
                       'event frequency': shape(TEMPLATES.frequency), 'blank': shape(BLANK)};
  var translateOne = (def, freeText, options) => {
    const before = state.freeText;
    state.freeText = freeText;
    // E5a: the page's default (D52d, the index anchor) unless --form pinned (D49's point windows, E0b's request).
    try { return storeRequest({...defaultDef(), ...def}, freeText, [...state.patients.keys()], {...(PINNED ? {indexAnchor: false} : {}), ...options}); }
    catch (e) { if (e instanceof StoreRefusal) return {refused: e.code}; throw e; }
    finally { state.freeText = before; }
  };
`;

function pageContext(cohortText) {
  const stub = {addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }};
  const context = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, performance, DATA: cohortText,
                                    POST: () => { throw new Error('E0 never calls the page engine'); }});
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
      cases.push({name, query: q.query, conditions: q.conditions, windows: q.windows, index: q.index, index_anchor: q.index_anchor,
                  anchor_mode: q.index ? 'index' : q.index_anchor ? 'point' : 'none'});
    }
  }
  return {cases, refusals};
}

module.exports = {requests};

if (require.main === module) {
  const i = process.argv.indexOf('--cohort');
  if (i < 0) { console.error('usage: node demos/mockups/e5_requests.cjs --cohort FILE [--form anchored|pinned]'); process.exit(2); }
  process.stdout.write(JSON.stringify(requests(fs.readFileSync(process.argv[i + 1], 'utf8'))) + '\n');
}
