'use strict';
/* W18: the trajectory page's time on its own search (plan v2.1, §2), on hand-made patients.

   Each part pins one mechanism, and each check also runs with that mechanism's switch off (`TIME_FIX`, core.js) and must
   then see the old page's answer, so a check that passes either way is caught here:
   - A, readings (§2.2): bare years as the whole year of age; no expression as D30's range; whole days, "about a week
     ago" as E0's, and the clamp to D30's range.
   - B, joins and marks (§2.4): a mention never joins; a record two or more happenings meet stays apart and is marked
     possibly the same as each; a diary entry two seizures meet stands alone as no item; clusters.
   - C, order (§2.3): first/Nth over ranges as possible targets with a sure flag; Nth ranks count clusters; the envelope
     and where it may stand in for the targets.
   - D, windows (§2.5): an event-placed end as a range, the link between the ends, the cut at the last contact.
   - E, count runs (§2.6): sure only when within the span, distinct and inside the period; the run's latest time.
   - F, the cap (§2.3): exact only when every bound candidate is sure and no two bound items may be one happening.
   - H, T7-T9 (plan §13): a window whose Nth anchor may not exist caps; a capped engine answer falls back to the page's
     own search; withEnvelope counts possibly-same partners as shared.
   - I, T16-T18 and T20 (plan §13): a relaxed exact over an unsure anchor caps; readings floored to whole days; any
     other occurrence reads as first; marks and clusters per free-text setting (T24: plant coded_marks_lost); a course's mark
     range; the display hint.
   - G, the performance memos (T15): dayOf, windowRanges and candidates give what they would without a memo when the
     patient's birth date, the concept table, the free-text setting, a switch or a plant changes.
   Every plant (`TIME_PLANT`) is also set once and must change an answer here, except abs_tol_off (test_negatives_page T29).

     node demos/mockups/test_page_time.cjs

   `dupSureChecks()` (exported; requiring the file runs no part) gives dup_sure's two ruled checks for the defects run (T29).

   Hand-made synthetic patients only; reads no file but the page's code. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const here = __dirname;
const LAST = 1439 / 1440;

// The page (core.js and app.js) in a stub DOM, over a cohort given as an object.
function pageOver(cohort) {
  const stub = {addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }};
  const context = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, DATA: JSON.stringify(cohort)});
  const app = fs.readFileSync(path.join(here, 'trajectory/app.js'), 'utf8').replace(/\nmain\(\);\s*$/, '\n');
  vm.runInContext(fs.readFileSync(path.join(here, 'shared/core.js'), 'utf8') + '\n' + app + `
    state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
    for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
    for (const p of state.data.patients) state.patients.set(p.patient_id, p);
    state.freeText = 'present'; state.matcher = 'browser';`, context);
  return code => { const v = vm.runInContext(code, context); return v !== null && typeof v === 'object' ? JSON.parse(JSON.stringify(v)) : v; };
}

const CONCEPTS = {
  seizure: {kind: 'phenotype', label: 'Seizure', parents: [], classes: [], codings: [{system: 'ICD-10', code: 'R56.8'}]},
  febrile_seizure: {kind: 'phenotype', label: 'Febrile seizure', parents: ['seizure'], classes: [], codings: [{system: 'ICD-10', code: 'R56.0'}]},
  valproate: {kind: 'medication', label: 'Valproate', parents: [], classes: ['antiseizure'], codings: [{system: 'ATC', code: 'N03AG01'}]},
  antiseizure: {kind: 'drug_class', label: 'Antiseizure', parents: [], classes: [], codings: []},
};
const CODES = {seizure: ['ICD-10', 'R56.8'], febrile_seizure: ['ICD-10', 'R56.0'], valproate: ['ATC', 'N03AG01']};
const iso = (birth, day, time = '00:00') => new Date(Date.parse(birth + 'T00:00:00Z') + day * 86400000).toISOString().slice(0, 10) + 'T' + time;

function record(birth, id, concept, day, {kind = 'condition', source = 'ehr', to = day, precision = 'day'} = {}) {
  const [system, code] = CODES[concept];
  return {record_id: id, source, kind, coding: {system, code}, occurred: {earliest: iso(birth, day), latest: iso(birth, to, '23:59'), precision},
          recorded_at: iso(birth, to, '23:59'), available_at: iso(birth, to, '23:59')};
}
function letter(birth, id, day, mentions) {
  return {record_id: id, source: 'letters', kind: 'note', occurred: {earliest: iso(birth, day), latest: iso(birth, day, '23:59'), precision: 'day'},
          recorded_at: iso(birth, day, '12:00'), available_at: iso(birth, day, '12:00'), text: '',
          mentions: mentions.map(([concept, time_expression]) => ({concept, assertion: 'present', experiencer: 'patient',
                                                                    ...(time_expression ? {time_expression} : {})}))};
}
function patient(id, birth, records, lastContact = 4000) {
  return {patient_id: id, sex: 'F', birth_date: birth, records, quality: [], truth: {events: []},
          follow_up: {last_contact: iso(birth, lastContact), snapshot: iso(birth, lastContact)}};
}
const cohortOf = patients => ({concepts: CONCEPTS, patients});

// The time the page gives a patient's only letter's mention number `k`.
const mentionTime = (run, pid, k = 0) => run(`(() => {
  const p = state.patients.get(${JSON.stringify(pid)}), n = p.records.find(r => r.kind === 'note'); n.p = p;
  const t = textSpan({note: n, m: n.mentions[${k}]}, d => dayOf(p, d));
  return [t.e, t.l];
})()`);
const withPlant = (run, name, fn) => { run(`TIME_PLANT.name = ${JSON.stringify(name)}; state.evidence.clear()`);
  try { return fn(); } finally { run('TIME_PLANT.name = null; state.evidence.clear()'); } };
const ddmmyyyy = (birth, day) => iso(birth, day).slice(0, 10).split('-').reverse().join('-');
const withSwitch = (run, name, on, fn) => { run(`TIME_FIX.${name} = ${on}`); try { return fn(); } finally { run(`TIME_FIX.${name} = true`); } };
const near = (got, want, what) => assert.ok(Math.abs(got[0] - want[0]) < 1e-6 && Math.abs(got[1] - want[1]) < 1e-6,
                                           `${what}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);

/* Parts C to F share these: a step's candidates (with the order the page attaches), and a window by ages. */
const W10 = {start: {kind: 'birth'}, end: {kind: 'age', amount: 10, unit: 'year'}};
const cands = (run, pid, node, window = W10) => run(`(() => {
  state.evidence.clear(); const v = evidenceFor(${JSON.stringify(pid)});
  const w = windowRanges(v, {freeText: state.freeText, knownByIndex: false, window: ${JSON.stringify(window)}});
  const c = candidates(v, ${JSON.stringify(node)}, new Set(), w);
  return {list: c.map(x => ({recs: x.item ? x.item.recs.map(r => r.record_id) : [], mention: !!(x.item && x.item.mentions.length), e: x.e, l: x.l,
                             sure: x.sure !== false})), order: c.order || null};
})()`);
const statusOf = (run, pid, def) => run(`(() => { state.evidence.clear(); const d = ${JSON.stringify(def)};
  return matchPatient(${JSON.stringify(pid)}, d, analyse(d)).status; })()`);
