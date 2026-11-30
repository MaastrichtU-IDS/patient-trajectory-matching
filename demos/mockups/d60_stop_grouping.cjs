/* D60: the page's grouping of a medicine course follows the store's on a stop (rule reconcile_v2, shared/core.js step 3).

   Since D60 the page re-pairs every stop with an order by the store's own algorithm (patterns/synthetic_ingest.py,
   convert_patient) after v1's pass; dispensing membership is v1's; an item's end is clamped as the store's exposure end.
   This tool loads the page's code into node:vm contexts, main's from git at --base (default 0b47eed) and this tree's,
   and checks the decision log's D60 rules.

     node demos/mockups/d60_stop_grouping.cjs census [--output REPORT.json] [--seeds 5201-5230,6303-6330]
       Rules 2, 3 and 6 on the page's cohort and the declared seeds: pairing against the store, the merge classes, the end
       against the store's exposure end, the mutants, and the movement of the page's own search, index periods, store
       requests and the patient-first comparison.
     (library) MUTANTS, CASES, pageContext, pagePairs, storeFacts, pairingDiffers: used by test_engine_parity.cjs.

   Synthetic data only (generator patient ids). Needs git for main's page and the repository's python for the store. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const vm = require('node:vm');
const {execFileSync} = require('node:child_process');
const d47 = require('./d47_page.cjs');
const {withoutMentions} = require('./d49_flip.cjs');
const d53 = require('./d53_coded_start.cjs');

const here = __dirname, root = path.resolve(here, '../..');
const python = process.env.PYTHON || 'python';
const COHORT = path.join(here, 'data/synthetic-paediatric-rare.json');
const arg = (name, fallback) => { const i = process.argv.indexOf(name); return i < 0 ? fallback : process.argv[i + 1]; };
const BASE = arg('--base', '0b47eed');  // main before D60
const J = JSON.stringify, same = (a, b) => J(a) === J(b);
const sha = file => crypto.createHash('sha256').update(fs.readFileSync(path.join(root, file))).digest('hex');
const shaText = text => crypto.createHash('sha256').update(text).digest('hex');
const FREE_TEXT = ['present', 'off', 'possible'];
const FILES = {core: 'demos/mockups/shared/core.js', app: 'demos/mockups/trajectory/app.js',
               translator: 'demos/mockups/trajectory/store_request.js', sweep: 'demos/mockups/option_sweep.js'};
const gitText = rel => execFileSync('git', ['show', `${BASE}:${rel}`], {cwd: root, encoding: 'utf8', maxBuffer: 1 << 28});
const treeText = rel => fs.readFileSync(path.join(root, rel), 'utf8');
// As d53's run (D44): a child's stdin is a regular file, never a pipe (a large input over a pipe can hang on macOS).
function runPython(args, input) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'd60-stdin-')), file = path.join(dir, 'stdin');
  fs.writeFileSync(file, input);
  const fd = fs.openSync(file, 'r');
  try {
    return execFileSync(python, args, {cwd: root, stdio: [fd, 'pipe', 'inherit'], encoding: 'utf8', maxBuffer: 1 << 29});
  } finally { fs.closeSync(fd); fs.rmSync(dir, {recursive: true, force: true}); }
}
const stub = {addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }};

/* The mutants (rule 4): each a departure from one clause of the rule, a substitution that must occur exactly once in core.js. */
const MUTANTS = {
  stops_sorted_by_latest: ['const stops = recs.filter(r => r.kind === \'medication_order\' && r.status !== \'active\').sort(byBounds);',
                           'const stops = recs.filter(r => r.kind === \'medication_order\' && r.status !== \'active\').sort((a, b) => day(a.occurred.latest) - day(b.occurred.latest) || byRecord(a, b));'],
  orders_without_latest_bound_tiebreak: ['const orders = recs.filter(r => r.kind === \'medication_order\' && r.status === \'active\').sort(byBounds);',
                                         'const orders = recs.filter(r => r.kind === \'medication_order\' && r.status === \'active\').sort((a, b) => day(a.occurred.earliest) - day(b.occurred.earliest) || byRecord(a, b));'],
  first_eligible_order: ['const order = open[open.length - 1];', 'const order = open[0];'],
  no_unclosed_check: ['orders.filter(o => !closing.has(o) && day(o.occurred.earliest)', 'orders.filter(o => day(o.occurred.earliest)'],
  skipped_stop_stays_in_order_course: ['for (const stop of k.recs.filter(r => r.kind === \'medication_order\' && r.status !== \'active\' && r !== pairedWith.get(order))) {', 'for (const stop of []) {'],
  no_repairing: ['if (!order) continue;  // the store skips this stop; it stays where v1 put it', 'continue;  // mutant: no stop is re-paired'],
  no_end_clamp: ['if (active) { end.e = Math.max(end.e, start.e); end.l = Math.max(end.l, end.e); }', ''],
  range_start_pulled_back: ['Math.min(...(starts.length ? starts : spans.map(s => s.e)))', 'Math.min(...spans.map(s => s.e))'],
  first_draft_sort: ['recs.sort((a, b) => day(a.occurred.earliest) - day(b.occurred.earliest) || RANK(a) - RANK(b) || byRecord(a, b));',
                     'recs.sort((a, b) => (RANK(a) === 2 ? day(a.occurred.latest) : day(a.occurred.earliest)) - (RANK(b) === 2 ? day(b.occurred.latest) : day(b.occurred.earliest)) || RANK(a) - RANK(b) || byRecord(a, b));'],
};
// The reference's mutant (index_reference.py, mutant (e)): no stop is re-paired.
const REFERENCE_MUTANT = ['if not open_orders:', 'if True:'];
const mutate = (text, [from, to], what) => {
  assert.equal(text.split(from).length - 1, 1, `${what}: its text must occur once`);
  return text.replace(from, to);
};

/* Constructed cohorts: the page cohort's concepts, one patient per case (C026 cloned, its prednisolone replaced). X1 to X5 are
   the review's counterexamples to a post-pass; Y1 to Y4 more edges of the store's algorithm. */
