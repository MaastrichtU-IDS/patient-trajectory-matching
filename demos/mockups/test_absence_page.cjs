'use strict';
/* W6: the page's absence matcher (trajectory/app.js `absenceDecision`), against an oracle that has none of its shortcuts.

   `absenceDecision` reads "no X recorded between A and B" at a full binding: exact over the recorded ranges alone, possible by
   the empty period, a staircase over records that share no variable with the binding or with each other, and branching over
   the rest, after dropping records no world puts inside. The oracle here builds the same network of variables and then
   tries every combination: the empty period or a before/after choice for every record of every absence, each checked by the
   page's own `consistent` (a Floyd-Warshall over the whole network, not `feasibleWith`'s touched nodes). Exact is the
   absence of any feasible "record inside" world, record by record. The two must agree on `exact` and `feasible` on every
   random case, with records that are the bound steps' own events (shared variables), records shared by two absences, and
   open ends; and a search budget too small to finish stops (never "none").

     node demos/mockups/test_absence_page.cjs

   Synthetic data only; the cases are drawn from string seeds `w6-dev-page-*`. */
const assert = require('node:assert/strict');
const {pageContext} = require('./d61_partial.cjs');

const page = pageContext({script: () => [500, {}]});
page.run(`state.matcher = 'browser'; state.store = null;`);