CONCEPTS.dravet = {kind: 'diagnosis', label: 'Dravet syndrome', parents: [], classes: [], codings: [{system: 'ICD-10', code: 'G40.84'}]};
CODES.dravet = ['ICD-10', 'G40.84'];

/* dup_sure's ruled checks (T29), named for the W18 defects run (tools/w18_measure.py): Part F's cap on a marked pair and
   patient X end to end, each with every switch on (`clean`) and under the plant (`planted`). The pair is caught only when
   partF is {clean: true, planted: false} and patientX is {clean: 'possible', planted: 'exact'}. Requiring this file runs
   nothing else. */
function dupSureChecks() {
  const B = '2019-01-01';
  // Patient X: a day record and a month-wide record of one seizure are one item, timed by the day record [100, 101) over a
  // hull [90, 131); a letter dates a seizure to day 125, inside the hull only, so the two items may be one happening. The
  // edge holds for every time (24-26 days) and every candidate is sure: only the marks cap it.
  const run = pageOver(cohortOf([patient('X', B, [record(B, 'R1', 'seizure', 100), record(B, 'R2', 'seizure', 90, {to: 130, precision: 'month'}),
                                                  letter(B, 'L1', 400, [['seizure', ddmmyyyy(B, 125)]])])]));
  const pair = `(() => { const a = {id: 'a', sameAs: ['b']}, b = {id: 'b', sameAs: ['a']}; return new Map([['A', {item: a}], ['B', {item: b}]]); })()`;
  const cap = () => run(`capped(${pair})`);
  const gap = {window: W10, scope: 'any', nodes: [{id: 'A', concept: 'seizure', occ: 'any'}, {id: 'B', concept: 'seizure', occ: 'any'}],
               edges: [{from: 'A', to: 'B', rel: 'after', min: 1, max: 30, unit: 'day'}]};
  return {partF: {clean: cap(), planted: withPlant(run, 'dup_sure', cap)},
          patientX: {clean: statusOf(run, 'X', gap), planted: withPlant(run, 'dup_sure', () => statusOf(run, 'X', gap))}};
}
module.exports = {dupSureChecks};

