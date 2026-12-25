'use strict';
/* W6: hand-built absence cases, each the smallest case that one planted bug in the page's matcher (or the page's reading of an
   end point) gets wrong. Used by test_absence_page.cjs (the page's `absenceDecision` against the cases' hand-worked answers
   and the unshortcut oracle) and by test_engine_parity.cjs (the same records through the engine, when it has absences).

   A case: `steps` (id -> a candidate: start [e, l], and for a span its end [fe, fl], fl null for an open end), `records`
   (id -> a record of X, same shape), `edges` (the page's own edges; an absent edge lists its records by id in `recs`, and a
   record whose id is a step's is that step's own event: one event, shared variables), and the answer worked by hand:
   `status` ('exact', 'possible', 'none'), and where it pins them `spends`: the checks the possible phase makes.
   Days; the engine's grid is minutes. */
const pt = (e, l = e) => ({e, l, point: true});
const span = (s, f) => ({e: s[0], l: s[1], fe: f[0], fl: f[1], point: false});

const CASES = {
  // B2. The record is A itself, bound: A's end is forced to B's start plus 5 or more, so "A ended before the period began"
  // is false, though A's end range alone (10 to 30) would let it. Treating a bound step's record as independent says possible.
  'a record that is a bound step: its end is tied to the period, not free': {
    steps: {A: span([0, 2], [10, 30]), B: pt(5, 15), C: pt(30, 40)}, records: {},
    edges: [{from: 'B', to: 'C', rel: 'after', min: 10}, {from: 'B', to: 'A', rel: 'after', min: 5, toPoint: 'end'},
            {from: 'B', to: 'C', rel: 'absent', recs: ['A']}],
    status: 'none'},
  // B2. One record in two absences: it must be before the first period and after the second, which is impossible
  // (the first period starts at 15, the second ends at 20, so after-the-second means s >= 20 and before-the-first e <= 15).
  'a record shared by two absences: before one and after the other cannot both hold': {
    steps: {P1: pt(15), P2: pt(55), P3: pt(5), P4: pt(20)}, records: {x: span([0, 40], [10, 30])},
    edges: [{from: 'P1', to: 'P2', rel: 'absent', recs: ['x']}, {from: 'P3', to: 'P4', rel: 'absent', recs: ['x']}],
    status: 'none'},
  // B1. The absence starts when A stops. A's end is 30 to 40 (its start is 15 to 19), so a record of X at 25 is before it in
  // every world: exact. Read from A's start it could lie inside.
  'an absence from a stop reads the stop, not the start': {
    steps: {A: span([15, 19], [30, 40])}, records: {y: pt(25)}, end: 60,
    edges: [{from: 'A', to: 'END', rel: 'absent', fromPoint: 'end', recs: ['y']}],
    status: 'exact'},
  // The unary filter: a record entirely after the period (r2) or entirely before it (r3) lies inside in no world and is
  // dropped, so only r1 is staircased: 3 boxes alone (the empty period fails), 1 more in the product = 4 checks.
  'records that no world puts inside are dropped before the staircase': {
    steps: {P1: pt(10), P2: pt(20)}, records: {r1: pt(5, 25), r2: pt(30, 35), r3: pt(0, 2)},
    edges: [{from: 'P1', to: 'P2', rel: 'absent', recs: ['r1', 'r2', 'r3']}],
    status: 'possible', spends: 4},
  // The same absence without the records to drop: the same 4 checks.
  'the same without them': {
    steps: {P1: pt(10), P2: pt(20)}, records: {r1: pt(5, 25)},
    edges: [{from: 'P1', to: 'P2', rel: 'absent', recs: ['r1']}],
    status: 'possible', spends: 4},
  // Two independent records whose boxes interact: x must be before the period or y after it, each alone forced one way.
  'independent records: a staircase of boxes': {
    steps: {P1: pt(10), P2: pt(20)}, records: {x: pt(0, 15), y: pt(12, 30)},
    edges: [{from: 'P1', to: 'P2', rel: 'absent', recs: ['x', 'y']}],
    status: 'possible'},
};

const G = 1440;
const grid = v => Math.round(v * G);
/* The engine's request for a case, as the page's engine route writes it: every step one `any` step with its one candidate,
   X's records as events named for the absence (`absent:<k>`), an event shared by name shared in its variables. */
function engineBody(c) {
  const ev = (id, o, concept) => ({id: `${concept}#${id}`, concepts: [concept], start: [grid(o.e), grid(o.l)], start_var: `ev:${id}.s`,
    ...(o.point ? {} : {end: [grid(o.fe), o.fl == null ? null : grid(o.fl)], end_var: `ev:${id}.f`})});
  const events = Object.entries(c.steps).map(([id, o]) => ev(id, o, id));
  const relations = [];
  c.edges.forEach((e, k) => {
    const pts = {...(e.fromPoint === 'end' ? {from_point: 'end'} : {}), ...(e.toPoint === 'end' ? {to_point: 'end'} : {})};
    if (e.rel === 'absent') {
      relations.push({id: `edge:${k}`, kind: 'absent', from: e.from, to: e.to, concept: `absent:${k}`, ...pts});
      for (const r of e.recs) events.push(ev(r, c.steps[r] || c.records[r], `absent:${k}`));
    } else relations.push({id: `edge:${k}`, kind: 'after', from: e.from, to: e.to, min: grid(e.min), ...pts});
  });
  return {query: {profile: 'trajectory-graph-1.0', scope: 'any', steps: Object.keys(c.steps).map(id => ({id, concept: id})), relations,
                  relaxations: [], budget: '0', search_budget: 1000},
          patients: [{patient_id: 'p', window: {start: 0, end: grid(c.end || 200)}, events}]};
}
module.exports = {CASES, engineBody};