function CASES(cohort, {outOfScope = false} = {}) {
  // Z1: the review's F182 (fuzz seed 7), a lone-stop item that gains mentions from a touched course, its time from its first mention.
  const z1 = FUZZ(cohort, 7, 400).patients.find(p => p.patient_id === 'F182');
  // Z2: the review's F87 (fuzz seed 13), a lone approximate stop with mentions absorbed into its order: its mentions form an item of their own.
  const z2 = FUZZ(cohort, 13, 400).patients.find(p => p.patient_id === 'F87');
  const base = cohort.patients.find(p => p.patient_id === 'C026');
  const tmpl = {};
  for (const r of base.records) if (r.coding?.code === 'H02AB06') tmpl[r.kind === 'dispensing' ? 'disp' : r.status] = r;
  const D = s => s + 'T00:00', L = s => s + 'T23:59';
  const rec = (id, kind, e, l, precision, status) => {
    const t = structuredClone(tmpl[kind === 'dispensing' ? 'disp' : status]);
    t.record_id = id; t.occurred = {earliest: e, latest: l, precision, as_written: 'x'};
    delete t.truth_event_id;
    return t;
  };
  const O = (id, d) => rec(id, 'medication_order', D(d), L(d), 'day', 'active');
  const S = (id, e, l) => rec(id, 'medication_order', D(e), L(l), 'approximate', 'stopped');
  const P = (id, d) => rec(id, 'dispensing', D(d), L(d), 'day');
  const cases = {
    // two orders; the store gives S1 to O2 (latest eligible) and S2 to O1
    X1: [O('X1-1', '2021-01-10'), S('X1-2', '2021-01-05', '2021-04-10'), O('X1-3', '2021-02-20'), rec('X1-4', 'medication_order', D('2021-03-01'), L('2021-03-01'), 'day', 'stopped')],
    // v1 attaches the stop to O1 (open); the store gives it to O2, which starts inside the stop's window
    X2: [O('X2-1', '2021-01-01'), S('X2-2', '2021-01-05', '2021-04-10'), O('X2-3', '2021-02-20')],
    // two competing stops; the store sorts stops by earliest bound
    X3: [O('X3-1', '2021-01-01'), rec('X3-2', 'medication_order', D('2021-01-10'), L('2021-01-10'), 'day', 'stopped'), S('X3-3', '2021-01-20', '2021-07-20'), S('X3-4', '2021-01-30', '2021-04-10'), O('X3-5', '2021-02-20')],
    // orders tie on the earliest bound: the store breaks the tie by the latest bound, then record id
    X4: [rec('X4-2', 'medication_order', '2021-02-20T00:00', '2021-02-20T23:59', 'day', 'active'),
         rec('X4-3', 'medication_order', '2021-02-20T00:00', '2021-02-20T00:00', 'exact', 'active'),
         S('X4-1', '2021-01-30', '2021-04-10')],
    // a course holds an order and dispensings; a later dispensing opens a course of its own; the stop is the first order's
    X5: [O('X5-1', '2021-01-01'), P('X5-2', '2021-01-02'), P('X5-3', '2021-06-01'), S('X5-4', '2021-06-20', '2021-08-20')],
    // v1 puts S2 in O's course, the store pairs O with S1 (earliest bound first) and skips S2: S2 must leave the course
    X6: [S('X6-1', '2021-01-01', '2021-03-01'), O('X6-2', '2021-02-01'), rec('X6-3', 'medication_order', D('2021-02-10'), L('2021-02-10'), 'day', 'stopped')],
    // three stops, two skipped: S1 pairs with O (earliest bound first); the store skips S2 and S3
    X8: [S('X8-1', '2021-01-01', '2021-03-01'), O('X8-2', '2021-02-01'), rec('X8-3', 'medication_order', D('2021-02-10'), L('2021-02-10'), 'day', 'stopped'), rec('X8-4', 'medication_order', D('2021-02-20'), L('2021-02-20'), 'day', 'stopped')],
    // two orders eligible for one stop: the latest wins
    Y1: [O('Y1-1', '2021-01-01'), O('Y1-2', '2021-02-01'), S('Y1-3', '2021-01-15', '2021-03-15')],
    // the latest eligible order is already stopped: the next stop falls back to the earlier order
    Y2: [O('Y2-1', '2021-01-01'), O('Y2-2', '2021-02-01'), S('Y2-3', '2021-02-10', '2021-02-20'), S('Y2-4', '2021-02-12', '2021-03-20')],
    // a stop that ended before the only order began: skipped by the store, alone on the page
    Y3: [S('Y3-1', '2020-10-01', '2020-12-20'), O('Y3-2', '2021-01-02')],
    // a stop with no order beside a dispensing-only course: skipped by the store, v1's grouping
    Y4: [P('Y4-1', '2021-02-01'), S('Y4-2', '2021-01-01', '2021-02-28')],
  };
  // Out of scope, documented (D60 follow-up): the page's stop test is any status other than active, the store's is 'stopped'
  // only (and it drops superseded and non-performed records), so an order with status null or final is an order to the store
  // and a stop to the page. Not in the default cases; the test asserts that it differs.
  if (outOfScope) for (const k of Object.keys(cases)) delete cases[k];
  if (outOfScope) cases.X7 = [Object.assign(O('X7-1', '2021-01-01'), {status: null}), S('X7-2', '2021-02-01', '2021-02-01')];
  const patients = [...Object.entries(cases).map(([pid, recs]) => {
    const p = structuredClone(base);
    p.patient_id = pid;
    p.records = [...p.records.filter(r => r.coding?.code !== 'H02AB06'), ...recs];
    p.quality = (p.quality || []).filter(q => !['R0056', 'R0057', 'R0058'].some(x => J(q).includes(x)));
    return p;
  }), ...(outOfScope ? [] : [Object.assign(z1, {patient_id: 'Z1'}), Object.assign(z2, {patient_id: 'Z2'})])];
  return {...cohort, patients};
}

