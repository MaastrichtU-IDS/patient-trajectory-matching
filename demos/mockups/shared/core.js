'use strict';
/* Shared by every mockup page: the synthetic dataset, concepts, time, records grouped into
   events, the index window, the diary rise rule and the timeline renderer. Pages keep their
   own interface state in the same \`state\` object and set \`hooks.hidden\` if they hide
   anything from view. Records are grouped into events by a stated rule that reads none of the
   generator's truth (`reconcile`, rule reconcile_v2: D46 for index periods, D47 for the whole
   page); only the truth lens's display code reads it, to show what happened. */

const state = {data: null, concepts: null, codeIndex: new Map(), patients: new Map(), evidence: new Map(), ancestry: new Map(),
               indexViews: new Map()};
const hooks = {hidden: () => false};

async function loadData() {
  const response = await fetch(DATA_URL);
  if (!response.ok) throw new Error(`${DATA_URL}: HTTP ${response.status}`);
  state.data = await response.json();
  state.concepts = state.data.concepts;
  for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(`${coding.system}|${coding.code}`, cid);
  for (const p of state.data.patients) state.patients.set(p.patient_id, p);
}


const DATA_URL = '../data/synthetic-paediatric-rare.json';
const DAY_MS = 86400000;
const MONTH = 30.44;
const PRECISION = {minute: 0, day: 1, approximate: 2, month: 3};
const CATEGORY = {missing: 'Missing', incorrect: 'Incorrect', temporal: 'Timing', coding: 'Coding', free_text: 'Free text'};
const SOURCE_SHORT = {ehr: 'Hospital EHR', letters: 'Clinic letter', referral_nl: 'Referral letter (NL)',
  discharge_fr: 'Discharge summary (FR)', genetics: 'Genetics lab', pharmacy: 'Pharmacy', diary: 'Parent diary',
  registry: 'ERN registry', nbs: 'Newborn screening'};
const GROUP_LABEL = {dravet: 'Dravet syndrome', gefs_plus: 'GEFS+', febrile_only: 'Febrile seizures only',
  pcdh19: 'PCDH19 clustering epilepsy', cdkl5: 'CDKL5 deficiency disorder', tsc: 'Tuberous sclerosis complex',
  rett: 'Rett syndrome', sma: 'Spinal muscular atrophy'};
const LANES = [
  {key: 'phenotype', label: 'Seizures & findings'},
  {key: 'diagnosis', label: 'Diagnoses'},
  {key: 'tests', label: 'Tests & genetics'},
  {key: 'medication', label: 'Medication'},
  {key: 'frequency', label: 'Seizures / month', fixed: 48},
  {key: 'growth', label: 'Weight', fixed: 34},
  {key: 'letters', label: 'Letters', fixed: 24},
];
const COLOR = {phenotype: '#174EA6', diagnosis: '#172B3A', tests: '#68449A', medication: '#126B5D', letters: '#8592A0'};

const $ = (sel, root = document) => root.querySelector(sel);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const clone = value => JSON.parse(JSON.stringify(value));
const uniq = list => [...new Set(list)];
const min = list => list.length ? Math.min(...list) : null;
function push(map, key, value) { if (!map.has(key)) map.set(key, []); map.get(key).push(value); }

/* Concepts */

function ancestors(cid) {
  if (state.ancestry.has(cid)) return state.ancestry.get(cid);
  const out = new Set(), stack = [cid];
  while (stack.length) {
    const c = stack.pop();
    if (out.has(c)) continue;
    out.add(c);
    (state.concepts[c]?.parents || []).forEach(p => stack.push(p));
  }
  state.ancestry.set(cid, out);
  return out;
}
const isA = (cid, target) => !!cid && ancestors(cid).has(target);
const label = cid => state.concepts[cid]?.label || cid;
const conceptOf = coding => coding ? state.codeIndex.get(`${coding.system}|${coding.code}`) || null : null;
const mostSpecific = list => list.reduce((best, c) => (!best || ancestors(c).size > ancestors(best).size) ? c : best, null);
const classesOf = cid => state.concepts[cid]?.classes || [];
const codeText = c => c.code.startsWith(`${c.system}:`) ? c.code : `${c.system} ${c.code}`;
/* Time */

/* Days of age, fractional: a record written at 14:32 is 0.6 of a day after midnight, so
   hours and minutes keep their meaning when a window or gap is set in those units. */
// W18 performance: remembered per patient and text (the same value, computed once).
const DAYS = new WeakMap();
function dayOf(p, iso) {
  let memo = DAYS.get(p);
  if (!memo || memo.birth !== p.birth_date) { DAYS.set(p, memo = new Map()); memo.birth = p.birth_date; }
  let v = memo.get(iso);
  if (v === undefined) {
    const at = iso.length > 10 ? Date.parse(iso.slice(0, 16) + 'Z') : Date.parse(iso.slice(0, 10) + 'T00:00:00Z');
    v = (at - Date.parse(p.birth_date + 'T00:00:00Z')) / DAY_MS;
    memo.set(iso, v);
  }
  return v;
}

const UNITS = {second: [1 / 86400, 's'], minute: [1 / 1440, 'min'], hour: [1 / 24, 'h'], day: [1, 'd'], week: [7, 'wk'], month: [MONTH, 'mo'], year: [365.25, 'y']};
const toDays = (amount, unit) => (+amount || 0) * (UNITS[unit] || UNITS.day)[0];
const fromDays = (days, unit) => days / (UNITS[unit] || UNITS.day)[0];
const amountText = (amount, unit) => `${+amount} ${unit}${Math.abs(+amount) === 1 ? '' : 's'}`;
const unitShort = unit => (UNITS[unit] || UNITS.day)[1];
function unitSelect(value, attrs) {
  return `<select ${attrs} aria-label="Unit">${Object.keys(UNITS).map(u => `<option value="${u}" ${u === value ? 'selected' : ''}>${u}s</option>`).join('')}</select>`;
}
function ageText(d) {
  if (d == null || Number.isNaN(d)) return '—';
  if (d < 0) return 'before birth';
  if (d < 1) return `${Math.round(d * 24)} h`;
  if (d < 60) return `${Math.round(d)} d`;
  if (d < 730) return `${Math.round(d / MONTH)} mo`;
  let y = Math.floor(d / 365.25), m = Math.round((d - y * 365.25) / MONTH);
  if (m === 12) { y += 1; m = 0; }
  return m ? `${y} y ${m} mo` : `${y} y`;
}
function relText(d, anchor) {
  if (Math.abs(d) < 15) return anchor;
  return (d < 0 ? '−' : '+') + ageText(Math.abs(d));
}
const dateOf = iso => iso.slice(0, 10);

/* Evidence: records grouped into events, plus series and letters */

function span(r, day) {
  return {e: day(r.occurred.earliest), l: day(r.occurred.latest), precision: r.occurred.precision,
          as: r.occurred.as_written, source: r.source};
}

/* W18 (plan v2.1, §3): one switch per mechanism, all on. They exist for the W18 harness's attribution (a switch turned
   off brings back the page as it was for that mechanism) and its plants; the page never changes them. */
const TIME_FIX = {years: true, noexpr: true, clamp: true, order: true, window: true, merge: true, dup: true, count: true};
const TIME_PLANT = {name: null};  // harness only: the name of one planted defect (W18 plan §6.1), never set by the page
const LAST_MINUTE = 1439 / 1440;  // a day's last minute: a range that covers day d whole ends at d + 1439/1440

/* D30's range for a letter mention, the one the store gives a mention with no time expression: from birth, or the start of
   an earlier record (a prenatal scan), to the letter's latest time (patterns/synthetic_ingest.py, `earliest`). */
const FLOORS = new WeakMap();
function earliestDay(p) {
  if (!FLOORS.has(p)) FLOORS.set(p, Math.min(0, ...p.records.filter(r => r.occurred).map(r => dayOf(p, r.occurred.earliest))));
  return FLOORS.get(p);
}
// The calendar date `months` months after `iso` (YYYY-MM-DD), its day of the month clamped to the month's last
// (mention_time.add_months), as days of age.
function monthsAfter(p, months) {
  const [y0, m0, d0] = p.birth_date.slice(0, 10).split('-').map(Number);
  const k = m0 - 1 + months, y = y0 + Math.floor(k / 12), m = ((k % 12) + 12) % 12;
  const last = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
  return (Date.UTC(y, m, Math.min(d0, last)) - Date.parse(p.birth_date.slice(0, 10) + 'T00:00:00Z')) / DAY_MS;
}

/* A letter mention's time, read from the generator's time expression (D47). W18 (plan §2.2):
   - a bare "N years" (no months) is the whole year of age, as E0 reads it (patterns/mention_time.py, `at [around] N
     years`): the hull of days 365N to 365N + 364 and of the calendar years N to N + 1 less a day. The old reading, N years
     plus or minus 45 days, missed the generator's "N years" printed up to 365N + 364 (switch `years`);
   - a mention with no expression has D30's range, as in the store (switch `noexpr`; before, the 120 days before the letter);
   - every range covers whole days (its last day to 23:59, as records and E0 write them), "about a week ago" is E0's
     [letter - 11, letter - 3], and the range is clamped to D30's range, falling back to D30's range when it does not meet
     it, as the store's normaliser does (switch `clamp`). Every other form keeps its reading, which contains E0's. */
function textSpan(x, day) {
  const nd = day(x.note.occurred.earliest), t = x.m.time_expression || '';
  const out = (e, l) => ({e, l, precision: 'approximate', as: t || `before the letter of ${dateOf(x.note.occurred.earliest)}`,
                          source: x.note.source});
  const p = x.note.p, fix = TIME_FIX.clamp;
  const top = TIME_PLANT.name === 'clamp_early' ? nd : day(x.note.occurred.latest), floor = earliestDay(p);
  const d30 = () => out(floor, top);
  // Whole days (its first day from 00:00, its last to 23:59), clamped to D30's range (a range that misses it is D30's range).
  const fit = (e, l, extra = {}) => {
    if (!fix) return {...out(e, l), ...extra};
    const a = Math.max(Math.floor(e), floor), b = Math.min(l + LAST_MINUTE, top);  // T17 (1): whole days at both ends
    return a <= b ? {...out(a, b), ...extra} : d30();
  };
  let m;
  if (/this week/.test(t)) return fit(nd - 7, nd);
  if (/a week ago/.test(t)) return fix ? fit(nd - 11, Math.floor(day(x.note.occurred.latest)) - 3) : fit(nd - 10, nd - 4);
  if ((m = t.match(/about (\d+) weeks ago/))) return fit(nd - (+m[1] + 1) * 7, nd - Math.max(0, +m[1] - 1) * 7);
  if ((m = t.match(/(\d{2})-(\d{2})-(\d{4})/))) { const d = dayOf(p, `${m[3]}-${m[2]}-${m[1]}`); return fit(d, d, {precision: 'day'}); }
  if ((m = t.match(/(\d+) (days?|months?|years?)(?: (\d+) months?)?/))) {
    const n = +m[1], unit = m[2][0];
    if (unit === 'y' && m[3] === undefined && TIME_FIX.years && TIME_PLANT.name !== 'years_naive')
      return fit(Math.min(365 * n, monthsAfter(p, 12 * n)), Math.max(365 * n + 364, monthsAfter(p, 12 * (n + 1)) - 1));
    const d = unit === 'd' ? n : unit === 'm' ? n * MONTH : n * 365.25 + (+m[3] || 0) * MONTH;
    const spread = unit === 'y' ? 45 : 30;
    return fit(Math.round(d - spread), Math.round(d + spread));
  }
  if (TIME_FIX.noexpr && TIME_PLANT.name !== 'noexpr_120') return d30();
  return fit(nd - 120, nd);
}

