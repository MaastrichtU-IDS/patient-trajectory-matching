/* W17 (plan v2.3, 4.3, "JavaScript sites"): W6's test_relation_kinds.cjs approach extended to step polarity. Every line of the
   page's matcher, translator and workspace (trajectory/app.js, trajectory/store_request.js, trajectory/workspace.js,
   shared/core.js) that reads a step's concept, kind or alternatives (`n.concept`, `n.or`, `stepKind(`, `stepConcepts(`,
   `hasOr(`, a step looked up by id) is a reviewed site, pinned below by its file and text (line numbers excluded), with its
   class:
     names-polarity  the line reads the step's polarity itself (isNegative, storeNegative, `polarity`)
     negative-only   reached only by a negative step (the guard names where)
     guarded         positive-only behaviour a negative step never reaches (the guard names why)
     measure-only    acts on a measurement step, which cannot be documented absent (analyse and the translator refuse it,
                     NEGATIVE_STEP_CONDITIONED)
     same-both       the concept or kind means the same whatever the polarity (the event chosen, its label, its kind for the
                     editor, the "while taking" and stop rules, the caps, the id written)
     helper          a definition every other site goes through
     not-a-step      reads an absence's X (W6), not a step
     comment         prose
   The test fails when a site is new or changed (classify it), or a pinned site is gone (re-pin); and it checks the guards the
   pins name, on the page itself.

     node demos/mockups/test_polarity_sites.cjs            (the test)
     node demos/mockups/test_polarity_sites.cjs --list     (the scanned sites, for re-pinning)
*/
const assert = require('node:assert');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = __dirname;
const FILES = ['trajectory/app.js', 'trajectory/store_request.js', 'trajectory/workspace.js', 'shared/core.js'];
const SITE = /\b(n|node|step|previous)\.(concept|or)\b|stepKind\(|byId(Ui)?\[[^\]]+\]\.concept|stepConcepts\(|storeStepConcepts\(|hasOr\(/;
const CLASSES = ['names-polarity', 'negative-only', 'guarded', 'measure-only', 'same-both', 'helper', 'not-a-step', 'comment'];

function scan() {
  const out = [];
  for (const f of FILES) fs.readFileSync(path.join(ROOT, f), 'utf8').split('\n').forEach(t => { if (SITE.test(t)) out.push({file: f, text: t.trim()}); });
  return out;
}
const digest = sites => crypto.createHash('sha256').update(sites.map(s => `${s.file}: ${s.text}`).join('\n')).digest('hex');

// The reviewed sites: [file, text, class, guard?]. Pinned at W17's page commit.
const PIN = [
  ["trajectory/app.js", "// A step reads `n.concept` (its first concept, a string) everywhere; W4's \"or\" adds `n.or`, the further alternatives, which only", "comment"],
  ["trajectory/app.js", "const stepKind = n => conceptKind(n.concept);", "helper"],
  ["trajectory/app.js", "const stepConcepts = n => [n.concept, ...(n.or || [])];", "helper"],
  ["trajectory/app.js", "const hasOr = n => Array.isArray(n.or) && n.or.length > 0;", "helper"],
  ["trajectory/app.js", "const absenceItem = e => ({id: '@absence', concept: e.concept, ...(hasOr(e) ? {or: e.or} : {}), occ: 'any'});", "not-a-step"],
  ["trajectory/app.js", "const conditionedEnd = n => !isNegative(n) && (['measure', 'gene'].includes(stepKind(n)) || n.occ === 'count' || ((n.occ === 'nth' || n.occ === 'nth_last') && Math.max(1, +n.n || 1) > 1));", "names-polarity"],
  ["trajectory/app.js", "def.nodes.forEach(n => { if (!stepKind(n)) errors.push(`Step ${n.id} has no event yet: search for one by name or code.`); });", "same-both"],
  ["trajectory/app.js", "const kind = stepKind(n), all = stepConcepts(n);", "same-both"],
  ["trajectory/app.js", "if (stepKind(n) !== 'medicine') errors.push(`Step ${n.id}: only a medicine has a duration.`);", "same-both"],
  ["trajectory/app.js", "if (stepKind(n) === 'measure') errors.push(`Step ${n.id}: a measurement carries a value condition, so it cannot be documented absent; only a finding, a diagnosis, a medicine or a gene (NEGATIVE_STEP_CONDITIONED).`);", "negative-only", "inside analyse()'s loop over negative steps"],
  ["trajectory/app.js", "if (hasOr(n)) errors.push(`Step ${n.id}: a documented absence names one event, not alternatives (NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED).`);", "negative-only", "inside analyse()'s loop over negative steps"],
  ["trajectory/app.js", "const limit = alternativesLimit(), counted = def.nodes.filter(hasOr).filter(n => stepKind(n)).map(n => [n, new Set(stepConcepts(n).filter(Boolean)).size]);", "same-both"],
  ["trajectory/app.js", "const absent = def.edges.map((e, k) => [e, k]).filter(([e]) => isAbsent(e) && hasOr(e)).map(([e, k]) => [{id: `of constraint ${k + 1}`}, new Set(absenceConcepts(e).filter(Boolean)).size]);", "not-a-step"],
  ["trajectory/app.js", "if (e.rel === 'during' && (isAnchor(e.from) || stepKind(byId[e.from] || {}) !== 'medicine')) errors.push(`${name}: \"while taking\" needs a medicine as its first step, because only a medicine has an end.`);", "same-both"],
  ["trajectory/app.js", "else if (id in byId && stepKind(byId[id]) !== 'medicine') errors.push(`${name}: only a medicine has a stop, and step ${id} is not one.`);", "same-both"],
  ["trajectory/app.js", "const kind = stepKind(n), name = n.concept ? stepConcepts(n).map(c => c ? label(c).toLowerCase() : 'unset').join(' or ') : 'unset';", "same-both"],
  ["trajectory/app.js", "return kind === 'gene' ? `${which}no relevant ${label(n.concept)} variant documented` : `${which}${name} documented absent`;", "negative-only", "inside nodeText()'s negative branch"],
  ["trajectory/app.js", "const what = hasOr(n) ? stepConcepts(n).map(c => c ? one(c) : 'unset').join(' or ') : state.concepts[n.concept].kind === 'drug_class' ? `any ${n.concept === 'sodium_channel_blocker' ? 'sodium-channel blocker' : name}` : name;", "guarded", "nodeText() returns the negative wording first for a negative step"],
  ["trajectory/app.js", "if (kind === 'gene') return `${label(n.concept)} variant reported`;", "guarded", "nodeText() returns the negative wording first for a negative step"],
  ["trajectory/app.js", "if (kind === 'measure') return `${name} ${CONDITIONS[n.cond]}${relative(n.cond) ? '' : ' '}${n.param}${relative(n.cond) ? '' : ' ' + (MEASURE_UNIT[n.concept] || '')}`;", "guarded", "nodeText() returns the negative wording first for a negative step"],
  ["trajectory/app.js", "const kind = stepKind(n);", "guarded", "candidates() returns negativeCandidates() first for a negative step"],
  ["trajectory/app.js", "const targets = relax.has(`node:${n.id}`) ? [state.concepts[n.concept].parents[0] || n.concept] : stepConcepts(n);", "guarded", "candidates() returns negativeCandidates() first for a negative step"],
  ["trajectory/app.js", "const isClass = state.concepts[n.concept].kind === 'drug_class';", "guarded", "candidates() returns negativeCandidates() first for a negative step"],
  ["trajectory/app.js", "const cls = isClass ? n.concept : relax.has(`node:${n.id}`) ? classesOf(n.concept).find(k => k !== 'antiseizure') : null;", "guarded", "candidates() returns negativeCandidates() first for a negative step"],
  ["trajectory/app.js", "const matches = hasOr(n) ? i => stepConcepts(n).some(c => state.concepts[c].kind === 'drug_class' ? classesOf(i.concept).includes(c) : i.concept === c)", "guarded", "candidates() returns negativeCandidates() first for a negative step"],
  ["trajectory/app.js", ": i => cls ? classesOf(i.concept).includes(cls) : i.concept === n.concept;", "guarded", "candidates() returns negativeCandidates() first for a negative step"],
  ["trajectory/app.js", "out = items.filter(i => i.kind === 'genetic' && i.concept === n.concept).flatMap(i => {", "guarded", "candidates() returns negativeCandidates() first for a negative step"],
  ["trajectory/app.js", "out = measureEvents(view.series[n.concept] || [], n.cond, param).map(r => ({...r, fe: r.e, fl: r.l, point: true, measure: true}));", "guarded", "candidates() returns negativeCandidates() first for a negative step"],
  ["trajectory/app.js", "if (stepKind(byId[id]) === 'measure') {", "measure-only"],
  ["trajectory/app.js", "if (!measureObservable(view.series[byId[id].concept] || [], byId[id].cond, p, within)) { blind.push({id, after: e.from, p}); return; }", "measure-only"],
  ["trajectory/app.js", "const out = (view.negatives || []).filter(x => isA(n.concept, x.concept) && !(state.freeText === 'off' && x.kind === 'mention'))", "negative-only", "negativeCandidates(), reached only by a negative step"],
  ["trajectory/app.js", "const kind = stepKind(n), c = state.concepts[n.concept];", "guarded", "relaxOptions() returns nothing for a negative step"],
  ["trajectory/app.js", "if (kind === 'occurrence' && c.parents.length && !hasOr(n)) out.push({key: `node:${n.id}`, cost: 0.5, text: `${n.id} as any ${label(c.parents[0]).toLowerCase()}`});", "guarded", "relaxOptions() returns nothing for a negative step"],
  ["trajectory/app.js", "if (kind === 'medicine' && c.kind === 'medication' && !hasOr(n) && classesOf(n.concept).some(k => k !== 'antiseizure')) out.push({key: `node:${n.id}`, cost: 0.25, text: `${n.id} as any drug in the same class`});", "guarded", "relaxOptions() returns nothing for a negative step"],
  ["trajectory/app.js", "const riseNodes = def.nodes.filter(n => stepKind(n) === 'measure' && !(view.series[n.concept] || []).some(s => typeof s.value === 'number'));", "measure-only"],
  ["trajectory/app.js", "if (partial.best) return {pid, win, status: 'incomparable', reason: `the other steps match, but there are no ${riseNodes.map(n => label(n.concept).toLowerCase()).join(' or ')} measurements for ${[...ids].join(', ')}`};", "measure-only"],
  ["trajectory/app.js", "const rise = def.nodes.filter(n => stepKind(n) === 'measure' && !(view.series[n.concept] || []).some(s => typeof s.value === 'number'));", "measure-only"],
  ["trajectory/app.js", ": ['exact', 'possible'].includes(r.status) ? {pid: r.patient_id, win, status: 'incomparable', reason: `the other steps match, but there are no ${rise.map(n => label(n.concept).toLowerCase()).join(' or ')} measurements for ${[...gone].join(', ')}`}", "measure-only"],
  ["trajectory/app.js", "const measured = def.nodes.filter(n => stepKind(n) === 'measure' && def.edges.some(e => e.to === n.id && !isAnchor(e.from) && !isAbsent(e)));", "measure-only"],
  ["trajectory/app.js", "if (!measureObservable(view.series[n.concept] || [], n.cond, p, within) && out.get(r.patient_id).status === 'none')", "measure-only"],
  ["trajectory/app.js", "const what = [...new Set(named.map(id => label(byId[id].concept).toLowerCase()))].join(' or ');", "negative-only", "negativeReason(), over negative steps only"],
  ["trajectory/app.js", "const how = own ? `◆ ${PERIOD_OWN_EVENT}` : isNegative(n) && st === 'absent' ? `○ not found: no documented absence of ${label(n.concept).toLowerCase()} fits` : mark[st] || st;", "names-polarity"],
  ["trajectory/app.js", "const negativeGene = def.nodes.filter(n => isNegative(n) && stepKind(n) === 'gene').map(n => n.id);", "names-polarity"],
  ["trajectory/app.js", "if (reason === 'ADMISSION_EXCLUDED_RECORDS' && !(excludedNegative && !def.nodes.some(n => stepKind(n) === 'measure')))", "same-both"],
  ["trajectory/app.js", "const kind = stepKind(n);", "guarded", "declaredCauses() passes a negative step by"],
  ["trajectory/app.js", "<td>${combo({value: n.concept, kinds: STEP_KINDS, action: 'node-concept', data: {i}, placeholder: 'Search a finding, diagnosis, medicine, gene or measurement'})}${comboCodes(n.concept, 3)}${alternativesEditor(def, n, i)}</td>", "same-both"],
  ["trajectory/app.js", "const byIdUi = nodeById(def), hasStop = id => id in byIdUi && stepKind(byIdUi[id]) === 'medicine';", "same-both"],
  ["trajectory/app.js", "const used = def.nodes.reduce((sum, x) => sum + (hasOr(x) ? stepConcepts(x).length : 0), 0)", "same-both"],
  ["trajectory/app.js", "+ def.edges.reduce((sum, x) => sum + (isAbsent(x) && hasOr(x) ? absenceConcepts(x).length : 0), 0);", "not-a-step"],
  ["trajectory/app.js", "const room = absenceConcepts(e).length < limit.perStep && used + (hasOr(e) ? 1 : 2) <= limit.total;", "not-a-step"],
  ["trajectory/app.js", "const options = hasOr(n) ? [['any', `any ${noun}`], ['first', `first ${noun}`], ['last', `last recorded ${noun}`]]", "guarded", "conditionEditor() sends a negative step to negativeEditor()"],
  ["trajectory/app.js", "const group = KIND_GROUP_KINDS[stepKind(n)];", "same-both"],
  ["trajectory/app.js", "if (!group || (isNegative(n) && !hasOr(n))) return '';  // W17: a documented absence names one event", "names-polarity"],
  ["trajectory/app.js", "const used = def.nodes.reduce((sum, x) => sum + (hasOr(x) ? stepConcepts(x).length : 0), 0);", "guarded", "alternativesEditor() shows \"or\" on a negative step only to remove alternatives analyse() refuses (NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED)"],
  ["trajectory/app.js", "const rows = (n.or || []).map((c, k) => `<div class=\"tj-or\"><span class=\"hint\">or</span> ${combo({value: c || null, kinds: group, action: 'node-or', data: {i, k}, placeholder: 'Search an alternative'})}${c ? comboCodes(c, 2) : ''}", "guarded", "alternativesEditor() shows \"or\" on a negative step only to remove alternatives analyse() refuses (NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED)"],
  ["trajectory/app.js", "const room = stepConcepts(n).length < limit.perStep && used + (hasOr(n) ? 1 : 2) <= limit.total;", "guarded", "alternativesEditor() shows \"or\" on a negative step only to remove alternatives analyse() refuses (NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED)"],
  ["trajectory/app.js", "return `${rows}<div class=\"actions\"><button class=\"btn small\" data-action=\"add-or\" data-i=\"${i}\" ${room && n.concept ? '' : 'disabled'}${room ? '' : ' title=\"The most alternatives this server allows\"'}>or…</button></div>`;", "guarded", "alternativesEditor() shows \"or\" on a negative step only to remove alternatives analyse() refuses (NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED)"],
  ["trajectory/app.js", "const kind = stepKind(n);", "same-both"],
  ["trajectory/app.js", "+ `<div class=\"hint\">${stepKind(n) === 'gene' ? 'A genetic result that states no relevant variant (or a benign or likely benign one) before any finding. ' : 'A letter that states the event is absent. '}${esc(NEGATIVE_HELP)}</div>`;", "negative-only", "negativeEditor(), reached only by a negative step"],
  ["trajectory/app.js", "const kind = stepKind(n);", "same-both"],
  ["trajectory/app.js", "const kind = stepKind(n);", "guarded", "conditionEditor() sends a negative step to negativeEditor()"],
  ["trajectory/app.js", "${field('param', n.param, 'aria-label=\"Value\"')} <span class=\"hint\">${relative(n.cond) ? 'times the mean of the one or two measurements before' : esc(MEASURE_UNIT[n.concept] || '')}</span>`;", "measure-only"],
  ["trajectory/app.js", "const sub = anchor ? 'each patient\\'s period' : n.concept ? KIND_LABEL[state.concepts[n.concept].kind] : 'no event yet';", "same-both"],
  ["trajectory/app.js", "const color = anchor ? '#174EA6' : {occurrence: '#174EA6', medicine: '#126B5D', gene: '#68449A', measure: '#C2410C'}[stepKind(n)] || '#8592A0';", "same-both"],
  ["trajectory/app.js", "const kind = stepKind(n);", "same-both"],
  ["trajectory/app.js", "if (previous && stepKind(previous) === kind) return {...previous, id, concept};", "same-both"],
  ["trajectory/app.js", "n.or = [...(n.or || []), null];", "guarded", "alternativesEditor() shows \"or\" on a negative step only to remove alternatives analyse() refuses (NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED)"],
  ["trajectory/app.js", "n.or = n.or.map((c, j) => j === k ? el.value : c);", "guarded", "alternativesEditor() shows \"or\" on a negative step only to remove alternatives analyse() refuses (NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED)"],
  ["trajectory/app.js", "n.or = n.or.filter((c, j) => j !== +el.dataset.k);", "guarded", "alternativesEditor() shows \"or\" on a negative step only to remove alternatives analyse() refuses (NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED)"],
  ["trajectory/app.js", "if (!n.or.length) delete n.or;", "guarded", "alternativesEditor() shows \"or\" on a negative step only to remove alternatives analyse() refuses (NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED)"],
  ["trajectory/app.js", "delete n.or; delete n.lasts; delete n.within;", "negative-only", "the polarity field handler, setting a step documented absent"],
  ["trajectory/store_request.js", "const storeConditioned = n => n.polarity !== 'absent' && (['measure', 'gene'].includes(stepKind(n)) || n.occ === 'count' || derivedOcc(n));", "names-polarity"],
  ["trajectory/store_request.js", "const storeStepConcepts = n => [n.concept, ...(n.or || [])];", "helper"],
  ["trajectory/store_request.js", "const storeHasOr = n => Array.isArray(n.or) && n.or.length > 0;", "helper"],
  ["trajectory/store_request.js", "const relativeCondition = (n, factor) => ({kind: n.cond, factor: storeDecimal(factor), unit: STORE_UNIT[n.concept],", "measure-only"],
  ["trajectory/store_request.js", "if (n.occ === 'count' || derivedOcc(n) || stepKind(n) === 'measure') throw new StoreRefusal('NEGATIVE_STEP_CONDITIONED', n.id);", "negative-only", "negativeRefusals(), over negative steps only"],
  ["trajectory/store_request.js", "const gene = negative.find(n => stepKind(n) === 'gene');", "negative-only", "negativeRefusals(), over negative steps only"],
  ["trajectory/store_request.js", "const kind = stepKind(n);", "guarded", "storeRefusals() skips a negative step (negativeRefusals() has refused or passed it)"],
  ["trajectory/store_request.js", "if (stepKind(n) !== 'measure' && n.occ !== 'count' && !derivedOcc(n)) throw new StoreRefusal('FREE_TEXT_CODED_ONLY_UNSUPPORTED', n.id);", "same-both"],
  ["trajectory/store_request.js", "const kind = stepKind(n);", "same-both"],
  ["trajectory/store_request.js", "const alts = [...new Set(storeStepConcepts(n).filter(Boolean))].sort();", "same-both"],
  ["trajectory/store_request.js", "return {id: n.id, concept: alts.length >= 2 ? alts : n.concept, ...(storeNegative(n) ? {polarity: 'absent'} : {}), occurrence, ...(duration ? {duration} : {})};", "names-polarity"],
  ["trajectory/store_request.js", "if (stepKind(n) === 'measure' && relative(n.cond)) {", "measure-only"],
  ["trajectory/store_request.js", "} else if (stepKind(n) === 'measure') {", "measure-only"],
  ["trajectory/store_request.js", "steps11[n.id] = {unit: STORE_UNIT[n.concept], [n.cond === 'above' ? 'ge' : 'le']: storeDecimal(n.param)};", "measure-only"],
  ["trajectory/store_request.js", "} else if (stepKind(n) === 'gene' && !storeNegative(n)) {", "names-polarity"],
  ["trajectory/store_request.js", "const parent = n => stepKind(n) === 'medicine' ? classesOf(n.concept).find(k => k !== 'antiseizure') : state.concepts[n.concept].parents[0];", "guarded", "a widening comes only from relaxOptions(), which skips a negative step"],
  ["trajectory/store_request.js", "const n = byId[x.step], kind = stepKind(n), what = x.id.split(':')[0];", "guarded", "a widening comes only from relaxOptions(), which skips a negative step"],
  ["trajectory/store_request.js", "condition: {unit: STORE_UNIT[n.concept], [n.cond === 'above' ? 'ge' : 'le']: storeDecimal(relaxedParam(n))}});", "measure-only"],
];

module.exports = {scan, digest, PIN, CLASSES};

if (require.main === module) {
  const sites = scan();
  if (process.argv.includes('--list')) {
    for (const s of sites) console.log(`${s.file}: ${s.text}`);
    console.log(`# ${sites.length} sites; sha256 ${digest(sites)}`);
    process.exit(0);
  }
  const key = (f, t) => `${f}\u0000${t}`;
  const pinned = new Map();
  for (const [file, text, cls, guard] of PIN) {
    assert.ok(CLASSES.includes(cls), `${file}: unknown class ${cls}`);
    assert.ok(!['guarded', 'negative-only'].includes(cls) || guard, `${file}: a ${cls} site names its guard: ${text}`);
    pinned.set(key(file, text), (pinned.get(key(file, text)) || 0) + 1);
  }
  const seen = new Map();
  for (const s of sites) seen.set(key(s.file, s.text), (seen.get(key(s.file, s.text)) || 0) + 1);
  const fresh = sites.filter(s => (seen.get(key(s.file, s.text)) || 0) > (pinned.get(key(s.file, s.text)) || 0));
  const gone = PIN.filter(([f, t]) => (pinned.get(key(f, t)) || 0) > (seen.get(key(f, t)) || 0));
  assert.deepStrictEqual(fresh.map(s => `${s.file}: ${s.text}`), [], 'new or changed step-concept sites: classify each in PIN');
  assert.deepStrictEqual(gone.map(([f, t]) => `${f}: ${t}`), [], 'pinned sites no longer present: re-pin');

  // The guards, on the page: a negative step's candidates are its negative items alone (no positive item, even of the same
  // concept); relaxOptions offers nothing for it; nodeText words it; a negative measurement is refused on the page and in the
  // translator by one code; the translator's per-step loop and gene entry pass a negative step by.
  const stub = {addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }};
  const ctx = vm.createContext({document: stub, addEventListener() {}, console, structuredClone,
                                DATA: fs.readFileSync(path.join(ROOT, 'data/synthetic-paediatric-rare.json'), 'utf8')});
  vm.runInContext(fs.readFileSync(path.join(ROOT, 'shared/core.js'), 'utf8') + '\n'
    + fs.readFileSync(path.join(ROOT, 'trajectory/app.js'), 'utf8').replace(/\nmain\(\);\s*$/, '\n') + '\n'
    + fs.readFileSync(path.join(ROOT, 'trajectory/store_request.js'), 'utf8') + `
    state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
    for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
    for (const p of state.data.patients) state.patients.set(p.patient_id, p);`, ctx);
  const got = vm.runInContext(`(() => {
    const neg = (concept, more = {}) => ({id: 'N', concept, polarity: 'absent', occ: 'any', ...more});
    const ages = {start: {kind: 'birth'}, end: {kind: 'age', amount: 2, unit: 'year'}};
    const def = (nodes, edges = []) => ({scope: 'any', window: ages, nodes, edges});
    let onlyNegative = true, some = 0;
    for (const pid of state.patients.keys()) {
      const view = evidenceFor(pid), win = {start: 0, end: view.lastContact};
      for (const c of ['dev_regression', 'hypomelanotic_macule', 'seizure', 'valproate', 'gene:SCN1A']) {
        const got = candidates(view, neg(c), new Set(), win);
        some += got.length;
        if (!got.every(x => x.item && x.item.negative)) onlyNegative = false;
      }
    }
    const refused = d => { try { storeRequest(d, 'present', ['C001']); return null; } catch (e) { return e.code || String(e); } };
    const weight = neg('weight', {cond: 'above', param: 10});
    const geneBody = storeRequest(def([neg('gene:SCN1A')]), 'present', ['C001']);
    return {onlyNegative, some,
      relax: relaxOptions(def([neg('febrile_seizure'), neg('valproate', {id: 'M'})])).length,
      text: nodeText(neg('dev_regression')), geneText: nodeText(neg('gene:SCN1A')),
      measurePage: analyse(def([weight])).errors.join(' '), measureStore: refused(def([weight])),
      geneRefusal: refused(def([neg('gene:SCN1A', {occ: 'first'})])), geneConditions: JSON.stringify(geneBody.conditions || null)};
  })()`, ctx);
  assert.ok(got.onlyNegative && got.some > 0, 'a negative step bound an item that is not a negative item');
  assert.equal(got.relax, 0, 'relaxOptions offers a widening of a negative step');
  assert.equal(got.text, 'developmental regression documented absent');
  assert.equal(got.geneText, 'no relevant SCN1A variant documented');
  assert.ok(got.measurePage.includes('(NEGATIVE_STEP_CONDITIONED)'), got.measurePage);
  assert.equal(got.measureStore, 'NEGATIVE_STEP_CONDITIONED');
  assert.equal(got.geneRefusal, null, 'a negative gene step with "first" is a plain step (no OCCURRENCE_ON_GENE_STEP)');
  assert.ok(!/gene/.test(got.geneConditions), `a negative gene step has no gene condition: ${got.geneConditions}`);
  const counts = Object.fromEntries(CLASSES.map(c => [c, PIN.filter(p => p[2] === c).length]));
  console.log(`test_polarity_sites: ${sites.length} sites, every one reviewed (${Object.entries(counts).map(([c, n]) => `${c} ${n}`).join(', ')}); `
              + `the guards hold on the page; sha256 ${digest(sites).slice(0, 16)}`);
}