// A small seeded fuzz: random patients (1 to 3 orders, 0 to 3 stops some approximate, 0 to 3 dispensings of one medicine), as
// the review's fuzz.cjs built them.
function FUZZ(cohort, seed, n) {
  const base = cohort.patients.find(p => p.patient_id === 'C026');
  const tmpl = {};
  for (const r of base.records) if (r.coding?.code === 'H02AB06') tmpl[r.kind === 'dispensing' ? 'disp' : r.status] = r;
  let x = seed; const rnd = () => (x = (x * 1103515245 + 12345) % 2147483648) / 2147483648;
  const iso = d => new Date(Date.UTC(2021, 0, 1) + d * 864e5).toISOString().slice(0, 10);
  const rec = (id, kind, e, l, status) => {
    const t = structuredClone(tmpl[kind === 'dispensing' ? 'disp' : status]);
    t.record_id = id; t.occurred = {earliest: iso(e) + 'T00:00', latest: iso(l) + 'T23:59', precision: e === l ? 'day' : 'approximate', as_written: 'x'};
    delete t.truth_event_id;
    return t;
  };
  const patients = [];
  for (let i = 0; i < n; i++) {
    const pid = 'F' + i, recs = [];
    const no = 1 + Math.floor(rnd() * 3), ns = Math.floor(rnd() * 4), nd = Math.floor(rnd() * 4);
    let k = 0;
    for (let j = 0; j < no; j++) { const e = Math.floor(rnd() * 200); recs.push(rec(`${pid}-${k++}`, 'medication_order', e, e, 'active')); }
    for (let j = 0; j < ns; j++) { const e = Math.floor(rnd() * 220), w = rnd() < 0.5 ? 0 : Math.floor(rnd() * 80); recs.push(rec(`${pid}-${k++}`, 'medication_order', e, e + w, 'stopped')); }
    for (let j = 0; j < nd; j++) { const e = Math.floor(rnd() * 250); recs.push(rec(`${pid}-${k++}`, 'dispensing', e, e, undefined)); }
    const p = structuredClone(base);
    p.patient_id = pid;
    p.records = [...p.records.filter(r => r.coding?.code !== 'H02AB06'), ...recs];
    p.quality = (p.quality || []).filter(q => !['R0056', 'R0057', 'R0058'].some(y => J(q).includes(y)));
    patients.push(p);
  }
  return {...cohort, patients};
}

function pageContext(cohortText, which, {core} = {}) {
  const read = f => which === 'main' ? gitText(FILES[f]) : treeText(FILES[f]);
  const context = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, performance, DATA: cohortText,
                                    POST: () => { throw new Error('D60 never calls the page engine'); }});
  vm.runInContext((core || read('core')) + '\n' + read('app').replace(/\nmain\(\);\s*$/, '\n') + '\n' + read('translator') + `
    state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
    for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
    for (const p of state.data.patients) state.patients.set(p.patient_id, p);
    state.freeText = 'present';
  ` + d47.DEFINITIONS + EXTRA, context);
  vm.runInContext(read('sweep'), context);
  return context;
}
const inContext = (context, code) => JSON.parse(vm.runInContext(`JSON.stringify(${code})`, context));
const EXTRA = `
  // Medicine items as (active order | stops) pairs and their ends, per patient.
  var medItems = () => {
    const out = {};
    for (const pid of state.patients.keys()) {
      const p = state.patients.get(pid), id = r => r.source + '/' + r.record_id;
      out[pid] = evidenceFor(pid).items.filter(i => i.kind === 'medication').map(i => {
        const o = i.recs.filter(r => r.kind === 'medication_order'), orders = o.filter(r => r.status === 'active'), stops = o.filter(r => r.status !== 'active');
        const minutes = x => Math.round(x * 1440);
        return {orders: orders.map(id).sort(), stops: stops.map(id).sort(), recs: i.recs.map(r => r.record_id + ':' + r.kind + ':' + (r.status || '')).sort(),
                mentions: i.mentions.map(mentionKey).sort(), sig: sigOf(i),
                start: i.med.start && minutes(i.med.start.e), end: i.med.end && [minutes(i.med.end.e), minutes(i.med.end.l)],
                birth: p.birth_date, stopFirst: stops.length && orders.length ? Math.min(...stops.map(r => minutes(dayOf(p, r.occurred.earliest)))) : null,
                orderStart: orders.length ? Math.min(...orders.map(r => minutes(dayOf(p, r.occurred.earliest)))) : null};
      });
    }
    return out;
  };
  // A course's range must not start before its first order or dispensing (D60).
  var rangeStartsEarly = () => {
    const out = [];
    for (const [pid, p] of state.patients) for (const h of reconcile(p).happenings) {
      const first = h.recs.filter(r => r.kind === 'dispensing' || (r.kind === 'medication_order' && r.status === 'active')).map(r => dayOf(p, r.occurred.earliest));
      if (h.range && first.length && h.range.e < Math.min(...first)) out.push(pid + ' ' + h.recs.map(r => r.record_id).join(','));
    }
    return out;
  };
  var sigOf = i => [...i.recs.map(r => r.record_id), ...i.mentions.map(mentionKey)].sort();
  var SEARCH_FIELDS = ${J(d53.SEARCH_FIELDS)};
  var notedItems = () => {
    const out = [];
    for (const pid of state.patients.keys()) for (const i of evidenceFor(pid).items) {
      if (i.freeTextOnly) continue;
      const c = codedOf(i), d = c ? SEARCH_FIELDS.filter(k => JSON.stringify(i[k]) !== JSON.stringify(c[k])) : ['not searched'];
      if (d.length) out.push(pid + ':' + i.kind + ':' + i.concept + ':' + d);
    }
    return out;
  };
`;

/* The store's facts, from synthetic_ingest.convert_patient: each exposure's order, its closing stop, its end and the patient's
   birth in the store's microseconds. */
function storeFacts(cohortText) {
  const out = runPython(['-c', `
import json, sys
from patterns import synthetic_ingest as si
cohort = json.load(sys.stdin); codes = si._codes(cohort); facts = {}
for p in cohort['patients']:
    rec, _ = si.convert_patient(p, codes)
    ex = []
    for e in rec['events']:
        if e['kind'] == 'medication_exposure':
            stop = e['evidence'].get('stop') or {}
            ex.append({'order': e['event_id'], 'stop': (stop['source'] + '/' + stop['record_id']) if stop else '', 'start': e['start'], 'end': e['end']})
    facts[p['patient_id']] = {'exposures': ex, 'birth': si.micros(p['birth_date'] + 'T00:00')}
print(json.dumps(facts))`], cohortText);
  return JSON.parse(out);
}
const storePairs = facts => Object.fromEntries(Object.entries(facts).map(([pid, f]) => [pid, f.exposures.map(e => `${e.order}|${e.stop}`).sort()]));