function evidenceFor(pid) {
  if (state.evidence.has(pid)) return state.evidence.get(pid);
  const p = state.patients.get(pid);
  const day = iso => dayOf(p, iso);
  const lastContact = day(p.follow_up.last_contact);
  const {happenings, measured, notes} = reconcile(p);
  // Data-quality cases (injected and known by the generator, a declared shortcut) attach per record (D47): to each item,
  // series reading, letter and unplaced record that holds one of a case's records. A case's link to a true event is never read,
  // so a case on a letter stays with the letter, a case on a record the rule could not place stays with that record, and
  // only a case with no record at all (a measurement never taken) is unattached.
  const byRecord = new Map();
  for (const q of p.quality) q.record_ids.forEach(id => push(byRecord, id, q));
  const casesOf = recs => uniq(recs.flatMap(r => byRecord.get(r.record_id) || []));
  const items = [], series = {weight: [], height: [], head_circ: [], seizure_frequency: []};
  happenings.forEach((k, i) => {
    const id = `ix${i + 1}`, recs = k.recs, ms = k.ms;
    // A hedged mention written before anything was coded is an earlier, separate assertion ("possible Dravet syndrome;
    // genetics awaited"), not a copy of the later diagnosis: before the happening's first coded record.
    const firstCoded = min(recs.filter(r => r.coding && r.occurred).map(r => day(r.occurred.earliest)));
    const early = firstCoded == null ? [] : ms.filter(x => x.m.assertion === 'possible' && day(x.note.occurred.earliest) < firstCoded);
    if (early.length) {
      const provisional = makeItem(p, `${id}:provisional`, [], early, [], day, lastContact);
      if (provisional) { provisional.provisional = true; items.push(provisional); }
    }
    const item = makeItem(p, id, recs, ms.filter(x => !early.includes(x)), casesOf(recs), day, lastContact);
    if (item) {
      // W18 (T18): the happening's range as rule 5 reads it, which the possibly-same marks hull with the item's own range.
      item.happeningRange = k.range || null;
      if (item.coded) item.coded.happeningRange = item.happeningRange;
      items.push(item); k.item = item;
    }
  });
  // W18 (§2.4): each record whose join was refused, with each happening that met it (by item id).
  const refusedPairs = happenings.flatMap(k => k.item ? (k.refused || []).filter(h => h.item).map(h => [k.item.id, h.item.id]) : []);
  markSame(items, refusedPairs, lastContact);
  for (const r of measured) {
    const cid = conceptOf(r.coding);
    if (series[cid] && r.occurred) {
      series[cid].push({day: day(r.occurred.earliest), end: day(r.occurred.latest), value: r.value, unit: r.unit, record: r,
                        cases: casesOf([r])});
    }
  }
  const letters = notes.map(n => ({record: n, day: day(n.occurred.earliest), availableDay: day(n.available_at),
                                   cases: byRecord.get(n.record_id) || []}));
  // Records the rule could not place (D47 review, M1): held by no item, series reading or letter, such as a record
  // coded only in a local code no concept carries, or a diary entry that meets no seizure. They are listed, with their
  // cases, but are not events: no search or index period reads them.
  const held = new Set([...items.flatMap(i => i.recs), ...Object.values(series).flat().map(s => s.record), ...notes].map(r => r.record_id));
  const unplaced = p.records.filter(r => !held.has(r.record_id)).map(r => ({record: r, day: r.occurred ? day(r.occurred.earliest) : null,
                                                                           cases: casesOf([r])}));
  const attached = new Set([...items.flatMap(i => i.cases), ...Object.values(series).flat().flatMap(s => s.cases),
                            ...letters.flatMap(l => l.cases), ...unplaced.flatMap(u => u.cases)].map(q => q.case_id));
  Object.values(series).forEach(s => s.sort((a, b) => a.day - b.day));
  const view = {p, items, series, letters, unplaced, lastContact, snapshot: day(p.follow_up.snapshot), rule: 'reconcile_v2', refusedPairs,
                unattached: p.quality.filter(q => !attached.has(q.case_id)), byId: new Map(items.map(i => [i.id, i])),
                negatives: negativeItems(p, day)};
  state.evidence.set(pid, view);
  return view;
}

/* W18 (plan §2.4, switch dup): which items may be one happening. Two items are marked possibly the same when
   - one is a letter mention's own item (no record), their concepts are compatible, and their ranges meet; or
   - one is a coded finding's or gene record's item whose join was refused because two or more happenings met it
     (`reconcile`), and the other is one of those.
   Any other two items are distinct (D47 rule 1's trust in coded records). `sameAs` lists an item's marked partners, and
   `cluster` names its connected group (the first item of the group, in the view's order): a group may be fewer
   happenings than items, never more. The search caps what depends on two marked items being distinct (app.js).
   T17 (3): marks and clusters are formed per free-text setting, over the items that setting reads (`markedFor`); the
   view's own items carry those of "Stated or hedged", which reads every item. T18: an item's range for the marks is the
   hull of its range in the search (a course from its start's low end to its end's high end, or to the later of the last
   contact and its start's high end when ongoing) and its happening's range as rule 5 reads it (`reconcile`). */
function itemRange(i, lastContact) {
  const own = i.kind === 'medication' ? (i.med.start ? {e: i.med.start.e, l: i.med.end ? i.med.end.l : Math.max(lastContact, i.med.start.l)} : null)
    : i.time?.env || null;
  const h = i.happeningRange;
  if (!h) return own;
  if (!own) return {e: h.e, l: h.l};
  return {e: Math.min(own.e, h.e), l: Math.max(own.l, h.l)};
}
function markSame(items, refused, lastContact) {
  for (const i of items) { i.sameAs = []; i.cluster = i.id; }
  if (!TIME_FIX.dup) return;
  // W18 performance: each concept pair's compatibility is decided once per view (the same value; reset with every view).
  const memo = new Map();
  const compatible = (a, b) => {
    let row = memo.get(a);
    if (!row) memo.set(a, row = new Map());
    let v = row.get(b);
    if (v === undefined) row.set(b, v = !!a && !!b && (isA(a, b) || isA(b, a)));
    return v;
  };
  const pair = (a, b) => { if (a && b && a !== b && !a.sameAs.includes(b.id)) { a.sameAs.push(b.id); b.sameAs.push(a.id); } };
  const byId = new Map(items.map(i => [i.id, i]));
  for (const [a, b] of refused) pair(byId.get(a), byId.get(b));
  const ranges = new Map(items.map(i => [i, itemRange(i, lastContact)]));
  const meets = (a, b) => !!a && !!b && a.e <= b.l && a.l >= b.e;
  for (const m of items.filter(i => !i.recs.length && i.mentions.length))
    for (const j of items) if (j !== m && compatible(m.concept, j.concept) && meets(ranges.get(m), ranges.get(j))) pair(m, j);
  const parent = new Map(items.map(i => [i.id, i.id])), order = new Map(items.map((i, k) => [i.id, k]));
  const find = x => { while (parent.get(x) !== x) { parent.set(x, parent.get(parent.get(x))); x = parent.get(x); } return x; };
  for (const i of items) for (const j of i.sameAs) {
    const a = find(i.id), b = find(j);
    if (a !== b) { if (order.get(a) < order.get(b)) parent.set(b, a); else parent.set(a, b); }
  }
  for (const i of items) { i.sameAs.sort((a, b) => order.get(a) - order.get(b)); i.cluster = find(i.id); }
}

/* W17: documented absences, "X documented absent". A negative item is a statement, written at a known time, that a concept
   was absent (rule documented_v1, the store's patterns/store_negatives.py, written again here):
   - (L) a letter's mention asserted `absent` of the patient, of a concept that is not a gene, in a note that is performed
     and that no record supersedes, a point within the letter's own date range (never D30's range back from the letter);
   - (G) for a genetic result that no record supersedes, its reports (its own and those of every record it supersedes,
     followed through `supersedes`) in D38's order (recorded_at, then supersession order): each report classified no
     relevant variant, benign or likely benign before the first that is not (a finding, or unclassified) is one negative,
     a point at that report's recorded_at. A report after a finding is not a negative.
   Negative items live in `view.negatives`, apart from `view.items`: only a negative step reads them, so no positive step,
   index period, feature or "not recorded" constraint ever sees one. Their ids are the store's (`<source>/<record>#n<i>`,
   `<source>/<record>#g<k>`), so a store binding finds its item. Nothing here reads `truth`, `quality` or a truth link. */
const GENE_NEGATIVE = ['no relevant variant', 'benign', 'likely benign'];
// The converter's performed statuses (patterns/synthetic_ingest.py PERFORMED; a record with another status holds no event).
const PERFORMED_STATUS = [undefined, null, 'active', 'final', 'amended', 'stopped'];
function negativeItems(p, day) {
  const out = [];
  const superseded = new Set(p.records.filter(r => r.supersedes).map(r => `${r.source}/${r.supersedes}`));
  const bySource = new Map(p.records.map(r => [`${r.source}/${r.record_id}`, r]));
  for (const r of p.records) {
    if (r.kind !== 'note' || superseded.has(`${r.source}/${r.record_id}`) || !PERFORMED_STATUS.includes(r.status)) continue;
    const e = day(r.occurred.earliest), l = day(r.occurred.latest);
    (r.mentions || []).forEach((m, i) => {
      if (m.assertion !== 'absent' || m.experiencer !== 'patient' || !m.concept || m.concept.startsWith('gene:')) return;
      out.push({id: `${r.source}/${r.record_id}#n${i}`, negative: true, kind: 'mention', concept: m.concept, e, l,
                source: r.source, record_id: r.record_id, note: r, mention: m, as_written: r.occurred.as_written});
    });
  }
  for (const r of p.records) {
    if (r.kind !== 'genetic_result' || superseded.has(`${r.source}/${r.record_id}`) || !PERFORMED_STATUS.includes(r.status)) continue;
    const chain = [];
    for (let x = r, seen = new Set(); x && !seen.has(x); x = x.supersedes ? bySource.get(`${x.source}/${x.supersedes}`) : null) { seen.add(x); chain.push(x); }
    chain.reverse();   // oldest first, as the store's gene_reports
    const order = chain.map((x, k) => k).sort((a, b) => day(chain[a].recorded_at) - day(chain[b].recorded_at) || a - b);
    const concept = conceptOf(r.coding) || (r.attributes?.gene ? `gene:${r.attributes.gene}` : null);
    if (!concept) continue;
    for (const k of order) {
      const c = chain[k].attributes?.classification;
      if (!GENE_NEGATIVE.includes(c)) break;
      const t = day(chain[k].recorded_at);
      out.push({id: `${r.source}/${r.record_id}#g${k}`, negative: true, kind: 'genetic_result', concept, e: t, l: t,
                source: r.source, record_id: r.record_id, record: r, report: chain[k], classification: c,
                method: chain[k].attributes?.method || r.attributes?.method || null});   // the report's, else the result's (as the store's C7)
    }
  }
  return out;
}

/* An item, and (D53) the item as "Coded records only" searches it. A search under that setting reads no clinical note
   for any step, so it reads each item as its coded records alone make it: `buildItem` without the item's letter
   mentions, its kind, concept, label, times, course and gene from records only (`codedOf`). An item with no coded record
   is not searched under it. A medicine course whose only medication record is a stop has no coded start, so under
   "Coded records only" it is not usable for any step or index period (the store skips such a stop and counts it,
   patterns/synthetic_ingest.py). Readers: `usable` (so index periods and the patient-first page's features), the
   trajectory page's `candidates`, and the patient-first page's similarity weights (`icTable`) and comparison tooltip. The
   item keeps its mentions as the evidence it holds; the timeline and the inspectors still show the item as every record
   and mention make it. */
