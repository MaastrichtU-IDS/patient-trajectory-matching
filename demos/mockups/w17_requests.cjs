'use strict';
/* W17: the trajectory page's census of documented absences, "X documented absent", for `tools/w17_measure.py` (plan v2.3, 6 C).
   One definition of the page, its templates, their predicted refusals and the causes of a page/store difference: the ones
   `test_negatives_page.cjs` exports (team-lead's ruling), required here as a module (it runs nothing when required).

     node demos/mockups/w17_requests.cjs --cohort FILE --set census|parity [--label NAME]

   - `census`: the cohort's negated concepts (every negative item's concept on the page, rule documented_v1) plus febrile_seizure
     and a medicine (valproate), by the 8 plan templates (the exported TEMPLATES less the extra "first statement" variant, which is
     kept as a ninth row), under stated findings ('present') and "Coded records only" ('off'); each case translated by the page's
     own translator (`storeRequest`) on each patient's own window (the harness's OWN, [birth, last contact]) or the event-placed
     window, or refused by it (a StoreRefusal's code), with its predicted refusal (the exported PREDICTED);
     prints {concepts, cases: [{name, template, concept, setting, freeText, query, conditions, windows, index, partial, refused,
     predicted, errors}]}.
   - `parity`: the exported `parity` on the cohort (the page's engine path and own search against the store, `negatives_parity.py`),
     every difference classified by the exported `causes`; prints its tally ({cases, refusedBoth, answered, patients, equal, causes,
     unexplained, ...}), or {failures: [[what, detail]]} when one of its checks fails, or when the engine or the store refuses
     what the page sent (both findings of the rule; a plant whose swap no longer matches fails by the preload's own error).
   A planted page comes in through node's --require (`tools/w17_measure.py`, PAGE_PRELOAD). Synthetic data only. */
const fs = require('node:fs');
const {execFileSync} = require('node:child_process');
const os = require('node:os');
const path = require('node:path');
const P = require('./test_negatives_page.cjs');

const EXTRA = ['febrile_seizure', 'valproate'];
const SETTINGS = [['stated findings', 'present'], ['coded only', 'off']];

function negatedConcepts(ctx) {
  return P.inPage(ctx, `(() => { const out = new Set(); for (const pid of state.patients.keys()) for (const x of evidenceFor(pid).negatives)
    out.add(x.concept); return [...out].sort(); })()`);
}

function census(cohortPath) {
  const ctx = P.load(cohortPath);
  const concepts = [...negatedConcepts(ctx).filter(c => !EXTRA.includes(c)), ...EXTRA];
  const cases = [];
  for (const x of concepts) for (const [template, make] of Object.entries(P.TEMPLATES)) for (const [setting, freeText] of SETTINGS) {
    const t = make(x);
    const c = {name: `${template} / ${x} / ${setting}`, template, concept: x, setting, freeText, partial: !!t.partial,
               def: {scope: 'any', window: t.window ? 'EVENT' : 'OWN', nodes: t.nodes, edges: t.edges}};
    const got = P.inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: __c.def.window === 'OWN' ? OWN : __w};
      let spec = null, code = null; try { spec = storeRequest(def, __c.freeText, [...state.patients.keys()]); }
      catch (e) { if (!(e instanceof StoreRefusal)) throw e; code = e.code; }
      return {spec, code, errors: analyse(def).errors}; })()`, {__c: c, __w: P.EVENT_WINDOW});
    const spec = got.spec || {};
    cases.push({name: c.name, template, concept: x, setting, freeText, query: spec.query || null, conditions: spec.conditions || null,
                windows: spec.windows || null, index: spec.index || null, partial: c.partial || undefined,
                refused: got.code, predicted: P.PREDICTED(template, x), errors: [...got.errors]});
  }
  return {concepts, cases};
}

// Each case the page answers itself (no translator or analyse refusal): its engine request (`engineSteps`' first body) answered by
// `api.match_events` one by one, so that a refusal is named per cell against its predicted code (team-lead's ruling: a refusal
// counts only as a mismatch against PREDICTED; the clean page must give none on every cohort).
const ENGINE_ASK = `import json, sys
from patterns import api
from patterns.trajectory_times import TrajectoryError
out = []
for b in json.load(open(sys.argv[1])):
    try:
        api.match_events(b['query'], b['patients']); out.append(None)
    except (TrajectoryError, ValueError) as e:
        out.append(str(e).split(':')[0].strip())