// The page's (active order | stops) pairs per patient, and its patients where the page and the store differ, with a cause.
function pagePairs(ctx) {
  const items = inContext(ctx, 'medItems()'), out = {};
  for (const [pid, list] of Object.entries(items)) out[pid] = list.filter(i => i.orders.length).map(i => `${i.orders.join(',')}|${i.stops.join(',')}`).sort();
  return {items, pairs: out};
}
function pairingDiffers(page, store) {
  const differ = [];
  let aloneButPaired = 0;
  for (const pid of Object.keys(store)) {
    const a = page.pairs[pid] || [], b = store[pid];
    const storeStops = new Set(b.map(s => s.split('|')[1]).filter(Boolean));
    const alone = (page.items[pid] || []).filter(i => !i.orders.length && i.stops.length && i.stops.some(s => storeStops.has(s)));
    aloneButPaired += alone.length;
    if (!same(a, b) || alone.length) {
      const cause = alone.length ? 'a stop stands alone that the store paired' : a.length !== b.length ? 'a different number of exposures'
        : 'an order closed by a different stop';
      differ.push({patient_id: pid, cause, page: a, store: b});
    }
  }
  return {differ, aloneButPaired};
}

// The page's item ends against the store's exposure ends at minute resolution, for every paired item.
function endsAgainstStore(page, facts) {
  let paired = 0, mismatches = [];
  for (const [pid, f] of Object.entries(facts)) {
    for (const e of f.exposures) {
      if (!e.stop) continue;
      const item = (page.items[pid] || []).find(i => i.orders.includes(e.order));
      paired += 1;
      if (!item || !item.end) { mismatches.push({patient_id: pid, order: e.order, why: 'no item end'}); continue; }
      // The page's minutes count from the patient's birth date at 00:00; the store's micros from 0001-01-01T00:00.
      const birth = f.birth / 6e7, want = [e.end[0] / 6e7, e.end[1] / 6e7], got = [birth + item.end[0], birth + item.end[1]];
      if (got[0] !== want[0] || got[1] !== want[1]) mismatches.push({patient_id: pid, order: e.order, page: got, store: want});
    }
  }
  return {paired, mismatches};
}