const CODED_FIELDS = ['kind', 'concept', 'textConcept', 'display', 'time', 'med', 'gene', 'procedure', 'freeTextOnly', 'possibleOnly',
                      'recordedDay', 'availableDay'];
function makeItem(p, id, recs, ms, cases, day, lastContact) {
  const item = buildItem(p, id, recs, ms, cases, day, lastContact);
  if (item && !item.freeTextOnly && ms.length) {
    const alone = buildItem(p, id, recs, [], cases, day, lastContact);
    item.coded = alone && {...item, ...Object.fromEntries(CODED_FIELDS.map(k => [k, alone[k]]))};
  }
  return item;
}
// The item a search reads under "Coded records only" (D53): null for an item with no coded record; the item itself when
// it holds no mention.
const codedOf = item => item.freeTextOnly ? null : item.mentions.length ? item.coded : item;
// The items a search reads under a free-text setting (D53): under "Coded records only" each as its coded records make it.
// W18 (T17 (3)): under "Coded records only" and "Stated", copies of those items carrying the setting's own possibly-same
// marks and clusters, formed over the items it reads (placed once per view, setting, switch state and concept table);
// "Stated or hedged" reads every item, with the view's marks.
const MARKED = new WeakMap();
function markedFor(view, setting) {
  let memo = MARKED.get(view);
  if (!memo || memo.concepts !== state.concepts) { MARKED.set(view, memo = new Map()); memo.concepts = state.concepts; }
  const key = JSON.stringify([setting, TIME_FIX, TIME_PLANT.name]);
  let out = memo.get(key);
  if (!out) {
    const read = setting === 'off' ? view.items.map(codedOf).filter(Boolean) : view.items.filter(i => admissible(i, {freeText: setting}));
    out = read.map(i => ({...i}));
    // plant `coded_marks_lost`: "Coded records only" reads items with no marks, as 5e3f8b5 did (T24).
    if (setting === 'off' && TIME_PLANT.name === 'coded_marks_lost') for (const i of out) { i.sameAs = []; i.cluster = i.id; }
    else markSame(out, view.refusedPairs || [], view.lastContact);
    memo.set(key, out);
  }
  return out;
}
const searchable = (view, q) => q.freeText === 'possible' ? view.items : markedFor(view, q.freeText === 'off' ? 'off' : 'present');

function buildItem(p, id, recs, ms, cases, day, lastContact) {
  const kinds = new Set(recs.map(r => r.kind));
  const structured = recs.filter(r => r.coding);
  const coded = uniq(structured.map(r => conceptOf(r.coding)).filter(Boolean));
  const texted = uniq(ms.map(x => x.m.concept));
  const all = uniq([...coded, ...texted]);
  const kindOf = c => state.concepts[c]?.kind;
  let kind = 'phenotype';
  if (['test_order', 'genetic_result', 'screening_result'].some(k => kinds.has(k)) || (!recs.length && all.some(c => c.startsWith('gene:')))) kind = 'genetic';
  else if (kinds.has('medication_order') || kinds.has('dispensing') || all.some(c => kindOf(c) === 'medication')) kind = 'medication';
  else if (kinds.has('procedure')) kind = 'procedure';
  else if (all.some(c => kindOf(c) === 'diagnosis')) kind = 'diagnosis';

  const item = {id, kind, recs, mentions: ms, cases, freeTextOnly: !structured.length,
                possibleOnly: !structured.length && ms.length > 0 && ms.every(x => x.m.assertion === 'possible'),
                codings: uniq(structured.map(r => JSON.stringify({...r.coding, source: r.source}))).map(s => JSON.parse(s)),
                recordedDay: min([...recs.map(r => day(r.recorded_at)), ...ms.map(x => day(x.note.recorded_at))]),
                availableDay: min([...recs.map(r => day(r.available_at)), ...ms.map(x => day(x.note.available_at))])};

  if (kind === 'genetic') {
    const order = recs.find(r => r.kind === 'test_order');
    const results = recs.filter(r => r.kind === 'genetic_result').sort((a, b) => a.recorded_at.localeCompare(b.recorded_at));
    const gene = results[0]?.attributes.gene || order?.attributes?.gene_requested || (texted.find(c => c.startsWith('gene:')) || '').slice(5);
    item.concept = `gene:${gene}`;
    item.gene = {gene, method: results[0]?.attributes.method || order?.label_as_recorded,
                 history: results.map(r => ({recorded: day(r.recorded_at), available: day(r.available_at), status: r.status,
                                              classification: r.attributes.classification, hgvs: r.attributes.hgvs}))};
    const base = order || results[0];
    item.time = timeOf(base ? [span(base, day)] : ms.map(x => textSpan(x, day)));
    item.display = `${gene} test`;
    return item;
  }
  if (kind === 'medication') {
    const cid = mostSpecific(all.filter(c => kindOf(c) === 'medication'));
    if (!cid) return null;
    const orders = recs.filter(r => r.kind === 'medication_order');
    const active = orders.find(r => r.status === 'active'), stop = orders.find(r => r.status === 'stopped');
    const disp = recs.filter(r => r.kind === 'dispensing').sort((a, b) => a.occurred.earliest.localeCompare(b.occurred.earliest));
    const start = active ? span(active, day) : disp.length ? {...span(disp[0], day), fromDispensing: true}
      : ms.length ? textSpan(ms[0], day) : null;
    let end = null, ongoing = false;
    if (stop) {
      // As the store ends an exposure, [max(stop earliest, order start), max(stop latest, that)] (D60): a stop attached to an
      // order whose day falls inside the stop's window does not end before the order starts.
      end = span(stop, day);
      if (active) { end.e = Math.max(end.e, start.e); end.l = Math.max(end.l, end.e); }
    }
    else if (disp.length) {
      const last = disp[disp.length - 1], runOut = day(last.occurred.earliest) + (last.attributes?.supply_days || 30);
      if (runOut + 45 < lastContact) end = {e: runOut, l: runOut + 45, precision: 'approximate', as: 'supply ran out', source: 'pharmacy'};
      else ongoing = true;
    } else ongoing = true;
    Object.assign(item, {concept: cid, display: label(cid), med: {start, end, ongoing, dispensings: disp.length},
                         time: timeOf(start ? [start] : [])});
    return item;
  }
  const pool = (coded.length ? coded : texted).filter(c => kindOf(c) === kind || (kind === 'procedure' && kindOf(c) === 'procedure'));
  item.concept = mostSpecific(pool);
  if (!item.concept) return null;
  item.textConcept = texted.find(c => c !== item.concept && isA(c, item.concept)) || null;
  item.display = label(item.textConcept || item.concept);
  const spans = recs.filter(r => r.occurred).map(r => span(r, day));
  item.time = timeOf(spans.length ? spans : ms.map(x => textSpan(x, day)));
  if (kind === 'procedure') {
    const proc = recs.find(r => r.kind === 'procedure');
    item.procedure = {result: proc?.text || null, status: proc?.status};
  }
  return item;
}

function timeOf(spans) {
  if (!spans.length) return {best: null, env: null, conflicting: false, spans};
  const best = [...spans].sort((a, b) => PRECISION[a.precision] - PRECISION[b.precision] || a.e - b.e)[0];
  const env = {e: Math.min(...spans.map(s => s.e)), l: Math.max(...spans.map(s => s.l))};
  const conflicting = spans.some(a => spans.some(b => a.l < b.e));
  return {best, env, conflicting, spans};
}

/* Records into happenings without the generator's truth: rule reconcile_v2 (v1 from D46, for index periods; since D47 the
   page's whole view, evidenceFor). It reads no link to a true event, no truth and no quality field:
   1. Coded findings, diagnoses and procedures (every record that is not a note, a measurement or diary summary, a
      medication record or a genetic record, with a code some concept carries), most precise first (precision, then
      earliest time, then record id): each joins the existing happening whose first record (its head) has a compatible
      concept (equal, or one a descendant of the other) and an occurred range that meets the record's, the nearest (by the
      midpoint of the happening's records' span against the record's; ties: the happening made first); otherwise it starts one. Records of one source may join.
   2. Uncoded seizure-diary entries (source diary, kind diary_entry), in order of earliest time and record id: each
      joins the nearest happening whose head is a seizure (the concept or a descendant) and whose range meets its own;
      otherwise it stands alone, as before (no item). Any other uncoded record stands alone.
   3. Medications, per medicine concept, in order of earliest time (an active order, then a dispensing, then a stop,
      then record id): an active order joins the open course if that course has no active order and the order starts
      by the course's reach, and otherwise opens a course; a dispensing joins the open course if it starts by the
      course's reach, and otherwise opens one; a stop joins and closes the open course (alone if none is open). A
      course's reach is its last dispensing plus that dispensing's supply (30 days if none is given) plus 45 days, the
      page's own run-out rule; a course of an order without dispensings stays open, its reach unbounded, and a stop
      closes the open course whatever its time. Both suit the generator's records; real data would need a bound (an
      order not dispensed for years is not one course) and a stop no earlier than its course's start.
      v2 (D60) keeps all of that, so which orders and dispensings form a course is v1's, and then re-pairs every stop with
      the store's own algorithm (a port of patterns/synthetic_ingest.py, convert_patient: orders and stops each sorted by
      earliest bound, latest bound, record id; each stop closes the latest still-unclosed order of the medicine whose
      earliest bound is no later than the stop's latest bound). A stop paired with an order joins that order's course, so
      the page's pairing of orders and stops equals the store's by construction; a stop the store skips (no such order)
      stays where v1 put it, unless that is a course with an active order: a course with an active order holds exactly the
      stop the store pairs with that order, or none, so any other stop v1 put there leaves it and stands alone. No order and
      no dispensing changes course. A course's range starts at its first order or
      dispensing, never earlier: a stop's earliest bound does not pull it back (the store's end, max(stop earliest,
      start)); a course of a stop alone starts at the stop.
   4. Genetic records (test orders, results, screening results) of one gene (attributes.gene or gene_requested), in
      order of earliest time and record id, join the nearest group of that gene whose head's range meets theirs.
   5. Letter mentions stated or hedged about the patient (every one; before D47 the page took those with a truth link),
      narrowest wording interval first (textSpan; then earliest, letter id, position): each joins the nearest
      happening of rules 1, 3 or 4 whose concept is compatible and whose range (its records' occurred span; a course
      to its last dispensing's supply, an order-only course to last contact) meets the interval; otherwise the nearest
      mention-only happening whose head mention has a compatible concept and an interval that meets; otherwise it
      starts one.
   6. Measured records (measurements, diary summaries) stand apart: evidenceFor makes each a series reading, and none
      is an item. evidenceFor makes each happening an item (makeItem), with the provisional split of early hedged
      mentions: those written before the happening's first coded record are a separate, provisional item. */
