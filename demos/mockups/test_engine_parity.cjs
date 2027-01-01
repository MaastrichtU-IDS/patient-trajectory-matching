/* The trajectory page matched by the engine agrees with the page's own browser search.

   The page script runs in a stub DOM against the generated synthetic cohort. For every
   template and three heavier trajectories, each patient is matched twice: by the page's
   in-browser search, and through the page's engine path, whose requests are answered by
   patterns/trajectory_graph.py. Status, certainty and relaxation set must agree.
   D46: the index periods both paths share are placed without the generator's truth, checked at the end; D47: so is the
   page's whole view.
   Run after demos/mockups/synthetic/generate.py. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {execFileSync} = require('node:child_process');

const here = __dirname, root = path.resolve(here, '../..');
const python = process.env.PYTHON || 'python';
const post = body => JSON.parse(execFileSync(python, ['-c',
  "import json,sys; from patterns import trajectory_graph as t; d=json.load(sys.stdin); print(json.dumps(t.run(d['query'], d['patients'])))"],
  {cwd: root, input: JSON.stringify(body), encoding: 'utf8', maxBuffer: 1 << 28}));

// W5: end points and durations need the engine of feature/w5-end-points; against an engine without `ended_steps` the END
// trajectories below are skipped (and said to be), and the coordinator runs this file again after the rebase.
const W5_ENGINE = execFileSync(python, ['-c', 'from patterns import trajectory_graph as t; print(hasattr(t, "ended_steps"))'],
  {cwd: root, encoding: 'utf8'}).trim() === 'True';

// W6: absences need the engine of feature/w6-absence (`absences` is its one gate predicate); against an engine without it the
// ABSENCE trajectories below are skipped (and said to be), and the coordinator runs this file again after the rebase.
const W6_ENGINE = execFileSync(python, ['-c', 'from patterns import trajectory_graph as t; print(hasattr(t, "absences"))'],
  {cwd: root, encoding: 'utf8'}).trim() === 'True';

const stub = {addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }};
const context = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, POST: post,
                                  DATA: fs.readFileSync(path.join(here, 'data/synthetic-paediatric-rare.json'), 'utf8')});
const page = fs.readFileSync(path.join(here, 'trajectory/app.js'), 'utf8').replace(/\nmain\(\);\s*$/, '\n');
vm.runInContext(fs.readFileSync(path.join(here, 'shared/core.js'), 'utf8') + '\n' + page + `
  state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
  for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
  for (const p of state.data.patients) state.patients.set(p.patient_id, p);
  var HEAVY = {
    'two seizures then a same-day SCN1A result': {nodes: [{id: 'A', concept: 'seizure', occ: 'any'}, {id: 'B', concept: 'seizure', occ: 'any'}, {id: 'C', concept: 'gene:SCN1A', occ: 'any'}],
      edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 24, unit: 'month'}, {from: 'B', to: 'C', rel: 'after', min: 0, max: 1, unit: 'day'}]},
    'three seizures months apart': {nodes: [{id: 'A', concept: 'seizure', occ: 'any'}, {id: 'B', concept: 'seizure', occ: 'any'}, {id: 'C', concept: 'seizure', occ: 'any'}],
      edges: [{from: 'A', to: 'B', rel: 'after', min: 1, max: 24, unit: 'month'}, {from: 'B', to: 'C', rel: 'after', min: 1, max: 24, unit: 'month'}]},
    'two seizures then a febrile seizure': {nodes: [{id: 'A', concept: 'seizure', occ: 'any'}, {id: 'B', concept: 'seizure', occ: 'any'}, {id: 'C', concept: 'febrile_seizure', occ: 'any'}],
      edges: [{from: 'A', to: 'B', rel: 'after', min: 1, max: 24, unit: 'month'}, {from: 'B', to: 'C', rel: 'after', min: 1, max: 24, unit: 'month'}]},
  };
  // W4: "or" within a step. The engine path binds each step to this page's candidates (the union over the alternatives), so the
  // two must agree on every trajectory below, with any, first and last, a class beside a medication, and two "or" steps.
  var ALTERNATIVES = {
    'Dravet syndrome or a febrile seizure, then valproate or levetiracetam': {nodes: [{id: 'A', concept: 'dravet', or: ['febrile_seizure'], occ: 'first'},
      {id: 'B', concept: 'valproate', or: ['levetiracetam'], occ: 'first'}], edges: [{from: 'A', to: 'B', rel: 'after', min: -24, max: 36, unit: 'month'}]},
    'the last of seizure or status epilepticus, then a blocker class or stiripentol': {nodes: [{id: 'A', concept: 'seizure', or: ['status_epilepticus'], occ: 'last'},
      {id: 'B', concept: 'sodium_channel_blocker', or: ['stiripentol'], occ: 'any'}], edges: [{from: 'B', to: 'A', rel: 'after', min: -12, max: 36, unit: 'month'}]},
    'a blocker class or valproate while a seizure is recorded': {nodes: [{id: 'A', concept: 'sodium_channel_blocker', or: ['valproate'], occ: 'first'},
      {id: 'B', concept: 'seizure', occ: 'any'}], edges: [{from: 'A', to: 'B', rel: 'during', grace: 30, unit: 'day'}]},
    'any of three, alone': {nodes: [{id: 'A', concept: 'status_epilepticus', or: ['febrile_seizure', 'dravet'], occ: 'any'}], edges: [{from: 'START', to: 'A', rel: 'after', min: 0, max: 24, unit: 'month'}]},
    'the sequence template with its blocker step as "or"': {nodes: TEMPLATES.sequence.nodes.map(n => n.id === 'B' ? {...n, or: ['stiripentol']} : n), edges: TEMPLATES.sequence.edges},
  };
  // W5: timing from a medicine's stop, and durations. The page binds a step whose end is read to courses (its medicine
  // candidates are courses), the engine to the events it is given that have an end; the two must agree. An ongoing course ends
  // at the last contact or later on both. The cohort has stopped courses of carbamazepine, lamotrigine, phenytoin and prednisolone.
  var seizure = id => ({id, concept: 'seizure', occ: 'any'}), med = (id, concept, extra) => ({id, concept, occ: 'any', ...extra});
  var END = {
    'a seizure within 30 days after carbamazepine stops': {nodes: [med('A', 'carbamazepine'), seizure('B')],
      edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 30, unit: 'day'}]},
    'the first phenytoin stops, then a seizure within a year': {nodes: [med('A', 'phenytoin', {occ: 'first'}), seizure('B')],
      edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 12, unit: 'month'}]},
    'a seizure, then carbamazepine stops 0 to 36 months later': {nodes: [seizure('A'), med('B', 'carbamazepine')],
      edges: [{from: 'A', to: 'B', rel: 'after', toPoint: 'end', min: 0, max: 36, unit: 'month'}]},
    'lamotrigine stops 0 to 24 months after carbamazepine stops': {nodes: [med('A', 'carbamazepine'), med('B', 'lamotrigine')],
      edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', toPoint: 'end', min: 0, max: 24, unit: 'month'}]},
    'carbamazepine lasting at most 90 days, then a seizure': {nodes: [med('A', 'carbamazepine', {lasts: {max: 90, unit: 'day'}}), seizure('B')],
      edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 36, unit: 'month'}]},
    'an anti-seizure course lasting at least 6 months, then a seizure': {nodes: [med('A', 'antiseizure', {lasts: {min: 6, unit: 'month'}}), seizure('B')],
      edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 36, unit: 'month'}]},
    'valproate lasting 1 to 4 years': {nodes: [med('A', 'valproate', {lasts: {min: 1, max: 4, unit: 'year'}})],
      edges: [{from: 'START', to: 'A', rel: 'after', min: 0, max: 18, unit: 'year'}]},
    'a blocker meets (same day) lamotrigine': {nodes: [med('A', 'sodium_channel_blocker'), med('B', 'lamotrigine')],
      edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', toPoint: 'start', min: 0, max: 0, unit: 'day'}]},
    'carbamazepine before lamotrigine': {nodes: [med('A', 'carbamazepine'), med('B', 'lamotrigine')],
      edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', toPoint: 'start', min: 1, max: null, unit: 'day'}]},
    'carbamazepine or phenytoin stops, then the last seizure': {nodes: [med('A', 'carbamazepine', {or: ['phenytoin']}), {id: 'B', concept: 'seizure', occ: 'last'}],
      edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: -6, max: 24, unit: 'month'}]},
    'an end point and a while-taking beside it': {nodes: [med('A', 'carbamazepine'), seizure('B'), med('C', 'valproate')],
      edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 12, unit: 'month'}, {from: 'C', to: 'B', rel: 'during', grace: 30, unit: 'day'}]},
  };
  // W6: "no X recorded between A and B". The page builds the absence itself (its candidates for X, the same independence rule,
  // the unary filter); the engine path sends X's records as events named for the absence, so the two must agree: on the
  // roadmap's example, two absences, an alternative list, an anchor as an end, both anchors, a stop as an end, an ongoing
  // course, and an absence beside an end point and a duration.
  var none = (from, to, concept, extra) => ({from, to, rel: 'absent', concept, ...extra});
  var ABSENCE = {
    'no anti-seizure medicine between the first seizure and status epilepticus': {nodes: [{id: 'A', concept: 'seizure', occ: 'first'}, {id: 'B', concept: 'status_epilepticus', occ: 'any'}],
      edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}, none('A', 'B', 'antiseizure')]},
    'no anti-seizure medicine before the first seizure, and none between it and status epilepticus': {nodes: [{id: 'A', concept: 'seizure', occ: 'first'}, {id: 'B', concept: 'status_epilepticus', occ: 'any'}],
      edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}, none('START', 'A', 'antiseizure'), none('A', 'B', 'antiseizure')]},
    'no seizure between any seizure and status epilepticus': {nodes: [seizure('A'), seizure('B')], edges: [{from: 'A', to: 'B', rel: 'after', min: 1, max: 60, unit: 'month'}, none('A', 'B', 'status_epilepticus')]},
    'no sodium-channel blocker or valproate between the first seizure and the last': {nodes: [{id: 'A', concept: 'seizure', occ: 'first'}, {id: 'B', concept: 'seizure', occ: 'last'}],
      edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}, none('A', 'B', 'sodium_channel_blocker', {or: ['valproate']})]},
    'no valproate in the window': {nodes: [seizure('A')], edges: [{from: 'START', to: 'A', rel: 'after', min: 0, max: 36, unit: 'month'}, none('START', 'END', 'valproate')]},
    'no seizure between carbamazepine stopping and the end of the window': {nodes: [med('A', 'carbamazepine')], edges: [none('A', 'END', 'seizure', {fromPoint: 'end'})]},
    'no seizure from a carbamazepine course stopping to the next seizure': {nodes: [med('A', 'carbamazepine'), seizure('B')],
      edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 24, unit: 'month'}, none('A', 'B', 'status_epilepticus', {fromPoint: 'end'})]},
    'no lamotrigine between the first carbamazepine and the last seizure': {nodes: [med('A', 'carbamazepine', {occ: 'first'}), {id: 'B', concept: 'seizure', occ: 'last'}],
      edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}, none('A', 'B', 'lamotrigine')]},
    'no anti-seizure medicine between a long course and a seizure': {nodes: [med('A', 'antiseizure', {lasts: {min: 6, unit: 'month'}}), seizure('B')],
      edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 36, unit: 'month'}, none('A', 'B', 'phenytoin')]},
    'the sequence template with no anti-seizure medicine between its first two steps': {nodes: TEMPLATES.sequence.nodes, edges: [...TEMPLATES.sequence.edges, none('A', 'B', 'antiseizure')]},
  };
  // W17: documented absences ("X documented absent"). The page binds a negative step to its negative items (core.js
  // negativeItems); the engine path sends them as events with polarity "absent", answered by api.match_events as the server's
  // engine route answers them. Each patient's own window, birth to last contact (both paths read it from windowFor): an
  // event-placed one refuses a negative step, and one by ages leaves out the patients not followed to its end.
  var neg = (id, concept, occ = 'any') => ({id, concept, polarity: 'absent', occ});
  var OWN_WINDOW = {start: {kind: 'birth'}, end: {kind: 'age', amount: 18, unit: 'year'}, own: true};
  var __windowFor = windowFor;
  windowFor = (view, q) => q.window && q.window.own ? {start: 0, end: view.lastContact} : __windowFor(view, q);
  var NEGATIVE = {
    'no developmental regression documented, then a seizure': {nodes: [neg('N', 'dev_regression'), seizure('B')],
      edges: [{from: 'N', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}]},
    'a seizure, then the first statement of no hypomelanotic macules within a year': {nodes: [seizure('A'), neg('N', 'hypomelanotic_macule', 'first')],
      edges: [{from: 'A', to: 'N', rel: 'after', min: 0, max: 12, unit: 'month'}]},
    'the last statement of no regression before a febrile seizure': {nodes: [neg('N', 'dev_regression', 'last'), {id: 'B', concept: 'febrile_seizure', occ: 'any'}],
      edges: [{from: 'N', to: 'B', rel: 'after', min: 0, max: 36, unit: 'month'}]},
    'no relevant SCN1A variant documented, and no status epilepticus after it': {nodes: [neg('N', 'gene:SCN1A')], edges: [none('N', 'END', 'status_epilepticus')]},
    'regression documented absent, then present': {nodes: [neg('N', 'dev_regression'), {id: 'B', concept: 'dev_regression', occ: 'any'}],
      edges: [{from: 'N', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}]},
    'valproate while a seizure is recorded, and no regression documented during it': {nodes: [med('A', 'valproate'), neg('N', 'dev_regression')],
      edges: [{from: 'A', to: 'N', rel: 'during', grace: 0, unit: 'day'}]},
  };
  var negativeParity = function (post) {
    const out = [];
    const key = x => x.status + (x.certainty ? '/' + x.certainty : '') + (x.relaxKeys ? ' ' + [...x.relaxKeys].sort().join('+') : '');
    for (const [name, t] of Object.entries(NEGATIVE)) for (const freeText of ['present', 'off']) {
      state.freeText = freeText;
      const def = {...defaultDef(), scope: 'any', window: OWN_WINDOW, ...clone(t)}, a = analyse(def);
      if (a.errors.length) throw new Error(name + ': the page refuses it: ' + a.errors.join(' '));
      const steps = engineSteps(def);
      let step = steps.next();
      while (!step.done) step = steps.next(post(step.value));
      const tally = {}, diffs = [];
      for (const r of step.value) {
        const b = matchPatient(r.pid, def, a);
        tally[key(r)] = (tally[key(r)] || 0) + 1;
        if (key(r) !== key(b)) diffs.push(r.pid + ': engine ' + key(r) + ', page ' + key(b));
      }
      out.push({name: name + ' (' + freeText + ')', tally, diffs});
    }
    state.freeText = 'present';
    return out;
  };
  var parity = function (withEnd, withAbsence) {
    const out = [];
    const defs = [...Object.entries(TEMPLATES), ...Object.entries(HEAVY), ...Object.entries(ALTERNATIVES), ...(withEnd ? Object.entries(END) : []), ...(withAbsence ? Object.entries(ABSENCE) : [])].map(([name, t]) => [name, {...defaultDef(), ...clone(t)}]);
    const key = x => x.status + (x.certainty ? '/' + x.certainty : '') + (x.relaxKeys ? ' ' + [...x.relaxKeys].sort().join('+') : '');
    for (const [name, def] of defs) {
      const a = analyse(def);
      const steps = engineSteps(def);
      let step = steps.next();
      while (!step.done) step = steps.next(POST(step.value));
      const tally = {}, diffs = [];
      for (const r of step.value) {
        const b = matchPatient(r.pid, def, a);
        tally[key(r)] = (tally[key(r)] || 0) + 1;
        if (key(r) !== key(b)) diffs.push(r.pid + ': engine ' + key(r) + ', page ' + key(b));
      }
      out.push({name, tally, diffs});
    }
    return out;
  };`, context);

const results = vm.runInContext(`parity(${W5_ENGINE}, ${W6_ENGINE})`, context);
let matched = 0, patients = 0;
for (const {name, tally, diffs} of results) {
  // The arrays come from the sandbox's realm, so compare their contents, not their prototypes.
  assert.equal(diffs.length, 0, `${name}: the engine and the page disagree:\n${[...diffs].join('\n')}`);
  patients += Object.values(tally).reduce((a, b) => a + b, 0);
  matched += Object.entries(tally).filter(([k]) => /^(exact|possible|relaxed)/.test(k)).reduce((a, [, v]) => a + v, 0);
}
assert.ok(matched > 0, 'no trajectory matched anyone: the comparison would be vacuous');
console.log(`Trajectory page: engine and in-page search agree on ${patients} patient results over ${results.length} trajectories (${matched} matches).`);
if (W5_ENGINE) {
  // W5: the END trajectories are non-vacuous: some match, and some patient is decided by a stop or a duration.
  const end = vm.runInContext('Object.keys(END)', context);
  const hit = results.filter(r => end.includes(r.name) && Object.keys(r.tally).some(k => /^(exact|possible|relaxed)/.test(k)));
  assert.ok(hit.length >= 6, `only ${hit.length} of ${end.length} end-point and duration trajectories matched anyone`);
  console.log(`W5 end points and durations: ${end.length} trajectories, ${hit.length} with matches, engine and page agree on each.`);
} else console.log('W5 end points and durations: SKIPPED, the engine has no `ended_steps` (needs feature/w5-end-points; run after the rebase).');

if (W6_ENGINE) {
  // W6: the ABSENCE trajectories are non-vacuous: most match someone, and the absence changes some patient's answer against the
  // same trajectory without it.
  const names = vm.runInContext('Object.keys(ABSENCE)', context);
  const hit = results.filter(r => names.includes(r.name) && Object.keys(r.tally).some(k => /^(exact|possible|relaxed)/.test(k)));
  assert.ok(hit.length >= 7, `only ${hit.length} of ${names.length} absence trajectories matched anyone`);
  const changed = vm.runInContext(`(() => {
    let n = 0;
    for (const def0 of Object.values(ABSENCE)) {
      const def = {...defaultDef(), ...clone(def0)}, twin = {...def, edges: def.edges.filter(e => e.rel !== 'absent')};
      const a = analyse(def), b = analyse(twin);
      for (const pid of state.patients.keys()) if (matchPatient(pid, def, a).status !== matchPatient(pid, twin, b).status) { n += 1; break; }
    }
    return n;
  })()`, context);
  assert.ok(changed >= 6, `the absence changes some patient's answer on only ${changed} of ${names.length} trajectories`);
  // The hand-built cases (w6_cases.cjs: a bound step as a record, a record shared by two absences, a stop as an end, the unary
  // filter, a staircase), written as the page's engine route writes a request (`any` steps, X's records as events), must be
  // answered as worked by hand: the same answers the page's own decision gives (test_absence_page.cjs).
  const {CASES, engineBody} = require('./w6_cases.cjs');
  for (const [name, c] of Object.entries(CASES)) {
    const answer = post(engineBody(c)), r = (answer.results || answer).find(x => x.patient_id === 'p');
    assert.equal(r.status, c.status, `${name}: the engine says ${r.status}, worked by hand ${c.status}`);
  }
  console.log(`W6 hand-built cases: ${Object.keys(CASES).length}, the engine answers each as worked by hand.`);
  console.log(`W6 absences: ${names.length} trajectories, ${hit.length} with matches, ${changed} where the absence changes an answer; engine and page agree on each.`);
} else console.log('W6 absences: SKIPPED, the engine has no `absences` (needs feature/w6-absence; run after the rebase).');

// W17: documented absences need the engine of feature/w17-negatives (`negatives_loaded`, the context api.match_events enters).
const W17_ENGINE = execFileSync(python, ['-c', 'from patterns import trajectory_graph as t; print(hasattr(t, "negatives_loaded"))'],
  {cwd: root, encoding: 'utf8'}).trim() === 'True';
if (W17_ENGINE) {
  const postServed = body => JSON.parse(execFileSync(python, ['-c',
    "import json,sys; from patterns import api; d=json.load(sys.stdin); print(json.dumps(api.match_events(d['query'], d['patients'])))"],
    {cwd: root, input: JSON.stringify(body), encoding: 'utf8', maxBuffer: 1 << 28}));
  context.POST_SERVED = postServed;
  const negative = vm.runInContext('negativeParity(POST_SERVED)', context);
  for (const {name, diffs} of negative) assert.equal(diffs.length, 0, `${name}: the engine and the page disagree:\n${[...diffs].join('\n')}`);
  // non-vacuous: most match someone under stated findings (the cohort's negatives are mostly letters), the gene one under
  // "Coded records only" too (the bracket matches no one here: no child of this cohort has regression stated both ways)
  const hit = negative.filter(r => Object.keys(r.tally).some(k => /^(exact|possible|relaxed)/.test(k))).map(r => r.name);
  assert.ok(hit.filter(n => n.endsWith('(present)')).length >= 4, `only ${hit.length} documented-absence trajectories matched anyone: ${hit.join('; ')}`);
  assert.ok(hit.some(n => n.includes('SCN1A') && n.endsWith('(off)')), 'the gene negative matches no one under coded records only');
  console.log(`W17 documented absences: ${negative.length} trajectories (stated findings and coded records only), ${hit.length} with matches; engine and page agree on each.`);
} else console.log('W17 documented absences: SKIPPED, the engine has no `negatives_loaded` (needs feature/w17-negatives).');

/* D46: index periods are placed over the index view (shared/core.js, rule reconcile_v1), which reads no truth. Every
   window under the twelve period rules and three free-text settings is the same with every truth field removed from the
   cohort, and again with the stripped cohort's records shuffled or its record ids permuted (the review's S2), and equals
   the reference's (index_reference.py) to the minute. */