if (require.main === module) {
/* Part A: readings. Birth 2019-01-01: the 3rd birthday is day 1096 (2020 is a leap year), the 4th day 1461. */
{
  const B = '2019-01-01';
  const run = pageOver(cohortOf([
    patient('Y', B, [letter(B, 'L1', 1612, [['seizure', 'at around 3 years'], ['seizure', null], ['seizure', 'at 5 days'],
                                            ['seizure', 'about a week ago'], ['seizure', 'at 6 months'], ['seizure', 'this week']])]),
    patient('P', B, [record(B, 'R0', 'seizure', -30, {kind: 'screening', to: -30}), letter(B, 'L1', 400, [['seizure', null]])]),
  ]));
  // Bare years: the whole year of age, hull of [365N, 365N + 364] and the calendar years N to N + 1 less a day.
  near(mentionTime(run, 'Y', 0), [1095, 1460 + LAST], 'at around 3 years: the whole year of age');
  near(withSwitch(run, 'years', false, () => mentionTime(run, 'Y', 0)), [1051, 1141 + LAST], 'years off: 3 years plus or minus 45 days');
  // No expression: D30's range, from birth (or an earlier record) to the letter's latest minute.
  near(mentionTime(run, 'Y', 1), [0, 1612 + LAST], 'no expression: birth to the letter');
  near(mentionTime(run, 'P', 0), [-30, 400 + LAST], 'no expression: from an earlier record');
  near(withSwitch(run, 'noexpr', false, () => mentionTime(run, 'Y', 1)), [1612 - 120, 1612 + LAST], 'noexpr off: 120 days before');
  // The clamp: "at 5 days" is 5 plus or minus 30 days, cut at birth; whole days end at 23:59.
  near(mentionTime(run, 'Y', 2), [0, 35 + LAST], 'at 5 days: cut at birth, whole days');
  near(withSwitch(run, 'clamp', false, () => mentionTime(run, 'Y', 2)), [-25, 35], 'clamp off: before birth, ends at 00:00');
  // "About a week ago": E0's [letter - 11, letter - 3], whole days; the old reading was [letter - 10, letter - 4].
  near(mentionTime(run, 'Y', 3), [1612 - 11, 1612 - 3 + LAST], 'about a week ago: as E0');
  near(withSwitch(run, 'clamp', false, () => mentionTime(run, 'Y', 3)), [1612 - 10, 1612 - 4], 'clamp off: the old week');
  // Other forms keep their reading, now in whole days; "this week" ends with the letter's day.
  near(mentionTime(run, 'Y', 4), [Math.round(6 * 30.44 - 30), Math.round(6 * 30.44 + 30) + LAST], 'at 6 months');
  near(mentionTime(run, 'Y', 5), [1612 - 7, 1612 + LAST], 'this week: to the letter\'s last minute');
  near(withSwitch(run, 'clamp', false, () => mentionTime(run, 'Y', 5)), [1612 - 7, 1612], 'clamp off: this week ends at 00:00');
  // A reading that misses D30's range falls back to it: "at 5 years" in a letter written at 400 days.
  const run2 = pageOver(cohortOf([patient('Q', B, [letter(B, 'L1', 400, [['seizure', 'at 5 years']])])]));
  near(mentionTime(run2, 'Q', 0), [0, 400 + LAST], 'a reading after its letter: D30\'s range');
  // Plants.
  near(withPlant(run, 'years_naive', () => mentionTime(run, 'Y', 0)), [1051, 1141 + LAST], 'plant years_naive');
  near(withPlant(run, 'noexpr_120', () => mentionTime(run, 'Y', 1)), [1612 - 120, 1612 + LAST], 'plant noexpr_120');
  near(withPlant(run, 'clamp_early', () => mentionTime(run, 'Y', 5)), [1612 - 7, 1612], 'plant clamp_early: cut at the letter\'s first minute');
  console.log('A readings: ok');
}

/* Part B: joins and possibly-same marks. */
{
  const B = '2019-01-01';
  const diary = (id, day) => ({record_id: id, source: 'diary', kind: 'diary_entry', occurred: {earliest: iso(B, day), latest: iso(B, day, '23:59'), precision: 'day'},
                               recorded_at: iso(B, day, '23:59'), available_at: iso(B, day, '23:59')});
  const run = pageOver(cohortOf([
    // M: a coded seizure on day 100 and a letter on day 200 naming a seizure with no time written.
    patient('M', B, [record(B, 'R1', 'seizure', 100), letter(B, 'L1', 200, [['seizure', null]])]),
    // T: two day-precise seizures (days 100, 110) and a month-precise febrile seizure over days 95-125 meeting both;
    // a diary entry on day 110 meets... only the second; one on day 100 only the first; plus a mention at 5 years (no meet).
    patient('T', B, [record(B, 'R1', 'seizure', 100), record(B, 'R2', 'seizure', 110),
                     record(B, 'R3', 'febrile_seizure', 95, {to: 125, precision: 'month'}), letter(B, 'L1', 2000, [['seizure', 'at 5 years']])]),
    // D: two seizures a day apart and a diary entry spanning both days.
    patient('D', B, [record(B, 'R1', 'seizure', 100), record(B, 'R2', 'seizure', 101),
                     {...diary('E1', 100), occurred: {earliest: iso(B, 100), latest: iso(B, 101, '23:59'), precision: 'approximate'}}]),
  ]));
  const view = pid => run(`(() => { state.evidence.clear(); const v = evidenceFor(${JSON.stringify(pid)});
    return v.items.map(i => ({id: i.id, recs: i.recs.map(r => r.record_id), ms: i.mentions.length, sameAs: i.sameAs, cluster: i.cluster})); })()`);
  const held = pid => run(`evidenceFor(${JSON.stringify(pid)}).items.flatMap(i => i.recs.map(r => r.record_id)).sort()`);
  // M: the mention is its own item, marked possibly the same as the seizure; with merge off it joins the seizure.
  let v = view('M');
  assert.equal(v.length, 2, 'M: the record and the mention are two items');
  assert.deepEqual(v.map(i => i.sameAs.length), [1, 1], 'M: each marked possibly the same as the other');
  assert.equal(v[0].cluster, v[1].cluster, 'M: one cluster');
  v = withSwitch(run, 'merge', false, () => view('M'));
  assert.equal(v.length, 1, 'merge off: the mention joins the seizure (D47)');
  // T: R3 meets both heads, so it stays apart, marked with both; the mention at 5 years meets nothing and is unmarked.
  v = view('T');
  const r3 = v.find(i => i.recs.includes('R3')), men = v.find(i => i.ms);
  assert.deepEqual(r3.recs, ['R3'], 'T: R3 stays its own item');
  assert.equal(r3.sameAs.length, 2, 'T: R3 possibly the same as each seizure');
  assert.deepEqual(men.sameAs, [], 'T: a mention that meets no compatible item is certainly its own event');
  assert.equal(v.filter(i => i.recs.length === 2).length, 0, 'T: no record joined another');
  v = withSwitch(run, 'merge', false, () => view('T'));
  assert.ok(v.some(i => i.recs.length === 2 && i.recs.includes('R3')), 'merge off: R3 joins the nearest seizure');
  // D: the diary entry meets both seizures: it stands alone as no item; merge off, it joins one.
  run('state.evidence.clear()');
  assert.deepEqual(held('D'), ['R1', 'R2'], 'D: the diary entry is held by no item');
  assert.deepEqual(withSwitch(run, 'merge', false, () => { run('state.evidence.clear()'); return held('D'); }), ['E1', 'R1', 'R2'], 'merge off: it joins');
  // dup off: no marks at all.
  v = withSwitch(run, 'dup', false, () => view('M'));
  assert.deepEqual(v.map(i => i.sameAs.length), [0, 0], 'dup off: no marks');
  run('state.evidence.clear()');
  assert.equal(withPlant(run, 'merge_nearest', () => view('T')).filter(i => i.recs.length === 2).length, 1, 'plant merge_nearest: R3 joins');
  assert.equal(withPlant(run, 'merge_single', () => view('M')).length, 1, 'plant merge_single: the mention joins its one target');
  console.log('B joins and marks: ok');
}



/* Part C: order. */
{
  const B = '2019-01-01';
  const run = pageOver(cohortOf([
    // O: a febrile seizure recorded over days 100-130 and a letter naming a seizure on day 110 (possibly the same one);
    // Dravet syndrome diagnosed on day 125.
    patient('O', B, [record(B, 'R1', 'febrile_seizure', 100, {to: 130, precision: 'month'}), letter(B, 'L1', 400, [['seizure', ddmmyyyy(B, 110)]]),
                     record(B, 'D1', 'dravet', 125)]),
    // N: a seizure on day 100, a letter naming a seizure that day, and a seizure on day 300.
    patient('N', B, [record(B, 'R1', 'seizure', 100), letter(B, 'L1', 400, [['seizure', ddmmyyyy(B, 100)]]), record(B, 'R2', 'seizure', 300)]),
    // S: two seizures, days 100 and 300, nothing else.
    patient('S', B, [record(B, 'R1', 'seizure', 100), record(B, 'R2', 'seizure', 300)]),
  ]));
  const first = {id: 'A', concept: 'seizure', occ: 'first'};
  // O: either could be first; neither is sure; the true first starts in [100, 110 + 23:59].
  let c = cands(run, 'O', first);
  assert.equal(c.list.length, 2, 'O: two possible first seizures');
  assert.ok(c.list.every(x => !x.sure), 'O: neither is sure');
  assert.deepEqual([c.order.sure, c.order.n], [false, 1]);
  near([c.order.envelope.e, c.order.envelope.l], [100, 110 + LAST], 'O: the envelope');
  for (const [what, fn] of [['order off', () => withSwitch(run, 'order', false, () => cands(run, 'O', first))],
                            ['plant order_certain', () => withPlant(run, 'order_certain', () => cands(run, 'O', first))]]) {
    c = fn();
    assert.deepEqual([c.list.length, c.list[0].recs, c.order], [1, ['R1'], null], `${what}: one first, taken as certain`);
  }
  // S: the first is certain.
  c = cands(run, 'S', first);
  assert.deepEqual([c.list.length, c.list[0].recs, c.list[0].sure, c.order.sure], [1, ['R1'], true, true], 'S: the first is sure');
  // N: the second seizure. R1 and the mention may be one event, so R2 may be the second; counting items would rule it out.
  const second = {id: 'A', concept: 'seizure', occ: 'nth', n: 2};
  c = cands(run, 'N', second);
  assert.ok(c.list.some(x => x.recs.includes('R2')), 'N: R2 may be the second seizure');
  assert.ok(c.list.every(x => !x.sure), 'N: no second is sure');
  near([c.order.envelope.e, c.order.envelope.l], [100, 300 + LAST], 'N: the second\'s envelope counts clusters');
  assert.ok(!withPlant(run, 'nth_items', () => cands(run, 'N', second)).list.some(x => x.recs.includes('R2')), 'plant nth_items: R2 ruled out');
  c = withPlant(run, 'nth_env_items', () => cands(run, 'N', second));
  near([c.order.envelope.e, c.order.envelope.l], [100, 100 + LAST], 'plant nth_env_items: the envelope counts items');
  // The envelope stands in for the targets only where no other step has any of them among its candidates.
  const stood = (extra) => run(`(() => { state.evidence.clear(); const v = evidenceFor('O');
    const w = windowRanges(v, {freeText: state.freeText, knownByIndex: false, window: ${JSON.stringify(W10)}});
    const a = candidates(v, ${JSON.stringify(first)}, new Set(), w), b = candidates(v, {id: 'B', concept: 'seizure', occ: 'any'}, new Set(), w);
    return withEnvelope(${extra ? '[a, b], [\'A\', \'B\']' : '[a], [\'A\']'})[0].map(x => !!x.envelope); })()`);
  assert.deepEqual(stood(false), [true], 'O alone: the envelope stands in');
  assert.deepEqual(stood(true), [false, false], 'O with a step sharing the items: the targets stay');
  assert.deepEqual(withPlant(run, 'envelope_unsafe', () => stood(true)), [true], 'plant envelope_unsafe: the envelope despite a shared item');
  // End to end: the first seizure, then Dravet syndrome. The true first starts by day 110 + 23:59, before day 125: exact.
  // The old pick (R1, days 100-130) left it possible.
  const def = {window: W10, scope: 'any', nodes: [first, {id: 'D', concept: 'dravet', occ: 'any'}], edges: [{from: 'A', to: 'D', rel: 'after', min: 0, max: null, unit: 'day'}]};
  assert.equal(statusOf(run, 'O', def), 'exact', 'O: exact over the envelope');
  assert.equal(withSwitch(run, 'order', false, () => statusOf(run, 'O', def)), 'possible', 'order off: the old pick');
  console.log('C order: ok');
}

/* Part D: windows placed by an event. */
{
  const B = '2019-01-01';
  const run = pageOver(cohortOf([
    patient('W', B, [record(B, 'R1', 'febrile_seizure', 100, {to: 130, precision: 'month'})]),
    patient('C', B, [record(B, 'R1', 'febrile_seizure', 100, {to: 130, precision: 'month'})], 400),
  ]));
  const at = (offset, unit = 'month') => ({kind: 'event', event: 'seizure', which: 'first', n: 1, offset, unit});
  const win = (pid, window) => run(`(() => { state.evidence.clear();
    return windowRanges(evidenceFor(${JSON.stringify(pid)}), {freeText: state.freeText, knownByIndex: false, window: ${JSON.stringify(window)}}); })()`);
  const year = run("toDays(12, 'month')"), half = run("toDays(6, 'month')"), nine = run("toDays(9, 'month')");
  let w = win('W', {start: at(0), end: {kind: 'span', amount: 12, unit: 'month'}});
  near([w.startLo, w.startHi], [100, 130 + LAST], 'W: the start over the seizure\'s range');
  near([w.endLo, w.endHi], [100 + year, 130 + LAST + year], 'W: the end a year later');
  assert.ok(Math.abs(w.link - year) < 1e-9, 'W: the ends linked by the span');
  for (const [what, fn] of [['window off', () => withSwitch(run, 'window', false, () => win('W', {start: at(0), end: {kind: 'span', amount: 12, unit: 'month'}}))],
                            ['plant window_point', () => withPlant(run, 'window_point', () => win('W', {start: at(0), end: {kind: 'span', amount: 12, unit: 'month'}}))]]) {
    w = fn();
    assert.equal(w.startHi - w.startLo, 0, `${what}: one time`);
  }
  // Two offsets of one event: linked by their difference, so the period is never empty.
  w = win('W', {start: at(0), end: at(6)});
  assert.ok(!w.reason && Math.abs(w.link - half) < 1e-9, 'W: linked by the offsets\' difference');
  assert.ok(withPlant(run, 'link_wrong', () => win('W', {start: at(0), end: at(6)})).reason, 'plant link_wrong: a wrong link empties the period');
  // The end is cut at the last contact (day 400): the answer holds over the periods that end by then.
  w = win('C', {start: at(0), end: {kind: 'span', amount: 9, unit: 'month'}});
  near([w.endLo, w.endHi], [100 + nine, 400], 'C: the end cut at the last contact');
  assert.ok(withPlant(run, 'cut_early', () => win('C', {start: at(0), end: {kind: 'span', amount: 9, unit: 'month'}})).reason, 'plant cut_early: cut too early, no period');
  console.log('D windows: ok');
}

/* Part E: count runs. */
{
  const B = '2019-01-01';
  const run = pageOver(cohortOf([
    // K: seizures on days 100 and 120, and a letter on day 400 naming a seizure with no time written.
    patient('K', B, [record(B, 'R1', 'seizure', 100), record(B, 'R2', 'seizure', 120), letter(B, 'L1', 400, [['seizure', null]])]),
    // K2: a seizure on day 100 and a febrile seizure recorded over days 110-140.
    patient('K2', B, [record(B, 'R1', 'seizure', 100), record(B, 'R2', 'febrile_seizure', 110, {to: 140, precision: 'month'})]),
    // K3: a febrile seizure over days 100-140 and a letter naming a seizure on day 110.
    patient('K3', B, [record(B, 'R1', 'febrile_seizure', 100, {to: 140, precision: 'month'}), letter(B, 'L1', 400, [['seizure', ddmmyyyy(B, 110)]])]),
    // KP: a febrile seizure over days 100-130 places the period (6 months from it); seizures on days 200 and 300.
    patient('KP', B, [record(B, 'R0', 'febrile_seizure', 100, {to: 130, precision: 'month'}), record(B, 'R1', 'seizure', 200), record(B, 'R2', 'seizure', 300)]),
  ]));
  const month = {id: 'A', concept: 'seizure', occ: 'count', n: 2, within: {amount: 1, unit: 'month'}};
  // K: the run with the mention may be one event and may be years apart: not sure. R1, R2: sure, reached on day 120.
  let c = cands(run, 'K', month);
  assert.deepEqual(c.list.map(x => x.sure), [false, true], 'K: the run with the mention is not sure; R1, R2 is');
  near([c.list[1].e, c.list[1].l], [120, 120 + LAST], 'K: reached at the run\'s latest time');
  assert.deepEqual(withSwitch(run, 'count', false, () => cands(run, 'K', month)).list.map(x => x.sure), [true, true], 'count off: every run sure');
  // K2: the gap may be 40 days: not sure.
  assert.deepEqual(cands(run, 'K2', month).list.map(x => x.sure), [false], 'K2: the gap may exceed a month');
  assert.deepEqual(withPlant(run, 'count_favourable', () => cands(run, 'K2', month)).list.map(x => x.sure), [true], 'plant count_favourable');
  // K3: the count is reached at the run's latest time, R1's end, not at its last item's.
  c = cands(run, 'K3', month);
  near([c.list[0].e, c.list[0].l], [110, 140 + LAST], 'K3: the run\'s latest time');
  c = withPlant(run, 'run_time_last', () => cands(run, 'K3', month));
  near([c.list[0].e, c.list[0].l], [110, 110 + LAST], 'plant run_time_last: the last item\'s time');
  // KP: every item that may lie in the period is in the pool; none is certainly inside it, so no run is sure.
  const period = {start: {kind: 'event', event: 'febrile_seizure', which: 'first', n: 1, offset: 0, unit: 'month'}, end: {kind: 'span', amount: 6, unit: 'month'}};
  const inPeriod = {id: 'A', concept: 'seizure', occ: 'count', n: 2, within: 'period'};
  c = cands(run, 'KP', inPeriod, period);
  assert.ok(c.list.length > 0 && c.list.every(x => !x.sure), 'KP: runs in the pool, none sure');
  assert.ok(withPlant(run, 'pool_partial', () => cands(run, 'KP', inPeriod, period)).list.some(x => x.sure), 'plant pool_partial: a run read as inside');
  console.log('E count runs: ok');
}

/* Part F: the cap. */
{
  const B = '2019-01-01';
  const run = pageOver(cohortOf([
    patient('O', B, [record(B, 'R1', 'febrile_seizure', 100, {to: 130, precision: 'month'}), letter(B, 'L1', 400, [['seizure', ddmmyyyy(B, 110)]]),
                     record(B, 'D1', 'dravet', 135)]),
  ]));
  const cap = bind => run(`capped(new Map(${bind}))`);
  const pair = `(() => { const a = {id: 'a', sameAs: ['b']}, b = {id: 'b', sameAs: ['a']}; return [['A', {item: a}], ['B', {item: b}]]; })()`;
  assert.equal(cap(`[['A', {sure: false, item: null}]]`), true, 'an unsure candidate caps');
  const dup = dupSureChecks();
  assert.equal(dup.partF.clean, true, 'two items that may be one happening cap');
  assert.equal(withSwitch(run, 'dup', false, () => cap(pair)), false, 'dup off: no cap');
  assert.equal(dup.partF.planted, false, 'plant dup_sure: no cap');
  // End to end: a second seizure step shares the first's items, so the envelope cannot stand in: the unsure first caps
  // the answer at possible (every placement puts the first before day 135, but the page does not claim it).
  const def = {window: W10, scope: 'any', nodes: [{id: 'A', concept: 'seizure', occ: 'first'}, {id: 'B', concept: 'seizure', occ: 'any'}, {id: 'D', concept: 'dravet', occ: 'any'}],
               edges: [{from: 'A', to: 'D', rel: 'after', min: 0, max: null, unit: 'day'}]};
  assert.equal(statusOf(run, 'O', def), 'possible', 'O: capped');
  // End to end, the marks' condition alone (T28, patient X in dupSureChecks).
  assert.equal(dup.patientX.clean, 'possible', 'X: the marks cap a binding whose times are certain');
  assert.equal(dup.patientX.planted, 'exact', 'plant dup_sure: the old exact on X');
  assert.equal(withPlant(run, 'order_certain', () => statusOf(run, 'O', def)), 'exact', 'plant order_certain: the old exact');
  console.log('F the cap: ok');
}

/* Part H: T7, T8, T9. */
{
  const B = '2019-01-01';
  const run = pageOver(cohortOf([
    // T: a seizure on day 100 and a letter naming a seizure that day (possibly the same one); Dravet syndrome on day 150.
    patient('T', B, [record(B, 'R1', 'seizure', 100), letter(B, 'L1', 400, [['seizure', ddmmyyyy(B, 100)]]), record(B, 'D1', 'dravet', 150)]),
    patient('O', B, [record(B, 'R1', 'febrile_seizure', 100, {to: 130, precision: 'month'}), letter(B, 'L1', 400, [['seizure', ddmmyyyy(B, 110)]]),
                     record(B, 'D1', 'dravet', 135)]),
  ]));
  // T7: "from the 2nd seizure for 12 months": one cluster of two items, so the 2nd seizure may not exist.
  const second = {start: {kind: 'event', event: 'seizure', which: 'nth', n: 2, offset: 0, unit: 'month'}, end: {kind: 'span', amount: 12, unit: 'month'}};
  const def = {window: second, scope: 'within', nodes: [{id: 'D', concept: 'dravet', occ: 'any'}], edges: []};
  const w = run(`(() => { state.evidence.clear(); return windowRanges(evidenceFor('T'), {freeText: state.freeText, knownByIndex: false, window: ${JSON.stringify(second)}}); })()`);
  assert.equal(w.sure, false, 'T7: the window carries the unsure anchor');
  assert.equal(statusOf(run, 'T', def), 'possible', 'T7: an exact over it is capped');
  assert.equal(withPlant(run, 'nth_anchor_sure', () => statusOf(run, 'T', def)), 'exact', 'plant nth_anchor_sure: the old exact');
  // T8: an engine answer whose binding the cap fires on: the page's own search answers, and says so.
  const defF = {window: W10, scope: 'any', nodes: [{id: 'A', concept: 'seizure', occ: 'first'}, {id: 'B', concept: 'seizure', occ: 'any'}, {id: 'D', concept: 'dravet', occ: 'any'}],
                edges: [{from: 'A', to: 'D', rel: 'after', min: 0, max: null, unit: 'day'}]};
  const viaEngine = run(`(() => { state.evidence.clear(); const d = ${JSON.stringify(defF)}; const req = engineRequest(d, ['O'], false);
    const ids = {}; for (const [key, c] of req.lookup) { const [pid, id] = key.split('/'); const step = id.split('#')[0];
      if (!(step in ids) && (step !== 'A' || c.sure === false)) ids[step] = id; }
    const r = fromEngine({patient_id: 'O', status: 'exact', binding: ids}, d, req);
    return {own: !!r.ownSearch, status: r.status}; })()`);
  assert.deepEqual(viaEngine, {own: true, status: 'possible'}, 'T8: a capped engine exact falls back to the own search');
  // T9: a target's possibly-same partner among another step's candidates counts as shared.
  const shared = run(`(() => { const o = {which: 'first', n: 1, sure: false, envelope: {e: 0, l: 1}};
    const a = [{e: 0, l: 0, point: true, item: {id: 'x', sameAs: ['y']}}, {e: 1, l: 1, point: true, item: {id: 'z', sameAs: []}}]; a.order = o;
    const b = [{e: 5, l: 5, point: true, item: {id: 'y', sameAs: ['x']}}];
    return [withEnvelope([a, b], ['A', 'B'])[0].length, withEnvelope([a, [{e: 5, l: 5, point: true, item: {id: 'w', sameAs: []}}]], ['A', 'B'])[0].length]; })()`);
  assert.deepEqual(shared, [2, 1], 'T9: a partner through sameAs keeps the targets; an unrelated item does not');
  console.log('H T7-T9: ok');
}

/* Part I: T16-T18, T20 (plan §13). */
{
  const B = '2019-01-01';
  const possibleLetter = (id, day, concept) => { const l = letter(B, id, day, [[concept]]); l.mentions[0].assertion = 'possible'; return l; };
  const order = (id, day) => ({...record(B, id, 'valproate', day, {kind: 'medication_order'}), status: 'active'});
  const run = pageOver(cohortOf([
    // K16: a seizure record and its twin mention (one cluster), Dravet syndrome on day 150.
    patient('T', B, [record(B, 'R1', 'seizure', 100), letter(B, 'L1', 400, [['seizure', ddmmyyyy(B, 100)]]), record(B, 'D1', 'dravet', 150)]),
    // Two distinct seizure records and a hedged mention with no time meeting both: one cluster under "Stated or hedged",
    // two under "Stated" (the mention is not read, so it links nothing).
    patient('S', B, [record(B, 'R1', 'seizure', 100), record(B, 'R2', 'seizure', 200), possibleLetter('L1', 400, 'seizure')]),
    // A month-wide seizure record both day records meet: its join is refused, and under "Coded records only" it stays
    // marked possibly the same as each.
    patient('F', B, [record(B, 'R1', 'seizure', 100), record(B, 'R2', 'seizure', 300), record(B, 'R3', 'seizure', 90, {to: 310, precision: 'month'})]),
    // A course opened by a dispensing on day 80 and ordered on day 100 (its search starts at the order); a letter names
    // valproate on day 85, which only the course's rule-5 range (from the dispensing) meets.
    patient('M', B, [record(B, 'P1', 'valproate', 80, {kind: 'dispensing', source: 'pharmacy'}), order('O1', 100),
                     letter(B, 'L1', 400, [['valproate', ddmmyyyy(B, 85)]])]),
  ]));
  // T16 / K16: a relaxed exact over a window whose 2nd seizure may not exist is capped as well.
  const second = {start: {kind: 'event', event: 'seizure', which: 'nth', n: 2, offset: 0, unit: 'month'}, end: {kind: 'span', amount: 12, unit: 'month'}};
  const relax = {window: second, scope: 'any', nodes: [{id: 'S', concept: 'seizure', occ: 'any'}, {id: 'D', concept: 'dravet', occ: 'any'}],
                 edges: [{from: 'S', to: 'D', rel: 'after', min: 0, max: 40, unit: 'day'}]};  // 50 days apart: 1.5 x 40 reaches it
  const relaxed = () => run(`(() => { state.evidence.clear(); const d = ${JSON.stringify(relax)}; const r = matchPatient('T', d, analyse(d));
    return [r.status, r.certainty || null]; })()`);
  assert.deepEqual(relaxed(), ['relaxed', 'possible'], 'T16: a relaxed exact over an unsure Nth anchor is possible');
  assert.deepEqual(withPlant(run, 'nth_anchor_sure', relaxed), ['relaxed', 'exact'], 'T16: plant nth_anchor_sure gives the old relaxed exact');
  // T17 (1): a letter written at 10:30 saying "this week": the reading starts at 00:00 of its first day.
  const p = run(`(() => { const p = state.patients.get('T'), n = {...p.records.find(r => r.kind === 'note'), p};
    n.occurred = {...n.occurred, earliest: n.occurred.earliest.slice(0, 11) + '10:30'};
    const t = textSpan({note: n, m: {concept: 'seizure', time_expression: 'this week'}}, d => dayOf(p, d)); return [t.e, t.l]; })()`);
  near(p, [393, 400 + LAST], 'T17 (1): whole days at both ends');
  assert.ok(withSwitch(run, 'clamp', false, () => run(`(() => { const p = state.patients.get('T'), n = {...p.records.find(r => r.kind === 'note'), p};
    n.occurred = {...n.occurred, earliest: n.occurred.earliest.slice(0, 11) + '10:30'};
    return textSpan({note: n, m: {concept: 'seizure', time_expression: 'this week'}}, d => dayOf(p, d)).e; })()`)) % 1 > 0, 'switch clamp off: the old unfloored start');
  // T17 (3): an occurrence other than first, last, nth and nth_last reads as first.
  const rangeOf = which => run(`(() => { state.evidence.clear(); const v = indexViewFor('F');
    return eventRange(v, {freeText: 'present', knownByIndex: false}, 'seizure', ${JSON.stringify(which)}, 3); })()`);
  assert.deepEqual(rangeOf('any'), rangeOf('first'), 'T17 (3): any other occurrence is the first');
  // T17 (3): clusters per free-text setting.
  const clusters = ft => run(`(() => { state.evidence.clear(); const v = evidenceFor('S');
    return searchable(v, {freeText: ${JSON.stringify(ft)}}).filter(i => i.recs.length).map(i => i.cluster); })()`);
  assert.equal(new Set(clusters('possible')).size, 1, 'T17 (3): linked through the hedged mention under "Stated or hedged"');
  assert.equal(new Set(clusters('present')).size, 2, 'T17 (3): distinct under "Stated", which does not read the mention');
  const nth2 = {window: W10, scope: 'any', nodes: [{id: 'A', concept: 'seizure', occ: 'nth', n: 2}], edges: []};
  const status2 = ft => run(`(() => { state.evidence.clear(); state.freeText = ${JSON.stringify(ft)}; const d = ${JSON.stringify(nth2)};
    const s = matchPatient('S', d, analyse(d)).status; state.freeText = 'present'; return s; })()`);
  assert.deepEqual([status2('present'), status2('possible')], ['exact', 'possible'], 'T17 (3): the 2nd seizure is sure under "Stated" only');
  const refusedOff = run(`(() => { state.evidence.clear(); const v = evidenceFor('F');
    return searchable(v, {freeText: 'off'}).find(i => i.recs.some(r => r.record_id === 'R3')).sameAs.length; })()`);
  assert.equal(refusedOff, 2, 'T17 (3): a refused join keeps its marks under "Coded records only"');
  // T24: so three seizures are not sure under "Coded records only" (the month-wide record may be either other); the plant
  // coded_marks_lost (the marks dropped there, as on 5e3f8b5) gives the unsound exact.
  const three = {window: W10, scope: 'any', nodes: [{id: 'A', concept: 'seizure', occ: 'count', n: 3, within: 'period'}], edges: []};
  const offStatus = () => run(`(() => { state.evidence.clear(); state.freeText = 'off'; const d = ${JSON.stringify(three)};
    const s = matchPatient('F', d, analyse(d)).status; state.freeText = 'present'; return s; })()`);
  assert.equal(offStatus(), 'possible', 'T24: three seizures are possible under "Coded records only"');
  assert.equal(withPlant(run, 'coded_marks_lost', offStatus), 'exact', 'plant coded_marks_lost: the old unsound exact');
  // T18: a course's mark range reaches back to its first dispensing.
  const marksM = () => run(`(() => { state.evidence.clear(); const v = evidenceFor('M');
    return v.items.filter(i => !i.recs.length).map(i => i.sameAs.length); })()`);
  assert.deepEqual(marksM(), [1], 'T18: the mention on day 85 may be the same as the course');
  // T20: the hint shows that one happening; matching never reads it.
  // The hint removed (sameHint replaced by one that finds nothing) against the page as it is.
  const hint = on => run(`(() => { const keep = sameHint; if (!${on}) sameHint = () => null; state.evidence.clear(); const v = evidenceFor('M'); const m = v.items.find(i => !i.recs.length);
    const j = sameHint(v, m), svg = timelineSVG('M', {width: 600, minDay: 0, maxDay: 500}), tip = timeTip(m, v); sameHint = keep;
    return [j ? j.display : null, svg.includes('same-hint'), tip.includes('may be the same as Valproate')]; })()`);
  assert.deepEqual(hint(true), ['Valproate', true, true], 'T20: the hint is shown');
  assert.deepEqual(hint(false), [null, false, false], 'T20: hint off shows none');
  const answers = on => run(`(() => { const keep = sameHint; if (!${on}) sameHint = () => null; const out = [];
    for (const pid of ['T', 'S', 'F', 'M']) for (const ft of ['off', 'present', 'possible']) for (const d of ${JSON.stringify([relax, nth2,
      {window: W10, scope: 'any', nodes: [{id: 'V', concept: 'valproate', occ: 'first'}, {id: 'A', concept: 'seizure', occ: 'any'}], edges: []}])}) {
      state.evidence.clear(); state.freeText = ft; const r = matchPatient(pid, d, analyse(d));
      out.push([r.status, r.certainty || null, r.best ? [...r.best.bind].map(([k, c]) => [k, c.item?.id, c.e, c.l]) : null]); }
    sameHint = keep; state.freeText = 'present'; return JSON.stringify(out); })()`);
  assert.equal(answers(false), answers(true), 'T20: answers identical with the hint on and off');
  console.log('I T16-T18, T20: ok');
}

/* Part G: the performance memos (T15). Each memo must give what a fresh computation gives. */
{
  const B = '2019-01-01';
  const run = pageOver(cohortOf([
    patient('G', B, [record(B, 'R1', 'febrile_seizure', 100, {to: 130, precision: 'month'}), letter(B, 'L1', 400, [['seizure', ddmmyyyy(B, 110)]])]),
  ]));
  // dayOf: a changed birth date is read again.
  assert.equal(run(`(() => { const p = state.patients.get('G'); const a = dayOf(p, '2019-01-11'); p.birth_date = '2019-01-02';
    const b = dayOf(p, '2019-01-11'); p.birth_date = '2019-01-01'; return [a, b, dayOf(p, '2019-01-11')].join(','); })()`), '10,9,10', 'dayOf after a birth date change');
  const at = {kind: 'event', event: 'seizure', which: 'first', n: 1, offset: 0, unit: 'month'};
  const W = {start: at, end: {kind: 'span', amount: 12, unit: 'month'}};
  const win = () => run(`(() => { const v = evidenceFor('G'); return windowRanges(v, {freeText: state.freeText, knownByIndex: false, window: ${JSON.stringify(W)}}); })()`);
  const first = {id: 'A', concept: 'seizure', occ: 'first'};
  const fresh = (what) => run(`(() => { const v = evidenceFor('G'); const w = windowRanges(v, {freeText: state.freeText, knownByIndex: false, window: ${JSON.stringify(W10)}});
    return JSON.stringify([${what === 'cands' ? `candidates(v, ${JSON.stringify(first)}, new Set(), w).map(c => [c.e, c.l, c.sure])` : 'null'}, buildCandidates(v, ${JSON.stringify(first)}, new Set(), w).map(c => [c.e, c.l, c.sure])]); })()`);
  run('state.evidence.clear(); state.indexViews.clear()');
  const w0 = win();
  // a switch or a plant changed without rebuilding the views: the memo follows it
  run('TIME_FIX.window = false'); const wOff = win(); run('TIME_FIX.window = true');
  assert.equal(wOff.startHi - wOff.startLo, 0, 'windowRanges memo: window off is one time');
  run("TIME_PLANT.name = 'window_point'"); const wPlant = win(); run('TIME_PLANT.name = null');
  assert.equal(wPlant.startHi - wPlant.startLo, 0, 'windowRanges memo: the plant applies');
  near([win().startLo, win().startHi], [w0.startLo, w0.startHi], 'windowRanges memo: back to the switch on');
  // the concept table replaced: the window is placed again (febrile seizure no longer a seizure: no first seizure at all)
  run(`(() => { state.__saved = state.concepts; state.concepts = JSON.parse(JSON.stringify(state.concepts)); state.concepts.febrile_seizure.parents = []; state.ancestry.clear(); })()`);
  const wNew = win();
  run('state.concepts = state.__saved; state.ancestry.clear()');
  assert.ok(wNew.startLo !== w0.startLo || wNew.reason, 'windowRanges memo: a new concept table places the window again');
  // candidates: memo against a fresh build, under each setting and with the order switch off
  for (const ft of ['present', 'possible', 'off']) {
    run(`state.freeText = ${JSON.stringify(ft)}`);
    const [memo, built] = JSON.parse(fresh('cands'));
    assert.deepEqual(memo, built, `candidates memo under ${ft}`);
    run('TIME_FIX.order = false');
    const [memo2, built2] = JSON.parse(fresh('cands'));
    run('TIME_FIX.order = true');
    assert.deepEqual(memo2, built2, `candidates memo under ${ft}, order off`);
  }
  run("state.freeText = 'present'");
  console.log('G memos: ok');
}

console.log('test_page_time: ok');
}