function reconcile(p) {
  const day = iso => dayOf(p, iso);
  const lastContact = day(p.follow_up.last_contact);
  const compatible = (a, b) => !!a && !!b && (isA(a, b) || isA(b, a));
  const meets = (a, b) => a.e <= b.l && a.l >= b.e;
  const mid = r => (r.e + r.l) / 2;
  const nearest = (list, x) => list.reduce((best, h) => !best || Math.abs(mid(h.range) - mid(x)) < Math.abs(mid(best.range) - mid(x)) ? h : best, null);
  // W18 (§2.4, switch merge): a record joins only the one happening that meets it. With two or more it stays apart (the
  // caller marks it possibly the same as each); D47's nearest of them is what the page did before.
  const joinOf = (met, x) => !TIME_FIX.merge || TIME_PLANT.name === 'merge_nearest' ? {h: nearest(met, x), refused: []}
    : met.length === 1 ? {h: met[0], refused: []} : {h: null, refused: met};
  const rangeOf = r => ({e: day(r.occurred.earliest), l: day(r.occurred.latest)});
  const byRecord = (a, b) => a.record_id < b.record_id ? -1 : a.record_id > b.record_id ? 1 : 0;
  const MEASURED = new Set(['measurement', 'diary_summary']), MEDICATION = new Set(['medication_order', 'dispensing']),
        GENETIC = new Set(['test_order', 'genetic_result', 'screening_result']);
  const happenings = [];  // {recs, ms, concept, range}
  const findings = [], diary = [], meds = new Map(), genetic = [], notes = [], measured = [];
  for (const r of p.records) {
    if (r.kind === 'note') notes.push(r);
    else if (MEASURED.has(r.kind)) measured.push(r);
    else if (!r.occurred) happenings.push({recs: [r], ms: [], concept: null, range: null});
    else if (MEDICATION.has(r.kind) && conceptOf(r.coding)) push(meds, conceptOf(r.coding), r);
    else if (GENETIC.has(r.kind)) genetic.push(r);
    else if (!MEDICATION.has(r.kind) && conceptOf(r.coding)) findings.push(r);
    else if (r.source === 'diary' && r.kind === 'diary_entry') diary.push(r);
    else happenings.push({recs: [r], ms: [], concept: null, range: null});
  }
  // 1. Coded findings, diagnoses and procedures.
  const coded = [];
  findings.sort((a, b) => PRECISION[a.occurred.precision] - PRECISION[b.occurred.precision] || day(a.occurred.earliest) - day(b.occurred.earliest) || byRecord(a, b));
  for (const r of findings) {
    const c = conceptOf(r.coding), range = rangeOf(r);
    const {h, refused} = joinOf(coded.filter(k => compatible(k.concept, c) && meets(k.head, range)), range);
    if (h) { h.recs.push(r); h.range = {e: Math.min(h.range.e, range.e), l: Math.max(h.range.l, range.l)}; }
    else coded.push({recs: [r], ms: [], concept: c, head: range, range: {...range}, refused});
  }
  // 2. Uncoded seizure-diary entries, in order of earliest time and record id.
  diary.sort((a, b) => day(a.occurred.earliest) - day(b.occurred.earliest) || byRecord(a, b));
  for (const r of diary) {
    const range = rangeOf(r);
    // W18: with two or more seizures meeting it, it stands alone as no item, as an unjoined entry does (§2.4, V14).
    const {h} = joinOf(coded.filter(k => isA(k.concept, 'seizure') && meets(k.head, range)), range);
    // It times the happening only if it is its most precise record, as in evidenceFor.
    if (h) { h.recs.push(r); h.range = {e: Math.min(h.range.e, range.e), l: Math.max(h.range.l, range.l)}; }
    else happenings.push({recs: [r], ms: [], concept: null, range: null});
  }
  // 3. Medication courses.
  const courses = [];
  const RANK = r => r.kind === 'dispensing' ? 1 : r.status === 'active' ? 0 : 2;
  for (const [c, recs] of meds) {
    recs.sort((a, b) => day(a.occurred.earliest) - day(b.occurred.earliest) || RANK(a) - RANK(b) || byRecord(a, b));
    let open = null;
    const reach = k => k.lastDisp ? day(k.lastDisp.occurred.earliest) + (k.lastDisp.attributes?.supply_days || 30) + 45 : Infinity;
    const start = r => { open = {recs: [r], ms: [], concept: c, ordered: r.kind === 'medication_order', lastDisp: r.kind === 'dispensing' ? r : null}; courses.push(open); };
    for (const r of recs) {
      const at = day(r.occurred.earliest);
      if (r.kind === 'dispensing') {
        if (open && at <= reach(open)) { open.recs.push(r); open.lastDisp = r; } else start(r);
      } else if (r.status === 'active') {
        if (open && !open.ordered && at <= reach(open)) { open.recs.push(r); open.ordered = true; } else start(r);
      } else if (open) { open.recs.push(r); open = null; }
      else { courses.push({recs: [r], ms: [], concept: c, closed: true}); }
    }
    // v2 (D60), after v1's pass: every stop is paired with an order by the store's own algorithm (a port of
    // patterns/synthetic_ingest.py, convert_patient, "each stop closes the latest still-open order"), and joins that order's course.
    const mine = courses.filter(k => k.concept === c), where = new Map();
    for (const k of mine) for (const r of k.recs) where.set(r, k);
    const byBounds = (a, b) => day(a.occurred.earliest) - day(b.occurred.earliest) || day(a.occurred.latest) - day(b.occurred.latest) || byRecord(a, b);
    const orders = recs.filter(r => r.kind === 'medication_order' && r.status === 'active').sort(byBounds);
    const stops = recs.filter(r => r.kind === 'medication_order' && r.status !== 'active').sort(byBounds);
    const closing = new Set(), pairedWith = new Map();
    for (const stop of stops) {
      const open = orders.filter(o => !closing.has(o) && day(o.occurred.earliest) <= day(stop.occurred.latest));
      const order = open[open.length - 1];
      if (!order) continue;  // the store skips this stop; it stays where v1 put it
      closing.add(order);
      pairedWith.set(order, stop);
      const to = where.get(order), from = where.get(stop);
      if (to === from) continue;
      from.recs.splice(from.recs.indexOf(stop), 1);
      to.recs.push(stop);
      where.set(stop, to);
      if (!from.recs.length) courses.splice(courses.indexOf(from), 1);
    }
    // A course with an active order holds exactly the stop the store pairs with that order, or none: any other stop v1 put
    // there (one the store skips, or gave to another order) leaves it and stands alone. A stop in a dispensing-only course stays.
    for (const k of courses.filter(k => k.concept === c)) {
      const order = k.recs.find(r => r.kind === 'medication_order' && r.status === 'active');
      if (!order) continue;
      for (const stop of k.recs.filter(r => r.kind === 'medication_order' && r.status !== 'active' && r !== pairedWith.get(order))) {
        k.recs.splice(k.recs.indexOf(stop), 1);
        courses.push({recs: [stop], ms: [], concept: c, closed: true});
      }
    }
  }
  for (const k of courses) {
    const spans = k.recs.map(rangeOf), disp = k.recs.filter(r => r.kind === 'dispensing');
    const supplied = disp.map(r => day(r.occurred.earliest) + (r.attributes?.supply_days || 30));
    const stopped = k.recs.some(r => r.kind === 'medication_order' && r.status !== 'active');
    const l = Math.max(...spans.map(s => s.l), ...supplied, !disp.length && !stopped ? lastContact : -Infinity);
    const starts = k.recs.filter(r => RANK(r) !== 2).map(r => rangeOf(r).e);  // v2: a stop's earliest bound does not pull the start back
    k.range = {e: Math.min(...(starts.length ? starts : spans.map(s => s.e))), l};
  }
  // 4. Genetic tests.
  const tests = [];
  const geneOf = r => r.attributes?.gene || r.attributes?.gene_requested || null;
  genetic.sort((a, b) => day(a.occurred.earliest) - day(b.occurred.earliest) || byRecord(a, b));
  for (const r of genetic) {
    const g = geneOf(r), range = rangeOf(r);
    const {h, refused} = g ? joinOf(tests.filter(k => k.gene === g && meets(k.head, range)), range) : {h: null, refused: []};
    if (h) { h.recs.push(r); h.range = {e: Math.min(h.range.e, range.e), l: Math.max(h.range.l, range.l)}; }
    else tests.push({recs: [r], ms: [], gene: g, concept: g ? `gene:${g}` : null, head: range, range: {...range}, refused});
  }
  // 5. Letter mentions.
  const mentions = [];
  for (const n of notes) {
    n.p = p;
    (n.mentions || []).forEach((m, i) => {
      if (m.experiencer === 'patient' && (m.assertion === 'present' || m.assertion === 'possible')) {
        const x = {note: n, m}, t = textSpan(x, day);
        mentions.push({x, i, range: {e: t.e, l: t.l}});
      }
    });
  }
  mentions.sort((a, b) => (a.range.l - a.range.e) - (b.range.l - b.range.e) || a.range.e - b.range.e
                          || byRecord(a.x.note, b.x.note) || a.i - b.i);
  const targets = [...coded, ...courses, ...tests].filter(k => k.concept), spoken = [];
  for (const y of mentions) {
    const c = y.x.m.concept;
    // W18 (§2.4, switch merge): a mention never joins another item; it is its own, marked possibly the same as every
    // compatible item it meets (evidenceFor). Overlap alone says nothing about identity.
    if (TIME_FIX.merge && TIME_PLANT.name !== 'merge_nearest') {
      const one = TIME_PLANT.name === 'merge_single' ? targets.filter(k => compatible(k.concept, c) && meets(k.range, y.range)) : [];
      if (one.length === 1) one[0].ms.push(y.x);
      else spoken.push({recs: [], ms: [y.x], concept: c, head: y.range, range: {...y.range}});
      continue;
    }
    const h = nearest(targets.filter(k => compatible(k.concept, c) && meets(k.range, y.range)), y.range);
    if (h) { h.ms.push(y.x); continue; }
    const s = nearest(spoken.filter(k => compatible(k.concept, c) && meets(k.head, y.range)), y.range);
    if (s) s.ms.push(y.x);
    else spoken.push({recs: [], ms: [y.x], concept: c, head: y.range, range: {...y.range}});
  }
  return {happenings: [...coded, ...courses, ...tests, ...spoken, ...happenings], measured, notes};
}

// The index view (D46) is the page's view since D47: index periods are placed over the same items the page searches.
function indexViewFor(pid) {
  if (state.indexViews.has(pid)) return state.indexViews.get(pid);
  const view = evidenceFor(pid);
  state.indexViews.set(pid, view);
  return view;
}

function truthItems(pid) {
  const p = state.patients.get(pid), view = evidenceFor(pid);
  const lane = {phenotype: 'phenotype', diagnosis: 'diagnosis', genetic: 'tests', procedure: 'tests', medication: 'medication'};
  // The truth lens's display code is the only code that reads the generator's truth (D47): to show what happened, and
  // which recorded events hold each true event's records or mentions (every one, if the rule split it). It builds no event.
  const holders = id => view.items.filter(i => i.recs.some(r => r.truth_event_id === id) || i.mentions.some(x => x.m.truth_event_id === id));
  return p.truth.events.filter(e => lane[e.kind]).map(e => ({
    id: e.event_id, truth: e, kind: e.kind, concept: e.concept, lane: lane[e.kind],
    display: e.kind === 'genetic' ? `${e.gene} test` : label(e.concept), recorded: holders(e.event_id),
    day: e.day, end: e.end_day ?? null,
  }));
}

/* Index, availability and features */

const conceptFor = (item, q) => q.freeText !== 'off' && item.textConcept ? item.textConcept : item.concept;

function admissible(item, q) {
  if (item.freeTextOnly && q.freeText === 'off') return false;
  if (item.possibleOnly && q.freeText !== 'possible') return false;
  return true;
}

function knownResult(item, end, q) {
  const known = item.gene.history.filter(h => (q.knownByIndex ? h.available : h.recorded) <= end);
  return known.length ? known[known.length - 1] : null;
}

/* The index window. Findings count if they occurred inside it; diagnoses and genetic
   results are states, so they count if established by its end; medicines count if taken
   at any time during it. With knownByIndex, nothing counts that was not available by the end. */
