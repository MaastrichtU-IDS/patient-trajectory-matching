'use strict';
/* W18: the trajectory page's time on its own search (plan v2.1, §2), on hand-made patients.

   Each part pins one mechanism, and each check also runs with that mechanism's switch off (`TIME_FIX`, core.js) and must
   then see the old page's answer, so a check that passes either way is caught here:
   - A, readings (§2.2): bare years as the whole year of age; no expression as D30's range; whole days, "about a week
     ago" as E0's, and the clamp to D30's range.
   - B, joins and marks (§2.4): a mention never joins; a record two or more happenings meet stays apart and is marked
     possibly the same as each; a diary entry two seizures meet stands alone as no item; clusters.

     node demos/mockups/test_page_time.cjs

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
const withSwitch = (run, name, on, fn) => { run(`TIME_FIX.${name} = ${on}`); try { return fn(); } finally { run(`TIME_FIX.${name} = true`); } };
const near = (got, want, what) => assert.ok(Math.abs(got[0] - want[0]) < 1e-6 && Math.abs(got[1] - want[1]) < 1e-6,
                                           `${what}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);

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
  console.log('B joins and marks: ok');
}

console.log('test_page_time: ok');