// Classify the changes main -> this tree of the medicine items (rule 3). Every changed item is explained by a stop that changed
// course or by v1's grouping changing: a lone stop absorbed by the order the store pairs it with (OS); a stop leaving a
// non-lone course for the course of the order the store pairs it with (moved); a stop leaving an order's course to stand
// alone because the store skips it (left_alone); a dispensing-only course merged into a closed course (DO); a lone stop
// merged into a dispensing-only course (DS); anything else is `other` (or `split`).
function classify(mainItems, hereItems, pairsStore) {
  const out = {OS: 0, moved: 0, left_alone: 0, DO: 0, DS: 0, split: 0, other: 0, merged_stops_checked: 0, merged_stops_not_store_paired: 0,
               moved_not_store_paired: 0, left_alone_not_store_skipped: 0, left_items_changed: 0, mention_only_from_touched: 0,
               mentions_moved_with_merge: 0, mentions_moved_with_move: 0, mentions_moved_other: 0, changed_patients: [], changed_sigs: {}};
  const key = i => J([i.recs, i.mentions]);
  const rkey = i => J(i.recs);
  for (const pid of Object.keys(hereItems)) {
    const A = mainItems[pid] || [], B = hereItems[pid];
    if (A.length === B.length && A.every(a => B.some(b => key(b) === key(a) && same(b.end, a.end) && same(b.start, a.start)))) continue;
    out.changed_patients.push(pid);
    const akeys = new Set(A.map(key));
    out.changed_sigs[pid] = [...A.filter(i => !B.some(b => key(b) === key(i) && same(b.end, i.end))), ...B.filter(i => !A.some(a => key(a) === key(i) && same(a.end, i.end)))].map(i => i.sig);
    const store = pairsStore[pid] || [], storeStops = new Set(store.map(x => x.split('|')[1]).filter(Boolean));
    const explained = new Set();  // here items explained by a stop's move (by key), main items too (prefixed)
    const departed = new Map();   // main item key -> stops that left it
    const arrivals = new Map();   // J(orders) of a here item -> the rec entries of stops that arrived in it
    const touchedMain = new Set(); // main items a stop left or joined, or a lone stop absorbed
    const recOf = (item, st) => item.recs.find(r => r.startsWith(st.split('/')[1] + ':'));
    const arrive = (hi, st) => { const k = J(hi.orders); (arrivals.get(k) || arrivals.set(k, []).get(k)).push(recOf(hi, st)); const t = A.find(a => J(a.orders) === k); if (t) touchedMain.add(key(t)); };
    const holder = (items, stop) => items.find(i => i.stops.includes(stop));
    const stopIds = [...new Set([...A, ...B].flatMap(i => i.stops))];
    let osAbsorbed = new Set();
    for (const st of stopIds) {
      const mi = holder(A, st), hi = holder(B, st);
      if (!mi || !hi) { out.other += 1; continue; }
      if (J(mi.stops) === J(hi.stops) && J(mi.orders) === J(hi.orders)) continue;  // the stop did not change course (the item may change otherwise: below)
      const mLone = mi.recs.length === 1, hLone = hi.recs.length === 1;
      if (mLone && hi.orders.length) {
        out.OS += 1; out.merged_stops_checked += 1;
        if (!store.includes(`${hi.orders.join(',')}|${hi.stops.join(',')}`)) out.merged_stops_not_store_paired += 1;
        explained.add(key(hi)); osAbsorbed.add(key(mi)); touchedMain.add(key(mi)); arrive(hi, st);
      } else if (mLone && !hi.orders.length) { out.DS += 1; }
      else if (!mLone && hLone && mi.orders.length) {
        out.left_alone += 1;
        if (storeStops.has(st)) out.left_alone_not_store_skipped += 1;
        explained.add(key(hi)); touchedMain.add(key(mi)); (departed.get(key(mi)) || departed.set(key(mi), []).get(key(mi))).push(st);
      } else if (!mLone && hi.orders.length && !hLone) {
        out.moved += 1;
        if (!store.includes(`${hi.orders.join(',')}|${hi.stops.join(',')}`)) out.moved_not_store_paired += 1;
        explained.add(key(hi)); touchedMain.add(key(mi)); arrive(hi, st); (departed.get(key(mi)) || departed.set(key(mi), []).get(key(mi))).push(st);
      } else out.other += 1;
    }
    // The items a stop left: the here item holding the same order has main's records, minus the departed stops, plus the stops
    // that arrived there (absorbed or moved), and nothing else.
    const leftKeys = new Set();
    for (const [k, sts] of departed) {
      const mi = A.find(a => key(a) === k);
      const want = [...mi.recs.filter(r => !sts.some(st => r.startsWith(st.split('/')[1] + ':'))), ...(arrivals.get(J(mi.orders)) || [])].sort();
      const hi = B.find(b => J([...b.recs].sort()) === J(want) && (mi.orders.length ? J(b.orders) === J(mi.orders) : !b.orders.length));
      if (hi) { leftKeys.add(key(hi)); out.left_items_changed += 1; } else out.split += 1;
    }
    // Remaining changed here items: DO / other (a dispensing-only course merged into a closed course, or anything else).
    for (const h of B) {
      if (A.some(a => key(a) === key(h) && same(a.end, h.end) && same(a.start, h.start))) continue;
      if (explained.has(key(h)) || leftKeys.has(key(h))) continue;
      // A mention-only item (no records) all of whose mentions come from touched main items: a lone stop absorbed into its order's
      // course, or a course a stop left or joined, no longer meets those mentions (its range changed), so they form an item of
      // their own: explained by that absorption or move.
      if (!h.recs.length && h.mentions.length && h.mentions.every(m => A.some(a => touchedMain.has(key(a)) && a.mentions.includes(m)))) { out.mention_only_from_touched += 1; continue; }
      // An item whose records are main's, changed only through mentions that came from, or went to, a touched course (a lone stop
      // absorbed elsewhere, a course a stop left or joined), and whose time changed only through its mentions (no order or
      // dispensing in it: its start is its first mention's): explained by that move.
      const sameRecs = A.find(a => J(a.recs) === J(h.recs));
      if (sameRecs) {
        const fromTouched = new Set(A.filter(a => touchedMain.has(key(a))).flatMap(a => a.mentions));
        const toTouched = new Set(B.filter(b => explained.has(key(b)) || leftKeys.has(key(b))).flatMap(b => b.mentions));
        const gained = h.mentions.filter(m => !sameRecs.mentions.includes(m)), lost = sameRecs.mentions.filter(m => !h.mentions.includes(m));
        const mentionTimed = !sameRecs.recs.some(r => /:dispensing:|:medication_order:active$/.test(r));
        const timeSame = same(sameRecs.start, h.start) && same(sameRecs.end, h.end);
        if (gained.every(m => fromTouched.has(m)) && lost.every(m => toTouched.has(m)) && (timeSame || mentionTimed)) continue;
      }
      const mains = A.filter(a => a.recs.length && a.recs.every(r => h.recs.includes(r)) && a.mentions.every(m => h.mentions.includes(m)));
      if (mains.length >= 2) {
        const t = i => i.orders.length ? 'O' : i.stops.length ? 'S' : 'D';
        const sig = mains.map(t).sort().join('');
        if (sig === 'DO') out.DO += 1; else if (sig !== 'DS') out.other += 1;
      } else out.other += 1;
    }
    // mentions: a mention of a lone stop's item absorbed into the order's item (merge); a mention of a course a stop left or joined
    // may re-attach to another item (with_move, traced to that stop's move); any other movement is `other`
    for (const a of A) for (const m of a.mentions) {
      const h = B.find(b => b.mentions.includes(m));
      if (h && key(h) === key(a)) continue;
      if (a.recs.length && !a.orders.length && a.stops.length && osAbsorbed.has(key(a))) out.mentions_moved_with_merge += 1;
      else if (touchedMain.has(key(a)) || (h && (explained.has(key(h)) || leftKeys.has(key(h))))) out.mentions_moved_with_move += 1;  // its item, or the course it re-attaches to, is one a stop joined or left (its range changed)
      else out.mentions_moved_other += 1;
    }
  }
  return out;
}

function pageViews(text, bare) {
  const ctx = {main: pageContext(text, 'main'), here: pageContext(text, 'this'),
               here_bare: pageContext(J(bare), 'this')};
  return ctx;
}

const patientFirst = (cohortText, which, freeText) => {
  const text = which === 'main' ? gitText('demos/mockups/shared/core.js') : treeText('demos/mockups/shared/core.js');
  const app = (which === 'main' ? gitText('demos/mockups/patient-first/app.js') : treeText('demos/mockups/patient-first/app.js')).replace(/\nmain\(\);\s*$/, '\n');
  const ctx = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, DATA: cohortText});
  vm.runInContext(text + '\n' + app + `
    state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
    for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
    for (const p of state.data.patients) state.patients.set(p.patient_id, p);`, ctx);
  return inContext(ctx, `(() => {
    const out = {};
    for (const ref of ['C001', 'C026']) for (const m of Object.keys(MEASURES)) for (const k of [true, false]) {
      state.referenceId = ref;
      const q = {...defaultQuery(), freeText: '${freeText}', knownByIndex: k, conceptMeasure: m}, r = evaluate(q);
      out[ref + ' ' + m + (k ? ' known' : '')] = {ref: r.ref.pid, excluded: r.excluded, rows: Object.fromEntries(r.rows.map(x => [x.pid, {score: x.score, coverage: x.coverage, sims: x.sims}]))};
    }
    return out;
  })()`);
};