const summary = page.run(`(() => {
  const seeded = seed => { let x = 2166136261; for (const c of seed) x = Math.imul(x ^ c.charCodeAt(0), 16777619) >>> 0;
    return () => { x = Math.imul(x ^ (x >>> 15), 2246822507) >>> 0; x = Math.imul(x ^ (x >>> 13), 3266489909) >>> 0; return ((x ^= x >>> 16) >>> 0) / 4294967296; }; };
  let uid = 0;
  const cand = (rand, over = {}) => {
    const tight = rand() < 0.5, span = tight ? 12 : 40;   // half the cases crowd the records together, where the choices interact
    const e = Math.floor(rand() * span), width = rand() < 0.5 ? 0 : Math.floor(rand() * (tight ? 4 : 12)), point = rand() < 0.4;
    const fe = e + Math.floor(rand() * (tight ? 5 : 15)), open = rand() < 0.2;
    return {e, l: e + width, fe: point ? e : fe, fl: point ? e + width : open ? Infinity : fe + Math.floor(rand() * 20), point, item: {id: 'r' + (++uid)}, what: 'x', ...over};
  };
  const BIG = Infinity;
  // The oracle's network: the page's own compile, the records' variables added by hand.
  const oracle = (def, win, bind, recsByAbs) => {
    const comp = compile(def, win, bind, new Set());
    const vars = comp.vars.map(v => ({...v})), at = {...comp.at}, cons = comp.cons.slice();
    const add = (key, lo, hi) => { if (key in at) { const v = vars[at[key]]; v.lo = Math.max(v.lo, lo); v.hi = Math.min(v.hi, hi); } else { at[key] = vars.length; vars.push({lo, hi}); } return at[key]; };
    const abs = recsByAbs.map(({e, k, recs}) => {
      const rs = recs.map(c => {
        const key = eventKey(c), had = (key + '.s') in at, s = add(key + '.s', c.e, c.l); let f = s;
        if (!c.point) { f = add(key + '.f', c.fe, c.fl); if (!had) cons.push({i: s, j: f, lo: 0, hi: BIG, tag: 'self'}); }
        return {s, f};
      });
      const end = (id, pt) => at[isAnchor(id) ? id : comp.term[id][pt === 'end' ? 'f' : 's']];
      return {f: end(e.from, e.fromPoint), t: end(e.to, e.toPoint), rs};
    });
    const E = 1 / 1440, facts = cons.filter(c => c.tag === 'self');
    let exact = true;
    for (const a of abs) for (const r of a.rs) {
      const inside = [{i: a.f, j: a.t, lo: E, hi: BIG}, {i: r.s, j: a.t, lo: E, hi: BIG}, {i: a.f, j: r.f, lo: E, hi: BIG}];
      if (consistent({vars, cons: [...facts, ...inside]})) exact = false;
    }
    if (exact) return {exact: true, feasible: true};
    const go = (ai, ri, extra) => {
      if (ai === abs.length) return true;
      const a = abs[ai];
      if (ri === -1) {   // the empty period, or the non-empty one with every record before or after
        if (consistent({vars, cons: [...cons, ...extra, {i: a.t, j: a.f, lo: 0, hi: BIG}]}) && go(ai + 1, -1, [...extra, {i: a.t, j: a.f, lo: 0, hi: BIG}])) return true;
        return go(ai, 0, [...extra, {i: a.f, j: a.t, lo: E, hi: BIG}]);
      }
      if (ri === a.rs.length) return go(ai + 1, -1, extra);
      const r = a.rs[ri];
      for (const c of [{i: r.f, j: a.f, lo: 0, hi: BIG}, {i: a.t, j: r.s, lo: 0, hi: BIG}]) {
        const now = [...extra, c];
        if (consistent({vars, cons: [...cons, ...now]}) && go(ai, ri + 1, now)) return true;
      }
      return false;
    };
    return {exact: false, feasible: consistent({vars, cons}) && go(0, -1, [])};
  };
  const result = {cases: 0, exact: 0, possible: 0, impossible: 0, linked: 0, shared: 0, stopped: 0, disagreements: []};
  const win = {start: 0, end: 200};
  const def = rand => {
    const two = rand() < 0.4;
    return {...defaultDef(), nodes: [{id: 'A', concept: 'seizure', occ: 'any'}, {id: 'B', concept: 'status_epilepticus', occ: 'any'}, {id: 'C', concept: 'dravet', occ: 'any'}],
      edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: rand() < 0.3 ? 15 : null, unit: 'day', ...(rand() < 0.4 ? {fromPoint: 'end'} : {})},
              {from: 'A', to: 'B', rel: 'absent', concept: 'antiseizure', ...(rand() < 0.3 ? {fromPoint: 'end'} : {}), ...(rand() < 0.2 ? {toPoint: 'end'} : {})},
              ...(two ? [{from: 'B', to: 'C', rel: 'absent', concept: 'valproate'}] : []), ...(rand() < 0.15 ? [{from: 'START', to: 'END', rel: 'absent', concept: 'valproate'}] : [])]};
  };
  for (let n = 0; n < 3000; n++) {
    const rand = seeded('w6-dev-page-' + n), d = def(rand);
    // A and B are courses or points (a medicine step reads its end; here every step is just a candidate with ranges).
    const bind = new Map([['A', cand(rand, rand() < 0.5 ? {point: false, fe: undefined} : {})], ['B', cand(rand)], ['C', cand(rand)]]);
    for (const c of bind.values()) if (c.fe === undefined) { c.fe = c.e + 3; c.fl = c.l + 9; }
    const abs = absenceEdges(d).map(({e, k}) => {
      const recs = Array.from({length: Math.floor(rand() * 6)}, () => cand(rand));
      // some records are the binding's own events (shared variables); a record may be listed by two absences
      if (rand() < 0.4) recs.push(bind.get(rand() < 0.5 ? 'A' : 'B'));
      return {e, k, recs};
    });
    const shared = abs.length > 1 && rand() < 0.5 ? abs[0].recs.slice(0, 1) : [];
    if (shared.length) { abs[1].recs.push(...shared); result.shared += 1; }
    const live = abs.filter(a => a.recs.length);
    if (!live.length) continue;
    const comp = compile(d, win, bind, new Set());
    if (!consistent(comp)) continue;
    const mine = absenceDecision(comp, bind, live, () => true), theirs = oracle(d, win, bind, live);
    result.cases += 1;
    if (live.some(a => a.recs.some(r => [...bind.values()].includes(r)))) result.linked += 1;
    result[theirs.exact ? 'exact' : theirs.feasible ? 'possible' : 'impossible'] += 1;
    if (mine.exact !== theirs.exact || (!theirs.exact && mine.feasible !== theirs.feasible) || mine.stopped)
      result.disagreements.push({n, mine: {exact: mine.exact, feasible: mine.feasible, stopped: mine.stopped}, theirs});
    // a budget of one check cannot decide a case that needs more: it stops, and never says "no binding"
    if (!theirs.exact) {
      let left = 1;
      const small = absenceDecision(comp, bind, live, () => left-- > 0);
      if (small.stopped) result.stopped += 1;
      else if (small.feasible !== theirs.feasible) result.disagreements.push({n, small: small.feasible, theirs, why: 'a stop read as a result'});
    }
  }
  return result;
})()`);