function usable(view, q, win) {
  return searchable(view, q).filter(i => {
    if (!i.concept) return false;
    if (i.kind === 'genetic') return !!knownResult(i, win.end, q);
    if (q.knownByIndex && i.availableDay > win.end) return false;
    if (i.kind === 'medication') {
      const m = i.med;
      return !!m.start && m.start.e <= win.end && (m.ongoing || !m.end || m.end.l >= win.start);
    }
    const at = i.time.best?.e;
    if (at == null || at > win.end) return false;
    return i.kind === 'diagnosis' || at >= win.start;
  });
}

/* Index events are any concept, matched with its narrower concepts, at its first occurrence;
   two pseudo-concepts stand for any diagnosis and any genetic result. */
const SPECIAL = {'@any_diagnosis': 'any diagnosis', '@any_genetic': 'any genetic result'};
const eventLabel = id => SPECIAL[id] || label(id).toLowerCase();

/* Which occurrence: a variable, not a fixed "first". Occurrences are reconciled events, so a
   seizure entered twice by two sources counts once. "Last" means last recorded, and moves
   as follow-up grows. */
const OCCURRENCES = {first: 'first', last: 'last', nth: 'Nth', nth_last: 'Nth from last'};
const ordinal = n => `${n}${[11, 12, 13].includes(n % 100) ? 'th' : ({1: 'st', 2: 'nd', 3: 'rd'})[n % 10] || 'th'}`;
function occurrenceText(which, n) {
  n = Math.max(1, +n || 1);
  if (which === 'nth') return n === 1 ? 'first' : ordinal(n);
  if (which === 'nth_last') return n === 1 ? 'last recorded' : `${ordinal(n)}-to-last recorded`;
  return which === 'last' ? 'last recorded' : which === 'any' ? 'any' : 'first';
}
function pickOccurrence(sorted, which, n) {
  n = Math.max(1, +n || 1);
  if (which === 'first') return sorted.slice(0, 1);
  if (which === 'last') return sorted.slice(-1);
  if (which === 'nth') return sorted.slice(n - 1, n);
  if (which === 'nth_last') return sorted.length >= n ? [sorted[sorted.length - n]] : [];
  return sorted;
}

function eventTimes(view, q, id) {
  const items = usable(view, {...q, knownByIndex: false}, {start: -Infinity, end: Infinity});
  let times;
  if (id === '@any_diagnosis') times = items.filter(i => i.kind === 'diagnosis').map(i => i.time.best.e);
  else if (id === '@any_genetic') times = items.filter(i => i.kind === 'genetic' && i.gene.history.length).map(i => i.gene.history[0].recorded);
  else {
    const kind = state.concepts[id]?.kind;
    if (kind === 'medication' || kind === 'drug_class') times = items.filter(i => i.kind === 'medication' && (i.concept === id || classesOf(i.concept).includes(id))).map(i => i.med.start.e);
    else if (kind === 'gene') times = items.filter(i => i.kind === 'genetic' && i.concept === id && i.gene.history.length).map(i => i.gene.history[0].recorded);
    else times = items.filter(i => (i.kind === 'phenotype' || i.kind === 'diagnosis') && isA(conceptFor(i, q), id)).map(i => i.time.best.e);
  }
  return times.sort((a, b) => a - b);
}

/* W18 (plan §2.3, §2.5): order under uncertain times. `spans` are [{e, l, cluster}] (a start range and the item's
   possibly-same cluster, §2.4); `which` is first, last, nth or nth_last. Ranks count events, not items: two items of one
   cluster may be one event. */
const forwardOf = which => which === 'first' || which === 'nth';
const rankOf = (which, n) => which === 'first' || which === 'last' ? 1 : Math.max(1, +n || 1);
// The range the true Nth (from the start, or from the end) event's start can take, or null with fewer than N clusters
// (the events may be fewer than N). From the start: [the Nth least e over items, the Nth least over clusters of each
// cluster's least l]; from the end, the mirror image. N events have N distinct items, each starting no later than its
// event (the low end); each cluster holds an event no later than its least l (the high end).
function orderEnvelope(spans, which, n) {
  const k = rankOf(which, n), fwd = forwardOf(which);
  const clusters = new Map();
  for (const x of spans) {
    const c = clusters.get(x.cluster);
    clusters.set(x.cluster, c ? {e: Math.max(c.e, x.e), l: Math.min(c.l, x.l)} : {e: x.e, l: x.l});
  }
  if (spans.length < k || clusters.size < k) return null;
  const byItems = TIME_PLANT.name === 'nth_env_items';
  if (fwd) {
    const es = spans.map(x => x.e).sort((a, b) => a - b);
    const ls = (byItems ? spans : [...clusters.values()]).map(x => x.l).sort((a, b) => a - b);
    return {e: es[k - 1], l: ls[k - 1]};
  }
  const ls = spans.map(x => x.l).sort((a, b) => b - a);
  const es = (byItems ? spans : [...clusters.values()]).map(x => x.e).sort((a, b) => b - a);
  return {e: es[k - 1], l: ls[k - 1]};
}

// Each usable item of an index event's concept as a start range and cluster (the order eventTimes reads).
function eventSpans(view, q, id) {
  const items = usable(view, {...q, knownByIndex: false}, {start: -Infinity, end: Infinity});
  const of = (i, e, l) => ({e, l, cluster: i.cluster ?? i.id, item: i});
  const gene = i => of(i, i.gene.history[0].recorded, i.gene.history[0].recorded);
  if (id === '@any_diagnosis') return items.filter(i => i.kind === 'diagnosis').map(i => of(i, i.time.best.e, i.time.best.l));
  if (id === '@any_genetic') return items.filter(i => i.kind === 'genetic' && i.gene.history.length).map(gene);
  const kind = state.concepts[id]?.kind;
  if (kind === 'medication' || kind === 'drug_class')
    return items.filter(i => i.kind === 'medication' && (i.concept === id || classesOf(i.concept).includes(id))).map(i => of(i, i.med.start.e, i.med.start.l));
  if (kind === 'gene') return items.filter(i => i.kind === 'genetic' && i.concept === id && i.gene.history.length).map(gene);
  return items.filter(i => (i.kind === 'phenotype' || i.kind === 'diagnosis') && isA(conceptFor(i, q), id)).map(i => of(i, i.time.best.e, i.time.best.l));
}

// The range an index event's start can take (D52's order-statistic range, index_hull.py), or null when none is recorded.
// With fewer than N clusters the Nth event may not exist; if it does, it starts no earlier than the Nth least e (from the
// end: no later than the Nth greatest l) and within the items' hull. Switch `window` off (or the plant `window_point`):
// one time, as eventDay gives it.
const occurrenceRead = which => Object.hasOwn(OCCURRENCES, which) ? which : 'first';  // T17 (3): any other reads as first, as eventDay does
function eventRange(view, q, id, which = 'first', n = 1) {
  which = occurrenceRead(which);
  const spans = eventSpans(view, q, id), k = rankOf(which, n);
  if (spans.length < k) return null;
  if (!TIME_FIX.window || TIME_PLANT.name === 'window_point') { const d = eventDay(view, q, id, which, n); return {e: d, l: d}; }
  const env = orderEnvelope(spans, which, n);
  if (env) return env;
  // W18 (T7): fewer than N clusters, so the Nth event may not exist: the range is marked unsure, and a window it places
  // caps every exact over it (plant `nth_anchor_sure` drops the mark).
  const unsure = TIME_PLANT.name === 'nth_anchor_sure' ? {} : {sure: false};
  return forwardOf(which) ? {e: spans.map(x => x.e).sort((a, b) => a - b)[k - 1], l: Math.max(...spans.map(x => x.l)), ...unsure}
    : {e: Math.min(...spans.map(x => x.e)), l: spans.map(x => x.l).sort((a, b) => b - a)[k - 1], ...unsure};
}

function eventDay(view, q, id, which = 'first', n = 1) {
  return pickOccurrence(eventTimes(view, q, id), which, n)[0] ?? null;
}

/* Resolve a patient's window. Returns {start, end} in days of age, or {reason} when it cannot be placed. An event bound
   is placed over the index view (D46: grouped by the rule of `reconcile`, v1 then, v2 since D60, without the generator's truth), whatever view the
   caller holds; only its patient and last contact are read from `view`. */
function windowFor(view, q) {
  const resolve = (b, which) => {
    if (b.kind === 'birth') return {day: 0};
    if (b.kind === 'age') return {day: toDays(b.amount, b.unit)};
    if (b.kind === 'date') return {day: dayOf(view.p, b.date)};
    if (b.kind === 'event') {
      const d = eventDay(indexViewFor(view.p.patient_id), q, b.event, b.which, b.n);
      return d == null ? {reason: `no ${occurrenceText(b.which, b.n)} ${eventLabel(b.event)} recorded, so the window cannot ${which}`} : {day: d + toDays(b.offset, b.unit)};
    }
    return null;
  };
  const {start: s, end: e} = q.window;
  let start = s.kind === 'span' ? null : resolve(s, 'start');
  let end = e.kind === 'span' ? null : resolve(e, 'end');
  if (start?.reason) return start;
  if (end?.reason) return end;
  if (s.kind === 'span') start = {day: end.day - toDays(s.amount, s.unit)};
  if (e.kind === 'span') end = {day: start.day + toDays(e.amount, e.unit)};
  if (end.day < 0) return {reason: 'born after the window ends'};
  if (end.day <= start.day) return {reason: 'the window ends before it starts'};
  if (end.day > view.lastContact) return {reason: `not followed to the end of the window (last contact at ${ageText(view.lastContact)})`};
  return {start: Math.max(0, start.day), end: end.day};
}

/* W18 (plan §2.5): the window as the trajectory page's own search reads it: each end a range over every time its records
   allow, {start, end} at their low ends (as windowFor places them, for display), startLo/startHi/endLo/endHi, and `link`,
   the exact difference END - START when both ends are placed by one time (a span, or one event's two offsets), else null.
   END is cut at the last contact: the answer holds over the periods that end by then (D52's semantics). A patient is
   excluded only when no placement is possible. Switch `window` off: windowFor's one placement. */