print(json.dumps(out))`;
const ENGINE_ASK_TIMEOUT_MS = 600000;
function engineRefusals(ctx, concepts) {
  const asked = [];
  for (const x of concepts) for (const [template, make] of Object.entries(P.TEMPLATES)) for (const [setting, freeText] of SETTINGS) {
    const t = make(x);
    const c = {def: {scope: 'any', window: t.window ? 'EVENT' : 'OWN', nodes: t.nodes, edges: t.edges}, freeText};
    const body = P.inPage(ctx, `(() => { state.freeText = __c.freeText; const def = {...__c.def, window: __c.def.window === 'OWN' ? OWN : __w};
      if (analyse(def).errors.length) return null; return engineSteps(def).next().value; })()`, {__c: c, __w: P.EVENT_WINDOW});
    if (body) asked.push({name: `${template} / ${x} / ${setting}`, predicted: P.PREDICTED(template, x), body});
  }
  const root = path.resolve(__dirname, '../..');
  // the bodies (about 5 MB on the crafted pass) go through a file, never stdin: a 4.8 MB spawnSync `input` once left the child
  // reading stdin forever (2026-12-29); the timeout makes any other hang fail loudly (ETIMEDOUT) instead of waiting
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'w17-engine-ask-'));
  let got;
  try {
    const file = path.join(dir, 'bodies.json');
    fs.writeFileSync(file, JSON.stringify(asked.map(a => a.body)));
    got = JSON.parse(execFileSync(process.env.PYTHON || 'python', ['-c', ENGINE_ASK, file], {cwd: root, encoding: 'utf8',
      maxBuffer: 1 << 30, stdio: ['ignore', 'pipe', 'pipe'], timeout: ENGINE_ASK_TIMEOUT_MS, killSignal: 'SIGKILL'}));
  } finally {
    fs.rmSync(dir, {recursive: true, force: true});
  }
  return {asked: asked.length, refused: asked.map((a, k) => ({name: a.name, predicted: a.predicted, code: got[k]}))
    .filter(r => r.code !== null && r.code !== r.predicted)};
}

function parity(cohortPath, label) {
  const ctx = P.load(cohortPath);
  const concepts = [...negatedConcepts(ctx).filter(c => !EXTRA.includes(c)), ...EXTRA];
  const engine = engineRefusals(ctx, concepts);
  if (engine.refused.length)       // the page sent requests the engine refuses: findings per cell (the whole comparison would stop)
    return {concepts, engineAsked: engine.asked, engineRefused: engine.refused, failures: []};
  try {
    const t = P.parity(label, cohortPath, concepts);
    return {...t, concepts, engineAsked: engine.asked, engineRefused: [], failures: []};
  } catch (error) {
    if (error && error.code === 'ERR_ASSERTION') return {concepts, failures: [['a page check failed', String(error.message).slice(0, 400)]]};
    // the page's engine request or the store refused what the page sent (a Python child exited 1, its traceback on stderr):
    // the page sent an invalid request, a finding; any other error is a crash and is thrown
    if (error && typeof error.status === 'number' && /^Command failed/.test(String(error.message)))
      return {concepts, failures: [['the page\'s request was refused by the engine or the store', String(error.message).split('\n')[0].slice(0, 200)]]};
    throw error;
  }
}

if (require.main === module) {
  const arg = k => { const i = process.argv.indexOf(k); return i < 0 ? null : process.argv[i + 1]; };
  const cohort = arg('--cohort'), which = arg('--set') || 'census';
  if (!cohort || !['census', 'parity'].includes(which)) {
    console.error('usage: node demos/mockups/w17_requests.cjs --cohort FILE --set census|parity [--label NAME]');
    process.exit(2);
  }
  if (!fs.existsSync(cohort)) { console.error(`w17_requests: no cohort ${cohort}`); process.exit(2); }
  const out = which === 'census' ? census(cohort) : parity(cohort, arg('--label') || 'cohort');
  process.stdout.write(JSON.stringify(out) + '\n');
}

module.exports = {census, parity, negatedConcepts, EXTRA, SETTINGS};