const os = require('node:os');
const d46 = require('./d46_windows.cjs');
const cohortText = fs.readFileSync(path.join(here, 'data/synthetic-paediatric-rare.json'), 'utf8');
const placed = d46.windowsOf(cohortText);
assert.deepEqual(d46.windowsOf(d46.stripped(cohortText)), placed, 'an index period moved when the truth was removed');
for (const [how, text] of Object.entries(d46.perturbed(d46.stripped(cohortText))))
  assert.deepEqual(d46.windowsOf(text), placed, `an index period moved with the truth removed and ${how.replace(/_/g, ' ')}`);
const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'index-windows-'));
try {
  fs.writeFileSync(path.join(scratch, 'windows.json'), JSON.stringify(placed));
  let out;
  try {
    out = execFileSync(python, [path.join(here, 'index_reference.py'), 'compare', path.join(here, 'data/synthetic-paediatric-rare.json'),
                                path.join(scratch, 'windows.json')], {cwd: root, encoding: 'utf8'});
  } catch (e) { out = e.stdout; }
  const summary = JSON.parse(out);
  assert.equal(summary.mismatches, 0, `index periods differ from the reference:\n${JSON.stringify(summary.first_mismatches, null, 1)}`);
  assert.ok(summary.placed > 0, 'no index period placed: the comparison would be vacuous');
  console.log(`Index periods: ${summary.compared} windows (${summary.placed} placed) equal the reference's and do not read the truth.`);
} finally {
  fs.rmSync(scratch, {recursive: true, force: true});
}