// W18 performance: a patient's window ranges are placed once per index view, window, setting, switch state and concept table
// (the same object each time; nothing changes a window after it is placed).
const WINDOW_MEMO = new WeakMap();
function windowRanges(view, q) {
  const iv = indexViewFor(view.p.patient_id);
  let memo = WINDOW_MEMO.get(iv);
  if (!memo || memo.concepts !== state.concepts) { WINDOW_MEMO.set(iv, memo = new Map()); memo.concepts = state.concepts; }
  const key = JSON.stringify([q.window, q.freeText, !!q.knownByIndex, view.lastContact, TIME_FIX, TIME_PLANT.name]);
  let w = memo.get(key);
  if (w === undefined) memo.set(key, w = placeWindowRanges(view, q));
  return w;
}
function placeWindowRanges(view, q) {
  const one = windowFor(view, q);
  const point = () => one.reason ? one : {...one, startLo: one.start, startHi: one.start, endLo: one.end, endHi: one.end, link: null};
  // Only an event places an end over a range; a window by birth, ages, dates and spans is windowFor's one placement.
  if (!TIME_FIX.window || (q.window.start.kind !== 'event' && q.window.end.kind !== 'event')) return point();
  const resolve = (b, which) => {
    if (b.kind === 'birth') return {lo: 0, hi: 0};
    if (b.kind === 'age') { const d = toDays(b.amount, b.unit); return {lo: d, hi: d}; }
    if (b.kind === 'date') { const d = dayOf(view.p, b.date); return {lo: d, hi: d}; }
    if (b.kind === 'event') {
      const r = eventRange(indexViewFor(view.p.patient_id), q, b.event, b.which, b.n);
      if (!r) return {reason: `no ${occurrenceText(b.which, b.n)} ${eventLabel(b.event)} recorded, so the window cannot ${which}`};
      const off = toDays(b.offset, b.unit);
      return {lo: r.e + off, hi: r.l + off, ...(r.sure === false ? {sure: false} : {})};
    }
    return null;
  };
  const {start: s, end: e} = q.window;
  let start = s.kind === 'span' ? null : resolve(s, 'start');
  let end = e.kind === 'span' ? null : resolve(e, 'end');
  if (start?.reason) return start;
  if (end?.reason) return end;
  // A bound kind this function does not place is windowFor's alone (read as one time).
  if ((s.kind !== 'span' && !start) || (e.kind !== 'span' && !end)) return point();
  let link = null;
  if (s.kind === 'span') { const w = toDays(s.amount, s.unit); start = {lo: end.lo - w, hi: end.hi - w}; link = w; }
  if (e.kind === 'span') { const w = toDays(e.amount, e.unit); end = {lo: start.lo + w, hi: start.hi + w}; link = w; }
  if (s.kind === 'event' && e.kind === 'event' && s.event === e.event && occurrenceRead(s.which) === occurrenceRead(e.which) && (+s.n || 1) === (+e.n || 1))
    link = toDays(e.offset, e.unit) - toDays(s.offset, s.unit);
  if (TIME_PLANT.name === 'link_wrong' && link != null && s.kind === 'event') link = toDays(s.offset, s.unit);
  if (end.hi < 0) return {reason: 'born after the window ends'};
  if (link != null ? link <= 0 : end.hi <= start.lo) return {reason: 'the window ends before it starts'};
  if (end.lo > view.lastContact) return {reason: `not followed to the end of the window (last contact at ${ageText(view.lastContact)})`};
  // A start before birth is cut at birth, which breaks the link where it cuts.
  if (start.lo < 0) link = null;
  const cut = TIME_PLANT.name === 'cut_early' ? view.lastContact - 30 : view.lastContact;
  const w = {startLo: Math.max(0, start.lo), startHi: Math.max(0, start.hi), endLo: end.lo, endHi: Math.min(end.hi, cut), link,
             ...(start.sure === false || end.sure === false ? {sure: false} : {})};  // T7
  if (w.endHi < w.endLo) return {reason: `not followed to the end of the window (last contact at ${ageText(view.lastContact)})`};
  return {start: w.startLo, end: w.endLo, ...w};
}

function boundText(b, which) {
  if (b.kind === 'birth') return 'birth';
  if (b.kind === 'age') return `${amountText(b.amount, b.unit)} of age`;
  if (b.kind === 'date') return b.date;
  if (b.kind === 'event') {
    const m = +b.offset || 0, what = `the ${occurrenceText(b.which, b.n)} ${eventLabel(b.event)}`;
    return m ? `${amountText(Math.abs(m), b.unit)} ${m < 0 ? 'before' : 'after'} ${what}` : what;
  }
  return `${amountText(b.amount, b.unit)} ${which === 'start' ? 'before the end' : 'after the start'}`;
}
const windowText = w => `from ${boundText(w.start, 'start')} to ${boundText(w.end, 'end')}`;
const spanText = win => win ? `${ageText(win.start)} – ${ageText(win.end)}` : '—';

/* Trajectory: ordered steps with bounded gaps over the whole record */

/* Measurement conditions turn a series (a diary count, a weight) into events: the
   measurements where the value rises or falls by a factor against the mean of the one or two
   before it, or crosses a threshold. A change needs a measurement before it to compare with,
   so whether the series can answer at all is checked separately for each binding of the
   earlier steps. Values without a number are skipped, not read as zero. */
const CONDITIONS = {rise: 'rises to at least ×', fall: 'falls to at most ÷', above: 'is at least', below: 'is at most'};
const relative = cond => cond === 'rise' || cond === 'fall';

function measureEvents(series, cond, param) {
  const out = [], pts = series.filter(s => typeof s.value === 'number');
  pts.forEach((c, i) => {
    const when = dateOf(c.record.occurred.earliest);
    const show = `${c.value}${c.unit && c.unit !== '/month' ? ' ' + c.unit : ''}`;
    if (relative(cond)) {
      const prior = pts.slice(Math.max(0, i - 2), i).filter(s => c.day - s.day <= 75);
      if (!prior.length) return;
      const base = Math.max(1e-9, prior.reduce((t, s) => t + s.value, 0) / prior.length);
      const hit = cond === 'rise' ? c.value >= param * Math.max(1, base) : c.value <= base / param;
      if (hit) out.push({e: c.day, l: c.end ?? c.day, record_id: c.record.record_id, what: `${show} on ${when} (before: ${prior.map(s => s.value).join(', ')})`});
    } else if (cond === 'above' ? c.value >= param : c.value <= param) {
      out.push({e: c.day, l: c.end ?? c.day, record_id: c.record.record_id, what: `${show} on ${when}`});
    }
  });
  return out;
}

function measureObservable(series, cond, prev, within) {
  const pts = series.filter(s => typeof s.value === 'number');
  const window = pts.some(s => (s.end ?? s.day) >= prev.e && s.day <= prev.l + within);
  return window && (!relative(cond) || pts.some(s => s.day < prev.l && (s.end ?? s.day) >= prev.e - 75));
}

/* Timeline */

function laneOf(kind) { return {phenotype: 'phenotype', diagnosis: 'diagnosis', genetic: 'tests', procedure: 'tests', medication: 'medication'}[kind]; }

function worstCategory(cases) {
  const cats = cases.map(q => state.data.quality_kinds[q.kind].category);
  return cats.includes('incorrect') ? 'incorrect' : cats.length ? cats[0] : null;
}

function glyphShape(kind, cx, cy, r, attrs) {
  if (kind === 'diagnosis') return `<path ${attrs} d="M${cx} ${cy - r - 1}L${cx + r + 1} ${cy}L${cx} ${cy + r + 1}L${cx - r - 1} ${cy}Z"/>`;
  if (kind === 'genetic') return `<rect ${attrs} x="${cx - r}" y="${cy - r}" width="${2 * r}" height="${2 * r}" rx="1.5"/>`;
  if (kind === 'procedure') return `<path ${attrs} d="M${cx} ${cy - r - 1}L${cx + r + 1} ${cy + r}L${cx - r - 1} ${cy + r}Z"/>`;
  return `<circle ${attrs} cx="${cx}" cy="${cy}" r="${r}"/>`;
}