/* One cohort: every output of the census. `full` runs the option sweep too (the page's cohort); the seeds run the templates. */
function measure(label, text, {full}) {
  const bare = withoutMentions(JSON.parse(text)).cohort;
  const ctx = pageViews(text, bare);
  const q = (w, code) => inContext(ctx[w], code);
  const facts = storeFacts(text), store = storePairs(facts);
  const mainPage = pagePairs(ctx.main), herePage = pagePairs(ctx.here);
  const pairsMain = pairingDiffers(mainPage, store), pairsHere = pairingDiffers(herePage, store);
  const paired_stops = Object.values(store).reduce((n, a) => n + a.filter(s => s.split('|')[1]).length, 0);
  const merges = classify(mainPage.items, herePage.items, store);
  const ends = endsAgainstStore(herePage, facts);
  const endBefore = items => Object.values(items).reduce((n, l) => n + l.filter(i => i.start != null && i.end && i.end[0] < i.start).length, 0);
  // The clamp: items with a stop paired with an order whose start is after the stop's earliest bound (it acts), and any item
  // that still ends before it starts.
  const clampActed = Object.values(herePage.items).reduce((n, l) => n + l.filter(i => i.stopFirst !== null && i.stopFirst < i.orderStart).length, 0);
  const clampExceptions = Object.values(herePage.items).reduce((n, l) => n + l.filter(i => i.orders.length && i.stops.length && i.end && i.start != null && i.end[0] < i.start).length, 0);
  const pids = q('here', '[...state.patients.keys()]');
  const changed = new Set(merges.changed_patients);
  const sigsOf = pid => merges.changed_sigs[pid] || [];
  const defs = Object.entries(q('here', 'TEMPLATE_DEFS')).map(([name, def]) => ({name: `template: ${name}`, def}));
  if (full) for (const c of q('here', 'sweepCases()')) defs.push({name: `sweep: ${c.name}`, def: c.def});
  const t = {own: {compared: 0, changed: 0, untraced: 0}, windows: {compared: 0, changed: 0, untraced: 0},
             requests: {compared: 0, changed: 0, calls_differ: 0, windows_untraced: 0}, patient_first: {compared: 0, changed: 0, untraced: 0},
             coded_only: {unlike_removal: 0, noted: 0}};
  const moves = [];
  const noted = q('here', 'notedItems()');
  t.coded_only.noted = noted.length;
  for (const {name, def} of defs) for (const f of FREE_TEXT) {
    const d = J(def), fj = J(f);
    const om = q('main', `ownResults(${d}, ${fj})`), oh = q('here', `ownResults(${d}, ${fj})`);
    const wm = q('main', `windowsOf(${d}, ${fj})`), wh = q('here', `windowsOf(${d}, ${fj})`);
    const rm = q('main', `translateOne(${d}, ${fj}, {})`), rh = q('here', `translateOne(${d}, ${fj}, {})`);
    const movedWindows = new Set();
    for (const pid of pids) {
      t.windows.compared += 1;
      if (!same(wm[pid], wh[pid])) { t.windows.changed += 1; movedWindows.add(pid); if (!changed.has(pid)) t.windows.untraced += 1; moves.push({what: 'window', case: `${name} | ${f}`, patient_id: pid}); }
      t.own.compared += 1;
      if (!same(om[pid], oh[pid])) {
        t.own.changed += 1;
        const mc = q('main', `stepCands(${J(pid)}, ${d}, ${fj})`), hc = q('here', `stepCands(${J(pid)}, ${d}, ${fj})`);
        const ok = changed.has(pid) && (movedWindows.has(pid) || d53.traced(mc, hc, sigsOf(pid)));
        if (!ok) t.own.untraced += 1;
        moves.push({what: 'result', case: `${name} | ${f}`, patient_id: pid, main: om[pid], here: oh[pid], traced: ok});
      }
    }
    t.requests.compared += 1;
    const rd = d53.requestDiff(rm, rh);
    if (!rd.same) {
      t.requests.changed += 1;
      if (!rd.windows_only) t.requests.calls_differ += 1;
      t.requests.windows_untraced += rd.patients.filter(pid => !changed.has(pid) || !movedWindows.has(pid)).length;
    }
    if (f === 'off') {
      // D53's removal check on this tree: the same results and windows on the cohort without letter mentions.
      const ob = q('here_bare', `ownResults(${d}, ${fj})`), wb = q('here_bare', `windowsOf(${d}, ${fj})`);
      for (const pid of pids) if (!same(oh[pid], ob[pid]) || !same(wh[pid], wb[pid])) t.coded_only.unlike_removal += 1;
    }
  }
  for (const f of FREE_TEXT) {
    const pm = patientFirst(text, 'main', f), ph = patientFirst(text, 'this', f);
    for (const k of Object.keys(ph)) {
      for (const pid of Object.keys(ph[k].rows)) {
        t.patient_first.compared += 1;
        if (!same(pm[k].rows[pid], ph[k].rows[pid])) {
          t.patient_first.changed += 1;
          if (!changed.has(pid) && !changed.has(ph[k].ref)) t.patient_first.untraced += 1;
        }
      }
    }
  }
  return {label, cohort_sha256: shaText(text), patients: pids.length, defs: defs.length,
          pairs: {differ: pairsHere.differ.length, differ_patients: pairsHere.differ, alone_but_store_paired: pairsHere.aloneButPaired,
                  control_main_differ: pairsMain.differ.length, control_main_alone_but_store_paired: pairsMain.aloneButPaired},
          paired_stops,
          merges: {OS: merges.OS, moved: merges.moved, left_alone: merges.left_alone, DO: merges.DO, DS: merges.DS, split: merges.split, other: merges.other,
                   merged_stops_checked: merges.merged_stops_checked, merged_stops_not_store_paired: merges.merged_stops_not_store_paired,
                   moved_not_store_paired: merges.moved_not_store_paired, left_alone_not_store_skipped: merges.left_alone_not_store_skipped,
                   left_items_changed: merges.left_items_changed, mention_only_from_touched: merges.mention_only_from_touched, changed_patients: merges.changed_patients.length},
          mentions_moved: {with_merge: merges.mentions_moved_with_merge, with_move: merges.mentions_moved_with_move, other: merges.mentions_moved_other},
          clamp: {acted: clampActed, exceptions: clampExceptions},
          end_vs_store: {paired: ends.paired, mismatches: ends.mismatches.length, first: ends.mismatches.slice(0, 5)},
          items_end_before_start: {main: endBefore(mainPage.items), here: endBefore(herePage.items)},
          ...t, moves: moves.slice(0, 50)};
}