/* D46 rule 4's verdict (the review's M1 and S3), on constructed inputs: a moved window without a class, or with an
   unexplained bound, fails the census, and so does a changed result on it; "another occurrence ranks" needs the
   occurrences up to an anchor to differ between the two sides. */
{
  const anchor = (at, times, records) => ({at, times, from_end: false, records, mentions: []});
  const none = () => ({mainHereCount: 1, mineMainCount: 1});
  assert.equal(d46.classify(anchor(10, [10, 20], ['a:condition']), anchor(10, [10, 20], ['b:condition']), none), 'same anchor');
  assert.equal(d46.classify(anchor(20, [10, 20], ['a:condition']), anchor(15, [10, 15], ['b:condition']), none),
               'another happening: another occurrence ranks');
  assert.equal(d46.classify(anchor(20, [20], ['a:condition']), anchor(15, [20], ['b:condition']), none), 'unexplained');
  assert.equal(d46.classify(anchor(20, [20], ['a:condition', 'b:registry_entry']), anchor(15, [15], ['a:condition', 'b:registry_entry']), none),
               'unexplained');
  const windows = cls => ({r: {present: {patients: {C001: {class: cls}}}}});
  assert.equal(d46.censusMet(windows('start: another happening: another occurrence ranks'), 0).met, true);
  assert.equal(d46.censusMet(windows('start: another happening: another occurrence ranks'), 1).met, false);
  assert.equal(d46.censusMet(windows('unexplained'), 0).met, false);
  assert.equal(d46.censusMet(windows('start: anchored only here; end: unexplained'), 0).met, false);
  assert.equal(d46.explained('unexplained'), false);
  assert.equal(d46.explained(undefined), false);
  assert.equal(d46.explained('end: a mention-only happening anchors here'), true);
  console.log('Index-period census verdict: a moved window or a changed result without an explanation fails it.');
}