function timelineSVG(pid, opts) {
  const view = evidenceFor(pid);
  const W = Math.max(opts.width, 420), G = 116, R = 16;
  const offset = opts.offset || 0;
  const lo = opts.minDay, hi = opts.maxDay;
  const x = d => G + (Math.min(Math.max(d - offset, lo), hi) - lo) / (hi - lo) * (W - G - R);
  const truth = opts.lens === 'truth';
  let hiddenCount = 0;
  const items = (truth ? truthItems(pid) : view.items).filter(i => {
    if (hooks.hidden(i)) { hiddenCount += 1; return false; }
    if (truth) return true;
    return i.kind === 'medication' ? !!i.med.start : !!i.time.best;
  });
  const lanes = {};
  for (const lane of LANES) lanes[lane.key] = {rows: [], marks: []};
  // W18 (plan §4.1): an item whose range is wider than 30 days is drawn as a bar over its range with its mark in the
  // middle, not as a dot at its earliest day (a mention with no time written reads from birth).
  const wide = it => !truth && it.kind !== 'medication' && !!it.time.best && it.time.best.l - it.time.best.e > 30;
  const markDay = it => wide(it) ? (it.time.best.e + it.time.best.l) / 2 : it.time.best.e;
  const posOf = it => truth ? it.day : (it.kind === 'medication' ? it.med.start.l : markDay(it));
  for (const it of [...items].sort((a, b) => posOf(a) - posOf(b))) {
    const key = truth ? it.lane : laneOf(it.kind);
    const lane = lanes[key];
    if (key === 'medication') {
      let row = lane.rows.findIndex(r => r.concept === it.concept);
      if (row < 0) { lane.rows.push({concept: it.concept, last: 0}); row = lane.rows.length - 1; }
      lane.marks.push({it, row});
    } else {
      const px = x(posOf(it));
      let row = lane.rows.findIndex(r => px - r.last >= 14);
      if (row < 0) { if (lane.rows.length < 4) { lane.rows.push({last: -1e9}); row = lane.rows.length - 1; } else row = lane.rows.length - 1; }
      lane.rows[row].last = px;
      lane.marks.push({it, row});
    }
  }
  const tops = {};
  let y = 40;
  for (const lane of LANES) {
    const rows = Math.max(1, lanes[lane.key].rows.length);
    const h = lane.fixed || (lane.key === 'medication' ? rows * 15 + 10 : rows * 15 + 12);
    tops[lane.key] = {y, h};
    y += h + 2;
  }
  const H = y + 4;
  const out = [`<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(opts.title || 'Timeline')}">`,
    `<defs><pattern id="hatch-${pid}" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="6" stroke="#CBD5DF" stroke-width="2"/></pattern></defs>`];
  LANES.forEach((lane, i) => {
    const t = tops[lane.key];
    out.push(`<rect x="${G - 6}" y="${t.y}" width="${W - G + 6 - R + 8}" height="${t.h}" fill="${i % 2 ? '#FFFFFF' : '#F8FAFC'}" pointer-events="none"/>`,
             `<text class="lane-label" x="0" y="${t.y + 14}">${esc(lane.label)}</text>`);
  });
  const win = opts.window?.end != null ? opts.window : null;
  if (win) {
    out.push(`<rect x="${x(win.start)}" y="36" width="${Math.max(0, x(win.end) - x(win.start))}" height="${H - 40}" fill="#E8EFFB" opacity=".7" pointer-events="none"/>`);
  }
  const lc = view.lastContact;
  if (lc - offset < hi) {
    out.push(`<rect x="${x(lc)}" y="36" width="${Math.max(0, W - R - x(lc))}" height="${H - 40}" fill="url(#hatch-${pid})" opacity=".55" pointer-events="none"/>`,
             `<line x1="${x(lc)}" x2="${x(lc)}" y1="22" y2="${H}" stroke="#8592A0" stroke-dasharray="3 3"/>`,
             `<text class="region-label" x="${x(lc) + 3}" y="${H - 4}">last contact</text>`);
  }
  // axis
  const span = hi - lo, step = span <= 1100 ? 182.6 : span <= 2600 ? 365.25 : 730.5;
  out.push('<g class="axis">');
  for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) {
    const px = G + (t - lo) / span * (W - G - R);
    out.push(`<line x1="${px}" x2="${px}" y1="22" y2="${H}" stroke-dasharray="1 4"/>`,
             `<text x="${px}" y="14" text-anchor="middle">${opts.anchor ? relText(t, '0') : ageText(t)}</text>`);
  }
  out.push('</g>');
  if (win) {
    // Labels spread outward from the window so a short window does not stack them.
    const xs = x(win.start), xe = x(win.end), room = 112;
    const endRight = xe + room < W;
    out.push(`<line x1="${xe}" x2="${xe}" y1="22" y2="${H}" stroke="#174EA6" stroke-width="2"/>`,
             `<text class="index-label" x="${endRight ? xe + 4 : xe - 4}" y="31" text-anchor="${endRight ? 'start' : 'end'}">window end · ${esc(ageText(win.end))}</text>`);
    if (win.start > 0) {
      const left = xs - G >= room, inside = !endRight ? false : xe - xs >= room;
      out.push(`<line x1="${xs}" x2="${xs}" y1="22" y2="${H}" stroke="#174EA6" stroke-width="2"/>`,
               `<text class="index-label" x="${left ? xs - 4 : xs + 4}" y="${left || inside ? 31 : 22}" text-anchor="${left ? 'end' : 'start'}">window start · ${esc(ageText(win.start))}</text>`);
    }
  }
  // marks
  const placed = new Map();  // item id -> where its mark was drawn (T20's hints join a mention to its happening)
  for (const lane of ['phenotype', 'diagnosis', 'tests', 'medication']) {
    const t = tops[lane];
    for (const {it, row} of lanes[lane].marks) {
      const cy = t.y + 11 + row * 15;
      const color = COLOR[lane];
      const selected = opts.selected === it.id;
      if (truth) {
        const recorded = it.recorded.length > 0;
        const px = x(it.day);
        const tip = `${it.display} · happened at ${ageText(it.day)}${recorded ? '' : ' · not in any record'}${it.recorded.length > 1 ? ` · recorded as ${it.recorded.length} events` : ''}${it.day > lc ? ' · after last contact' : ''}`;
        let extra = '';
        for (const h of it.kind === 'medication' ? [] : it.recorded) {
          if (h.time.best && Math.abs(h.time.best.e - it.day) > 10) extra += `<line x1="${px}" x2="${x(h.time.best.e)}" y1="${cy}" y2="${cy}" stroke="#B42318" stroke-dasharray="2 2"/>`;
        }
        if (it.kind === 'medication') {
          const end = x(Math.min(it.end ?? view.snapshot, view.snapshot));
          out.push(`<g class="ev" data-tip="${esc(tip)}"><rect x="${px}" y="${cy - 4}" width="${Math.max(3, end - px)}" height="8" rx="3" fill="${recorded ? color : '#fff'}" stroke="${color}" ${recorded ? '' : 'stroke-dasharray="3 2"'} opacity=".85"/></g>`);
        } else {
          out.push(`<g class="ev" data-tip="${esc(tip)}">${extra}${glyphShape(it.kind, px, cy, 5, `class="glyph" fill="${recorded ? color : '#fff'}" stroke="${recorded ? color : '#8592A0'}" stroke-width="1.5" ${recorded ? '' : 'stroke-dasharray="2 2"'}`)}</g>`);
        }
        continue;
      }
      const cat = worstCategory(it.cases);
      const dot = cat ? `<circle cx="{DX}" cy="${cy - 6}" r="3.3" fill="${cat === 'incorrect' ? '#B42318' : '#C27C0E'}" stroke="#fff" stroke-width="1"/>` : '';
      const fill = it.freeTextOnly ? '#fff' : color;
      const dash = it.possibleOnly ? 'stroke-dasharray="2 2"' : '';
      const tip = `${it.display} · ${timeTip(it, view)}${it.cases.length ? ` · ${it.cases.length} data-quality case${it.cases.length > 1 ? 's' : ''}` : ''}`;
      const aria = `${it.display}, ${timeTip(it, view)}`;
      const g = [`<g class="ev${selected ? ' selected' : ''}" data-id="${esc(it.id)}" data-pid="${pid}" tabindex="${opts.selectable ? 0 : -1}" role="button" aria-label="${esc(aria)}" data-tip="${esc(tip)}">`];
      if (lane === 'medication') {
        const m = it.med, s0 = x(m.start.e), s1 = x(m.start.l);
        const endE = m.end ? x(m.end.e) : x(lc), endL = m.end ? x(m.end.l) : x(lc);
        if (s1 - s0 > 2) g.push(`<line x1="${s0}" x2="${s1}" y1="${cy}" y2="${cy}" stroke="${color}" stroke-width="3" stroke-dasharray="2 2"/>`);
        g.push(`<rect class="glyph" x="${s1}" y="${cy - 4.5}" width="${Math.max(3, endE - s1)}" height="9" rx="3" fill="${fill}" stroke="${color}" ${dash}/>`);
        if (m.end && endL - endE > 2) g.push(`<line x1="${endE}" x2="${endL}" y1="${cy}" y2="${cy}" stroke="${color}" stroke-width="3" stroke-dasharray="2 2"/>`);
        if (m.ongoing) g.push(`<path d="M${endE} ${cy - 5}L${endE + 6} ${cy}L${endE} ${cy + 5}Z" fill="${color}"/>`);
        g.push(`<rect class="focus-ring" x="${s0 - 3}" y="${cy - 7.5}" width="${Math.max(8, endE - s0 + 6)}" height="15" rx="5"/>`);
        const name = it.display.split(' (')[0];
        if (endE - s1 > name.length * 5.6 + 6) g.push(`<text x="${s1 + 4}" y="${cy + 3.5}" font-size="9.5" fill="#fff">${esc(name)}</text>`);
        else g.push(`<text x="${Math.max(endE, endL) + 8}" y="${cy + 3.5}" font-size="9.5" fill="${color}">${esc(name)}</text>`);
        g.push(dot.replace('{DX}', s1 + 2));
        placed.set(it.id, {px: s1, cy});
      } else {
        const px = x(markDay(it));
        if (wide(it)) {
          g.push(`<rect class="range-bar" x="${x(it.time.best.e)}" y="${cy - 3}" width="${Math.max(3, x(it.time.best.l) - x(it.time.best.e))}" height="6" rx="3" fill="${color}" opacity=".3"/>`);
        } else if (it.time.env && x(it.time.env.l) - x(it.time.env.e) > 4) {
          g.push(`<line x1="${x(it.time.env.e)}" x2="${x(it.time.env.l)}" y1="${cy}" y2="${cy}" stroke="${it.time.conflicting ? '#B42318' : color}" stroke-width="2" opacity=".45" ${it.time.conflicting ? 'stroke-dasharray="3 2"' : ''}/>`);
        }
        g.push(glyphShape(it.kind, px, cy, 5, `class="glyph" fill="${fill}" stroke="${color}" stroke-width="1.6" ${dash}`));
        g.push(`<circle class="focus-ring" cx="${px}" cy="${cy}" r="9"/>`);
        g.push(dot.replace('{DX}', px + 6));
        placed.set(it.id, {px, cy});
      }
      const tag = opts.highlight?.get(it.id);
      if (tag) {
        const hx = lane === 'medication' ? x(it.med.start.l) : x(markDay(it));
        g.push(`<circle cx="${hx}" cy="${cy}" r="10" fill="none" stroke="#C2410C" stroke-width="2.5"/>`,
               `<rect x="${hx - 8}" y="${cy - 25}" width="16" height="13" rx="3" fill="#C2410C"/><text x="${hx}" y="${cy - 15}" font-size="10" font-weight="700" fill="#fff" text-anchor="middle">${esc(tag)}</text>`);
      }
      g.push('</g>');
      out.push(g.join(''));
    }
  }
  // T20: a dotted line from a mention's mark to the one happening it may be the same as (display only).
  if (!truth) for (const it of items) {
    const j = sameHint(view, it), a = placed.get(it.id), b = j && placed.get(j.id);
    if (a && b) out.push(`<line class="same-hint" x1="${a.px}" y1="${a.cy}" x2="${b.px}" y2="${b.cy}" stroke="#8592A0" stroke-width="1" stroke-dasharray="1 2" pointer-events="none"><title>${esc(`may be the same as ${j.display}`)}</title></line>`);
  }
  // seizure frequency
  const f = tops.frequency, fs = view.series.seizure_frequency;
  if (fs.length) {
    const maxV = Math.max(4, ...fs.map(s => s.value));
    let path = '', prev = null;
    for (const s of fs) {
      const px = x(s.day + 15), py = f.y + f.h - 6 - (s.value / maxV) * (f.h - 14);
      path += (prev && s.day - prev.day < 45 ? 'L' : 'M') + `${px.toFixed(1)} ${py.toFixed(1)} `;
      prev = s;
    }
    out.push(`<g class="ev" data-id="__frequency" data-pid="${pid}" tabindex="${opts.selectable ? 0 : -1}" role="button" aria-label="Seizure diary, ${fs.length} months" data-tip="Parent diary: ${fs.length} months recorded, peak ${maxV} in a month">`,
             `<rect x="${G}" y="${f.y}" width="${W - G - R}" height="${f.h}" fill="transparent"/>`,
             `<path d="${path}" fill="none" stroke="#174EA6" stroke-width="1.6"/>`,
             `<text x="${W - R}" y="${f.y + 11}" font-size="9.5" fill="#6B7A89" text-anchor="end">max ${maxV}</text></g>`);
  } else {
    out.push(`<text x="${G}" y="${f.y + 18}" font-size="11" fill="#8592A0">No seizure diary</text>`);
  }
  for (const m of opts.markers || []) {
    const x0 = x(m.e), x1 = Math.max(x(m.l), x0 + 4);
    out.push(`<rect x="${x0}" y="${f.y + 2}" width="${x1 - x0}" height="${f.h - 4}" fill="none" stroke="#C2410C" stroke-width="2" rx="3"/>`,
             `<rect x="${x0}" y="${f.y - 11}" width="16" height="13" rx="3" fill="#C2410C"/><text x="${x0 + 8}" y="${f.y - 1}" font-size="10" font-weight="700" fill="#fff" text-anchor="middle">${esc(m.tag)}</text>`);
  }
  // weight
  const gt = tops.growth, ws = view.series.weight.filter(s => typeof s.value === 'number');
  if (ws.length) {
    const vals = ws.map(s => s.value), lo2 = Math.min(...vals), hi2 = Math.max(...vals);
    const py = v => gt.y + gt.h - 5 - (v - lo2) / ((hi2 - lo2) || 1) * (gt.h - 10);
    out.push(`<g class="ev" data-id="__growth" data-pid="${pid}" tabindex="${opts.selectable ? 0 : -1}" role="button" aria-label="Growth measurements" data-tip="Weight at clinic visits; red marks a known entry error">`,
             `<rect x="${G}" y="${gt.y}" width="${W - G - R}" height="${gt.h}" fill="transparent"/>`);
    for (const s of ws) {
      const bad = s.cases.some(q => state.data.quality_kinds[q.kind].category === 'incorrect');
      out.push(`<circle cx="${x(s.day)}" cy="${py(s.value)}" r="${bad ? 3.6 : 2.2}" fill="${bad ? '#B42318' : '#126B5D'}"/>`);
    }
    for (const s of [...view.series.height, ...view.series.head_circ].filter(s => s.cases.length)) {
      out.push(`<rect x="${x(s.day) - 1}" y="${gt.y + gt.h - 7}" width="2.5" height="7" fill="${worstCategory(s.cases) === 'incorrect' ? '#B42318' : '#C27C0E'}"/>`);
    }
    out.push('</g>');
  }
  // letters
  const lt = tops.letters;
  for (const l of view.letters) {
    const lang = l.record.language && l.record.language !== 'en' ? l.record.language.toUpperCase() : '';
    const cat = worstCategory(l.cases);
    const color = cat === 'incorrect' ? '#B42318' : lang || cat ? '#C27C0E' : COLOR.letters;
    out.push(`<g class="ev${opts.selected === 'n:' + l.record.record_id ? ' selected' : ''}" data-id="n:${esc(l.record.record_id)}" data-pid="${pid}" tabindex="${opts.selectable ? 0 : -1}" role="button" aria-label="${esc(l.record.label_as_recorded)} at ${ageText(l.day)}" data-tip="${esc(`${l.record.label_as_recorded} · ${dateOf(l.record.occurred.earliest)}${lang ? ' · ' + lang : ''}${l.cases.length ? ' · ' + l.cases.map(q => q.kind).join(', ') : ''}`)}">`,
             `<rect class="glyph" x="${x(l.day) - 1.5}" y="${lt.y + 5}" width="3" height="13" fill="${color}"/>`,
             `<rect class="focus-ring" x="${x(l.day) - 4}" y="${lt.y + 2}" width="8" height="19" rx="2"/>`,
             lang ? `<text x="${x(l.day) + 3}" y="${lt.y + 15}" font-size="8.5" font-weight="700" fill="#805400">${lang}</text>` : '', '</g>');
  }
  if (hiddenCount) out.push(`<text x="${W - R}" y="9" font-size="10.5" fill="#805400" text-anchor="end">${hiddenCount} event${hiddenCount > 1 ? 's' : ''} hidden from view</text>`);
  out.push('</svg>');
  return out.join('');
}