// The mutants on the constructed cohort and the page's cohort: caught when the pairing differs from the store, an end differs
// from the store's, or an item ends before it starts. The reference mutant runs d47's compare-view against a mutated index_reference.py.
function mutants(cohortText, devText) {
  const cx = J(CASES(JSON.parse(cohortText)));
  const core = treeText(FILES.core), out = {};
  for (const text of [cohortText, cx]) { /* the unmutated tree is checked first */
    const ctx = pageContext(text, 'this'), page = pagePairs(ctx), facts = storeFacts(text);
    assert.equal(pairingDiffers(page, storePairs(facts)).differ.length, 0, 'the unmutated tree differs from the store');
    assert.equal(endsAgainstStore(page, facts).mismatches.length, 0, 'the unmutated tree\'s ends differ from the store\'s');
    assert.equal(inContext(ctx, 'rangeStartsEarly()').length, 0, 'the unmutated tree\'s course range starts early');
  }
  const probe = (name, core2) => {
    let caught = [];
    if (name === 'first_draft_sort' && devText) {  // the first draft's sort moves dispensings: merges.DO > 0 on a development seed
      const m = classify(pagePairs(pageContext(devText, 'main')).items, pagePairs(pageContext(devText, 'this', {core: core2})).items, storePairs(storeFacts(devText)));
      if (m.DO > 0) caught.push(`development seed: merges.DO ${m.DO}`);
    }
    for (const [what, text] of [['page cohort', cohortText], ['constructed', cx]]) {
      const ctx = pageContext(text, 'this', {core: core2}), page = pagePairs(ctx), facts = storeFacts(text);
      if (pairingDiffers(page, storePairs(facts)).differ.length) caught.push(`${what}: pairing`);
      if (endsAgainstStore(page, facts).mismatches.length) caught.push(`${what}: end`);
      if (inContext(ctx, 'rangeStartsEarly()').length) caught.push(`${what}: a course range starts before its first order or dispensing`);
      const rows = Object.values(page.items).flat();
      if (rows.some(i => i.orders.length && i.stops.length && i.end && i.start != null && i.end[0] < i.start)) caught.push(`${what}: item ends before it starts`);
    }
    out[name] = {caught: caught.length > 0, by: caught};
  };
  for (const [name, m] of Object.entries(MUTANTS)) probe(name, mutate(core, m, `mutant ${name}`));
  // The reference (index_reference.py) without the re-pairing must fail D47's reference comparison on the constructed cohort.
  const refSrc = fs.readFileSync(path.join(here, 'index_reference.py'), 'utf8'), dir = fs.mkdtempSync(path.join(os.tmpdir(), 'd60-ref-'));
  try {
    const mutated = path.join(dir, 'index_reference.py');
    fs.writeFileSync(mutated, mutate(refSrc, REFERENCE_MUTANT, 'the reference mutant'));
    fs.writeFileSync(path.join(dir, 'cx.json'), cx);
    const ctx = pageContext(cx, 'this'), view = inContext(ctx, 'viewAll()');
    fs.writeFileSync(path.join(dir, 'view.json'), J(view));
    let outText;
    try { outText = execFileSync(python, [mutated, 'compare-view', path.join(dir, 'cx.json'), path.join(dir, 'view.json')], {cwd: root, encoding: 'utf8'}); } catch (e) { outText = e.stdout; }
    out.reference_without_repairing = {caught: JSON.parse(outText).mismatches > 0, by: ['D47 reference comparison']};
  } finally { fs.rmSync(dir, {recursive: true, force: true}); }
  return out;
}