/* D47: the page's whole view (shared/core.js, evidenceFor over rule reconcile_v1: items, series readings, letters and
   their data-quality cases, attached per record) reads no truth. It is the same with every truth link removed from the
   cohort (the cases kept), with the stripped cohort's records shuffled and with its record ids permuted, and equals the
   reference's (index_reference.py compare-view); every record is held exactly once; the page's own search gives the same
   results with the truth removed; and only the truth lens's display code names the truth. */
{
  const d47 = require('./d47_page.cjs');
  const view = d47.viewsOf(cohortText), free = d47.stripped(cohortText);
  assert.equal(d47.differingPatients(view, d47.viewsOf(free)), 0, 'the page\'s view moved when the truth was removed');
  for (const [how, {text, back}] of Object.entries(d47.perturbed(free)))
    assert.equal(d47.differingPatients(view, d47.mapBack(d47.viewsOf(text), back)), 0, `the page's view moved with ${how.replace(/_/g, ' ')}`);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'page-view-'));
  try {
    fs.writeFileSync(path.join(dir, 'view.json'), JSON.stringify(view));
    let out;
    try {
      out = execFileSync(python, [path.join(here, 'index_reference.py'), 'compare-view', path.join(here, 'data/synthetic-paediatric-rare.json'),
                                  path.join(dir, 'view.json')], {cwd: root, encoding: 'utf8'});
    } catch (e) { out = e.stdout; }
    const summary = JSON.parse(out);
    assert.equal(summary.mismatches, 0, `the page's view differs from the reference:\n${JSON.stringify(summary.first_mismatches, null, 1)}`);
    assert.ok(summary.items > 0, 'no item: the comparison would be vacuous');
    console.log(`Page view: ${summary.items} events over ${Object.keys(view).length} patients equal the reference's and do not read the truth.`);
  } finally {
    fs.rmSync(dir, {recursive: true, force: true});
  }
  // Only the truth lens's display code reads the truth (rule 2, static; widened after the review, S1): in the raw text of
  // every page script, each line naming a truth link (\`truth_event_id\`, \`.truth\`, \`['truth\`, \`["truth\`) is one of
  // these, the lens's own lines (core.js's truthItems; the "truth:" labels of two result lists).
  const LENS_LINES = new Set([
    "const holders = id => view.items.filter(i => i.recs.some(r => r.truth_event_id === id) || i.mentions.some(x => x.m.truth_event_id === id));",
    "return p.truth.events.filter(e => lane[e.kind]).map(e => ({",
    "${rowChips(r)}${state.lens === 'truth' ? ` <span class=\"hint\">truth: ${esc(GROUP_LABEL[p.truth.condition_group])}</span>` : ''}",
    "const truth = state.lens === 'truth' ? ` · <strong>truth: ${esc(GROUP_LABEL[view.p.truth.condition_group])}</strong>` : '';",
    "out.push(`<details class=\"excluded\"><summary>${res.excluded.length} not eligible, and why</summary><ul>${res.excluded.map(e => `<li><strong>${e.pid}</strong>: ${esc(e.reason)}${state.lens === 'truth' ? ` <em>(truth: ${esc(GROUP_LABEL[state.patients.get(e.pid).truth.condition_group])})</em>` : ''}</li>`).join('')}</ul></details>`);",
  ]);
  const TRUTH = /truth_event_id|\.truth\b|\[\s*['"]truth/;
  const flagged = [];
  for (const f of ['shared/core.js', 'trajectory/app.js', 'trajectory/store_request.js', 'patient-first/app.js', 'store-query/app.js'])
    fs.readFileSync(path.join(here, f), 'utf8').split('\n').forEach((line, k) => {
      if (TRUTH.test(line) && !LENS_LINES.has(line.trim()))
        flagged.push(`${f}:${k + 1}: ${line.trim().slice(0, 120)}`);
    });
  assert.deepEqual(flagged, [], 'a page script reads the truth outside the truth lens');
  // Every record is held exactly once: by an item, a series reading, a letter or the list of records the rule could not place.
  const pc = d47.pageContext(cohortText, 'this');
  const complete = d47.inContext(pc, 'completeness()');
  assert.ok(complete.met, `records held by none or by several: ${JSON.stringify(complete)}`);
  // The page's own search reads no truth (S1): the templates and the first 200 sweep definitions, three settings, give the
  // same results on the stripped cohort.
  const own = d47.inContext(pc, 'ownAll(200)'), ownFree = d47.inContext(d47.pageContext(free, 'this'), 'ownAll(200)');
  let ownCompared = 0;
  for (const k of Object.keys(own)) for (const pid of Object.keys(own[k])) { ownCompared += 1; assert.deepEqual(ownFree[k][pid], own[k][pid], `${k} ${pid}: the page's own search moved with the truth removed`); }
  console.log(`Page view: every one of ${complete.records} records held once; ${ownCompared} own-search results the same with the truth removed.`);
  // The census's classes (D47 rule 4), on constructed candidates.
  const c = (sig, t = [1, 1, 1, 1]) => ({t, sig});
  const held = map => (side, sig) => map[side + ':' + sig.join(',')] ?? [['other']];
  assert.equal(d47.classify({'step:A': [c(['r1'])]}, {'step:A': [c(['r1'])]}, held({})), 'unexplained');
  assert.equal(d47.classify({'step:A': [c(['r1', 'r2'])]}, {'step:A': [c(['r1'])]}, held({'here:r1,r2': [['r1'], ['r2']], 'main:r1': [['r1', 'r2']]})), 'regrouped + split');
  assert.equal(d47.classify({'step:A': [c(['r1'])]}, {'step:A': [c(['n1#0'])]}, held({})), 'mention-only + regrouped');
  assert.equal(d47.classify({'step:A': [c(['r1'], [1, 1, 1, 1])]}, {'step:A': [c(['r1'], [2, 2, 2, 2])]}, held({})), 'reordered');
  // S2: a holder with the candidate's own records and mentions explains nothing; nor do readings of an unchanged series;
  // nor a window placed on one side only.
  assert.equal(d47.classify({'step:A': [c(['r1'])]}, {'step:A': [c(['r2'])]}, held({'here:r1': [['r1']]})), 'unexplained');
  assert.equal(d47.classify({'step:B': [c(['measure:m1'])]}, {'step:B': []}, held({}), () => true), 'unexplained');
  assert.equal(d47.classify({'step:B': [c(['measure:m1'])]}, {'step:B': []}, held({}), () => false), 'series');
  assert.equal(d47.classify(null, {'step:A': []}, held({})), 'unexplained');
  // The same event picked on one side only (first, last, Nth, a count reached) is a reranking only if the step's events
  // before the pick differ.
  assert.equal(d47.classify({'step:A': [], 'all step:A': [c(['r1'])]}, {'step:A': [c(['r1'])], 'all step:A': [c(['r1'])]}, held({'main:r1': [['r1']]})), 'unexplained');
  assert.equal(d47.classify({'step:A': [], 'all step:A': [c(['r1']), c(['r2', 'r3'])]}, {'step:A': [c(['r1'])], 'all step:A': [c(['r1']), c(['r2']), c(['r3'])]},
                            held({'main:r1': [['r1']], 'here:r2,r3': [['r2'], ['r3']], 'main:r2': [['r2', 'r3']], 'main:r3': [['r2', 'r3']]})),
               'regrouped + reranked + split');
  console.log('Page-view census classes: a changed result whose candidates are unchanged is unexplained.');
}

/* D49: the census's pure parts (d49_flip.cjs), on constructed requests and results. */
{
  const d49 = require('./d49_flip.cjs');
  const q = {steps: []}, w = {C001: {start: 0, end: 1}};
  const coded = (steps, profile = 'execution-store-conditions-1.3') => ({query: q, windows: w, conditions: {profile, steps, exclude_kinds: ['mention']}});
  // The request without the exclusion: 1.3 to 1.1, 1.2 with a rise, no conditions without a conditioned step; joint to gene.
  assert.equal(d49.withoutExclusion(coded({A: {count: {n: 2}}})).conditions.profile, 'execution-store-conditions-1.1');
  assert.equal(d49.withoutExclusion(coded({A: {relative: {kind: 'rise'}}})).conditions.profile, 'execution-store-conditions-1.2');
  assert.equal(d49.withoutExclusion(coded({})).conditions, null);
  assert.equal(d49.withoutExclusion(coded({B: {gene: true}}, 'execution-store-conditions-gene-coded-1.0')).conditions.profile, 'execution-store-conditions-gene-1.0');
  assert.ok(!('exclude_kinds' in d49.withoutExclusion(coded({A: {count: {n: 2}}})).conditions));
  assert.throws(() => d49.withoutExclusion({query: q, windows: w, conditions: {profile: 'execution-store-conditions-1.1', steps: {}}}));
  // The classes of a changed result under a profile move; anything else is named by its transition.
  assert.equal(d49.moveClass({status: 'none'}, {status: 'not_comparable', reason: 'NO_SOURCE_COVERAGE'}), 'coverage');
  assert.equal(d49.moveClass({status: 'not_comparable', reason: 'NO_SOURCE_COVERAGE'}, {status: 'not_comparable', reason: 'NO_SOURCE_RECORDS_CONCEPT'}), 'other: not_comparable -> not_comparable');
  assert.equal(d49.moveClass({status: 'none'}, {status: 'none', reason: 'FILTERED'}), 'filtered');
  assert.equal(d49.moveClass({status: 'none', relaxations: ['x']}, {status: 'none', reason: 'FILTERED'}), 'other: none -> none');
  assert.equal(d49.moveClass({status: 'exact', certainty: 'exact'}, {status: 'possible', certainty: 'possible'}), 'other: exact/exact -> possible/possible');
  // The cohort without letter mentions keeps every record; the declarations are checked exactly once.
  const bare = d49.withoutMentions({patients: [{records: [{kind: 'letter', mentions: [{}, {}]}, {kind: 'diagnosis'}]}]});
  assert.equal(bare.removed, 2);
  assert.equal(bare.cohort.patients[0].records.length, 2);
  assert.throws(() => d49.declared('const STORE_CODED_ONLY = true;', 'true'));
  d49.declared('const STORE_CODED_ONLY = true;\nconst STORE_GENE_CODED_ONLY = true;', 'true');
  // The page's translator as committed: both constants on (D49).
  d49.declared(fs.readFileSync(path.join(here, 'trajectory/store_request.js'), 'utf8'), 'true');
  console.log('D49 census parts: the request without the exclusion, the move classes and the flipped declarations.');
}

/* D53: "Coded records only" reads no clinical note for any step, in the page's own search and its index periods too
   (D49's help text; D49 pinned one exception, C026's medicine, a course with only a stop order, started from a letter).
   Generic, over the whole cohort: every item as that setting searches it (core.js's codedOf) equals, in every field a
   search reads and its label, the item the same records make on the cohort with every letter mention removed; an item
   with no coded record is not searched. The index periods under that setting (D46's twelve rules, and windows anchored on
   every concept an item holds, first and last) and the page's own search (the templates and the first 200 sweep
   definitions) are the same on both cohorts. Not vacuous: some item's full form takes a searched field from a note, and
   under stated findings some anchored window still reads one. */
{
  const d49 = require('./d49_flip.cjs'), d53 = require('./d53_coded_start.cjs'), d47 = require('./d47_page.cjs');
  const bare = d49.withoutMentions(JSON.parse(cohortText)), bareText = JSON.stringify(bare.cohort);
  assert.ok(bare.removed > 0, 'no letter mention removed: the check would be vacuous');
  const FIELDS = JSON.stringify(['kind', 'concept', 'textConcept', 'display', 'time', 'med', 'gene', 'procedure', 'freeTextOnly',
                                 'possibleOnly', 'recordedDay', 'availableDay']);
  const READ = `(() => {
    const F = ${FIELDS}, form = i => JSON.stringify(F.map(k => i[k] === undefined ? null : i[k]));
    const out = {searched: {}, noted: [], concepts: {}};
    for (const pid of state.patients.keys()) for (const i of evidenceFor(pid).items) {
      const c = codedOf(i), key = pid + ' ' + i.recs.map(r => r.record_id).sort().join(',');
      if (c) out.searched[key] = form(c);
      if (c && i.mentions.length && ${JSON.stringify(d53.SEARCH_FIELDS)}.some(k => JSON.stringify(c[k]) !== JSON.stringify(i[k])))
        out.noted.push(pid + ' ' + i.kind + ' ' + i.concept + ' ' + i.recs.map(r => r.kind + ':' + r.status).join(','));
      if (i.concept) (out.concepts[pid] = out.concepts[pid] || new Set()).add(i.concept);
    }
    for (const pid of Object.keys(out.concepts)) out.concepts[pid] = [...out.concepts[pid]].sort();
    return out;
  })()`;
  const full = d47.pageContext(cohortText, 'this'), stripped = d47.pageContext(bareText, 'this');
  const a = d47.inContext(full, READ), b = d47.inContext(stripped, READ);
  assert.deepEqual(Object.keys(a.searched).sort(), Object.keys(b.searched).sort(), 'coded only searches other items than the records make without mentions');
  const unlike = Object.keys(a.searched).filter(k => a.searched[k] !== b.searched[k]);
  assert.deepEqual(unlike, [], 'an item under coded only takes a time, a concept or a label from a note');
  assert.equal(b.noted.length, 0);
  // Not vacuous (D60: reconcile_v2 groups C026's stop with its order, so on the page's cohort no item reads a note in a
  // searched field any more): on the cohort with C026's prednisolone order and dispensing removed, the stop alone is a
  // course dated by the letter's mention, and its full form reads a note.
  const witness = JSON.parse(cohortText);
  const c026 = witness.patients.find(x => x.patient_id === 'C026');
  c026.records = c026.records.filter(r => !['C026-R0056', 'C026-R0057'].includes(r.record_id));
  const witnessRead = d47.inContext(d47.pageContext(JSON.stringify(witness), 'this'), READ);
  assert.ok(witnessRead.noted.some(x => x.startsWith('C026 medication prednisolone')),
            'no item reads a note in a searched field: the check would be vacuous');
  // The index periods: D46's rules, and windows anchored on every concept an item holds (first and last, for 6 months).
  const placedBare = d46.windowsOf(bareText);
  for (const rule of Object.keys(placed.windows))
    assert.deepEqual(placedBare.windows[rule].off, placed.windows[rule].off, `${rule}: an index period under coded only reads a note`);
  const ANCHORED = setting => `(() => {
    const out = {};
    for (const [pid, cs] of Object.entries(${JSON.stringify(a.concepts)})) for (const c of cs) for (const which of ['first', 'last']) {
      const w = windowFor(evidenceFor(pid), {freeText: '${setting}', knownByIndex: false,
        window: {start: {kind: 'event', event: c, which, n: 1, offset: 0, unit: 'month'}, end: {kind: 'span', amount: 6, unit: 'month'}}});
      out[pid + ' ' + which + ' ' + c] = w.reason ? 'unplaced' : [w.start, w.end];
    }
    return out;
  })()`;
  const anchoredFull = d47.inContext(full, ANCHORED('off')), anchoredBare = d47.inContext(stripped, ANCHORED('off'));
  assert.deepEqual(anchoredFull, anchoredBare, 'a window anchored on an item under coded only reads a note');
  const statedFull = d47.inContext(full, ANCHORED('present')), statedBare = d47.inContext(stripped, ANCHORED('present'));
  const stated = Object.keys(statedFull).filter(k => JSON.stringify(statedFull[k]) !== JSON.stringify(statedBare[k]));
  assert.ok(stated.length > 0, 'under stated findings no anchored window reads a note: the check would be vacuous');
  // A step's candidates under coded only (trajectory/app.js's candidates: times, course ends and labels), one step on
  // every concept an item holds, over the whole record: the same on both cohorts.
  const CANDS = `(() => {
    const before = state.freeText, out = {}, all = {start: -Infinity, end: Infinity};
    state.freeText = 'off';
    try {
      for (const [pid, cs] of Object.entries(${JSON.stringify(a.concepts)})) for (const c of cs) {
        const n = {id: 'A', concept: c, occ: 'any'};
        if (stepKind(n) && stepKind(n) !== 'measure') out[pid + ' ' + c] = candidates(evidenceFor(pid), n, new Set(), all).map(x => [x.e, x.l, x.fe, x.fl, x.what]);
      }
    } finally { state.freeText = before; }
    return out;
  })()`;
  const candsFull = d47.inContext(full, CANDS), candsBare = d47.inContext(stripped, CANDS);
  assert.ok(Object.keys(candsFull).length > 0);
  assert.deepEqual(candsFull, candsBare, 'a step\'s candidates under coded only read a note');
  // The page's own search under coded only: the same on both cohorts.
  const OWN =`(() => { const out = {};
    const defs = [...Object.entries(TEMPLATE_DEFS).map(([n, def]) => ['template: ' + n, def]), ...sweepCases().slice(0, 200).map(c => ['sweep: ' + c.name, c.def])];
    for (const [name, def] of defs) out[name] = ownResults(def, 'off');
    return out; })()`;
  const ownFull = d47.inContext(full, OWN), ownBare = d47.inContext(stripped, OWN);
  let compared = 0;
  for (const k of Object.keys(ownFull)) for (const pid of Object.keys(ownFull[k])) {
    compared += 1;
    assert.deepEqual(ownBare[k][pid], ownFull[k][pid], `${k} ${pid}: the page's own search under coded only reads a note`);
  }
  // The census's pure parts (d53_coded_start.cjs).
  const req = w => ({query: {steps: []}, conditions: null, windows: w});
  assert.deepEqual(d53.requestDiff(req({C1: {start: 1, end: 2}}), req({C1: {start: 1, end: 2}})), {same: true, windows_only: true, patients: []});
  assert.deepEqual(d53.requestDiff(req({C1: {start: 1, end: 2}, C2: {start: 0, end: 3}}), req({C1: {start: 1, end: 9}, C2: {start: 0, end: 3}})),
                   {same: false, windows_only: true, patients: ['C1']});
  assert.equal(d53.requestDiff({...req({}), conditions: {profile: 'x'}}, req({})).windows_only, false);
  assert.equal(d53.requestDiff({refused: 'A'}, {refused: 'B'}).windows_only, false);
  const cand = (sig, t = [1, 1, 1, 1]) => ({t, sig});
  assert.equal(d53.traced({'step:A': [cand(['r1'])]}, {'step:A': [cand(['r1'])]}, [['r1']]), false, 'identical candidates trace nothing');
  assert.equal(d53.traced({'step:A': [cand(['r1'], [5, 5, 5, 5])]}, {'step:A': []}, [['r1']]), true);
  assert.equal(d53.traced({'step:A': [cand(['r1'], [5, 5, 5, 5])]}, {'step:A': []}, [['r2']]), false, 'a candidate of an item that reads no note');
  assert.equal(d53.traced({'step:A': [cand(['r2'])], 'all step:A': [cand(['r1']), cand(['r2'])]},
                          {'step:A': [cand(['r3'])], 'all step:A': [cand(['r2']), cand(['r3'])]}, [['r1'], ['r3']]), true, 'reranked by noted items');
  assert.equal(d53.traced({'step:A': [cand(['r2'])], 'all step:A': [cand(['r2'])]}, {'step:A': [], 'all step:A': [cand(['r2'])]}, [['r2']]), false,
               'a pick that moves over the same events is not traced');
  const tallies = (over = {}) => ({other: {results: 0, windows: 0, requests: 0}, noted_items: 1,
    off: {results_unlike_removal: 0, windows_unlike_removal: 0, untraced_results: 0, untraced_windows: 0, requests_not_windows_only: 0,
          request_windows_untraced: 0, ...over}});
  assert.ok(Object.values(d53.censusMet(tallies())).every(Boolean));
  assert.equal(d53.censusMet(tallies({untraced_results: 1})).traced, false);
  assert.equal(d53.censusMet(tallies({results_unlike_removal: 1})).removal, false);
  assert.equal(d53.censusMet({...tallies(), noted_items: 0}).not_vacuous, false);
  console.log(`D53 coded only reads no note: ${Object.keys(a.searched).length} searched items equal their records' own on the cohort without `
              + `${bare.removed} letter mentions (before D53, ${a.noted.length} read one in a searched field: ${a.noted.slice(0, 3).join('; ')}); `
              + `${Object.keys(placed.windows).length} period rules, ${Object.keys(anchoredFull).length} anchored windows, ${Object.keys(candsFull).length} steps' candidates and ${compared} `
              + `own-search results under coded only are the same without them; under stated findings ${stated.length} anchored windows read one.`);
}

/* D53 review (S1): the patient-first page under "Coded records only" reads no note either, its similarity weights
   (icTable) included. Its comparison (evaluate), for references C001 and C026, each similarity measure and "known by the
   end of the window" on and off, gives the same rows (scores, per-feature similarities, coverage, feature values) and
   exclusions on the cohort and on the cohort without letter mentions. Not vacuous: under stated findings some row differs. */
{
  const d49 = require('./d49_flip.cjs');
  const bareText = JSON.stringify(d49.withoutMentions(JSON.parse(cohortText)).cohort);
  const pfApp = fs.readFileSync(path.join(here, 'patient-first/app.js'), 'utf8').replace(/\nmain\(\);\s*$/, '\n');
  const pfRun = (text, freeText) => {
    const ctx = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, DATA: text});
    vm.runInContext(fs.readFileSync(path.join(here, 'shared/core.js'), 'utf8') + '\n' + pfApp + `
      state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
      for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
      for (const p of state.data.patients) state.patients.set(p.patient_id, p);`, ctx);
    return JSON.parse(vm.runInContext(`JSON.stringify((() => {
      const out = {};
      for (const ref of ['C001', 'C026']) for (const m of Object.keys(MEASURES)) for (const k of [true, false]) {
        state.referenceId = ref;
        const q = {...defaultQuery(), freeText: '${freeText}', knownByIndex: k, conceptMeasure: m}, r = evaluate(q);
        const shown = values => Object.fromEntries(FEATURES.map(f => [f.key, values[f.key] ? f.show(values[f.key].value) : null]));
        out[ref + ' ' + m + (k ? ' known' : '')] = {ref: shown(r.ref.values), excluded: r.excluded,
          rows: r.rows.map(x => ({pid: x.pid, score: x.score, coverage: x.coverage, sims: x.sims, values: shown(x.values)}))};
      }
      return out;
    })())`, ctx));
  };
  const offFull = pfRun(cohortText, 'off'), offBare = pfRun(bareText, 'off');
  let rows = 0;
  for (const k of Object.keys(offFull)) {
    rows += offFull[k].rows.length;
    assert.deepEqual(offBare[k], offFull[k], `patient-first, ${k}: the comparison under coded only reads a note`);
  }
  assert.ok(rows > 0);
  const statedFull = pfRun(cohortText, 'present'), statedBare = pfRun(bareText, 'present');
  const statedDiffer = Object.keys(statedFull).filter(k => JSON.stringify(statedFull[k]) !== JSON.stringify(statedBare[k])).length;
  assert.ok(statedDiffer > 0, 'under stated findings no patient-first comparison reads a note: the check would be vacuous');
  console.log(`D53 patient-first under coded only reads no note: ${Object.keys(offFull).length} comparisons (${rows} rows; 3 measures, 2 references) `
              + `the same without letter mentions; under stated findings ${statedDiffer} differ.`);
}