assert.deepEqual(summary.disagreements.slice(0, 5), [], 'the page\'s absence decision differs from the unshortcut oracle');
assert.ok(summary.cases >= 1000, `only ${summary.cases} cases ran`);
assert.ok(summary.exact >= 50 && summary.possible >= 300 && summary.impossible >= 50, `a thin mix: ${JSON.stringify(summary)}`);
assert.ok(summary.linked >= 200 && summary.shared >= 100, `too few cases with shared variables: ${JSON.stringify(summary)}`);
assert.ok(summary.stopped >= 100, `a one-check budget stopped only ${summary.stopped} times`);
console.log(`Absence matcher: ${summary.cases} random cases (${summary.exact} exact, ${summary.possible} possible, ${summary.impossible} no binding; ${summary.linked} with the binding's own events as records, ${summary.shared} with a record shared by two absences) equal the unshortcut oracle; a budget of one check stopped ${summary.stopped} times and never read a stop as a result.`);

/* The matcher end to end: an absence only removes bindings (never a better status than the same definition without it), and
   an absence with no record anywhere is the twin. */
const WINDOW = {start: {kind: 'birth'}, end: {kind: 'age', amount: 4, unit: 'year'}};
const mk = (nodes, edges) => ({window: WINDOW, scope: 'any', nodes, edges});
const statuses = definition => { page.context.__def = definition; return page.run(`(() => { const a = analyse(__def); if (a.errors.length) throw new Error(a.errors.join(' '));
  return Object.fromEntries([...state.patients.keys()].map(p => [p, matchPatient(p, __def, a).status])); })()`); };
const RANK = {exact: 0, possible: 1, relaxed: 2, unresolved: 3, none: 4, incomparable: 5, excluded: 6};
const A = {id: 'A', concept: 'seizure', occ: 'first'}, B = {id: 'B', concept: 'status_epilepticus', occ: 'any'};
const after = {from: 'A', to: 'B', rel: 'after', min: 0, max: '', unit: 'day'};
let changedPatients = 0;
for (const x of ['antiseizure', 'valproate', 'sodium_channel_blocker', 'seizure']) {
  const on = statuses(mk([A, B], [after, {from: 'A', to: 'B', rel: 'absent', concept: x}])), off = statuses(mk([A, B], [after]));
  for (const pid of Object.keys(on)) {
    if (on[pid] === 'relaxed' || off[pid] === 'relaxed') continue;   // a relaxed answer can move both ways
    assert.ok(RANK[on[pid]] >= RANK[off[pid]], `${pid} ${x}: ${on[pid]} with the absence, ${off[pid]} without it`);
    if (on[pid] !== off[pid]) changedPatients += 1;
  }
}
assert.ok(changedPatients > 0, 'no absence changed any patient: the check would be vacuous');
// an absence of an event no patient has is the twin: its answer is the twin's, patient by patient
assert.deepEqual(statuses(mk([A, B], [after, {from: 'A', to: 'B', rel: 'absent', concept: 'nusinersen'}])), statuses(mk([A, B], [after])));
console.log(`Absence matcher end to end: an absence only removes bindings (${changedPatients} patient results moved), and an absence of an event nobody has is its twin.`);