function census(output) {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'd60-census-'));
  const seeds = [];
  for (const part of arg('--seeds', '5201-5230,6303-6330').split(',')) { const [a, b] = part.split('-').map(Number); for (let s = a; s <= (b || a); s++) seeds.push(s); }
  try {
    const cohorts = [['page cohort', fs.readFileSync(COHORT, 'utf8'), true]];
    for (const seed of seeds) {
      const f = path.join(work, `cohort-${seed}.json`);
      execFileSync(python, ['demos/mockups/synthetic/generate.py', '--seed', String(seed), '--output', f], {cwd: root});
      cohorts.push([`seed ${seed}`, fs.readFileSync(f, 'utf8'), false]);
    }
    const per = {};
    const total = {pairs: {differ: 0, alone_but_store_paired: 0, control_main_differ: 0}, paired_stops: 0, merges: {OS: 0, moved: 0, left_alone: 0, DO: 0, DS: 0, split: 0, other: 0, merged_stops_checked: 0, merged_stops_not_store_paired: 0, moved_not_store_paired: 0, left_alone_not_store_skipped: 0, left_items_changed: 0, mention_only_from_touched: 0, changed_patients: 0},
                   mentions_moved: {with_merge: 0, with_move: 0, other: 0}, clamp: {acted: 0, exceptions: 0}, end_vs_store: {paired: 0, mismatches: 0},
                   items_end_before_start: {main: 0, here: 0}, own: {compared: 0, changed: 0, untraced: 0}, windows: {compared: 0, changed: 0, untraced: 0},
                   requests: {compared: 0, changed: 0, calls_differ: 0, windows_untraced: 0}, patient_first: {compared: 0, changed: 0, untraced: 0},
                   coded_only: {unlike_removal: 0, noted: 0}};
    const add = (a, b) => { for (const k of Object.keys(a)) { if (typeof a[k] === 'object') add(a[k], b[k] || {}); else a[k] += (b[k] || 0); } };
    for (const [label, text, full] of cohorts) {
      const r = measure(label, text, {full});
      per[label] = r;
      add(total, {pairs: {differ: r.pairs.differ, alone_but_store_paired: r.pairs.alone_but_store_paired, control_main_differ: r.pairs.control_main_differ},
                  paired_stops: r.paired_stops, merges: r.merges, mentions_moved: r.mentions_moved, clamp: r.clamp, end_vs_store: r.end_vs_store,
                  items_end_before_start: r.items_end_before_start, own: r.own, windows: r.windows, requests: r.requests, patient_first: r.patient_first, coded_only: r.coded_only});
      console.error(`${label}: pairing differs ${r.pairs.differ} (main ${r.pairs.control_main_differ}), merges OS ${r.merges.OS} moved ${r.merges.moved} left_alone ${r.merges.left_alone} DO ${r.merges.DO} DS ${r.merges.DS} split ${r.merges.split} other ${r.merges.other}, own changed ${r.own.changed}`);
    }
    // The groups of cohorts, apart: the page's, the development seeds (probed before the rules were written) and the fresh seeds
    // (the genuine prediction); seeds 6301 and 6302 (a smoke of this tool) belong to no group, only to the total.
    const groups = {};
    const groupOf = label => {
      if (label === 'page cohort') return 'page cohort';
      const n = +label.split(' ')[1];
      return n >= 5201 && n <= 5230 ? 'development seeds 5201-5230' : n >= 6303 && n <= 6330 ? 'fresh seeds 6303-6330' : null;
    };
    const zero = () => JSON.parse(JSON.stringify(total, (k, v) => typeof v === 'number' ? 0 : v));
    for (const [label] of cohorts) {
      const name = groupOf(label);
      if (!name) continue;
      const r = per[label], g = groups[name] = groups[name] || zero();
      add(g, {pairs: {differ: r.pairs.differ, alone_but_store_paired: r.pairs.alone_but_store_paired, control_main_differ: r.pairs.control_main_differ},
              paired_stops: r.paired_stops, merges: r.merges, mentions_moved: r.mentions_moved, clamp: r.clamp, end_vs_store: r.end_vs_store,
              items_end_before_start: r.items_end_before_start, own: r.own, windows: r.windows, requests: r.requests, patient_first: r.patient_first, coded_only: r.coded_only});
    }
    let devText = (cohorts.find(([l]) => l === 'seed 5201') || [])[1];
    if (!devText) { const f = path.join(work, 'cohort-5201.json'); execFileSync(python, ['demos/mockups/synthetic/generate.py', '--seed', '5201', '--output', f], {cwd: root}); devText = fs.readFileSync(f, 'utf8'); }
    const mut = mutants(cohorts[0][1], devText);
    // The verdict of one group (or the total): every lower bound and zero bar of rules 2 to 7, read from that group's own totals.
    const verdict = g => ({
      pairs_equal_store: g.pairs.differ === 0 && g.pairs.alone_but_store_paired === 0,
      control_not_vacuous: g.pairs.control_main_differ >= 1,
      stops_paired_not_vacuous: g.paired_stops >= 1 && g.end_vs_store.paired >= 1,
      only_classified_changes: g.merges.DO === 0 && g.merges.DS === 0 && g.merges.split === 0 && g.merges.other === 0 && g.mentions_moved.other === 0,
      stops_go_to_the_stores_order: g.merges.merged_stops_not_store_paired === 0 && g.merges.moved_not_store_paired === 0 && g.merges.left_alone_not_store_skipped === 0,
      clamp_no_exceptions: g.clamp.exceptions === 0 && g.items_end_before_start.here === 0,
      ends_equal_store: g.end_vs_store.mismatches === 0,
      traced: g.own.untraced === 0 && g.windows.untraced === 0 && g.requests.windows_untraced === 0 && g.requests.calls_differ === 0 && g.patient_first.untraced === 0,
      coded_only: g.coded_only.unlike_removal === 0 && g.coded_only.noted === 0,
    });
    const met = {total: verdict(total), mutants_caught: Object.values(mut).every(m => m.caught)};
    for (const [name, g] of Object.entries(groups)) met[name] = verdict(g);
    // All three groups must be present: a missing group is not met.
    const REQUIRED = ['page cohort', 'development seeds 5201-5230', 'fresh seeds 6303-6330'];
    met.groups_present = REQUIRED.every(n => groups[n]);
    const allMet = Object.entries(met).every(([k, v]) => typeof v === 'boolean' ? v : Object.values(v).every(Boolean));
    const report = {profile: 'd60-stop-grouping-census-1.0',
      rule: 'D60 rules 2, 3 and 6: the page (reconcile_v2) against the store\'s pairing of stops with orders, the merge classes against main, the ends against the store\'s exposure ends, the mutants, and the movement of the page\'s own search, index periods, store requests and patient-first comparison',
      base: BASE, cohorts: Object.fromEntries(cohorts.map(([l, text]) => [l, shaText(text)])), seeds_declared: seeds,
      totals: total, groups, per_cohort: per, mutants: mut, met, all_met: allMet,
      artifacts: Object.fromEntries(['demos/mockups/d60_stop_grouping.cjs', 'demos/mockups/shared/core.js', 'demos/mockups/index_reference.py', 'demos/mockups/d53_coded_start.cjs', 'demos/mockups/d47_page.cjs'].map(f => [f, sha(f)])),
      contains_patient_level_data: false};
    if (output) fs.writeFileSync(path.resolve(root, output), J(report, null, 1) + '\n');
    for (const [k, v] of Object.entries(met)) console.error(`census ${k}: ${typeof v === 'boolean' ? (v ? 'met' : 'MISSED') : Object.entries(v).map(([c, ok]) => `${c} ${ok ? 'met' : 'MISSED'}`).join(', ')}`);
    console.error(`census: all_met ${allMet}`);
    if (!output) console.log(J({totals: total, mutants: mut, met}, null, 1));
  } finally { fs.rmSync(work, {recursive: true, force: true}); }
}

module.exports = {runPython, MUTANTS, REFERENCE_MUTANT, CASES, FUZZ, pageContext, pagePairs, storeFacts, storePairs, pairingDiffers, endsAgainstStore, mutants, mutate, classify};

if (require.main === module) {
  const what = process.argv[2];
  if (what === 'census') census(arg('--output', null));
  else { console.error('usage: node demos/mockups/d60_stop_grouping.cjs census [--output FILE] [--seeds A-B,C-D]'); process.exit(2); }
}