/* D52: the index anchor as a hidden step. The translator's rewrite on the page's cohort, the page's reading of an
   indexed answer, and the census's pure parts (d52_anchor.cjs), on constructed results. */
{
  const d52 = require('./d52_anchor.cjs');
  const ctx = d52.pageContext(cohortText, 'here');
  const read = code => JSON.parse(vm.runInContext(`JSON.stringify(${code})`, ctx));
  // The page's default period (the first seizure, 24 months), Blank, coded only: one hidden step, the scope `any` with
  // its relations, eligibility from the hidden step; D49's request on request; a constant period is not rewritten.
  const r = read(`(() => { state.freeText = 'off'; const before = INDEX_REWRITES.calls;
    const mine = storeRequest({...defaultDef(), ...clone(BLANK)}, 'off', [...state.patients.keys()]);
    const pin = storeRequest({...defaultDef(), ...clone(BLANK)}, 'off', [...state.patients.keys()], {indexAnchor: false});
    const constant = {...defaultDef(), ...clone(BLANK), window: {start: {kind: 'birth'}, end: {kind: 'age', amount: 6, unit: 'year'}}};
    const mid = INDEX_REWRITES.calls;
    const c1 = storeRequest(constant, 'off', [...state.patients.keys()]), c2 = storeRequest(constant, 'off', [...state.patients.keys()], {indexAnchor: false});
    return {mine, pin, calls: [mid - before, INDEX_REWRITES.calls - mid], constantSame: JSON.stringify(c1) === JSON.stringify(c2)}; })()`);
  assert.deepEqual(r.calls, [1, 0]);
  assert.ok(r.constantSame);
  assert.deepEqual(r.mine.query.steps.map(s => s.id), ['A', '@index_start']);
  assert.equal(r.mine.query.scope, 'any');
  assert.deepEqual(r.mine.index, {rule: 'index_anchor_v1', start: {step: '@index_start', offset: 0}, end: {step: '@index_start', offset: 1052006}});
  assert.deepEqual(r.mine.query.relations.map(x => [x.id, x.from, x.to, x.min, x.max]),
    [['index:scope:A', 'START', 'A', 0, undefined], ['index:scope-start:A', '@index_start', 'A', 0, undefined],
     ['index:followed', '@index_start', 'END', 1052006, undefined], ['index:born', 'START', '@index_start', -1052006, undefined]].map(a => a.map(v => v === undefined ? undefined : v)));
  assert.equal(r.pin.index, undefined);
  assert.equal(r.pin.query.scope, 'from_start');
  // Every base window starts at birth and ends at last contact; the page's anchor plays no part.
  const C001 = read(`state.patients.get('C001').follow_up.last_contact`);
  assert.deepEqual(r.mine.windows.C001, {start: 0, end: read(`toGrid(dayOf(state.patients.get('C001'), ${JSON.stringify(C001)}))`)});
  // The page reads an indexed answer: the hidden step is kept out of the steps, the period placed from its witness.
  const page = read(`(() => {
    state.def = {...defaultDef(), ...clone(BLANK)};
    const answer = {conditions_profile: 'execution-store-conditions-1.3', index: {rule: 'index_hull_v1', reasons: {C002: 'INDEX_ANCHOR_NOT_RECORDED'},
      windows: {C001: [1440, 1440 * 800], C002: null}}, results: [
      {patient_id: 'C001', status: 'exact', binding: {A: {kind: 'condition', start: [14400, 14400]}, '@index_start': {kind: 'condition', start: [14400, 14400]}},
       witness: {A: 14400, '@index_start': 14400}},
      {patient_id: 'C002', status: 'excluded', reason: 'NO_INDEX_WINDOW'}]};
    return fromStore(answer, state.def).map(x => ({status: x.status, win: x.win, period: x.period, steps: x.best ? [...x.best.bind.keys()] : null,
                                                   anchor: x.anchor ? [...x.anchor.keys()] : null, reason: x.reason})); })()`);
  assert.deepEqual(page[0].steps, ['A']);
  assert.deepEqual(page[0].anchor, ['@index_start']);
  assert.deepEqual(page[0].period, {start: 10, end: 10 + 1052006 / 1440});
  assert.deepEqual(page[0].win, {start: 1, end: 800});
  assert.equal(page[1].status, 'excluded');
  assert.ok(/holds no record of the period's event/.test(page[1].reason));
  // D52c: where the server matched the period's event as any record of its concept (index_simplify_v1, c3), it binds no
  // record as the first and gives no witness for it; the page shows the hull only, never an anchor or a witnessed period,
  // and reads the note that withdraws a possible match's claim.
  const hull = read(`(() => {
    const answer = {conditions_profile: 'execution-store-conditions-1.3', index: {rule: 'index_hull_v1', reasons: {},
      windows: {C001: [1440, 1440 * 800]}, simplify: {rule: 'index_simplify_v1', dropped: ['index:scope-start:A'], merged: {},
      existential: '@index_start', implied: ['index:born'], weak_patients: 1}}, results: [
      {patient_id: 'C001', status: 'possible', note: 'ANCHOR_ORDER_MAY_MAKE_EXACT', binding: {A: {kind: 'condition', start: [14400, 14400]}},
       witness: {A: 14400}}]};
    return fromStore(answer, state.def).map(x => ({hullOnly: x.hullOnly, period: x.period, win: x.win, reason: x.reason,
                                                   anchor: x.anchor ? [...x.anchor.keys()] : null})); })()`);
  assert.equal(hull[0].hullOnly, true);
  assert.equal(hull[0].period, null);
  assert.deepEqual(hull[0].anchor, []);
  assert.deepEqual(hull[0].win, {start: 1, end: 800});
  assert.ok(/period's first event is uncertain/.test(hull[0].reason));
  // The census's classes through the pinned request (D52 review, M2), on constructed results.
  const ir = {ranges: {'@index_start': {P: [2, 100, 100], Q: [2, 100, 160]}}, windows: {P: {start: 100, end: 900}, Q: {start: 100, end: 960}},
              base_windows: {P: {start: 0, end: 2000}, Q: {start: 0, end: 2000}}, reasons: {}};
  const index = {start: {step: '@index_start', offset: 0}, end: {step: '@index_start', offset: 800}};
  const same3 = {main: {admitted: []}, pinned: {admitted: []}, hull: {admitted: []}};
  const one = (pid, m, p, h, at, extra = {}) => d52.classesOf({m, p, h, pid, ir, index, facts: same3,
    page: {reason: null, anchors: {start: at}, last: 2000}, hasStartMax: false, ...extra});
  const E = {status: 'exact'}, P = {status: 'possible'};
  // A certain anchor at the page's point explains nothing: the change is unexplained.
  assert.deepEqual(one('P', P, P, E, 100), {classes: [], unexplained: ['pinned -> D52']});
  assert.deepEqual(one('Q', P, P, E, 100), {classes: ['anchor_uncertain'], unexplained: []});
  assert.deepEqual(one('P', P, P, E, 90), {classes: ['anchor_moved'], unexplained: []});
  // Both sides `none` before the coverage rule: the change is that rule's verdict over the point window against the hull,
  // never the anchor; a change of the engine's own answer is the anchor's.
  const NC = {status: 'not_comparable', reason: 'NO_SOURCE_COVERAGE'};
  assert.deepEqual(one('Q', {status: 'none'}, {status: 'none'}, NC, 100), {classes: ['coverage_hull'], unexplained: []});
  assert.deepEqual(one('P', NC, NC, {status: 'none', reason: 'FILTERED'}, 100), {classes: ['coverage_hull'], unexplained: []});
  assert.deepEqual(one('Q', NC, NC, P, 100), {classes: ['anchor_uncertain'], unexplained: []});
  // Main to the pinned request: only D44's admission scope, verified on its facts.
  const ADM = {status: 'not_comparable', reason: 'ADMISSION_EXCLUDED_RECORDS'};
  assert.deepEqual(one('Q', P, ADM, ADM, 100), {classes: [], unexplained: ['main -> pinned']});
  assert.deepEqual(one('Q', P, ADM, ADM, 100, {facts: {...same3, pinned: {admitted: [['A', 1, 2]]}, hull: {admitted: [['A', 1, 2]]}}}),
                   {classes: ['admission_scope'], unexplained: []});
  assert.deepEqual(one('Q', E, E, {status: 'unresolved', reason: 'OCCURRENCE_ORDER_UNCERTAIN'}, 100, {related: true}),
                   {classes: ['anchor_uncertain', 'coupled'], unexplained: []});
  assert.deepEqual(d52.classesOf({m: {status: 'excluded'}, p: {status: 'excluded'}, h: P, pid: 'P', ir, index, hasStartMax: false, facts: same3,
    page: {reason: 'not followed to the end of the window (last contact at 2y)', anchors: {start: 100}, last: 2000}}), {classes: ['eligibility_gained'], unexplained: []});
  assert.deepEqual(one('Q', E, E, P, 100, {page: {reason: null, anchors: {start: 100}, last: 850}}),
                   {classes: ['anchor_uncertain', 'eligibility_partial'], unexplained: []});
  // The pinned request: main's, its scope written as relations, the same windows.
  const pin = d52.pinned({query: {scope: 'within', relations: [{id: 'edge:0'}], steps: []}, conditions: null, windows: {P: {start: 1, end: 2}}}, {nodes: [{id: 'A'}]});
  assert.deepEqual(pin.query.relations.map(x => [x.id, x.from, x.to]), [['edge:0', undefined, undefined], ['index:scope:A', 'START', 'A'], ['index:scope-end:A', 'A', 'END']]);
  assert.equal(pin.query.scope, 'any');
  // D52's point reasons fit their shapes only (review, S2), and a point period is D49's request, marked.
  const w = (start, end) => ({window: {start, end}, nodes: []});
  const ev = (event, which = 'first', n = 1) => ({kind: 'event', event, which, n, offset: 0, unit: 'month'});
  assert.ok(d52.pointFits('INDEX_ANCHOR_ANY_UNSUPPORTED', w(ev('@any_diagnosis'), {kind: 'span', amount: 1, unit: 'year'}), 'off', {}));
  assert.ok(!d52.pointFits('INDEX_ANCHOR_ANY_UNSUPPORTED', w(ev('seizure'), {kind: 'span', amount: 1, unit: 'year'}), 'off', {}));
  assert.ok(d52.pointFits('FREE_TEXT_COUNT_UNSUPPORTED', w(ev('seizure', 'nth', 3), {kind: 'span', amount: 1, unit: 'year'}), 'present', {}));
  assert.ok(!d52.pointFits('FREE_TEXT_COUNT_UNSUPPORTED', w(ev('seizure', 'nth', 3), {kind: 'span', amount: 1, unit: 'year'}), 'off', {}));
  const pt = read(`(() => { state.freeText = 'off'; const def = {...defaultDef(), ...clone(BLANK), window: {start: {kind: 'event', event: '@any_diagnosis', which: 'first', n: 1, offset: 0, unit: 'month'}, end: {kind: 'span', amount: 2, unit: 'year'}}};
    const mine = storeRequest(def, 'off', [...state.patients.keys()]), pin = storeRequest(def, 'off', [...state.patients.keys()], {indexAnchor: false});
    const {index_anchor, ...rest} = mine; return {index_anchor, same: JSON.stringify(rest) === JSON.stringify(pin)}; })()`);
  assert.deepEqual(pt, {index_anchor: {mode: 'point', reason: 'INDEX_ANCHOR_ANY_UNSUPPORTED'}, same: true});
  console.log('D52: the rewrite of the default period (one hidden step, scope any, eligibility from the step), D49\'s request on '
              + 'request, a constant period untouched, a point period marked; the page\'s reading of an indexed answer; the census\'s '
              + 'classes through the pinned request and the point reasons\' shapes; D52c: an existential anchor shown as the hull only.');
}

/* D60: rule reconcile_v2, step 3 (shared/core.js): v1's grouping (so dispensing membership is v1's), then every stop is
   re-paired by the store's own algorithm (a port of synthetic_ingest.convert_patient) and joins its order's course; an item's
   end is clamped as the store's exposure end; a course starts at its first order or dispensing, never at a stop's earlier bound. Checks: (1) on the page's cohort the page's medicine items pair
   their orders and stops as the store's exposures do, patient by patient; (2) constructed cases of the ordering (the C026
   case: an approximate stop beginning the day before the order). */
{
  const d47 = require('./d47_page.cjs'), d60 = require('./d60_stop_grouping.cjs');
  const page = d47.pageContext(cohortText, 'this');
  const pageGroups = d47.inContext(page, `(() => { const out = {};
    for (const pid of state.patients.keys()) out[pid] = evidenceFor(pid).items.filter(i => i.kind === 'medication').map(i => {
      const o = i.recs.filter(r => r.kind === 'medication_order'), id = r => r.source + '/' + r.record_id;
      return o.filter(r => r.status === 'active').map(id).sort().join(',') + '|' + o.filter(r => r.status !== 'active').map(id).sort().join(',');
    }).filter(g => g !== '|').sort();
    return out; })()`);
  const storeGroups = JSON.parse(d60.runPython(['-c', `
import json, sys
from patterns import synthetic_ingest as si
cohort = json.load(sys.stdin); codes = si._codes(cohort); out = {}
for p in cohort['patients']:
    rec, _ = si.convert_patient(p, codes)
    out[p['patient_id']] = sorted(e['event_id'] + '|' + ((e['evidence'].get('stop') or {}).get('source', '') + '/' + (e['evidence'].get('stop') or {}).get('record_id', '') if e['evidence'].get('stop') else '') for e in rec['events'] if e['kind'] == 'medication_exposure')
print(json.dumps(out))`], cohortText));
  let pairs = 0, withStop = 0;
  for (const [pid, groups] of Object.entries(storeGroups)) {
    // The page's items that hold an order, as the store's exposures; a stop the store skips (no order) is a page item with no order.
    const pageOrders = [...pageGroups[pid]].filter(g => !g.startsWith('|'));
    assert.deepEqual(pageOrders, [...groups], `${pid}: the page's order and stop pairs differ from the store's exposures`);
    pairs += groups.length; withStop += groups.filter(g => !g.endsWith('|')).length;
  }
  assert.ok(withStop > 0, 'no exposure with a stop: the comparison would be vacuous');
  // The end is clamped as the store's exposure end is: C026's item ends no earlier than it starts, and its end equals the store's.
  const c026End = d47.inContext(page, `(() => { const i = evidenceFor('C026').items.find(i => i.concept === 'prednisolone');
    return {start: i.med.start.e, end: [i.med.end.e, i.med.end.l]}; })()`);
  const storeEnd = JSON.parse(d60.runPython(['-c', `
import json, sys
from patterns import synthetic_ingest as si
cohort = json.load(sys.stdin); codes = si._codes(cohort)
p = next(x for x in cohort['patients'] if x['patient_id'] == 'C026')
rec, _ = si.convert_patient(p, codes)
e = next(e for e in rec['events'] if e['kind'] == 'medication_exposure' and e['concepts'] == ['prednisolone'])
print(json.dumps({'start': e['start'], 'end': e['end']}))`], cohortText));
  assert.ok(c026End.end[0] >= c026End.start, 'the item ends before it starts');
  // store times are microseconds; compare the clamp through the order of the bounds: the store's end starts at the order's start
  assert.equal(storeEnd.end[0], storeEnd.start[0], 'the store clamps its end to the order\'s start');
  assert.equal(c026End.end[0], c026End.start, 'the page\'s end starts where the order starts, as the store\'s does');
  // C026's course: one item, order, dispensing and stop (before v2 the stop stood alone).
  const c026 = d47.inContext(page, `evidenceFor('C026').items.filter(i => i.concept === 'prednisolone').map(i => i.recs.map(r => r.record_id).sort())`);
  assert.deepEqual(c026, [['C026-R0056', 'C026-R0057', 'C026-R0058']]);
  // The ordering, constructed: records of one medicine, as C026's.
  const base = JSON.parse(cohortText).patients.find(x => x.patient_id === 'C026');
  const rec = id => structuredClone(base.records.find(r => r.record_id === id));
  const courses = (records) => d47.inContext(page, `(() => { const p = JSON.parse(${JSON.stringify(JSON.stringify({...base, records}))});
    return reconcile(p).happenings.filter(h => h.concept === 'prednisolone').map(h => ({recs: h.recs.map(r => r.record_id).sort(), e: h.range.e, l: h.range.l, d: dayOf(p, ${JSON.stringify(base.records[0].occurred.earliest)})})); })()`);
  const day = iso => d47.inContext(page, `dayOf(state.patients.get('C026'), ${JSON.stringify(iso)})`);
  const order = rec('C026-R0056'), stop = rec('C026-R0058');
  assert.equal(order.status, 'active'); assert.equal(stop.status, 'stopped');
  const at = (r, earliest, latest) => { r.occurred.earliest = earliest; r.occurred.latest = latest; return r; };
  {  // the C026 case: the stop's window begins before the order's day and ends after it: one closed course, starting at the order
    const [k, ...rest] = courses([order, at(stop, '2021-01-01T00:00', '2021-02-28T23:59')]);
    assert.equal(rest.length, 0); assert.deepEqual(k.recs, ['C026-R0056', 'C026-R0058']);
    assert.equal(k.e, day(order.occurred.earliest), 'the stop\'s earlier bound pulled the course start back');
    assert.equal(k.l, day('2021-02-28T23:59'));
  }
  {  // a stop that ended before the order began does not close it: the stop stands alone, the order opens its own course
    const ks = courses([order, at(rec('C026-R0058'), '2020-11-01T00:00', '2020-12-31T23:59')]);
    assert.deepEqual(ks.map(k => k.recs).sort(), [['C026-R0056'], ['C026-R0058']]);
  }
  {  // a course of a stop alone starts at the stop
    const [k] = courses([at(rec('C026-R0058'), '2021-01-01T00:00', '2021-02-28T23:59')]);
    assert.equal(k.e, day('2021-01-01T00:00'));
  }
  {  // no other record moves: a dispensing inside an approximate stop's window stays in its own course (v1's grouping)
    const b4 = JSON.parse(cohortText).patients.find(x => x.patient_id === 'C004');
    const ids = ['C004-R0041', 'C004-R0042', 'C004-R0044', 'C004-R0043'];
    const recs4 = ids.map(i => structuredClone(b4.records.find(r => r.record_id === i)));
    assert.deepEqual(recs4.map(r => r.kind + ':' + r.status), ['medication_order:active', 'dispensing:undefined', 'medication_order:stopped', 'dispensing:undefined']);
    const ks = d47.inContext(page, `(() => { const p = JSON.parse(${JSON.stringify(JSON.stringify({...b4, records: recs4}))});
      return reconcile(p).happenings.filter(h => h.concept === 'carbamazepine').map(h => h.recs.map(r => r.record_id).sort()).sort(); })()`);
    assert.deepEqual(ks, [['C004-R0041', 'C004-R0042', 'C004-R0044'], ['C004-R0043']]);
    // a stop with no order stays alone beside a dispensing-only course (the store skips such a stop)
    const ks2 = d47.inContext(page, `(() => { const p = JSON.parse(${JSON.stringify(JSON.stringify({...b4, records: [recs4[2], recs4[3]]}))});
      return reconcile(p).happenings.filter(h => h.concept === 'carbamazepine').map(h => h.recs.map(r => r.record_id).sort()).sort(); })()`);
    assert.deepEqual(ks2, [['C004-R0043'], ['C004-R0044']]);
  }
  console.log(`D60 reconcile_v2: the page's medicine items pair orders and stops as the store's exposures do (${pairs} exposures, ${withStop} with a stop, 48 patients); C026's prednisolone is one course; the store's pairing ported, constructed (a stop with no order, a stop ended before its order, a dispensing inside a stop's window staying put).`);
}

/* D60 (d60_stop_grouping.cjs): the page's pairing of orders and stops and its item ends equal the store's on the page's cohort
   and on constructed patients (the review's counterexamples X1 to X5 to a post-pass, and more edges of the store's algorithm:
   two eligible orders, the latest already stopped, a stop before its order, a stop with no order); and each mutant of the rule
   is caught (core.js: stops sorted by the latest bound, orders without the latest-bound tie-break, the first eligible order,
   no unclosed check, no re-pairing, no end clamp, the range start pulled back, the first draft's sort; index_reference.py
   without the re-pairing, caught by D47's reference comparison). Each substitution must occur exactly once. */
{
  const d60 = require('./d60_stop_grouping.cjs');
  const checks = {};
  for (const [what, text] of [['page cohort', cohortText], ['constructed patients', JSON.stringify(d60.CASES(JSON.parse(cohortText)))]]) {
    const page = d60.pagePairs(d60.pageContext(text, 'this')), facts = d60.storeFacts(text);
    const {differ, aloneButPaired} = d60.pairingDiffers(page, d60.storePairs(facts));
    assert.deepEqual(differ.map(x => x.patient_id), [], `${what}: the page's pairing differs from the store's`);
    assert.equal(aloneButPaired, 0);
    const ends = d60.endsAgainstStore(page, facts);
    assert.deepEqual(ends.mismatches, [], `${what}: an item's end differs from the store's exposure end`);
    assert.ok(ends.paired > 0, `${what}: no paired stop: the comparison would be vacuous`);
    checks[what] = ends.paired;
  }
  // The constructed patients (X1 to X6, X8, Y1 to Y4) exercise every named class of change against main: a stop moved to the order the store pairs it
  // with (X2, X5), a stop left alone because the store skips it (X6), a lone stop absorbed (X1 and others).
  const cx = JSON.stringify(d60.CASES(JSON.parse(cohortText)));
  const store = d60.storePairs(d60.storeFacts(cx));
  const classes = d60.classify(d60.pagePairs(d60.pageContext(cx, 'main')).items, d60.pagePairs(d60.pageContext(cx, 'this')).items, store);
  assert.ok(classes.moved >= 1 && classes.left_alone >= 1 && classes.OS >= 1, `the constructed patients show no moved, left-alone and absorbed stop: ${JSON.stringify(classes)}`);
  assert.equal(classes.moved_not_store_paired + classes.left_alone_not_store_skipped + classes.merged_stops_not_store_paired, 0);
  // Every change on the constructed patients is a named move: nothing is a split or an unclassified change (X6 and X8 swaps included).
  assert.ok(classes.mention_only_from_touched >= 1, 'Z2 (F87) shows no mention-only item from a touched course');
  assert.deepEqual([classes.split, classes.other, classes.DO, classes.DS, classes.mentions_moved_other], [0, 0, 0, 0, 0], `an unclassified change on the constructed patients: ${JSON.stringify(classes)}`);
  // The seeded fuzz (the review's, 200 patients): pairing and ends equal the store's, every change of an item is classified, and
  // main differs from the store (the check is not vacuous).
  const fuzzRuns = [];
  for (const [seed, n] of [[1, 200], [7, 400], [11, 400], [13, 400]]) {
    const fuzz = JSON.stringify(d60.FUZZ(JSON.parse(cohortText), seed, n));
    const fuzzFacts = d60.storeFacts(fuzz), fuzzStore = d60.storePairs(fuzzFacts);
    const fuzzHere = d60.pagePairs(d60.pageContext(fuzz, 'this')), fuzzMain = d60.pagePairs(d60.pageContext(fuzz, 'main'));
    assert.equal(d60.pairingDiffers(fuzzHere, fuzzStore).differ.length, 0, `the fuzz ${seed}: the page's pairing differs from the store's`);
    assert.equal(d60.endsAgainstStore(fuzzHere, fuzzFacts).mismatches.length, 0, `the fuzz ${seed}: an end differs from the store's`);
    const mainDiffers = d60.pairingDiffers(fuzzMain, fuzzStore).differ.length;
    assert.ok(mainDiffers > 0, `the fuzz ${seed}: main agrees with the store, so the check would be vacuous`);
    const k = d60.classify(fuzzMain.items, fuzzHere.items, fuzzStore);
    assert.deepEqual([k.split, k.other, k.DO, k.DS, k.mentions_moved_other], [0, 0, 0, 0, 0], `the fuzz ${seed}: an unclassified change: ${JSON.stringify({...k, changed_sigs: undefined})}`);
    fuzzRuns.push(`seed ${seed} x ${n}: main differs on ${mainDiffers}, this tree 0 (${k.OS} absorbed, ${k.moved} moved, ${k.left_alone} left alone)`);
  }
  // Out of scope, documented: a status the page reads as a stop and the store as an order (X7) is paired differently.
  const x7 = JSON.stringify(d60.CASES(JSON.parse(cohortText), {outOfScope: true}));
  const x7pairs = d60.pairingDiffers(d60.pagePairs(d60.pageContext(x7, 'this')), d60.storePairs(d60.storeFacts(x7)));
  assert.deepEqual(x7pairs.differ.map(x => x.patient_id), ['X7'], 'X7 documents a known difference (the stop test of real data); it must differ');
  // The first draft's sort is caught through the dispensing class on a development seed (seed 5201).
  const dev = path.join(os.tmpdir(), 'd60-test-5201.json');
  execFileSync(python, ['demos/mockups/synthetic/generate.py', '--seed', '5201', '--output', dev], {cwd: root});
  const fuzzNums = null;
  const caught = d60.mutants(cohortText, fs.readFileSync(dev, 'utf8'));
  assert.ok(caught.first_draft_sort.by.some(x => x.startsWith('development seed: merges.DO')), 'the first draft\'s sort is not caught by merges.DO on seed 5201');
  fs.rmSync(dev, {force: true});
  for (const [name, m] of Object.entries(caught)) assert.ok(m.caught, `mutant ${name} is not caught`);
  assert.equal(Object.keys(caught).length, Object.keys(d60.MUTANTS).length + 1);
  console.log(`D60: pairing and ends equal the store's (with classes moved ${classes.moved}, left alone ${classes.left_alone}, absorbed ${classes.OS} on the constructed patients; fuzz: ${fuzzRuns.join('; ')}; 0 unclassified) for ${checks['page cohort']} stops on the page's cohort and ${checks['constructed patients']} on constructed patients; ${Object.keys(caught).length} mutants caught.`);
}