/* W18 (T20, owner ruling on D-3): a letter mention's item whose marks hold exactly one recorded happening is shown beside
   it, worded "may be the same as" (the marks' words). Display only: no search, index period or count reads it. It follows
   switch dup, as the marks do. */
function sameHint(view, it) {
  if (!TIME_FIX.dup || !view || it.recs.length || !it.mentions.length) return null;
  const held = (it.sameAs || []).map(id => view.byId.get(id)).filter(j => j && j.recs.length);
  return held.length === 1 ? held[0] : null;
}
const hintAt = j => j.kind === 'medication' ? j.med.start?.e : j.time.best?.e;

function timeTip(it, view) {
  const same = (it.sameAs || []).length, hint = sameHint(view, it);
  const sameText = hint ? ` · may be the same as ${hint.display}${hintAt(hint) != null ? ` (${ageText(hintAt(hint))})` : ''}`
    : same ? ` · may be the same as ${same === 1 ? 'one other item' : `${same} other items`}` : '';
  if (it.kind === 'medication') {
    const m = it.med;
    return `started ${ageText(m.start.e)}${m.start.l - m.start.e > 2 ? '–' + ageText(m.start.l) : ''}${m.end ? `, stopped ~${ageText(m.end.e)}` : ', ongoing'}${sameText}`;
  }
  const b = it.time.best;
  return `${ageText(b.e)}${b.l - b.e > 2 ? '–' + ageText(b.l) : ''}${it.time.conflicting ? ' (sources disagree)' : ''}${sameText}`;
}

function freshBound(kind, which) {
  return {birth: {kind: 'birth'}, age: {kind: 'age', amount: which === 'start' ? 6 : 24, unit: 'month'}, date: {kind: 'date', date: '2021-01-01'},
          event: {kind: 'event', event: 'seizure', which: 'first', n: 2, offset: 0, unit: 'month'}, span: {kind: 'span', amount: 24, unit: 'month'}}[kind];
}

function boundEditor(which, b, other) {
  const kinds = [['birth', 'at birth'], ['age', 'at an age'], ['date', 'on a date'], ['event', 'at an event'],
                 ['span', which === 'start' ? 'a length of time before the end' : 'a length of time after the start']];
  const sel = `<select data-action="bound-kind" data-which="${which}" aria-label="Window ${which}">${kinds
    .filter(([k]) => !(k === 'span' && other.kind === 'span')).filter(([k]) => !(k === 'birth' && which === 'end'))
    .map(([k, t]) => `<option value="${k}" ${b.kind === k ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select>`;
  const num = (field, value, label) => `<input type="number" step="any" value="${value ?? 0}" data-action="bound-field" data-which="${which}" data-field="${field}" aria-label="${label}">`;
  const unit = unitSelect(b.unit, `data-action="bound-field" data-which="${which}" data-field="unit"`);
  let extra = '';
  if (b.kind === 'age' || b.kind === 'span') extra = `<span class="inline">${num('amount', b.amount, 'Amount')}${unit}</span>`;
  if (b.kind === 'date') extra = `<input type="date" value="${esc(b.date)}" data-action="bound-field" data-which="${which}" data-field="date" aria-label="Date">`;
  if (b.kind === 'event') {
    const occ = `<select data-action="bound-field" data-which="${which}" data-field="which" aria-label="Which occurrence">${Object.entries(OCCURRENCES)
      .map(([k, t]) => `<option value="${k}" ${(b.which || 'first') === k ? 'selected' : ''}>${t}</option>`).join('')}</select>`
      + (b.which === 'nth' || b.which === 'nth_last' ? `<span class="inline">N = ${num('n', b.n || 2, 'Which occurrence number')}</span>` : '');
    extra = `<span class="bound-event">${occ} ${combo({value: b.event, kinds: ['phenotype', 'diagnosis', 'medication', 'drug_class', 'gene', 'special'], action: 'bound-field', data: {which, field: 'event'}})}</span>`
      + `<span class="inline">offset ${num('offset', b.offset, 'Offset (negative is before)')}${unit}</span>`;
  }
  return `<div class="row bound"><span class="bound-label">${which === 'start' ? 'Starts' : 'Ends'}</span>${sel}${extra}</div>`;
}

/* Terminology search: concepts by name, synonym-like display text, or code in any system the
   table holds (ICD-10, ICD-10-CM, SNOMED CT, ORPHA, OMIM, HPO, ATC, LOINC, HGNC, local).
   Choosing a concept also matches its narrower concepts. */

const KIND_LABEL = {phenotype: 'Finding', diagnosis: 'Diagnosis', medication: 'Medicine', drug_class: 'Medicine class',
  gene: 'Gene', measurement: 'Measurement', special: 'Any'};
let SEARCH = null;

function searchIndex() {
  if (SEARCH) return SEARCH;
  SEARCH = Object.entries(state.concepts).filter(([, c]) => KIND_LABEL[c.kind]).map(([id, c]) => ({
    id, label: c.label, kind: c.kind, codings: c.codings,
    narrower: Object.keys(state.concepts).filter(x => x !== id && isA(x, id)),
  })).concat(Object.entries(SPECIAL).map(([id, t]) => ({id, label: t[0].toUpperCase() + t.slice(1), kind: 'special', codings: [], narrower: []})));
  return SEARCH;
}

function searchConcepts(query, kinds) {
  const q = query.trim().toLowerCase();
  const pool = searchIndex().filter(e => kinds.includes(e.kind));
  if (!q) return pool.slice().sort((a, b) => a.label.localeCompare(b.label)).slice(0, 12).map(e => ({e, hit: null}));
  const scored = [];
  for (const e of pool) {
    let score = 0, hit = null;
    for (const c of e.codings) {
      const code = c.code.toLowerCase(), bare = code.replace(/^[a-z]+:/, '');
      if (code === q || bare === q) { score = 100; hit = c; break; }
      if ((code.startsWith(q) || bare.startsWith(q)) && score < 80) { score = 80; hit = c; }
      if (c.display.toLowerCase().includes(q) && score < 40) { score = 40; hit = c; }
    }
    const name = e.label.toLowerCase();
    if (name.startsWith(q)) score = Math.max(score, 70);
    else if (name.split(/[\s-]+/).some(w => w.startsWith(q))) score = Math.max(score, 55);
    else if (name.includes(q)) score = Math.max(score, 35);
    if (score) scored.push({e, hit, score});
  }
  return scored.sort((a, b) => b.score - a.score || a.e.label.localeCompare(b.e.label)).slice(0, 10);
}

const entryFor = id => searchIndex().find(e => e.id === id);

function combo({value, kinds, action, data = {}, placeholder = 'Search by name or code'}) {
  const e = value ? entryFor(value) : null;
  const attrs = Object.entries(data).map(([k, v]) => `data-${k}="${esc(v)}"`).join(' ');
  return `<span class="combo"><input type="text" class="combo-input" role="combobox" aria-autocomplete="list" aria-expanded="false" autocomplete="off" spellcheck="false"
    value="${esc(e ? e.label : '')}" data-selected="${esc(value || '')}" placeholder="${esc(placeholder)}" data-combo-action="${action}" data-kinds="${kinds.join(',')}" ${attrs} aria-label="${esc(placeholder)}"><span class="combo-list" role="listbox" hidden></span></span>`;
}

function comboCodes(id, max = 4) {
  const e = entryFor(id);
  if (!e) return '';
  const codes = e.codings.slice(0, max).map(c => `<code>${esc(codeText(c))}</code>`).join(' ');
  const more = e.narrower.length ? ` · includes ${e.narrower.slice(0, 3).map(label).join(', ')}${e.narrower.length > 3 ? ` and ${e.narrower.length - 3} more` : ''}` : '';
  return `<span class="combo-codes">${esc(KIND_LABEL[e.kind])}${codes ? ' · ' + codes : ''}${esc(more)}</span>`;
}

function wireCombos(onSelect) {
  let active = -1;
  const listOf = input => input.parentElement.querySelector('.combo-list');
  const show = input => {
    const results = searchConcepts(input.value === (entryFor(input.dataset.selected)?.label || '') ? '' : input.value, input.dataset.kinds.split(','));
    const list = listOf(input);
    active = results.length ? 0 : -1;
    list.innerHTML = results.map(({e, hit}, i) => `<span class="combo-option${i === active ? ' active' : ''}" role="option" id="opt-${esc(e.id)}" data-id="${esc(e.id)}" aria-selected="${i === active}">
      <strong>${esc(e.label)}</strong> <small>${esc(KIND_LABEL[e.kind])}${hit ? ` · ${esc(codeText(hit))}` : e.codings[0] ? ` · ${esc(codeText(e.codings[0]))}` : ''}${e.narrower.length ? ` · +${e.narrower.length} narrower` : ''}</small></span>`).join('')
      || '<span class="combo-empty">No concept matches. Try another name or a code such as G40, HP:0001250 or N03AF01.</span>';
    list.hidden = false;
    input.setAttribute('aria-expanded', 'true');
  };
  const hide = input => { listOf(input).hidden = true; input.setAttribute('aria-expanded', 'false'); };
  const choose = (input, id) => { hide(input); onSelect(input.dataset.comboAction, {dataset: {...input.dataset}, value: id}); };
  const move = (input, by) => {
    const opts = [...listOf(input).querySelectorAll('.combo-option')];
    if (!opts.length) return;
    active = (active + by + opts.length) % opts.length;
    opts.forEach((o, i) => { o.classList.toggle('active', i === active); o.setAttribute('aria-selected', String(i === active)); });
    input.setAttribute('aria-activedescendant', opts[active].id);
    opts[active].scrollIntoView({block: 'nearest'});
  };
  document.addEventListener('focusin', e => { if (e.target.matches('.combo-input')) { e.target.select(); show(e.target); } });
  document.addEventListener('input', e => { if (e.target.matches('.combo-input')) show(e.target); });
  document.addEventListener('keydown', e => {
    const input = e.target.closest?.('.combo-input');
    if (!input) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); move(input, e.key === 'ArrowDown' ? 1 : -1); }
    else if (e.key === 'Enter') {
      e.preventDefault();
      const opt = listOf(input).querySelectorAll('.combo-option')[active];
      if (opt) choose(input, opt.dataset.id);
    } else if (e.key === 'Escape') { e.stopPropagation(); input.value = entryFor(input.dataset.selected)?.label || ''; hide(input); }
  }, true);
  document.addEventListener('mousedown', e => {
    const opt = e.target.closest('.combo-option');
    if (opt) { e.preventDefault(); choose(opt.closest('.combo').querySelector('.combo-input'), opt.dataset.id); }
  });
  document.addEventListener('focusout', e => {
    if (!e.target.matches('.combo-input')) return;
    const input = e.target;
    setTimeout(() => { if (document.activeElement !== input) { input.value = entryFor(input.dataset.selected)?.label || ''; hide(input); } }, 120);
  });
}
