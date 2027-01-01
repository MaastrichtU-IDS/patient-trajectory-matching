'use strict';
/* Define a trajectory: the index period first, then a graph of steps and timing constraints.

   A sequence is a chain, a tree branches from one step into follow-ups with no order between
   them, and a graph lets a step depend on several earlier ones. All three are the same
   structure: steps bound to a patient's events, and constraints on the time between them.

   Each patient is matched as a simple temporal network. A step's time is the time of the
   event it is bound to, a variable bounded by the event's recorded range; a medicine also has
   an end. Steps bound to the same event share its time. Constraints are differences between
   variables. A binding is *possible* when some choice of times inside the recorded ranges
   satisfies every constraint jointly (checked exactly with shortest paths), and *exact* when
   every choice does. */

// D61: 'part' is a group of results (a none or not-comparable result with a recorded part), never a store status.
const ORDER = ['exact', 'possible', 'relaxed', 'incomparable', 'unresolved', 'part', 'none', 'excluded'];
const HIDDEN_BY_DEFAULT = ['none', 'excluded'];
const DEFAULT_FILTER = ORDER.filter(s => !HIDDEN_BY_DEFAULT.includes(s));
Object.assign(state, {lens: 'recorded', selected: null, def: null, results: [], filter: new Set(DEFAULT_FILTER), freeText: 'present',
  matcher: 'browser', engine: null, pending: false, engineError: null,
  // D37: the execution store under the page (its status, or why there is none), the last answer's identity, and
  // why this query fell back to the page's own search.
  limits: null, store: null, storeError: null, storeMeta: null, fallback: null, pageAnswers: new Map(),
  // D61: the partial answer's own fields (per-step counts, the rule), and whether it is still on its way.
  partial: null, partialPending: false});

const ANCHORS = {START: 'Index start', END: 'Index end'};
const STEP_KINDS = ['phenotype', 'diagnosis', 'medication', 'drug_class', 'gene', 'measurement'];
const MEASURE_UNIT = {seizure_frequency: 'per month', weight: 'kg', height: 'cm', head_circ: 'cm'};
const conceptKind = c => ({phenotype: 'occurrence', diagnosis: 'occurrence', medication: 'medicine', drug_class: 'medicine',
  gene: 'gene', measurement: 'measure'})[state.concepts[c]?.kind];
// A step reads `n.concept` (its first concept, a string) everywhere; W4's "or" adds `n.or`, the further alternatives, which only
// the candidates, `analyse`, the editor's label and the translator read. Only the translator writes the array the store takes.
const stepKind = n => conceptKind(n.concept);
const stepConcepts = n => [n.concept, ...(n.or || [])];
/* W17: a step with `polarity: 'absent'` asks for a documented absence, "X documented absent": it binds only negative items
   (core.js `negativeItems`, in `view.negatives`), a point each, of its concept or of an ancestor of it. A step without the
   field is present (every definition saved before W17 reads so). A negative step takes any, first or last; it has no end,
   no condition, no alternatives and no widening. */
const isNegative = n => !!n && n.polarity === 'absent';
const hasOr = n => Array.isArray(n.or) && n.or.length > 0;
const KIND_GROUP_KINDS = {occurrence: ['phenotype', 'diagnosis'], medicine: ['medication', 'drug_class']};
// What bounds the alternatives a step may list: the engine's 64, and on a hosted copy /api/limits' (8 a step, 16 a request). A
// served copy whose /api/limits is missing or unreadable (state.limitsFailed) may be a hosted one, so it keeps the hosted figures.
const HOSTED_ALTERNATIVES = {perStep: 8, total: 16};
const alternativesLimit = () => state.limits
  ? {perStep: state.limits.max_alternatives_per_step || HOSTED_ALTERNATIVES.perStep, total: state.limits.max_alternatives || HOSTED_ALTERNATIVES.total}
  : state.limitsFailed ? HOSTED_ALTERNATIVES : {perStep: 64, total: Infinity};
const SCOPES = {any: 'anywhere in the record', from_start: 'from the start of the index period onward',
  within: 'inside the index period', after: 'after the index period ends'};
const STATUS = {
  exact: ['■', 'Exact match'], possible: ['◧', 'Possible · times uncertain'], relaxed: ['▲', 'Relaxed'],
  incomparable: ['?', 'Not comparable'], unresolved: ['◌', 'Unresolved · search stopped'], none: ['○', 'No recorded match'],
  part: ['◐', 'Matches part · k of n steps'], excluded: ['–', 'No index period'],
};
const SEARCH_BUDGET = 40000;
const STOPPED = `the search stopped after ${SEARCH_BUDGET.toLocaleString('en')} attempts without finding or ruling out a match`;
// What a search that stopped early leaves open, for results it did not decide.
const STOPPED_NOTE = {possible: 'an exact binding may exist', relaxed: 'a cheaper or more certain relaxed match may exist',
  none: 'a relaxed match may exist'};

const TEMPLATES = {
  sequence: {
    label: 'Sequence', note: 'A, then B, then C: each step after the one before it.',
    nodes: [{id: 'A', concept: 'febrile_seizure', occ: 'first'}, {id: 'B', concept: 'sodium_channel_blocker', occ: 'first'},
            {id: 'C', concept: 'seizure_frequency', cond: 'rise', param: 2}],
    edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}, {from: 'B', to: 'C', rel: 'after', min: 0, max: 60, unit: 'day'}],
  },
  tree: {
    label: 'Tree', note: 'The first seizure branches into a genetic result and a sodium-channel blocker, in either order; the rise follows the blocker.',
    nodes: [{id: 'A', concept: 'seizure', occ: 'first'}, {id: 'B', concept: 'gene:SCN1A'}, {id: 'C', concept: 'sodium_channel_blocker', occ: 'first'},
            {id: 'D', concept: 'seizure_frequency', cond: 'rise', param: 2}],
    edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 2, unit: 'year'}, {from: 'A', to: 'C', rel: 'after', min: 0, max: 12, unit: 'month'},
            {from: 'C', to: 'D', rel: 'after', min: 0, max: 60, unit: 'day'}],
  },
  graph: {
    label: 'Graph', note: 'Stiripentol depends on two earlier steps: the rise while on a blocker, and the SCN1A result.',
    nodes: [{id: 'A', concept: 'seizure', occ: 'first'}, {id: 'B', concept: 'sodium_channel_blocker', occ: 'first'},
            {id: 'C', concept: 'seizure_frequency', cond: 'rise', param: 2}, {id: 'E', concept: 'gene:SCN1A'}, {id: 'D', concept: 'stiripentol', occ: 'any'}],
    edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}, {from: 'B', to: 'C', rel: 'during', grace: 30, unit: 'day'},
            {from: 'C', to: 'D', rel: 'after', min: 0, max: 18, unit: 'month'}, {from: 'E', to: 'D', rel: 'after', min: 0, max: 18, unit: 'month'}],
  },
  frequency: {
    label: 'Event frequency', note: 'At least 3 recorded seizures within 6 months, then a sodium-channel blocker within 6 months of the third.',
    nodes: [{id: 'A', concept: 'seizure', occ: 'count', n: 3, within: {amount: 6, unit: 'month'}}, {id: 'B', concept: 'sodium_channel_blocker', occ: 'first'}],
    edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 6, unit: 'month'}],
  },
};

// The Blank button's starting point.
const BLANK = {nodes: [{id: 'A', concept: 'seizure', occ: 'first'}], edges: []};

function defaultDef() {
  const t = clone(TEMPLATES.sequence);
  return {window: {start: {kind: 'event', event: 'seizure', which: 'first', n: 2, offset: 0, unit: 'month'}, end: {kind: 'span', amount: 24, unit: 'month'}},
          scope: 'from_start', nodes: t.nodes, edges: t.edges};
}

/* Structure */

const nodeById = def => Object.fromEntries(def.nodes.map(n => [n.id, n]));
const isAnchor = id => id in ANCHORS;
const finite = v => v !== '' && v != null && Number.isFinite(+v);

/* W5: timing from a medicine's stop, and how long it lasted. An `after` edge has `fromPoint` and `toPoint` ('start', the
   default, or 'end'); a medicine step may have `lasts: {min, max, unit}`. Only a medicine has a stop. A step whose end is read
   binds courses only: the page's medicine candidates are courses, so the store's "events that have an end" holds here by
   construction. */
const edgePoint = (e, side) => (side === 'from' ? e.fromPoint : e.toPoint) === 'end' ? 'end' : 'start';
const lastsOf = n => {
  const l = n.lasts;
  if (!l || !(finite(l.min) || finite(l.max))) return null;
  return {min: finite(l.min) ? toDays(+l.min, l.unit || 'day') : null, max: finite(l.max) ? toDays(+l.max, l.unit || 'day') : null};
};
const endRead = def => new Set([
  ...def.edges.filter(e => e.rel === 'after').flatMap(e => [edgePoint(e, 'from') === 'end' && !isAnchor(e.from) ? e.from : null, edgePoint(e, 'to') === 'end' ? e.to : null]),
  ...def.edges.filter(isAbsent).flatMap(e => [edgePoint(e, 'from') === 'end' && !isAnchor(e.from) ? e.from : null, edgePoint(e, 'to') === 'end' && !isAnchor(e.to) ? e.to : null]),
  ...def.nodes.filter(n => lastsOf(n)).map(n => n.id)].filter(Boolean));
/* W6: an absence, "no X recorded between A and B". An edge `{from, to, rel: 'absent', concept, or?, fromPoint?, toPoint?}`: `from`
   and `to` are steps or the anchors, `concept` and `or` are X (W4's list), the points are W5's. It orders nothing, so the
   cycle test, the shape and the order leave it out; it is read at a full binding by `absenceDecision`. The page says "not
   recorded" for it (a partial match's missing step is "not found"). */
const isAbsent = e => e.rel === 'absent';
const absenceEdges = def => def.edges.flatMap((e, k) => isAbsent(e) ? [{e, k}] : []);
const absenceConcepts = e => [e.concept, ...(e.or || [])];
const absenceItem = e => ({id: '@absence', concept: e.concept, ...(hasOr(e) ? {or: e.or} : {}), occ: 'any'});
const ABSENCE_KINDS = ['phenotype', 'diagnosis', 'medication', 'drug_class'];
const ABSENCES_HOSTED = 2, ABSENCES_LOCAL = 8;
const absenceLimit = () => state.limits || state.limitsFailed ? ABSENCES_HOSTED : ABSENCES_LOCAL;
const eventPlaced = w => !!w && (w.start.kind === 'event' || w.end.kind === 'event');
// An endpoint step with a condition entry in the store's sense (a value, a gene, a count, an Nth beyond the first).
// W17: a negative step (a gene's included) is a plain step, with no condition entry.
const conditionedEnd = n => !isNegative(n) && (['measure', 'gene'].includes(stepKind(n)) || n.occ === 'count' || ((n.occ === 'nth' || n.occ === 'nth_last') && Math.max(1, +n.n || 1) > 1));
const endName = (id, point) => isAnchor(id) ? `the ${ANCHORS[id].toLowerCase()}` : point === 'end' ? `${id} stops` : id;
function absenceText(e) {
  const x = absenceConcepts(e).map(c => c ? label(c).toLowerCase() : 'unset').join(' or ');
  return `no ${x} recorded between ${endName(e.from, e.fromPoint)} and ${endName(e.to, e.toPoint)}`;
}
const sentenceCase = text => text ? text[0].toUpperCase() + text.slice(1) : text;
// The first cell of a constraint row: a relation reads "<later step> <what it says>", an absence its own sentence.
const constraintLabel = e => isAbsent(e) ? esc(sentenceCase(absenceText(e))) : `<span class="tj-id">${esc(e.to)}</span> ${esc(edgeText(e))}`;
// The editor's two ready-made timings between a medicine and the next step (written as ordinary `after` edges).
const MEETS = {fromPoint: 'end', toPoint: 'start', min: 0, max: 0, unit: 'day'};
const BEFORE = {fromPoint: 'end', toPoint: 'start', min: 1, max: null, unit: 'day'};
const presetOf = e => e.rel !== 'after' || edgePoint(e, 'from') !== 'end' || edgePoint(e, 'to') !== 'start' ? e.rel
  : +e.min === 0 && e.min !== '' && e.min != null && +e.max === 0 && finite(e.max) ? 'meets'
  : +e.min === 1 && !finite(e.max) ? 'before' : e.rel;
const isMeets = e => e.rel === 'after' && presetOf(e) === 'meets';

function analyse(def) {
  const errors = [], warnings = [];
  const ids = def.nodes.map(n => n.id), byId = nodeById(def);
  const positive = def.edges.filter(e => !isAbsent(e));
  const inner = positive.filter(e => !isAnchor(e.from));
  def.nodes.forEach(n => { if (!stepKind(n)) errors.push(`Step ${n.id} has no event yet: search for one by name or code.`); });
  def.nodes.filter(hasOr).forEach(n => {
    const kind = stepKind(n), all = stepConcepts(n);
    if (!kind) return;
    if (all.some(c => !conceptKind(c))) errors.push(`Step ${n.id} lists an alternative that has no event yet: search for one or remove it.`);
    else if (new Set(all).size < 2) errors.push(`Step ${n.id} lists the same event twice: choose a different alternative or remove it.`);
    else if (new Set(all.map(conceptKind)).size > 1) errors.push(`Step ${n.id}: the alternatives must be of one kind (findings and diagnoses, or medicines and drug classes).`);
    if (kind === 'gene' || kind === 'measure') errors.push(`Step ${n.id}: "or" is not offered for a ${kind === 'gene' ? 'gene' : 'measurement'} step.`);
    if (n.occ === 'count' || (['nth', 'nth_last'].includes(n.occ) && +n.n > 1)) errors.push(`Step ${n.id}: "or" cannot be combined with a count or an Nth occurrence; choose any, first or last.`);
  });
  // W5: a duration belongs to a medicine course; it cannot be negative or backwards.
  def.nodes.forEach(n => {
    const l = n.lasts;
    if (!l || !(finite(l.min) || finite(l.max))) return;
    if (stepKind(n) !== 'medicine') errors.push(`Step ${n.id}: only a medicine has a duration.`);
    else if (n.occ === 'count') errors.push(`Step ${n.id} counts several records, so it has no single course to read a duration from.`);
    if ((finite(l.min) && +l.min < 0) || (finite(l.max) && +l.max < 0)) errors.push(`Step ${n.id}: a duration cannot be negative.`);
    if (finite(l.min) && finite(l.max) && +l.max < +l.min) errors.push(`Step ${n.id}: the longest duration is smaller than the shortest.`);
  });
  // W17: a documented absence is one statement at one time: no alternatives, no count or Nth beyond the first, no duration,
  // no stop to time from; and no window set from an event (the store refuses index windows with a negative step). The store
  // refuses each by the code named, and this page does not match such a definition.
  for (const n of def.nodes.filter(isNegative)) {
    if (stepKind(n) === 'measure') errors.push(`Step ${n.id}: a measurement carries a value condition, so it cannot be documented absent; only a finding, a diagnosis, a medicine or a gene (NEGATIVE_STEP_CONDITIONED).`);
    if (hasOr(n)) errors.push(`Step ${n.id}: a documented absence names one event, not alternatives (NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED).`);
    if (n.occ === 'count' || (['nth', 'nth_last'].includes(n.occ) && Math.max(1, +n.n || 1) > 1))
      errors.push(`Step ${n.id}: a documented absence takes any, first or last statement, not a count or an Nth (NEGATIVE_STEP_CONDITIONED).`);
    if (lastsOf(n)) errors.push(`Step ${n.id}: a documented absence is a statement at one time, so it has no duration (NEGATIVE_STEP_HAS_NO_END).`);
  }
  for (const e of def.edges) {
    const neg = id => id in byId && isNegative(byId[id]);
    if ((e.rel === 'during' && neg(e.from)) || ((e.rel === 'after' || isAbsent(e)) && ((edgePoint(e, 'from') === 'end' && neg(e.from)) || (edgePoint(e, 'to') === 'end' && neg(e.to)))))
      errors.push(`A constraint reads the stop of a documented absence, which is a statement at one time and has none (NEGATIVE_STEP_HAS_NO_END).`);
  }
  if (def.nodes.some(isNegative) && eventPlaced(def.window))
    errors.push('A documented absence cannot be asked for when the index window is set from an event: choose a window from birth, an age or a date (INDEX_WINDOW_NEGATIVE_UNSUPPORTED).');
  // The most alternatives this server takes (the engine's 64 a step; hosted, /api/limits' 8 a step and 16 a request).
  {
    const limit = alternativesLimit(), counted = def.nodes.filter(hasOr).filter(n => stepKind(n)).map(n => [n, new Set(stepConcepts(n).filter(Boolean)).size]);
    // W6: an absence's alternatives count toward the same caps.
    const absent = def.edges.map((e, k) => [e, k]).filter(([e]) => isAbsent(e) && hasOr(e)).map(([e, k]) => [{id: `of constraint ${k + 1}`}, new Set(absenceConcepts(e).filter(Boolean)).size]);
    counted.push(...absent);
    for (const [n, size] of counted) if (size > limit.perStep) errors.push(`Step ${n.id} lists ${size} alternatives; this server allows at most ${limit.perStep} in a step.`);
    const total = counted.reduce((sum, [, size]) => sum + size, 0);
    if (total > limit.total && counted.every(([, size]) => size <= limit.perStep)) errors.push(`The steps list ${total} alternatives in all; this server allows at most ${limit.total} in a query.`);
  }
  def.edges.forEach((e, k) => {
    const name = `Constraint ${k + 1}`;
    if (!(e.from in byId) && !isAnchor(e.from)) errors.push(`${name} starts from a step that no longer exists.`);
    if (!(e.to in byId) && !(isAbsent(e) && isAnchor(e.to))) errors.push(`${name} points to a step that no longer exists.`);
    if (e.from === e.to) errors.push(`${name} relates ${e.to} to itself.`);
    if (e.rel === 'during' && (isAnchor(e.from) || stepKind(byId[e.from] || {}) !== 'medicine')) errors.push(`${name}: "while taking" needs a medicine as its first step, because only a medicine has an end.`);
    if (e.rel === 'after' && finite(e.max) && finite(e.min) && +e.max < +e.min) errors.push(`${name}: the latest gap is smaller than the earliest.`);
    if (isAbsent(e)) {
      // W6: what X may be, which ends it may have, and where the index window forbids an anchor end.
      const all = absenceConcepts(e);
      if (!e.concept || all.some(c => !conceptKind(c))) errors.push(`${name}: choose the event that is not recorded (and give every alternative an event, or remove it).`);
      else if (all.some(c => !ABSENCE_KINDS.includes(state.concepts[c].kind))) errors.push(`${name}: only a finding, a diagnosis or a medicine can be not recorded, not a gene or a measurement.`);
      else if (new Set(all).size < all.length) errors.push(`${name} lists the same event twice: choose a different alternative or remove it.`);
      else if (new Set(all.map(conceptKind)).size > 1) errors.push(`${name}: the alternatives must be of one kind (findings and diagnoses, or medicines and drug classes).`);
      for (const id of [e.from, e.to]) if (id in byId && conditionedEnd(byId[id]))
        errors.push(`${name}: step ${id} has a condition of its own (a count, an Nth occurrence, a measurement or a gene), so an absence cannot start or end at it (ABSENCE_ON_CONDITIONED_STEP).`);
      if ((isAnchor(e.from) || isAnchor(e.to)) && eventPlaced(def.window))
        errors.push(`${name}: an absence cannot start or end at the window's edge when the window is set from an event (INDEX_WINDOW_ABSENCE_UNSUPPORTED).`);
    }
    if (e.rel === 'after' || isAbsent(e)) for (const [id, side] of [[e.from, 'from'], [e.to, 'to']]) {
      if (edgePoint(e, side) !== 'end') continue;
      if (isAnchor(id)) errors.push(`${name}: the ${ANCHORS[id].toLowerCase()} has no stop to time from.`);
      else if (id in byId && stepKind(byId[id]) !== 'medicine') errors.push(`${name}: only a medicine has a stop, and step ${id} is not one.`);
      else if (id in byId && byId[id].occ === 'count') errors.push(`${name}: step ${id} counts several records, so it has no single course to read a stop from.`);
    }
  });
  const nAbsences = absenceEdges(def).length;
  if (nAbsences > absenceLimit()) errors.push(`The definition has ${nAbsences} absences; this server allows at most ${absenceLimit()} (TOO_MANY_ABSENCES).`);
  const indeg = Object.fromEntries(ids.map(id => [id, 0])), outdeg = {...indeg}, adj = Object.fromEntries(ids.map(id => [id, []]));
  for (const e of inner) if (e.from in adj && e.to in adj && e.from !== e.to) { adj[e.from].push(e.to); indeg[e.to] += 1; outdeg[e.from] += 1; }
  const deg = {...indeg}, queue = ids.filter(id => !deg[id]), order = [];
  while (queue.length) { const id = queue.shift(); order.push(id); for (const t of adj[id]) if (--deg[t] === 0) queue.push(t); }
  if (order.length < ids.length) errors.push(`The constraints form a cycle (${ids.filter(id => !order.includes(id)).join(', ')}): a step cannot come after itself.`);
  const parent = Object.fromEntries(ids.map(id => [id, id]));
  const find = id => parent[id] === id ? id : (parent[id] = find(parent[id]));
  for (const e of inner) if (e.from in parent && e.to in parent) parent[find(e.from)] = find(e.to);
  const parts = new Set(ids.map(find)).size;
  const loose = ids.filter(id => !indeg[id] && !outdeg[id] && !positive.some(e => e.to === id));
  if (ids.length > 1 && loose.length) warnings.push(`${loose.join(', ')} ${loose.length > 1 ? 'are' : 'is'} not connected to any other step, so ${loose.length > 1 ? 'they match' : 'it matches'} independently.`);
  let shape = 'empty';
  if (errors.some(e => e.includes('cycle'))) shape = 'cycle';
  else if (ids.length === 1) shape = 'single step';
  else if (ids.length && parts === 1 && ids.every(id => indeg[id] <= 1 && outdeg[id] <= 1)) shape = 'sequence';
  else if (ids.length && parts === 1 && ids.every(id => indeg[id] <= 1)) shape = 'tree';
  else if (ids.length) shape = parts > 1 ? `graph in ${parts} separate parts` : 'graph';
  return {errors, warnings, shape, order, indeg, adj};
}

function nodeText(n) {
  const kind = stepKind(n), name = n.concept ? stepConcepts(n).map(c => c ? label(c).toLowerCase() : 'unset').join(' or ') : 'unset';
  if (isNegative(n) && kind) {
    // W17 (plan, section 10): what someone wrote, never that X did not happen; a gene step never reads "SCN1A absent".
    const which = n.occ && n.occ !== 'any' ? `${occurrenceText(n.occ, 1)} statement: ` : '';
    return kind === 'gene' ? `${which}no relevant ${label(n.concept)} variant documented` : `${which}${name} documented absent`;
  }
  if (kind === 'occurrence') {
    if (n.occ === 'count') return `${n.n || 2}× ${name} ${n.within === 'period' ? 'in the index period' : `within ${amountText(n.within.amount, n.within.unit)}`}`;
    return `${n.occ && n.occ !== 'any' ? occurrenceText(n.occ, n.n) + ' ' : ''}${name}`;
  }
  if (kind === 'medicine') {
    const one = c => state.concepts[c]?.kind === 'drug_class' ? `any ${c === 'sodium_channel_blocker' ? 'sodium-channel blocker' : label(c).toLowerCase()}` : label(c).toLowerCase();
    const what = hasOr(n) ? stepConcepts(n).map(c => c ? one(c) : 'unset').join(' or ') : state.concepts[n.concept].kind === 'drug_class' ? `any ${n.concept === 'sodium_channel_blocker' ? 'sodium-channel blocker' : name}` : name;
    const lasting = lastsOf(n) ? `, lasting ${lastsText(n.lasts)}` : '';
    return (n.occ && n.occ !== 'any' ? `${occurrenceText(n.occ, n.n)} start of ${what}` : `${what} started`) + lasting;
  }
  if (kind === 'gene') return `${label(n.concept)} variant reported`;
  if (kind === 'measure') return `${name} ${CONDITIONS[n.cond]}${relative(n.cond) ? '' : ' '}${n.param}${relative(n.cond) ? '' : ' ' + (MEASURE_UNIT[n.concept] || '')}`;
  return name;
}

const gapText = (e, v) => amountText(v, e.unit || 'day');
function lastsText(l) {
  const unit = l.unit || 'day', lo = finite(l.min) ? +l.min : null, hi = finite(l.max) ? +l.max : null;
  if (lo != null && hi != null) return `${lo}–${hi} ${unit}s`;
  return lo != null ? `at least ${amountText(lo, unit)}` : `at most ${amountText(hi, unit)}`;
}

function edgeText(e) {
  if (isAbsent(e)) return absenceText(e);
  if (e.rel === 'during') return `while taking ${e.from}${+e.grace ? ` (or within ${gapText(e, e.grace)} after it stops)` : ''}`;
  const lo = finite(e.min) ? +e.min : null, hi = finite(e.max) ? +e.max : null, unit = `${e.unit || 'day'}s`;
  const ref = (isAnchor(e.from) ? `the ${ANCHORS[e.from].toLowerCase()}` : e.from) + (edgePoint(e, 'from') === 'end' ? ' stops' : '');
  const preset = presetOf(e);
  const text = preset === 'meets' ? `the same day ${ref}`
    : preset === 'before' ? `at least ${gapText(e, 1)} after ${ref}`
    : lo != null && hi != null ? `${lo}–${hi} ${unit} after ${ref}`
    : lo != null ? `at least ${gapText(e, lo)} after ${ref}`
    : hi != null ? `at most ${gapText(e, hi)} after ${ref}` : `any time after ${ref}`;
  return edgePoint(e, 'to') === 'end' ? `stops ${text}` : text;
}

function reading(def, a) {
  if (a.errors.length || !def.nodes.length) return '';
  const byId = nodeById(def), positive = def.edges.filter(e => !isAbsent(e));
  let text;
  if (a.shape === 'sequence' && !positive.some(e => isAnchor(e.from))) {
    let id = a.order[0];
    const parts = [`${id} (${nodeText(byId[id])})`];
    for (;;) {
      const e = positive.find(x => x.from === id);
      if (!e) break;
      parts.push(e.rel === 'during' ? `then, while taking ${id}, ${e.to} (${nodeText(byId[e.to])})`
        : edgePoint(e, 'from') === 'end' || edgePoint(e, 'to') === 'end' ? `then ${e.to} (${nodeText(byId[e.to])}): ${edgeText(e)}`
        : `then ${edgeText(e).replace(/ after \w+$/, ' later')} ${e.to} (${nodeText(byId[e.to])})`);
      id = e.to;
    }
    text = parts.join(', ');
  } else {
    text = a.order.map(id => {
      const ins = positive.filter(e => e.to === id);
      return `${id}, ${nodeText(byId[id])}${ins.length ? ': ' + ins.map(edgeText).join(' and ') : ''}`;
    }).join('; ');
  }
  const none = absenceEdges(def).map(({e}) => `${sentenceCase(absenceText(e))}. `).join('');
  return `${text}. ${none}Every step falls ${SCOPES[def.scope]}.`;
}

/* Candidates: the events a step can be bound to in one patient */

// `sure` (W18, plan §2.3): false when the candidate may not be the step's event (an uncertain first, last or Nth, or a count
// run that is only possible); a binding on one is at most possible (the cap, `capped`).
const point = (e, l, what, item, sure = true) => ({e, l, fe: e, fl: l, what, item, point: true, sure});
const relaxedParam = n => relative(n.cond) ? Math.max(1.1, Math.round(n.param * 7.5) / 10) : +(n.param * (n.cond === 'above' ? 0.9 : 1.1)).toFixed(2);

// W18 performance: a step's candidates are built once per view, step, relaxation of that step, window, setting, switch state
// and concept table, and shared (the search and its callers only read them).
const CANDIDATE_MEMO = new WeakMap();
function candidates(view, n, relax, win) {
  let memo = CANDIDATE_MEMO.get(view);
  if (!memo || memo.concepts !== state.concepts) { CANDIDATE_MEMO.set(view, memo = new Map()); memo.concepts = state.concepts; }
  const key = JSON.stringify([n, relax.has(`node:${n.id}`), relax.has(`count:${n.id}`), win.start, win.end, win.startLo, win.startHi, win.endLo,
                              win.endHi, state.freeText, TIME_FIX, TIME_PLANT.name]);
  let out = memo.get(key);
  if (out === undefined) memo.set(key, out = buildCandidates(view, n, relax, win));
  return out;
}
function buildCandidates(view, n, relax, win) {
  if (isNegative(n)) return negativeCandidates(view, n);
  const q = {freeText: state.freeText};
  // Under "Coded records only" each item as its coded records alone make it (D53, core.js's searchable).
  const items = searchable(view, q);
  const kind = stepKind(n);
  let out = [];
  if (kind === 'occurrence') {
    // An "or" step has no `node:` relaxation (relaxOptions); an item that carries two alternatives is one candidate (filtered once).
    const targets = relax.has(`node:${n.id}`) ? [state.concepts[n.concept].parents[0] || n.concept] : stepConcepts(n);
    const evs = items.filter(i => (i.kind === 'phenotype' || i.kind === 'diagnosis') && i.time.best && targets.some(t => isA(conceptFor(i, q), t)))
      .sort((a, b) => a.time.best.e - b.time.best.e);
    if (n.occ === 'count') {
      // The step happens when the count is reached: at the Nth event of a run inside the span.
      const need = Math.max(1, (+n.n || 2) - (relax.has(`count:${n.id}`) ? 1 : 0));
      // W18 (plan §2.6, switch count): the pool holds the items that may lie in the period (over every placement of it);
      // a run is sure only when its items are certainly distinct events (no possibly-same pair, §2.4), certainly within
      // the span and, for the period, certainly inside it; the count is reached at the run's latest time.
      const sLo = win.startLo ?? win.start, sHi = win.startHi ?? win.start, eLo = win.endLo ?? win.end, eHi = win.endHi ?? win.end;
      const pool = n.within === 'period' ? evs.filter(i => i.time.best.l >= sLo && i.time.best.e <= eHi) : evs;
      const span = n.within === 'period' ? Infinity : toDays(n.within.amount, n.within.unit);
      const inside = i => TIME_PLANT.name === 'pool_partial' ? i.time.best.l >= sLo && i.time.best.e <= eHi : i.time.best.e >= sHi && i.time.best.l <= eLo;
      const seen = new Set();
      for (let a = 0; a + need - 1 < pool.length; a++) {
        const first = pool[a], last = pool[a + need - 1];
        if (last.time.best.e - first.time.best.l > span || seen.has(last.id)) continue;
        seen.add(last.id);
        const what = `${need} × ${last.display.toLowerCase()}, ${ageText(first.time.best.e)}–${ageText(last.time.best.e)}`;
        if (!TIME_FIX.count) { out.push(point(last.time.best.e, last.time.best.l, what, last)); continue; }
        const run = pool.slice(a, a + need);
        const within = TIME_PLANT.name === 'count_favourable' || Math.max(...run.map(i => i.time.best.l)) - first.time.best.e <= span;
        const distinct = run.every((x, j) => run.every((y, m) => m <= j || !(x.sameAs || []).includes(y.id)));
        const sure = within && distinct && (n.within !== 'period' || run.every(inside));
        const at = TIME_PLANT.name === 'run_time_last' ? last.time.best
          : {e: Math.max(...run.map(i => i.time.best.e)), l: Math.max(...run.map(i => i.time.best.l))};
        out.push({...point(at.e, at.l, what, last, sure), run: run.map(i => i.id)});
      }
    } else out = evs.map(i => point(i.time.best.e, i.time.best.l, i.display, i));
  } else if (kind === 'medicine') {
    const isClass = state.concepts[n.concept].kind === 'drug_class';
    const cls = isClass ? n.concept : relax.has(`node:${n.id}`) ? classesOf(n.concept).find(k => k !== 'antiseizure') : null;
    // Each alternative by its own class or identity (an "or" step has no `node:` relaxation, so `cls` is the first's class alone).
    const matches = hasOr(n) ? i => stepConcepts(n).some(c => state.concepts[c].kind === 'drug_class' ? classesOf(i.concept).includes(c) : i.concept === c)
      : i => cls ? classesOf(i.concept).includes(cls) : i.concept === n.concept;
    out = items.filter(i => i.kind === 'medication' && i.med.start && matches(i))
      .map(i => {
        const m = i.med;
        return {e: m.start.e, l: m.start.l, fe: m.end ? m.end.e : view.lastContact, fl: m.end ? m.end.l : Infinity, item: i, point: false,
                what: `${i.display}, ${ageText(m.start.e)}${m.end ? `–${ageText(m.end.e)}` : ' onward'}`};
      });
  } else if (kind === 'gene') {
    out = items.filter(i => i.kind === 'genetic' && i.concept === n.concept).flatMap(i => {
      const h = i.gene.history.find(x => !GENE_NEGATIVE.includes(x.classification));  // D-W17-4: NRV, benign and likely benign pass
      return h ? [point(h.recorded, h.recorded, `${i.gene.gene} ${h.classification}`, i)] : [];
    });
  } else if (kind === 'measure') {
    const param = relax.has(`node:${n.id}`) ? relaxedParam(n) : +n.param;
    out = measureEvents(view.series[n.concept] || [], n.cond, param).map(r => ({...r, fe: r.e, fl: r.l, point: true, measure: true}));
  }
  out.sort((a, b) => a.e - b.e);
  // "Last" counts back from the latest possible start, then the earliest, as the engine does (D30): an event known
  // only to lie somewhere in a long range may well be the latest.
  if (n.occ === 'last' || n.occ === 'nth_last') out.sort((a, b) => a.l - b.l || a.e - b.e);
  return n.occ === 'count' ? out : ordered(out, n.occ || 'any', n.n);
}

/* W18 (plan §2.3, switch order): first, last, Nth and Nth from last over candidates whose times are ranges. Ranks count
   events: the certain side of an item X is the number of distinct possibly-same clusters holding a candidate certainly
   before X (two identical points are ordered by `out`'s order, as the engine breaks that tie), the possible side the
   number of candidates possibly before X. X is a possible target when certain <= N - 1 <= possible, and sure when both are
   N - 1 and there are at least N clusters. The result is the possible targets, each with `sure`; `order` carries what
   `withEnvelope` needs. Switch off: the old pick by sort order, as if the order were certain. */
const clusterOf = c => c.item ? (c.item.cluster ?? c.item.id) : `measure:${c.record_id}`;
function ordered(out, which, n) {
  if (!['first', 'last', 'nth', 'nth_last'].includes(which)) return out;
  if (!TIME_FIX.order || TIME_PLANT.name === 'order_certain') return pickOccurrence(out, which, n);
  const k = rankOf(which, n), fwd = forwardOf(which);
  const tie = (y, x) => y.e === y.l && x.e === x.l && y.e === x.e;
  // y certainly before x (for the last: certainly after), by their start ranges
  const before = (iy, ix) => { const y = out[iy], x = out[ix];
    return fwd ? (y.l < x.e || (tie(y, x) && iy < ix)) : (y.e > x.l || (tie(y, x) && iy > ix)); };
  const clusters = new Set(out.map(clusterOf)).size;
  const targets = [];
  out.forEach((x, ix) => {
    const certain = new Set(), items = TIME_PLANT.name === 'nth_items';
    let possible = 0;
    // (W18 performance: once more than N - 1 events are certainly before X, X is no target; stop counting.)
    for (let iy = 0; iy < out.length && certain.size <= k - 1; iy++) {
      if (iy === ix) continue;
      if (before(iy, ix)) certain.add(items ? iy : clusterOf(out[iy]));
      if (!before(ix, iy)) possible += 1;
    }
    if (certain.size <= k - 1 && k - 1 <= possible)
      targets.push({...x, sure: certain.size === k - 1 && possible === k - 1 && clusters >= k && x.sure !== false});
  });
  const sure = targets.find(t => t.sure);
  const result = sure ? [sure] : targets.map(t => ({...t, ordering: {which, n: k, of: targets.length}}));
  // (W18 performance: the envelope is placed when first read.)
  let envelope;
  result.order = {which, n: k, sure: !!sure,
                  get envelope() { return envelope === undefined ? (envelope = orderEnvelope(out.map(c => ({e: c.e, l: c.l, cluster: clusterOf(c)})), which, k)) : envelope; }};
  return result;
}

/* W18 (plan §2.3): where the order is uncertain, every possible target is a point and no other step of the request has
   any of them among its candidates, the step's candidate is one point over the range the true Nth event's start can take
   (`orderEnvelope`), with a variable of its own: an exact over it holds for the true event, as the engine's D30 point does.
   `cands` is every step's candidate list, in `ids`' order. */
function withEnvelope(cands, ids) {
  return cands.map((list, k) => {
    const o = list.order;
    // A negative step keeps its possible targets: what it binds must be one of the patient's negative items (ledger #104).
    if (!o || o.sure || !o.envelope || !list.length || !list.every(c => c.point) || list.some(c => c.item?.negative)) return list;
    // T9: a possibly-same partner of a target, reached through another step, shares it too.
    const mine = new Set(list.flatMap(c => c.item ? [c.item.id, ...(c.item.sameAs || [])] : []));
    const shared = TIME_PLANT.name !== 'envelope_unsafe' && cands.some((other, j) => j !== k && other.some(c => c.item && mine.has(c.item.id)));
    if (shared) return list;
    const first = list[0].item || {};
    const item = {id: `@order:${ids[k]}:${o.which}:${o.n}`, synthetic: true, kind: first.kind, display: first.display, concept: first.concept,
                  recs: [], mentions: [], sameAs: [], cluster: `@order:${ids[k]}`, time: {best: o.envelope, env: o.envelope, spans: []}};
    const out = [{...point(o.envelope.e, o.envelope.l, `${occurrenceText(o.which, o.n)} ${(first.display || '').toLowerCase()} (over the times its records allow)`, item, true), envelope: true}];
    out.order = o;
    return out;
  });
}

// W18 (plan §10): what the drawer says where the page's times leave a result possible: an index period placed by an event
// known only within a range, an uncertain order, a count whose run is not sure, and bound items that may be one happening.
function timeNotes(r) {
  const out = [], w = r.win;
  if (r.ownSearch) out.push('This patient\'s index period is placed by an event known only within a range, so this page answered with its own search (the engine takes the period as one time).');
  if (w && !w.reason && w.startHi - w.startLo > 1e-9) out.push(`The period starts at an event recorded as between ${ageText(w.startLo)} and ${ageText(w.startHi)}.`);
  if (w && !w.reason && w.sure === false) out.push('The event that places the period may not exist: fewer of its recorded events than its rank may be distinct (some may be the same event), so the result is at most possible.');
  if (w && !w.reason && w.endHi - w.endLo > 1e-9) out.push(`The period ends at an event recorded as between ${ageText(w.endLo)} and ${ageText(w.endHi)}.`);
  if (!r.best) return out;
  for (const [id, c] of r.best.bind) {
    if (c.envelope) out.push(`${id}: which event is ${occurrenceText(c.item.id.split(':')[2], +c.item.id.split(':')[3])} is not certain; the step is timed over every time its records allow (${ageText(c.e)}${c.l - c.e > 2 ? '–' + ageText(c.l) : ''}).`);
    else if (c.sure === false && c.run) out.push(`${id}: the count is possible: the events' times leave the gap uncertain, or two of them may be the same event.`);
    else if (c.sure === false && c.ordering) out.push(`${id}: which ${(c.item?.display || 'event').toLowerCase()} is ${occurrenceText(c.ordering.which, c.ordering.n)} is not certain: ${c.ordering.of} recorded events could be. The result is possible.`);
  }
  const bound = [...r.best.bind].filter(([, c]) => c.item);
  bound.forEach(([ia, a], i) => bound.forEach(([ib, b], j) => {
    if (j > i && a.item.id !== b.item.id && (a.item.sameAs || []).includes(b.item.id))
      out.push(`${a.item.display} (${ia}) may be the same happening as ${b.item.display} (${ib}); where that matters the result is possible.`);
  }));
  return out;
}

// W18 (T20): for the drawer, each bound letter mention shown beside the one recorded happening it may be the same as.
// Display only: matching never reads it.
function hintNotes(view, r) {
  if (!r.best) return [];
  return [...r.best.bind].filter(([, c]) => c.item && view.byId.has(c.item.id)).flatMap(([id, c]) => {
    const j = sameHint(view, view.byId.get(c.item.id));
    return j ? [`${id}: ${c.item.display}, from a letter, may be the same as ${j.display}${hintAt(j) != null ? ` recorded at ${ageText(hintAt(j))}` : ''}.`] : [];
  });
}

// The cap (W18, plan §2.3): a binding is exact only if every bound candidate is sure and no two bound items are marked
// possibly the same happening (§2.4).
function capped(bind, win) {
  if (win && win.sure === false) return true;   // T7: the window's anchor may not exist
  const cs = [...bind.values()];
  if (cs.some(c => c.sure === false)) return true;
  if (!TIME_FIX.dup || TIME_PLANT.name === 'dup_sure') return false;
  const items = cs.map(c => c.item).filter(Boolean);
  return items.some((a, i) => items.some((b, j) => j > i && a.id !== b.id && (a.sameAs || []).includes(b.id)));
}

/* Temporal network: variables are the bound events' starts and ends; constraints bound x_j − x_i.

   Variables belong to events, not steps: one event bound to two steps has one time. Each
   step's candidates are rebuilt for that step, so an event is recognised by what it is --
   the recorded item (or measurement record), as a point or a span -- not by object
   identity. The same key names the event's variables in engine requests. If two steps ever
   see one event with different ranges, its time lies in both, as in the engine. */

const eventKey = c => `${c.item ? `item:${c.item.id}` : `measure:${c.record_id}`}|${c.point ? 'point' : 'span'}`;

function compile(def, win, bind, relax) {
  const vars = [], at = {}, cons = [], term = {};
  const add = (key, lo, hi) => {
    if (key in at) { const v = vars[at[key]]; v.lo = Math.max(v.lo, lo); v.hi = Math.min(v.hi, hi); }
    else { at[key] = vars.length; vars.push({lo, hi}); }
  };
  // W18 (plan §2.5): the window's ends are ranges over every placement, linked when one time places both (windowRanges).
  add('START', win.startLo ?? win.start, win.startHi ?? win.start);
  add('END', win.endLo ?? win.end, win.endHi ?? win.end);
  if (win.link != null) cons.push({i: at.START, j: at.END, lo: win.link, hi: win.link, tag: 'self'});
  for (const [id, c] of bind) {
    const k = eventKey(c);
    add(`${k}.s`, c.e, c.l);
    if (!c.point) add(`${k}.f`, c.fe, c.fl);
    term[id] = {s: `${k}.s`, f: c.point ? `${k}.s` : `${k}.f`};  // a point ends when it starts
  }
  const ref = (id, part) => isAnchor(id) ? id : term[id][part];
  const exact = {at, term};
  const C = (i, j, lo, hi, tag) => cons.push({i: at[i], j: at[j], lo, hi, tag});
  for (const [id, c] of bind) {
    if (!c.point) C(term[id].s, term[id].f, 0, Infinity, 'self');
    if (def.scope === 'from_start' || def.scope === 'within') C('START', term[id].s, 0, Infinity, 'scope');
    if (def.scope === 'within') C(term[id].s, 'END', 0, Infinity, 'scope');
    if (def.scope === 'after') C('END', term[id].s, 0, Infinity, 'scope');
  }
  // W5: a duration is end minus start of the step's own course.
  for (const n of def.nodes) {
    const l = lastsOf(n);
    if (l && bind.has(n.id) && !bind.get(n.id).point) C(term[n.id].s, term[n.id].f, l.min ?? -Infinity, l.max ?? Infinity, 'duration');
  }
  def.edges.forEach((e, k) => {
    const ok = id => isAnchor(id) || bind.has(id);
    if (isAbsent(e) || !ok(e.from) || !ok(e.to)) return;  // an absence is no constraint: absenceDecision reads it
    if (e.rel === 'after') {
      const hi = finite(e.max) ? toDays(e.max, e.unit) * (relax.has(`edge:${k}`) ? 1.5 : 1) : Infinity;
      C(ref(e.from, edgePoint(e, 'from') === 'end' ? 'f' : 's'), ref(e.to, edgePoint(e, 'to') === 'end' ? 'f' : 's'), finite(e.min) ? toDays(e.min, e.unit) : -Infinity, hi, k);
    } else {
      C(ref(e.from, 's'), ref(e.to, 's'), 0, Infinity, k);
      C(ref(e.from, 'f'), ref(e.to, 's'), -Infinity, toDays(+e.grace || 0, e.unit) + (relax.has(`edge:${k}`) ? 30 : 0), k);
    }
  });
  return {vars, cons, ...exact};
}

// Shortest paths with variable k at index k + 1 and time zero at 0: d[i + 1][j + 1] is the
// largest x_j − x_i the constraints allow.
function distances(vars, cons) {
  const n = vars.length + 1;
  const d = Array.from({length: n}, (_, i) => Array.from({length: n}, (_, j) => i === j ? 0 : Infinity));
  vars.forEach((v, k) => { d[0][k + 1] = Math.min(d[0][k + 1], v.hi); d[k + 1][0] = Math.min(d[k + 1][0], -v.lo); });
  for (const c of cons) {
    d[c.i + 1][c.j + 1] = Math.min(d[c.i + 1][c.j + 1], c.hi);
    d[c.j + 1][c.i + 1] = Math.min(d[c.j + 1][c.i + 1], -c.lo);
  }
  const t = tol();
  for (let k = 0; k < n; k++) for (let i = 0; i < n; i++) {
    if (d[i][k] === Infinity) continue;
    // W17: a tightening smaller than the tolerance (tol) is rounding, not a constraint: taking it lets the error of minute times held
    // as fractions of a day grow round every cycle until a sound binding reads as impossible (crafted cohort, C022)
    for (let j = 0; j < n; j++) if (d[i][k] + d[k][j] < d[i][j] - t) d[i][j] = d[i][k] + d[k][j];
  }
  return d;
}

/* W18 performance: `distances` again, in one flat Float64Array (row-major, n x n), with the same operations in the same order,
   so every value is bit-identical to it. With `stop`, it returns null as soon as a diagonal entry falls below -1e-9: entries
   only ever decrease, so the closed network's diagonal would fall below it too (`consistent` would be false). The search
   reuses one buffer for that check; `certainCon`'s facts get their own. */
let CLOSURE_BUFFER = new Float64Array(64);
function closure(vars, cons, stop) {
  const n = vars.length + 1, nn = n * n;
  if (stop && CLOSURE_BUFFER.length < nn) CLOSURE_BUFFER = new Float64Array(nn);
  const d = stop ? CLOSURE_BUFFER : new Float64Array(nn);
  d.fill(Infinity, 0, nn);
  for (let i = 0; i < n; i++) d[i * n + i] = 0;
  for (let k = 0; k < vars.length; k++) {
    const v = vars[k], a = k + 1, b = (k + 1) * n;
    d[a] = Math.min(d[a], v.hi); d[b] = Math.min(d[b], -v.lo);
  }
  for (const c of cons) {
    const a = (c.i + 1) * n + c.j + 1, b = (c.j + 1) * n + c.i + 1;
    d[a] = Math.min(d[a], c.hi); d[b] = Math.min(d[b], -c.lo);
  }
  const t = tol();
  for (let k = 0; k < n; k++) {
    const kn = k * n;
    for (let i = 0; i < n; i++) {
      const row = i * n;
      if (d[row + k] === Infinity) continue;
      for (let j = 0; j < n; j++) if (d[row + k] + d[kn + j] < d[row + j] - t) d[row + j] = d[row + k] + d[kn + j];
      if (stop && d[row + i] < -1e-9) return null;
    }
  }
  return {n, d};
}
const consistent = ({vars, cons}) => closure(vars, cons, true) !== null;

// A constraint is certain when every choice of times holds it: the recorded ranges, each
// event ending at or after it starts, alone bound x_j − x_i inside [lo, hi]. Two terms on
// one variable differ by exactly zero.
function certainCon(net, c) {
  net.facts ||= closure(net.vars, net.cons.filter(x => x.tag === 'self'), false);
  const {n, d} = net.facts;
  return -d[(c.j + 1) * n + c.i + 1] >= c.lo && d[(c.i + 1) * n + c.j + 1] <= c.hi;
}
const certainAll = net => net.cons.filter(c => c.tag !== 'self').every(c => certainCon(net, c));

/* W6: absences, at a full binding. The records of X are the page's candidates for X, as every step's are (so "Coded records
   only" leaves mentions out, and a medicine's courses end at the last contact or later). A record lies inside the period
   when f < t, s < t and e > f on the engine's grid (one minute is the least gap), so a record that is also a bound step is
   one record with its variables shared, and an endpoint's own point is never inside.
   - exact: no record can lie inside in any world the recorded ranges allow (the facts alone, as `certainCon` reads them);
   - possible: some world that satisfies the constraints puts the period empty, or every record before its start or after
     its end. A record that shares no variable with the binding or with another record of X is independent: only its
     earliest end and latest start matter, so they form a staircase of at most k + 1 boxes, each two unary bounds. A record
     that shares one (it is a bound step's event, or another absence lists it) is branched on, before or after. A record
     that no world puts inside is dropped first. The boxes of each absence are checked alone, and only the survivors are
     combined across absences.
   - every network check of the possible phase spends one step of the search budget, so a spent budget stops the search
     (`truncated`): never "no match". The exact phase spends none, as in the engine. */
const ABS_EPS = 1 / 1440, ABS_TOL_W17 = 1e-9;
// W18 plan §5 (abs_tol_off): the plant takes W17's rounding tolerance away, to show the tests still catch it.
const tol = () => TIME_PLANT.name === 'abs_tol_off' ? 0 : ABS_TOL_W17;
const ABS_STOPPED = Symbol('stopped');

// Is the closed network D (`distances`: index 0 is time zero, variable k is k + 1) consistent with these added constraints
// [i, j, lo, hi] (x_j - x_i in [lo, hi])? A negative cycle through the added edges is made of added edges and shortest
// paths of D between the nodes they touch, so only those nodes are searched.
function feasibleWith(D, extras) {
  const nodes = [...new Set(extras.flatMap(x => [x[0], x[1]]))], at = new Map(nodes.map((n, k) => [n, k]));
  const g = nodes.map(a => nodes.map(b => D[a][b]));
  for (const [i, j, lo, hi] of extras) {
    const a = at.get(i), b = at.get(j);
    if (hi < g[a][b]) g[a][b] = hi;
    if (-lo < g[b][a]) g[b][a] = -lo;
  }
  const t = tol();
  for (let k = 0; k < nodes.length; k++) for (let i = 0; i < nodes.length; i++) {
    if (g[i][k] === Infinity) continue;
    for (let j = 0; j < nodes.length; j++) if (g[i][k] + g[k][j] < g[i][j] - t) g[i][j] = g[i][k] + g[k][j];
  }
  return g.every((row, k) => row[k] >= -t);
}

// The absences with a record in this patient: [{e, k, recs}]. An absence with no record holds in every world and is left out
// (the engine's twin path); an absence whose end is not bound (a step left out) is not read.
// An absence the request forces empty (the engine's `forced_empty`, S5 iv): from P to Q, with an "after" from Q to P at the
// same points and a least gap of 0 or more. In every world where the request holds the period is empty and holds nothing, so
// dropping it is an identity (the page never lowers a least gap in a relaxation).
function forcedEmpty(def) {
  const side = (e, s) => isAnchor(e[s]) ? null : edgePoint(e, s);
  const forced = new Set(def.edges.filter(e => e.rel === 'after' && finite(e.min) && +e.min >= 0).map(e => [e.to, side(e, 'to'), e.from, side(e, 'from')].join('|')));
  return new Set(absenceEdges(def).filter(({e}) => forced.has([e.from, side(e, 'from'), e.to, side(e, 'to')].join('|'))).map(({k}) => k));
}
function absencesOf(view, def, win, stepIds) {
  const vacuous = forcedEmpty(def);
  return absenceEdges(def).filter(({e, k}) => !vacuous.has(k) && (isAnchor(e.from) || stepIds.has(e.from)) && (isAnchor(e.to) || stepIds.has(e.to)))
    .map(({e, k}) => ({e, k, recs: candidates(view, absenceItem(e), new Set(), win)})).filter(a => a.recs.length);
}

// {exact, feasible, stopped, each: [{k, exact}]} for a full binding. `spend` takes one step of the budget and says whether
// the budget is still there.
function absenceDecision(comp, bind, absences, spend, withPossible = true) {
  const vars = comp.vars.map(v => ({...v})), at = {...comp.at}, cons = comp.cons.slice();
  const addVar = (key, lo, hi) => {
    if (key in at) { const v = vars[at[key]]; v.lo = Math.max(v.lo, lo); v.hi = Math.min(v.hi, hi); }
    else { at[key] = vars.length; vars.push({lo, hi}); }
    return at[key];
  };
  const bound = new Set([...bind.values()].map(eventKey)), listed = new Map();
  const list = absences.map(({e, k, recs}) => {
    const end = (id, point) => 1 + (isAnchor(id) ? at[id] : at[comp.term[id][point === 'end' ? 'f' : 's']]);
    const rs = recs.map(c => {
      const key = eventKey(c), had = `${key}.s` in at, s = addVar(`${key}.s`, c.e, c.l);
      let f = s;
      if (!c.point) { f = addVar(`${key}.f`, c.fe, c.fl); if (!had) cons.push({i: s, j: f, lo: 0, hi: Infinity, tag: 'self'}); }
      listed.set(key, (listed.get(key) || 0) + 1);
      return {s: s + 1, f: f + 1, key};
    });
    return {k, f: end(e.from, e.fromPoint), t: end(e.to, e.toPoint), rs};
  });
  const facts = distances(vars, cons.filter(c => c.tag === 'self'));
  const each = list.map(a => ({k: a.k, exact: a.rs.every(r =>
    !feasibleWith(facts, [[a.f, a.t, ABS_EPS, Infinity], [r.s, a.t, ABS_EPS, Infinity], [a.f, r.f, ABS_EPS, Infinity]]))}));
  const exact = each.every(x => x.exact);
  if (exact || !withPossible) return {exact, feasible: exact ? true : undefined, stopped: false, each};
  const D = distances(vars, cons);
  const lo = v => -D[v][0], hi = v => D[0][v];
  const options = [];
  for (const a of list) {
    const opts = [{extras: [[a.t, a.f, 0, Infinity]], linked: []}];   // the period is empty: t <= f
    const live = a.rs.filter(r => !(hi(r.f) <= lo(a.f) + tol()) && !(lo(r.s) >= hi(a.t) - tol()));
    const base = [[a.f, a.t, ABS_EPS, Infinity]];
    const independent = live.filter(r => !bound.has(r.key) && listed.get(r.key) === 1).sort((x, y) => lo(x.f) - lo(y.f));
    const linked = live.filter(r => !(!bound.has(r.key) && listed.get(r.key) === 1));
    const seen = new Set();
    for (let j = 0; j <= independent.length; j++) {
      const floor = j > 0 ? lo(independent[j - 1].f) : -Infinity;
      const ceil = Math.min(Infinity, ...independent.slice(j).map(r => hi(r.s)));
      const id = `${floor}|${ceil}`;
      if (seen.has(id)) continue;
      seen.add(id);
      opts.push({extras: [...base, ...(floor > -Infinity ? [[0, a.f, floor, Infinity]] : []), ...(ceil < Infinity ? [[0, a.t, -Infinity, ceil]] : [])], linked});
    }
    // each absence's options alone first (a check apiece)
    const survivors = [];
    for (const o of opts) {
      if (!spend()) return {exact, feasible: undefined, stopped: true, each};
      if (feasibleWith(D, o.extras)) survivors.push(o);
    }
    options.push({a, opts: survivors});
  }
  const solve = (ai, extras) => {
    if (ai === options.length) return true;
    const {a, opts} = options[ai];
    for (const o of opts) {
      if (!spend()) return ABS_STOPPED;
      const now = [...extras, ...o.extras];
      if (!feasibleWith(D, now)) continue;
      const r = branch(a, o.linked, 0, now, ai);
      if (r !== false) return r;
    }
    return false;
  };
  const branch = (a, linked, li, extras, ai) => {
    if (li === linked.length) return solve(ai + 1, extras);
    const r = linked[li];
    for (const add of [[r.f, a.f, 0, Infinity], [a.t, r.s, 0, Infinity]]) {   // e_x <= f, or s_x >= t
      if (!spend()) return ABS_STOPPED;
      const now = [...extras, add];
      if (!feasibleWith(D, now)) continue;
      const res = branch(a, linked, li + 1, now, ai);
      if (res !== false) return res;
    }
    return false;
  };
  const r = solve(0, []);
  return {exact, feasible: r === true, stopped: r === ABS_STOPPED, each};
}

// Each absence's certainty for a bound result, for the drawer: [{k, exact}] (an absence with no record is exact).
function absenceVerdicts(view, def, win, bind) {
  const ids = new Set(bind.keys()), have = absencesOf(view, def, win, ids);
  const comp = compile(def, win, bind, new Set());
  const got = have.length ? absenceDecision(comp, bind, have, () => true, false).each : [];
  return absenceEdges(def).map(({k}) => ({k, exact: (got.find(x => x.k === k) || {exact: true}).exact}));
}

function search(view, def, a, win, relax) {
  const byId = nodeById(def);
  const order = a.order;
  const cands = withEnvelope(order.map(id => candidates(view, byId[id], relax, win)), order);
  const absences = absencesOf(view, def, win, new Set(order));
  const bind = new Map(), blind = [];
  let best = null, calls = 0;
  const spend = () => { calls += 1; return calls <= SEARCH_BUDGET; };
  const walk = (k, last) => {
    if (best?.status === 'exact' || calls > SEARCH_BUDGET) return;
    if (k === order.length) {
      const net = last || compile(def, win, bind, relax);   // the network the last step was just checked on
      let exact = !capped(bind, win) && certainAll(net);   // the cap first: a capped binding needs no closure of its facts
      if (absences.length) {
        // An absence only removes bindings: a binding whose absences cannot hold in any world is no binding.
        const d = absenceDecision(net, bind, absences, spend);
        if (d.stopped) return;
        if (!d.feasible && !d.exact) return;
        exact = exact && d.exact;
      }
      if (!best || exact) best = {status: exact ? 'exact' : 'possible', bind: new Map(bind), net};
      return;
    }
    const id = order[k];
    if (stepKind(byId[id]) === 'measure') {
      for (const e of def.edges.filter(x => x.to === id && !isAbsent(x) && bind.has(x.from))) {
        const p = bind.get(e.from);
        const within = e.rel === 'after' ? (finite(e.max) ? toDays(e.max, e.unit) : 365) : (Number.isFinite(p.fl) ? p.fl - p.e : 365) + toDays(+e.grace || 0, e.unit);
        if (!measureObservable(view.series[byId[id].concept] || [], byId[id].cond, p, within)) { blind.push({id, after: e.from, p}); return; }
      }
    }
    // W18 performance: at the last step, once an answer is held and with no absence to decide, a capped binding could only
    // reach a leaf that changes nothing (it cannot be exact, and a possible one is already held), so its network is not built.
    // The same budget is spent, so `truncated` and every answer stay as they were.
    const quiet = k === order.length - 1 && !absences.length;
    // ... and when the earlier steps already cap the binding, every candidate here would: spend their calls at once, as the
    // loop would (it stops once the budget is passed).
    if (quiet && best && capped(bind, win)) { calls = calls + cands[k].length <= SEARCH_BUDGET ? calls + cands[k].length : SEARCH_BUDGET + 1; return; }
    for (const c of cands[k]) {
      bind.set(id, c);
      calls += 1;
      if (!(quiet && best && capped(bind, win))) {
        const net = compile(def, win, bind, relax);
        if (consistent(net)) walk(k + 1, net);
      }
      bind.delete(id);
      if (best?.status === 'exact' || calls > SEARCH_BUDGET) return;
    }
  };
  walk(0);
  return {best, blind, truncated: calls > SEARCH_BUDGET};
}

// W17: a negative step's candidates: its negative items whose concept is its own or an ancestor's ("no seizures" documents
// febrile seizures absent; the closure runs downward), each a point; under "Coded records only" no letter's. First and last
// pick as for any step (D30's order over points).
function negativeCandidates(view, n) {
  const out = (view.negatives || []).filter(x => isA(n.concept, x.concept) && !(state.freeText === 'off' && x.kind === 'mention'))
    .map(x => point(x.e, x.l, negativeWhat(x), x));
  out.sort((a, b) => a.e - b.e);
  if (n.occ === 'last' || n.occ === 'nth_last') out.sort((a, b) => a.l - b.l || a.e - b.e);
  const which = n.occ === 'nth' ? 'first' : n.occ === 'nth_last' ? 'last' : (n.occ || 'any');
  return ordered(out, which, 1);   // W18: the same order rule as any step (§2.3)
}
// One negative item in words (plan, section 10): what was written, by whom and when; never "did not happen".
function negativeWhat(x) {
  if (x.kind === 'genetic_result')
    return `no relevant ${label(x.concept)} variant documented (${x.method || 'genetic test'}: ${x.classification}; reported ${dateOf(x.report.recorded_at)})`;
  return `${label(x.concept)} documented as absent on ${dateOf(x.note.occurred.earliest)} (${SOURCE_SHORT[x.source] || x.source}: '${x.mention.text}')`;
}

function relaxOptions(def) {
  const out = [];
  def.nodes.forEach(n => {
    if (isNegative(n)) return;  // W17: a negative step is never widened (the store refuses NEGATIVE_STEP_WIDEN_UNSUPPORTED)
    const kind = stepKind(n), c = state.concepts[n.concept];
    if (kind === 'occurrence' && c.parents.length && !hasOr(n)) out.push({key: `node:${n.id}`, cost: 0.5, text: `${n.id} as any ${label(c.parents[0]).toLowerCase()}`});
    if (kind === 'occurrence' && n.occ === 'count' && (+n.n || 2) > 1) out.push({key: `count:${n.id}`, cost: 0.5, text: `${n.id} ${(+n.n || 2) - 1} times instead of ${n.n}`});
    if (kind === 'medicine' && c.kind === 'medication' && !hasOr(n) && classesOf(n.concept).some(k => k !== 'antiseizure')) out.push({key: `node:${n.id}`, cost: 0.25, text: `${n.id} as any drug in the same class`});
    if (kind === 'measure') out.push({key: `node:${n.id}`, cost: 0.5, text: `${n.id} ${CONDITIONS[n.cond]}${relative(n.cond) ? '' : ' '}${relaxedParam(n)}`});
  });
  def.edges.forEach((e, k) => {
    if (e.rel === 'after' && finite(e.max) && !(isMeets(e) && +e.max === 0)) out.push({key: `edge:${k}`, cost: 0.25, text: `${e.from}→${e.to} up to ${gapText(e, +(+e.max * 1.5).toFixed(1))}`});
    if (e.rel === 'during') out.push({key: `edge:${k}`, cost: 0.25, text: `${e.from}→${e.to} up to 30 more days after stopping`});
  });
  return out;
}

function matchPatient(pid, def, a) {
  const view = evidenceFor(pid);
  const win = windowRanges(view, {freeText: state.freeText, knownByIndex: false, window: def.window});
  if (win.reason) return {pid, status: 'excluded', reason: win.reason};
  const riseNodes = def.nodes.filter(n => stepKind(n) === 'measure' && !(view.series[n.concept] || []).some(s => typeof s.value === 'number'));
  if (riseNodes.length) {
    // Not comparable only if everything that can be measured matches; otherwise it is simply no match.
    const ids = new Set(riseNodes.map(n => n.id));
    const rest = {...def, nodes: def.nodes.filter(n => !ids.has(n.id)), edges: def.edges.filter(e => !ids.has(e.from) && !ids.has(e.to))};
    const partial = rest.nodes.length ? search(view, rest, analyse(rest), win, new Set()) : {best: true};
    if (partial.best) return {pid, win, status: 'incomparable', reason: `the other steps match, but there are no ${riseNodes.map(n => label(n.concept).toLowerCase()).join(' or ')} measurements for ${[...ids].join(', ')}`};
    return partial.truncated ? {pid, win, status: 'unresolved', reason: `${STOPPED} on the steps that can be measured`}
      : {pid, win, status: 'none', reason: 'the steps that can be measured do not match'};
  }
  const first = search(view, def, a, win, new Set());
  if (first.best) return {pid, win, status: first.best.status, best: first.best, truncated: first.truncated, cost: 0, relaxations: []};
  const opts = relaxOptions(def);
  const subsets = [];
  opts.forEach((o, i) => { subsets.push([o]); opts.slice(i + 1).forEach(p => subsets.push([o, p])); });
  const ranked = subsets.map(s => ({s, cost: s.reduce((t, o) => t + o.cost, 0)})).filter(x => x.cost <= 1 && new Set(x.s.map(o => o.key)).size === x.s.length)
    .sort((x, y) => x.cost - y.cost || x.s.length - y.s.length);
  // A relaxed match counts only once the unrelaxed search has ruled out a match; a stopped
  // search ruled nothing out, so the patient is unresolved, not relaxed and not a non-match.
  let relaxed = null, skipped = false;
  for (const {s, cost} of ranked) {
    const r = search(view, def, a, win, new Set(s.map(o => o.key)));
    if (r.best) {
      relaxed = {certainty: r.best.status, best: r.best, cost, relaxations: s.map(o => o.text), relaxKeys: new Set(s.map(o => o.key)), truncated: skipped || r.truncated};
      break;
    }
    skipped ||= r.truncated;
  }
  if (first.truncated) {
    return relaxed ? {pid, win, status: 'unresolved', best: relaxed.best, relaxKeys: relaxed.relaxKeys,
      reason: `${STOPPED}; relaxing ${relaxed.relaxations.join('; ')} gives one at cost ${relaxed.cost}`}
      : {pid, win, status: 'unresolved', reason: STOPPED};
  }
  if (relaxed) return {pid, win, status: 'relaxed', ...relaxed};
  if (first.blind.length) {
    const b = first.blind[0];
    return {pid, win, status: 'incomparable', reason: `the measurements do not cover the time around ${b.after} (${b.p.what}, ${ageText(b.p.e)}), so ${b.id} cannot be judged`};
  }
  return {pid, win, status: 'none', truncated: skipped};
}

/* Engine matching. The page resolves each step's candidate events -- index window, free text,
   counts, measurement conditions and each relaxed alternative -- exactly as above, and the
   trajectory-graph engine (patterns/trajectory_graph.py, served by ../server.py) decides the
   temporal matching, relaxation and search budget. Each step's candidates become events
   tagged with that step, so concept matching stays here. Times go to the engine in minutes,
   its integer grid. Two statuses need the page's own data and are settled as above, with
   the engine deciding the steps that can be measured: no measurement series at all, and a
   measurement that cannot be observed after the event it follows. */
const ENGINE_URL = '../api/trajectory-graph/match';
const GRID = 1440;
const toGrid = d => Number.isFinite(d) ? Math.round(d * GRID) : (d < 0 ? -1e15 : 1e15);
const withoutNodes = (def, ids) => ({...def, nodes: def.nodes.filter(n => !ids.has(n.id)),
  edges: def.edges.filter(e => !ids.has(e.from) && !ids.has(e.to))});

// A duration's bounds in grid minutes (either may be absent).
const durationGrid = l => ({...(l.min != null ? {min: toGrid(l.min)} : {}), ...(l.max != null ? {max: toGrid(l.max)} : {})});

function engineRequest(def, pids, relax = true) {
  const opts = relax ? relaxOptions(def) : [];
  const lookup = new Map(), windows = new Map();
  const relations = def.edges.map((e, k) => isAbsent(e)
    // W6: X's records are this page's candidates for X, sent as events named for the absence (the translator writes X itself)
    ? {id: `edge:${k}`, kind: 'absent', from: e.from, to: e.to, concept: `absent:${k}`,
       ...(edgePoint(e, 'from') === 'end' ? {from_point: 'end'} : {}), ...(edgePoint(e, 'to') === 'end' ? {to_point: 'end'} : {})}
    : e.rel === 'after'
    ? {id: `edge:${k}`, kind: 'after', from: e.from, to: e.to,
       ...(edgePoint(e, 'from') === 'end' ? {from_point: 'end'} : {}), ...(edgePoint(e, 'to') === 'end' ? {to_point: 'end'} : {}),
       ...(finite(e.min) ? {min: toGrid(toDays(e.min, e.unit))} : {}), ...(finite(e.max) ? {max: toGrid(toDays(e.max, e.unit))} : {})}
    : {id: `edge:${k}`, kind: 'during', from: e.from, to: e.to, grace: toGrid(toDays(+e.grace || 0, e.unit))});
  const relaxations = opts.map(o => {
    const [kind, target] = o.key.split(':'), cost = String(o.cost);
    if (kind !== 'edge') return {id: o.key, kind: 'widen_concept', cost, step: target, concept: `${target}~${kind}`};
    const e = def.edges[+target];
    return e.rel === 'after'
      ? {id: o.key, kind: 'extend_max', cost, relation: `edge:${target}`, max: toGrid(toDays(e.max, e.unit) * 1.5)}
      : {id: o.key, kind: 'extend_grace', cost, relation: `edge:${target}`, grace: toGrid(toDays(+e.grace || 0, e.unit) + 30)};
  });
  const own = new Set();
  const patients = pids.map(pid => {
    const view = evidenceFor(pid);
    const win = windowRanges(view, {freeText: state.freeText, knownByIndex: false, window: def.window});
    windows.set(pid, win);
    if (win.reason) return {patient_id: pid, window: null, events: []};
    // W18 (plan §2.5): the engine's window is one time; a patient whose window is a range is answered by this page's own
    // search (fromEngine), and the answer says so.
    if (win.startHi - win.startLo > 1e-9 || win.endHi - win.endLo > 1e-9) { own.add(pid); return {patient_id: pid, window: null, events: []}; }
    const events = [];
    // W18: each step's unrelaxed candidates with the order envelope where it applies (withEnvelope), as the own search has them.
    const base = new Map(withEnvelope(def.nodes.map(n => candidates(view, n, new Set(), win)), def.nodes.map(n => n.id)).map((list, k) => [def.nodes[k].id, list]));
    // One engine event per step candidate; the same underlying event, emitted for several
    // steps, names the same time variables, so the engine gives it one time.
    const add = (n, keys, concept) => (keys.size === 0 && base.has(n.id) && concept === n.id ? base.get(n.id) : candidates(view, n, keys, win)).forEach((c, i) => {
      const id = `${concept}#${i}`, key = eventKey(c);
      lookup.set(`${pid}/${id}`, c);
      events.push({id, concepts: [concept], start: [toGrid(c.e), toGrid(c.l)], start_var: `${key}.s`,
        ...(isNegative(n) ? {polarity: 'absent'} : {}),   // W17: a negative item is a point, matched only by a negative step
        ...(c.point ? {} : {end: [Math.max(toGrid(c.fe), toGrid(c.e)), Number.isFinite(c.fl) ? toGrid(c.fl) : null], end_var: `${key}.f`})});
    });
    for (const n of def.nodes) {
      add(n, new Set(), n.id);
      for (const o of opts.filter(o => !o.key.startsWith('edge:') && o.key.endsWith(`:${n.id}`))) add(n, new Set([o.key]), `${n.id}~${o.key.split(':')[0]}`);
    }
    for (const {e, k} of absenceEdges(def)) add(absenceItem(e), new Set(), `absent:${k}`);
    return {patient_id: pid, window: {start: toGrid(win.start), end: toGrid(win.end)}, events};
  });
  const query = {profile: 'trajectory-graph-1.0', scope: def.scope || 'any', steps: def.nodes.map(n => ({id: n.id, concept: n.id, ...(isNegative(n) ? {polarity: 'absent'} : {}), ...(lastsOf(n) ? {duration: durationGrid(lastsOf(n))} : {})})),
                 relations, relaxations, budget: relax ? '1' : '0', search_budget: SEARCH_BUDGET};
  return {body: {query, patients}, lookup, windows, opts, own};
}

function fromEngine(r, def, req) {
  const pid = r.patient_id, win = req.windows.get(pid);
  const bindOf = ids => new Map(Object.entries(ids).map(([s, id]) => [s, req.lookup.get(`${pid}/${id}`)]));
  const textOf = key => req.opts.find(o => o.key === key).text;
  // W18 (plan §2.3): the engine sees each candidate as an event; the page caps what rests on an unsure candidate or on two
  // items marked possibly the same.
  const cap = (ids, certainty) => certainty === 'exact' && capped(bindOf(ids), win) ? 'possible' : certainty;
  // T8: the engine returns one binding; where the cap fires on it, another binding might be exact, so the page's own search
  // answers this patient (and says so).
  const own = () => ({...matchPatient(pid, def, analyse(def)), ownSearch: true});
  const best = (ids, certainty, keys) => { const bind = bindOf(ids); return {status: cap(ids, certainty), bind, net: compile(def, win, bind, keys)}; };
  if (req.own?.has(pid)) return {...matchPatient(pid, def, analyse(def)), ownSearch: true};
  if (r.status === 'excluded') return {pid, status: 'excluded', reason: win.reason};
  if (r.status === 'exact' && cap(r.binding, 'exact') !== 'exact') return own();
  if (r.status === 'relaxed' && r.certainty === 'exact' && cap(r.binding, 'exact') !== 'exact') return own();
  if (r.status === 'exact' || r.status === 'possible')
    return {pid, win, status: cap(r.binding, r.status), best: best(r.binding, r.status, new Set()), truncated: r.note === 'EXACT_SEARCH_STOPPED', cost: 0, relaxations: []};
  if (r.status === 'relaxed') {
    const keys = new Set(r.relaxations);
    return {pid, win, status: 'relaxed', certainty: cap(r.binding, r.certainty), best: best(r.binding, r.certainty, keys), cost: +r.cost,
            relaxations: r.relaxations.map(textOf), relaxKeys: keys, truncated: !!r.note};
  }
  if (r.status === 'unresolved') {
    const m = r.relaxed_match;
    if (!m) return {pid, win, status: 'unresolved', reason: STOPPED};
    const keys = new Set(m.relaxations);
    return {pid, win, status: 'unresolved', best: best(m.binding, m.certainty, keys), relaxKeys: keys,
            reason: `${STOPPED}; relaxing ${m.relaxations.map(textOf).join('; ')} gives one at cost ${+m.cost}`};
  }
  return {pid, win, status: 'none', truncated: !!r.note};
}

// A generator: it yields each request body and resumes with the engine's answer, so the page
// drives it with fetch and a test can drive it synchronously.
function* engineSteps(def) {
  const out = new Map();
  // W18 (plan §2.5): a patient whose index period is a range (placed by an uncertain event) gets this page's own search;
  // the engine's window is one time.
  const a = analyse(def), all = [...state.patients.keys()];
  const pids = all.filter(pid => {
    const win = windowRanges(evidenceFor(pid), {freeText: state.freeText, knownByIndex: false, window: def.window});
    if (win.reason || (win.startHi - win.startLo <= 1e-9 && win.endHi - win.endLo <= 1e-9)) return true;
    out.set(pid, {...matchPatient(pid, def, a), ownSearch: true});
    return false;
  });
  function* ask(d, ids, relax) {
    const req = engineRequest(d, ids, relax);
    const answer = yield req.body;
    return answer.results.map(r => [r, req]);
  }
  // Patients with no measurement series at all for a measured step: the other steps decide.
  const groups = new Map();
  for (const pid of pids) {
    const view = evidenceFor(pid);
    const rise = def.nodes.filter(n => stepKind(n) === 'measure' && !(view.series[n.concept] || []).some(s => typeof s.value === 'number'));
    const key = rise.map(n => n.id).join(',');
    if (!groups.has(key)) groups.set(key, {rise, pids: []});
    groups.get(key).pids.push(pid);
  }
  for (const [key, {rise, pids: ids}] of groups) {
    if (!key) {
      for (const [r, req] of yield* ask(def, ids, true)) out.set(r.patient_id, fromEngine(r, def, req));
      continue;
    }
    const gone = new Set(rise.map(n => n.id)), rest = withoutNodes(def, gone);
    const answers = rest.nodes.length ? yield* ask(rest, ids, false) : ids.map(pid => [{patient_id: pid, status: 'exact'}, null]);
    for (const [r] of answers) {
      const win = windowRanges(evidenceFor(r.patient_id), {freeText: state.freeText, knownByIndex: false, window: def.window});
      out.set(r.patient_id, r.status === 'excluded' || win.reason ? {pid: r.patient_id, status: 'excluded', reason: win.reason}
        : ['exact', 'possible'].includes(r.status) ? {pid: r.patient_id, win, status: 'incomparable', reason: `the other steps match, but there are no ${rise.map(n => label(n.concept).toLowerCase()).join(' or ')} measurements for ${[...gone].join(', ')}`}
        : r.status === 'unresolved' ? {pid: r.patient_id, win, status: 'unresolved', reason: `${STOPPED} on the steps that can be measured`}
        : {pid: r.patient_id, win, status: 'none', reason: 'the steps that can be measured do not match'});
    }
  }
  // A measurement that follows a step must be observable after the event bound to that step.
  // For patients with no match, the other steps go to the engine; if they match, the
  // measurement is checked after the bound event, as the browser search checks it.
  const measured = def.nodes.filter(n => stepKind(n) === 'measure' && def.edges.some(e => e.to === n.id && !isAnchor(e.from) && !isAbsent(e)));
  const unmatched = [...out.values()].filter(r => r.status === 'none' && !r.reason).map(r => r.pid);
  if (measured.length && unmatched.length) {
    const rest = withoutNodes(def, new Set(measured.map(n => n.id)));
    if (rest.nodes.length) for (const [r, req] of yield* ask(rest, unmatched, false)) {
      if (!['exact', 'possible'].includes(r.status)) continue;
      const view = evidenceFor(r.patient_id), bind = new Map(Object.entries(r.binding).map(([s, id]) => [s, req.lookup.get(`${r.patient_id}/${id}`)]));
      for (const n of measured) for (const e of def.edges.filter(x => x.to === n.id && !isAbsent(x) && bind.has(x.from))) {
        const p = bind.get(e.from);
        const within = e.rel === 'after' ? (finite(e.max) ? toDays(e.max, e.unit) : 365) : (Number.isFinite(p.fl) ? p.fl - p.e : 365) + toDays(+e.grace || 0, e.unit);
        if (!measureObservable(view.series[n.concept] || [], n.cond, p, within) && out.get(r.patient_id).status === 'none')
          out.set(r.patient_id, {pid: r.patient_id, win: req.windows.get(r.patient_id), status: 'incomparable',
            reason: `the measurements do not cover the time around ${e.from} (${p.what}, ${ageText(p.e)}), so ${n.id} cannot be judged`});
      }
    }
  }
  return all.map(pid => out.get(pid));
}

async function matchWithEngine(def, post) {
  const steps = engineSteps(def);
  let step = steps.next();
  while (!step.done) step = steps.next(await post(step.value));
  return step.value;
}

async function postEngine(body) {
  const response = await fetch(ENGINE_URL, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || `HTTP ${response.status}`);
  return value;
}

// D61: a result's group is its status, or 'part' once the partial answer puts it there (ranked by k, then by relations that hold).
const groupOf = r => r.group || r.status;
const partRank = r => r.group === 'part' ? [r.partial.k, Object.values(r.partial.relations || {}).filter(v => v === 'holds').length] : [0, 0];
const sortResults = results => results.sort((x, y) => ORDER.indexOf(groupOf(x)) - ORDER.indexOf(groupOf(y)) || partRank(y)[0] - partRank(x)[0]
  || partRank(y)[1] - partRank(x)[1] || (x.cost || 0) - (y.cost || 0) || x.pid.localeCompare(y.pid));
let runToken = 0;

function run() {
  const a = analyse(state.def);
  state.analysis = a;
  const token = ++runToken;
  state.fallback = null;
  state.storeMeta = null;
  state.partial = null;
  state.partialPending = false;
  state.pageAnswers = new Map();
  if (a.errors.length || !state.def.nodes.length) { state.results = []; state.pending = false; return; }
  if (state.matcher === 'store') return runStore(token);
  runPage(token, state.matcher === 'engine');
}

// The page's own candidates, matched by the engine (when reachable) or by the page's search.
function runPage(token, viaEngine) {
  if (viaEngine) {
    state.pending = true;
    state.engineError = null;
    matchWithEngine(state.def, postEngine).then(results => {
      if (token !== runToken) return;
      state.results = sortResults(results);
      state.pending = false;
      render();
    }).catch(error => {
      if (token !== runToken) return;
      // The engine refused or is unreachable: say so, and match in the browser instead.
      state.engineError = error.message;
      if (state.matcher === 'engine') state.matcher = 'browser';
      runPage(token, false);
      render();
    });
    return;
  }
  state.pending = false;
  state.results = sortResults([...state.patients.keys()].map(pid => matchPatient(pid, state.def, state.analysis)));
}

/* The execution store under the page (D29 stage 2, D37). The page's translator (store_request.js) writes the query in
   the store's language, with the index windows this page places; the server answers from a store of this cohort built
   by the converter (store_trajectory.py). What the translator or the store refuses by name is matched by the page's
   own search instead, and labelled "in-browser fallback: <code>". The answer shown is the store's. */
const STORE_URL = '../api/trajectory-store/match';
const STORE_REFUSAL = {
  GENE_CLASSIFICATION_UNSUPPORTED: 'the store has no form for a gene step (the first report that is not negative, with reclassification)',
  FREE_TEXT_HEDGED_UNSUPPORTED: 'the store holds no uncertain findings from clinical notes (such as "possible" or "suspected")',
  FREE_TEXT_COUNT_UNSUPPORTED: 'the store ranks and counts coded records only; an Nth occurrence or a count needs "Coded records only"',
  // Reachable only when a caller asks for it (`codedOnly: false` or null); the page itself never does since D49.
  FREE_TEXT_CODED_ONLY_UNSUPPORTED: 'the store was asked to answer "Coded records only" without leaving clinical notes out, which it can do only when every step is an Nth occurrence, a count or a measurement',
  // D49: unreachable from the page since the flip (gene steps under "Coded records only" are the joint profile); kept for a caller that asks for the refusal.
  GENE_WITH_CODED_ONLY_UNSUPPORTED: 'a gene step under "Coded records only" needs the store\'s own coded-only reading, which this query did not use',
  NTH_STEP_HAS_NO_END: '"while taking", a stop or a duration reads a course\'s end, and an Nth start has none in the store',
  // W5: the store's own words for the shapes the page does not send (analyse refuses them first) or cannot fold into a request.
  END_ON_CONDITIONED_STEP: 'the store reads a stop or a duration only on a step with no condition of its own',
  INDEX_END_UNSUPPORTED: 'the store places an index period by an event\'s start, not by a stop or a duration',
  // W6: "not recorded" (never "did not happen"); `analyse` refuses these first.
  ABSENCE_ON_CONDITIONED_STEP: 'the store reads "not recorded between" only from and to a step with no condition of its own (not a count, an Nth occurrence, a measurement or a gene)',
  ABSENCE_CONCEPT_UNSUPPORTED: 'only a finding, a diagnosis or a medicine can be "not recorded", not a gene or a measurement',
  TOO_MANY_ABSENCES: () => `this server allows at most ${ABSENCES_HOSTED} "not recorded" constraints in a query`,
  INDEX_WINDOW_ABSENCE_UNSUPPORTED: 'a "not recorded" constraint cannot start or end at the window\'s edge when the window is set from an event',
  INVALID_DURATION: 'a duration needs a shortest at most the longest, neither below 0',
  INVALID_RELATION_POINT: 'a relation reads a start or a stop',
  POINT_ON_ANCHOR: 'the index start and end have no stop',
  ENDED_NAME_COLLISION: 'a record already carries the name the store gives events that have an end',
  RELATIVE_CONDITION_UNSUPPORTED: 'rises and falls were not sent to the store',
  VALUE_NOT_A_PLAIN_DECIMAL: 'a threshold or factor is not a plain decimal number',
  STORE_UNREACHABLE: 'the store could not be reached',
  // W4: "or" within a step. The page's own checks keep the first two from being sent; they are the store's and the server's words.
  ALTERNATIVES_WITH_CONDITION: 'the store takes "or" only on a step with no condition of its own (not a count, an Nth occurrence beyond the first, a measurement or a gene)',
  INDEX_ALTERNATIVES_UNSUPPORTED: 'the store places an index period by one event, not by a list of alternatives',
  TOO_MANY_ALTERNATIVES: () => { const {perStep, total} = alternativesLimit(); return `this server allows at most ${perStep} alternatives in a step and ${total} in a query`; },
  // Refused by the store itself (the option sweep in test_store_parity.cjs finds these two among the page's options).
  INVALID_FACTOR: 'the store takes a rise or fall only by a factor above 1',
  VALUE_RELAXATION_MUST_WIDEN: 'the relaxed threshold would narrow the condition instead of widening it (a negative "at most")',
  // The server's own checks, before the store sees the query.
  TIME_OUT_OF_RANGE: 'a time or gap lies beyond what the server accepts (about 1,900 years)',
  TIME_MUST_BE_WHOLE_MINUTES: 'the server takes times in whole minutes',
  // W17: documented absences. The page's own checks refuse the first five first; the store and the server refuse them too.
  NEGATIVE_STEP_CONDITIONED: 'a documented absence takes any, first or last statement, with no condition of its own',
  NEGATIVE_STEP_HAS_NO_END: 'a documented absence is a statement at one time, so it has no stop and no duration',
  NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED: 'a documented absence names one event, not alternatives',
  NEGATIVE_STEP_WIDEN_UNSUPPORTED: 'a documented absence is never widened to a broader event',
  INDEX_WINDOW_NEGATIVE_UNSUPPORTED: 'a documented absence cannot be asked for when the window is set from an event',
  NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED: 'the store answers a documented absence only beside steps with no condition of their own (not a count, an Nth occurrence, a measurement or a gene)',
  NEGATIVE_STEP_UNSUPPORTED: 'this store route holds no documented absences',
  NEGATIVES_NOT_BUILT: 'the store\'s documented absences were not built',
  NEGATIVES_SNAPSHOT_MISMATCH: 'the store\'s documented absences are not its snapshot\'s',
};
// D52 (review, S2): why a period placed by an event was sent as this page's point window, not as a hidden step.
const STORE_POINT_REASON = {
  INDEX_ANCHOR_ANY_UNSUPPORTED: 'the store holds no single event for "any diagnosis" or "any genetic result"',
  INDEX_ANCHOR_GENE_UNSUPPORTED: 'the store holds no event for a gene\'s first result of any class',
  INDEX_PERIOD_COUNT_UNSUPPORTED: 'the store counts "in the index period" over a fixed period',
  INDEX_DATE_START_WITH_EVENT_END_UNSUPPORTED: 'a period from a date (or an age before birth) to an event',
  FREE_TEXT_COUNT_UNSUPPORTED: 'the store ranks coded records only, and this setting reads clinical notes',
  FREE_TEXT_CODED_ONLY_UNSUPPORTED: 'the period\'s event would read clinical notes under "Coded records only"',
};
// Why the store is not offered here (the server's status), shown so the fallback to the engine is not silent.
const STORE_UNAVAILABLE = {
  STORE_NOT_CONFIGURED: 'the server was started without it (--no-trajectory-store)',
  STORE_DEPENDENCY_MISSING: 'DuckDB is not installed on the server (pip install -r patterns/requirements-store.lock.txt)',
  STORE_BUILD_FAILED: 'building it from the synthetic cohort failed on the server',
  NO_SYNTHETIC_COHORT: 'the synthetic cohort has not been generated on the server (python demos/mockups/synthetic/generate.py)',
  NOT_THE_SYNTHETIC_COHORT: 'the cohort file on the server is not the synthetic cohort',
  STORE_NOT_THE_SERVED_COHORT: 'the built store does not hold the served cohort\'s patients',
  STORE_ROOT_INSIDE_REPOSITORY: 'its build directory was set inside a git working tree',
  STORE_BUILDING: 'it was still building',
  STORE_UNREACHABLE: 'its status could not be read',
};
const STORE_REASON = {
  FILTERED: 'no candidate events in the store',
  NO_SOURCE_COVERAGE: 'no source that records {steps} covers this patient\'s index period, so a non-match cannot be told from a gap in recording',
  NO_SOURCE_RECORDS_CONCEPT: 'no source covering the period records {steps} at all',
  ADMISSION_EXCLUDED_RECORDS: 'a record the converter left out (a measurement without a unit) could have matched {steps}',
  STEP_CONDITION_UNCERTAIN: 'whether {steps} holds (a count, an Nth occurrence or a rise) depends on record times that are uncertain',
  OCCURRENCE_TIME_COUPLED: 'the Nth occurrence of {steps} can share events with another step, so a possible match is left undecided',
  OCCURRENCE_ORDER_UNCERTAIN: 'the records leave it uncertain which event is the first or last, and the match depends on it',
  SEARCH_BUDGET_EXHAUSTED: 'the search stopped at its budget before deciding',
  // W6: filled in by absenceReasons (it names the event), not by reasonText.
  ABSENCE_EXCLUDED_RECORDS: 'records that this source left out could lie in the period of an absence',
  // D52: the server places the period from the store's records (index_hull_v1); a patient it cannot place is excluded.
  // D52c (review M2): never where the store holds an excluded record of the event; that patient is matched and is not
  // comparable for it (ADMISSION_EXCLUDED_RECORDS).
  INDEX_ANCHOR_NOT_RECORDED: 'the store holds no record of the period\'s event, kept or excluded',
  INDEX_NO_POSSIBLE_PERIOD: 'no period the store\'s records allow both starts before it ends and ends between birth and the last contact',
};
// D49: FILTERED under "Coded records only": the patient holds no coded record for some step (D39's candidate refinement).
const CODED_ONLY_PROFILES = ['execution-store-conditions-1.3', 'execution-store-conditions-gene-coded-1.0'];
const STORE_REASON_CODED_ONLY = {FILTERED: 'no coded record for some step'};
const STORE_NOTE = {
  EXACT_SEARCH_STOPPED: 'the search for an exact match stopped at its budget',
  CHEAPER_RELAXATION_SEARCH_STOPPED: 'a cheaper relaxation may exist; its search stopped',
  CHEAPER_RELAXATION_ORDER_UNCERTAIN: 'a cheaper relaxation was left undecided because the first or last event is uncertain',
  CHEAPER_RELAXATION_OCCURRENCE_COUPLED: 'a cheaper relaxation was left undecided because an Nth occurrence shares events with another step',
  RELAXATION_SEARCH_STOPPED: 'a relaxed search stopped at its budget before deciding',
  RELAXATION_ORDER_UNCERTAIN: 'a relaxed match was left undecided because the first or last event is uncertain',
  RELAXATION_OCCURRENCE_COUPLED: 'a relaxed match was left undecided because an Nth occurrence shares events with another step',
  EXCLUDED_RECORDS_MAY_MAKE_EXACT: 'excluded records could make the match exact',
  EXCLUDED_RECORDS_MAY_BREAK_ABSENCE: 'records left out of this source could lie in the period of an absence and break it',
  // D52c: the server matched the period's event as any record of its concept (index_simplify_v1, c3); where this patient's
  // records leave which one is first open in a way a single record cannot settle, a possible match may in fact be exact.
  ANCHOR_ORDER_MAY_MAKE_EXACT: 'which record is the period\'s first event is uncertain, and that could make the match exact',
};
const STORE_STATUS = {not_comparable: 'incomparable'};
// W6 (the owner's wording): what the store says of an absence, as "not recorded", never "did not happen". An absence id is
// the page's own `edge:<k>`. `absence_unobserved` lists the absences for which no source that records X observed the period;
// the answer is given as usual and flagged. `excluded_absences` lists those whose period meets a record the source left out.
const absenceName = (def, id) => { const e = def.edges[+String(id).split(':')[1]]; return e && isAbsent(e) ? absenceConcepts(e).map(c => c ? label(c).toLowerCase() : 'the event').join(' or ') : String(id); };
function absenceReasons(def, r) {
  const out = [];
  if (r.reason === 'ABSENCE_EXCLUDED_RECORDS' || (r.excluded_absences || []).length)
    out.push(`records of ${[...new Set((r.excluded_absences || []).map(id => absenceName(def, id)))].join(' and ') || 'the event'} were left out of this source and could lie in the period${r.reason === 'ABSENCE_EXCLUDED_RECORDS' ? ' (ABSENCE_EXCLUDED_RECORDS)' : ''}`);
  for (const id of r.absence_unobserved || []) out.push(`no source recording ${absenceName(def, id)} observed this period`);
  return out;
}
// W17 (plan, section 10): not comparable for want of a source that documents absences of a negative step's event.
function negativeReason(def, r) {
  const byId = nodeById(def), named = storeSteps(r).filter(id => isNegative(byId[id]));
  if (!named.length || !COVERAGE_REASONS.includes(r.reason)) return null;
  const what = [...new Set(named.map(id => label(byId[id].concept).toLowerCase()))].join(' or ');
  return r.reason === 'NO_SOURCE_RECORDS_CONCEPT' ? `No source in this dataset documents absence of ${what} (${r.reason})`
    : `No source documenting absence of ${what} covers this period (${r.reason})`;
}
const storeSteps = r => Object.entries(r).filter(([k, v]) => k.endsWith('_steps') && Array.isArray(v)).flatMap(([, v]) => v);
const reasonText = (dict, code, steps) => `${(dict[code] || '').replace('{steps}', steps.length ? `step ${steps.join(', ')}` : 'a step') || code} (${code})`;

function runStore(token) {
  const def = state.def;
  let req;
  try {
    req = storeRequest(def, state.freeText, [...state.patients.keys()]);
  } catch (error) {
    if (!(error instanceof StoreRefusal)) throw error;
    const where = error.message.startsWith(error.code + ': ') ? error.message.slice(error.code.length + 2) : '';
    state.fallback = {code: error.code, by: 'the translator', detail: !where ? '' : /^[A-Z]$/.test(where) ? `step ${where}` : where};
    return runPage(token, !!state.engine);
  }
  state.pending = true;
  postStore(req).then(answer => {
    if (token !== runToken) return;
    state.results = sortResults(fromStore(answer, def));
    state.storeMeta = {snapshot: answer.snapshot_id, context: answer.context_id, conditions: answer.conditions_profile,
                       store: answer.store_profile, ms: answer.elapsed_ms, index: !!answer.index, point: answer.index_anchor || null};
    state.pending = false;
    if (wantsPartial(req, state.results)) {
      // D61: the same body plus the flag, second; a newer query makes its answer stale (the token), and only an answer of
      // the same context is used. Where it fails, is refused or times out, the rows say "part not computed".
      state.partialPending = true;
      postStore({...req, partial: true}).then(partial => {
        if (token !== runToken) return;
        state.partialPending = false;
        applyPartial(partial.context_id === answer.context_id ? partial : null);
        render();
      }).catch(() => {
        if (token !== runToken) return;
        state.partialPending = false;
        applyPartial(null);
        render();
      });
    }
    render();
  }).catch(error => {
    if (token !== runToken) return;
    state.fallback = error.code ? {code: error.code, by: error.by === 'store' ? 'the store' : 'the server', detail: error.message}
      : {code: 'STORE_UNREACHABLE', by: 'the network', detail: error.message};
    runPage(token, !!state.engine);
    render();
  });
}

async function postStore(body) {
  const response = await fetch(STORE_URL, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const value = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(value.error || `HTTP ${response.status}`), {code: value.error, status: response.status, by: value.by});
  return value;
}

/* D61: partial matches. For a request with two or more counted steps, the page asks the store a second time, with the same
   body plus `partial: true`, and shows what the first answer leaves out: per step, how many patients have it (its own
   conditions, in the period, other steps ignored), and for a patient with no full match, the largest part of the expression
   they do match. A part is some of the steps with every constraint among them, no relaxation. The truth lens is untouched. */
const PARTIAL_RULE_SENTENCE = 'a part is some of the steps with every constraint among them, no relaxation; an order implied only through a missing step is not part of it';
const PERIOD_OWN_EVENT = 'the period\'s own event';
const PERIOD_SENTENCE = 'the period\'s own event does not meet the request\'s constraints';
const COVERAGE_REASONS = ['NO_SOURCE_COVERAGE', 'NO_SOURCE_RECORDS_CONCEPT'];

// The request's counted steps, as the store counts them (store_partial.anchor_identical): the user steps but those identical to
// a hidden step (first or last, no condition, the same concept and occurrence; no condition or relaxation on the step itself).
function countedSteps(req) {
  const q = req.query, cond = (req.conditions && req.conditions.steps) || {};
  const named = new Set([...(q.relaxations || []), ...((req.conditions && req.conditions.relaxations) || [])].map(x => x.step).filter(Boolean));
  const hidden = q.steps.filter(s => s.id.startsWith('@index_') && ['first', 'last'].includes(s.occurrence) && !(s.id in cond));
  const identical = s => !(s.id in cond) && !named.has(s.id)
    && hidden.some(h => h.concept === s.concept && JSON.stringify(h.occurrence) === JSON.stringify(s.occurrence));
  return q.steps.filter(s => !s.id.startsWith('@index_') && !identical(s)).map(s => s.id);
}
// Ask for the partial answer when there are two counted steps and some windowed patient has no exact match.
const wantsPartial = (req, results) => countedSteps(req).length >= 2 && results.some(r => r.status !== 'excluded' && r.status !== 'exact');

// Put the partial answer beside the results: each examined result gets its `partial`, and a none or not-comparable result
// with a part moves to the group 'part'. A null answer (it failed, was refused, or was another context's) marks those rows.
function applyPartial(answer) {
  const by = new Map(answer ? answer.results.filter(x => x.partial).map(x => [x.patient_id, x.partial]) : []);
  state.partial = answer ? {steps: answer.partial_steps || [], anchor: answer.partial_anchor || [], counts: answer.step_counts || {},
    undecided: answer.step_counts_undecided || {}, complete: answer.step_counts_complete !== false, anchorCounts: answer.anchor_counts || {}, anchorUndecided: answer.anchor_counts_undecided || 0,
    stopped: answer.partial_stopped || null, stoppedLevel: answer.partial_stopped_level, ms: answer.partial_ms, rule: answer.partial_rule} : null;
  for (const r of state.results) {
    delete r.group; delete r.partial; delete r.partialNotComputed; delete r.partBest;
    if (!['none', 'incomparable'].includes(r.status) || !r.win || r.win.reason) continue;
    if (!answer) { r.partialNotComputed = true; continue; }
    const p = by.get(r.pid);
    if (!p) continue;
    r.partial = p;
    if (p.class === 'part') r.group = 'part';
  }
  sortResults(state.results);
}

// "k of n", with what the store could not decide said beside it (plan 4.4).
function partialLabel(p) {
  const nc = Object.values(p.not_comparable || {}), m = nc.length;
  if (p.stopped) return `matches at least ${p.k} of ${p.n} (search stopped)`;
  if (m && nc.every(x => COVERAGE_REASONS.includes(x.reason))) return `${p.k} of ${p.n} (${m} not comparable)`;
  if (nc.some(x => x.reason === 'ADMISSION_EXCLUDED_RECORDS')) return `at least ${p.k} of ${p.n} (excluded admission records)`;
  return p.complete ? `${p.k} of ${p.n}` : `at least ${p.k} of ${p.n}`;
}
const partialRowText = p => p.stopped ? partialLabel(p) : `${partialLabel(p)} steps matched`;
// The note on a row outside the group: why it has no part (the period sentence leads whenever the period's own event fails).
function noPartNote(r) {
  const p = r.partial;
  if (!p) return r.partialNotComputed || (r.backend !== 'store' && ['none', 'incomparable'].includes(r.status) && state.def.nodes.length >= 2) ? 'part not computed' : '';
  if (p.period === 'absent') return PERIOD_SENTENCE;
  return p.class === 'nothing' ? 'no part recorded in the period' : p.class === 'nothing (not comparable)' ? 'no part recorded; some steps not comparable'
    : p.class === 'undecided' ? 'part undecided' : '';
}
// A row's chips: its status, or for a part the label with the full status as a secondary chip.
function rowChips(r) {
  if (r.group !== 'part') return chip(r.status, r.cost);
  const [cls, text] = r.status === 'incomparable' ? ['incomparable', 'not comparable as a whole'] : ['none', 'no full match'];
  return `<span class="status part">◐ ${esc(partialRowText(r.partial))}</span> <span class="status ${cls}">${text}</span>`;
}
const stoppedCount = rows => rows.filter(r => r.group === 'part' && r.partial.stopped).length;
const stoppedText = n => n ? ` · ${n} ${n === 1 ? 'search' : 'searches'} stopped` : '';

// "21 patients" beside a counted step ("≥ 21" when the counts are not complete); an anchor-identical step shows its own count,
// labelled "the period's own event" (stepIsOwn).
function stepCountText(partial, id) {
  if (!partial) return '';
  const own = partial.anchor.includes(id), n = (own ? partial.anchorCounts : partial.counts)[id];
  if (n === undefined) return '';
  const complete = own ? !(Number(partial.anchorUndecided) > 0) : partial.complete;      // an anchor's count is at least when some single is undecided
  return `${complete ? '' : '≥ '}${n} patients`;
}
const stepIsOwn = (partial, id) => !!partial && partial.anchor.includes(id);
const STEP_COUNT_TIP = 'patients with this step, its own conditions, in the period; other steps ignored';

const stepName = id => INDEX_STEP(id) ? PERIOD_OWN_EVENT : id;
// A not-comparable single's reason, with the steps the store names.
function notComparableText(info) {
  const named = ['uncovered_steps', 'unrecorded_steps', 'excluded_steps'].flatMap(k => info[k] || []);
  const where = named.length ? ` (${[...new Set(named)].map(stepName).join(', ')})` : '';
  if (info.reason === 'ADMISSION_EXCLUDED_RECORDS') return `excluded admission records could change this${where}`;
  if (COVERAGE_REASONS.includes(info.reason)) return `the period or the step is not covered${where}`;
  return `${info.reason}${where}`;
}

// The line under the result filters: the rule in one sentence, or that the partial answer is still on its way.
function partialNotice() {
  if (state.partialPending) return '<p class="hint">Looking for the steps each patient without a full match does have…</p>';
  if (!state.partial) return '';
  const s = state.partial, n = Object.keys(state.partial.counts).length;
  const stopped = s.stopped ? ` The search for parts stopped (${s.stopped}) before it finished, so some counts and parts are at least.` : '';
  return `<p class="hint">Matches part: ${esc(PARTIAL_RULE_SENTENCE)}.${n && !s.complete ? ' A count marked ≥ is at least that many.' : ''}${esc(stopped)}</p>`;
}
const partialSteps = r => {
  const st = r.partial.steps, ids = Object.keys(st).filter(id => !(r.partial.anchor || []).includes(id));
  const found = ids.filter(id => st[id] === 'found'), rest = ids.filter(id => st[id] !== 'found');
  return `<div class="hint">steps matched: ${esc(found.join(', ') || '—')}${rest.length ? ` · not matched: ${esc(rest.join(', '))}` : ''}</div>`;
};

// The largest part's binding as a match's: {step: candidate} (the hidden steps are not steps of the trajectory).
function partialBest(r) {
  const l = r.partial && r.partial.largest;
  if (!l) return null;
  if (!r.partBest) {
    r.partBest = storeBest(evidenceFor(r.pid), l.binding, l.witness, l.certainty);
    if (r.partBest) for (const id of [...r.partBest.bind.keys()]) if (INDEX_STEP(id)) r.partBest.bind.delete(id);
  }
  return r.partBest;
}

// The inspector's per-step and per-relation breakdown: found steps solid, missing hollow, the period's own event marked.
function partialTable(r, def) {
  const p = r.partial, inPart = new Set(p.largest ? p.largest.steps : []), anchor = p.anchor || [];
  const mark = {found: '● found', absent: '○ missing', not_comparable: '○ not comparable', undecided: '○ undecided', not_asked: '○ not asked'};
  const stepRows = def.nodes.map(n => {
    const own = anchor.includes(n.id), st = p.steps[n.id];
    // W17 (F13): a negative step's "absent" in the partial answer is "not found", unrelated to its polarity
    const how = own ? `◆ ${PERIOD_OWN_EVENT}` : isNegative(n) && st === 'absent' ? `○ not found: no documented absence of ${label(n.concept).toLowerCase()} fits` : mark[st] || st;
    const why = !own && st === 'not_comparable' && p.not_comparable[n.id] ? ` · ${esc(notComparableText(p.not_comparable[n.id]))}` : '';
    return `<tr><td><span class="tj-id">${esc(n.id)}</span> ${esc(nodeText(n))}</td><td>${esc(how)}${why}</td></tr>`;
  });
  const edgeRows = def.edges.flatMap((e, k) => {
    if (isAnchor(e.from) || isAnchor(e.to)) return [];
    const missing = [e.from, e.to].filter(x => !inPart.has(x) && !anchor.includes(x));
    // a relation to an anchor-identical step is not among the part's own relations (that step is fixed, not counted): it holds when the
    // other end is in the part, and otherwise the missing end is named
    const toOwn = [e.from, e.to].some(x => anchor.includes(x)), held = (p.relations || {})[`edge:${k}`] === 'holds' || (toOwn && !missing.length);
    const verdict = !p.largest ? '—' : held ? '■ holds' : `not in this part (${esc(missing.join(', '))} missing)`;
    return [`<tr><td>${constraintLabel(e)}</td><td>${verdict}</td></tr>`];
  });
  const unrelated = Object.entries(p.relations || {}).filter(([, v]) => v === 'unrelated').map(([key]) =>
    `<tr><td>${esc(key.split('+').join(' and '))}</td><td>not related in this part (no constraint links them)</td></tr>`);
  return `<table class="tj-table"><thead><tr><th>Step</th><th>In the period</th></tr></thead><tbody>${stepRows.join('')}</tbody></table>`
    + (edgeRows.length || unrelated.length ? `<table class="tj-table"><thead><tr><th>Constraint</th><th>In the largest part</th></tr></thead><tbody>${edgeRows.join('')}${unrelated.join('')}</tbody></table>` : '');
}

// A store result as a page result: the store's status, certainty, relaxations, cost and reason, its bound records,
// and the index period: the page's own (which the page placed and sent), or since D52, when the period is placed by an
// event, the one the store placed: the hull of the periods its records allow (`answer.index`), the period in the
// witness's choice of times, and the record the hidden step bound.
function fromStore(answer, def) {
  if (answer.index) return fromStoreIndexed(answer, def);
  const opts = relaxOptions(def);
  const textOf = key => key.split('+').map(k => (opts.find(o => o.key === k) || {text: k}).text);
  // D49: under "Coded records only" (profile 1.3 or the joint profile) a reason reads over coded records.
  const reasonDict = CODED_ONLY_PROFILES.includes(answer.conditions_profile) ? {...STORE_REASON, ...STORE_REASON_CODED_ONLY} : STORE_REASON;
  return answer.results.map(r => {
    const pid = r.patient_id, view = evidenceFor(pid);
    const win = windowFor(view, {freeText: state.freeText, knownByIndex: false, window: def.window});
    const base = {pid, win, backend: 'store', store: r, truncated: false};
    if (r.status === 'excluded') return {...base, status: 'excluded', reason: win.reason || reasonText(reasonDict, r.reason, [])};
    const m = r.relaxed_match, u = r.unverified_match, keys = r.relaxations || (m && m.relaxations) || [];
    const reasons = [];
    const am = r.absence_match;
    if (r.reason && r.reason !== 'ABSENCE_EXCLUDED_RECORDS') reasons.push(negativeReason(def, r) || reasonText(reasonDict, r.reason, storeSteps(r)));
    if (u) reasons.push(`an unrelaxed ${u.certainty} match was found but is not verified`);
    if (m) reasons.push(`relaxing ${keys.flatMap(textOf).join('; ')} gives ${m.certainty === 'exact' ? 'an exact' : 'a possible'} match at cost ${+m.cost}, but the unrelaxed query is undecided`);
    if (am) reasons.push(`without the records this source left out, a ${am.certainty} match was found, withdrawn because they could lie in an absence's period`);
    for (const note of (r.note || '').split('; ').filter(Boolean)) reasons.push(reasonText(STORE_NOTE, note, []));
    reasons.push(...absenceReasons(def, r));
    return {...base, status: STORE_STATUS[r.status] || r.status, certainty: r.certainty, cost: r.cost === undefined ? 0 : +r.cost,
            relaxations: r.status === 'relaxed' ? keys.flatMap(textOf) : [], relaxKeys: keys.length ? new Set(keys.flatMap(k => k.split('+'))) : null,
            reason: reasons.join('; '), unverified: !!(u && !r.binding),
            best: storeBest(view, r.binding || (u && u.binding) || (m && m.binding) || (am && am.binding), r.witness || (u && u.witness) || (m && m.witness) || (am && am.witness),
                            r.certainty || (u && u.certainty) || (m && m.certainty) || (am && am.certainty) || r.status)};
  });
}

/* D52: a store answer to a request whose index period is a hidden step (`index_anchor_v1`). The period shown is the
   store's: `win` is the hull of the periods its records allow (index_hull_v1); `period` is the period in the witness's
   choice of times, from the hidden step's witness time and its offset; `anchor` is what the hidden step bound. A patient
   the server could not place is excluded with its reason. The hidden steps are not steps of the trajectory, so they are
   kept out of `best`. D52c: where the server matched the period's event as any record of its concept (`index.simplify`
   names the step `existential`), it bound no record as the first and gave no witness time for it: the page shows only
   the hull (`hullOnly`), never a bound anchor or a witnessed period. */
const INDEX_STEP = id => id.startsWith('@index_');
function fromStoreIndexed(answer, def) {
  const opts = relaxOptions(def);
  const textOf = key => key.split('+').map(k => (opts.find(o => o.key === k) || {text: k}).text);
  const reasonDict = CODED_ONLY_PROFILES.includes(answer.conditions_profile) ? {...STORE_REASON, ...STORE_REASON_CODED_ONLY} : STORE_REASON;
  const sides = indexSides(def.window);
  const ix = answer.index;
  const hullOnly = !!(ix.simplify && ix.simplify.existential);
  return answer.results.map(r => {
    const pid = r.patient_id, view = evidenceFor(pid);
    const hull = ix.windows[pid];
    const win = hull ? {start: hull[0] / GRID, end: hull[1] / GRID} : {reason: reasonText(STORE_REASON, ix.reasons[pid] || 'NO_INDEX_WINDOW', [])};
    if (!hull) {
      const own = indexStaticReason(def, state.patients.get(pid));
      return {pid, win: own ? {reason: own} : win, backend: 'store', store: r, truncated: false, status: 'excluded', reason: own || win.reason};
    }
    const base = {pid, win, backend: 'store', store: r, truncated: false, indexed: true, hullOnly};
    const m = r.relaxed_match, u = r.unverified_match, keys = r.relaxations || (m && m.relaxations) || [];
    const reasons = [];
    const am = r.absence_match;
    if (r.reason && r.reason !== 'ABSENCE_EXCLUDED_RECORDS') reasons.push(reasonText(reasonDict, r.reason, storeSteps(r).map(st => INDEX_STEP(st) ? 'the period\'s event' : st)));
    if (u) reasons.push(`an unrelaxed ${u.certainty} match was found but is not verified`);
    if (m) reasons.push(`relaxing ${keys.flatMap(textOf).join('; ')} gives ${m.certainty === 'exact' ? 'an exact' : 'a possible'} match at cost ${+m.cost}, but the unrelaxed query is undecided`);
    if (am) reasons.push(`without the records this source left out, a ${am.certainty} match was found, withdrawn because they could lie in an absence's period`);
    for (const note of (r.note || '').split('; ').filter(Boolean)) reasons.push(reasonText(STORE_NOTE, note, []));
    reasons.push(...absenceReasons(def, r));
    const binding = r.binding || (u && u.binding) || (m && m.binding) || (am && am.binding);
    const witness = r.witness || (u && u.witness) || (m && m.witness) || (am && am.witness);
    const best = storeBest(view, binding, witness, r.certainty || (u && u.certainty) || (m && m.certainty) || (am && am.certainty) || r.status);
    let anchor = null, period = null;
    if (best) {
      anchor = new Map([...best.bind].filter(([id]) => INDEX_STEP(id)));
      for (const id of anchor.keys()) best.bind.delete(id);
      const at = side => side.step ? (witness && witness[side.step] != null ? (witness[side.step] + side.offset) / GRID : null) : constantDay(side.constant, state.patients.get(pid));
      const s = at(sides.start), e = at(sides.end);
      if (s != null && e != null && !hullOnly) period = {start: Math.max(0, s), end: e};
    }
    return {...base, status: STORE_STATUS[r.status] || r.status, certainty: r.certainty, cost: r.cost === undefined ? 0 : +r.cost,
            relaxations: r.status === 'relaxed' ? keys.flatMap(textOf) : [], relaxKeys: keys.length ? new Set(keys.flatMap(k => k.split('+'))) : null,
            reason: reasons.join('; '), unverified: !!(u && !r.binding), best, anchor, period};
  });
}

// The store's binding as the page's {step: candidate}: each bound record's recorded range, in days of age, and what it is.
function storeBest(view, binding, witness, status) {
  if (!binding) return null;
  const bind = new Map();
  for (const [step, d] of Object.entries(binding)) {
    const at = witness && witness[step] != null ? witness[step] / GRID : null;
    if (d.derived && d.gene_report) {  // D38: a gene step's point, at its result's first report that is not negative
      const g = d.gene_report, t = g.finding / GRID;
      const item = view.items.find(i => i.recs.some(x => x.record_id === g.record_id));
      bind.set(step, {e: t, l: t, fe: t, fl: t, point: true, item, store: d, at, measure: !item,
                      what: `${SOURCE_SHORT[g.source] || g.source} · ${g.display || g.kind} · ${g.record_id}: its first report that is not negative, at its recording`});
      continue;
    }
    if (d.derived) {
      bind.set(step, {e: NaN, l: NaN, what: 'the Nth occurrence: a point the store derives from the coded records', store: d, at, measure: true, derived: true});
      continue;
    }
    if (d.polarity === 'absent') {  // W17: a documented absence, described from the store's sidecar; this page's own item by id
      const e = d.start[0] / GRID, l = d.start[1] / GRID, item = (view.negatives || []).find(x => x.id === d.id) || null;
      const what = item ? negativeWhat(item) : d.kind === 'genetic_result'
        ? `no relevant ${label(d.concept)} variant documented (${d.classification || 'a negative report'}) · ${d.record_id}`
        : `${label(d.concept)} documented as absent (${SOURCE_SHORT[d.source] || d.source}: '${d.display || ''}'${d.as_written ? `, letter dated ${d.as_written}` : ''}) · ${d.record_id}`;
      bind.set(step, {e, l, fe: e, fl: l, point: true, what, item, store: d, at, measure: true, negative: true});
      continue;
    }
    const e = d.start[0] / GRID, l = d.start[1] / GRID;
    const source = SOURCE_SHORT[d.source] || d.source;
    const value = d.value !== undefined ? ` = ${d.value}${d.unit && d.unit !== '/month' ? ' ' + d.unit : d.unit ? ' per month' : ''}` : '';
    const written = d.kind === 'mention' ? `, stated in a letter dated ${d.as_written}` : d.as_written ? `, written "${d.as_written}"` : '';
    const what = `${source} · ${d.display || d.kind}${value}${written} · ${d.record_id}`;
    const item = view.items.find(i => d.kind === 'mention'
      ? i.mentions.some(x => x.note.record_id === d.record_id && x.m.text === d.display)
      : i.recs.some(x => x.record_id === d.record_id));
    bind.set(step, {e, l, fe: d.end ? d.end[0] / GRID : e, fl: d.end ? (d.end[1] == null ? Infinity : d.end[1] / GRID) : l,
                    point: !d.end, what, item, store: d, at, measure: !item});
  }
  return {status, bind};
}

// For the drawer: the page's own answer for one patient, and the declared differences that can explain a difference.
function pageAnswerFor(pid) {
  if (!state.pageAnswers.has(pid)) state.pageAnswers.set(pid, matchPatient(pid, state.def, state.analysis));
  return state.pageAnswers.get(pid);
}
function declaredCauses(r, page) {
  const out = new Map(), def = state.def, reason = r.store?.reason;
  const add = (cause, text) => { if (!out.has(cause)) out.set(cause, text || cause); };
  if (['NO_SOURCE_COVERAGE', 'NO_SOURCE_RECORDS_CONCEPT'].includes(reason)) add('coverage', 'coverage (the store\'s comparability rule)');
  // W17: a negative gene step's excluded records are the gene's unclassified reports; a measurement's, its unitless values.
  const negativeGene = def.nodes.filter(n => isNegative(n) && stepKind(n) === 'gene').map(n => n.id);
  const excludedNegative = negativeGene.some(id => (r.store?.excluded_steps || []).includes(id));
  if (excludedNegative) add('excluded records', 'excluded records (a report of the gene with no classification: the store cannot tell whether it came before the first finding)');
  if (reason === 'ADMISSION_EXCLUDED_RECORDS' && !(excludedNegative && !def.nodes.some(n => stepKind(n) === 'measure')))
    add('measurement records', 'measurement records (unitless values are excluded records in the store)');
  if (reason === 'OCCURRENCE_ORDER_UNCERTAIN') add('order uncertain', 'order uncertain (the store decides first and last over every time the records allow)');
  if (r.indexed || (r.store && r.status === 'excluded' && hasEventBound(def.window) && state.storeMeta?.index))
    add('index anchor', 'index anchor (the store places the period from its own records of the event, over every time they allow; this page places it at one time)');
  if (page.status === 'incomparable' && /do not cover the time around/.test(page.reason || '')) add('measurement observability', 'measurement observability (a page-only check)');
  // W6: an absence reads every record of X. The store reads each dispensing as a point record and gives an ongoing course
  // any stop after its start; this page folds dispensings into courses and ends an ongoing course at the last contact or later.
  for (const {e} of absenceEdges(def)) {
    const mentions = state.freeText !== 'off', kinds = absenceConcepts(e).map(conceptKind);
    if (mentions && kinds.includes('occurrence')) add('letter mentions');
    if (kinds.includes('occurrence')) add('record reconciliation');
    if (kinds.includes('medicine')) { add('medication records'); add('absence dispensings', 'absence dispensings (the store reads each dispensing as a record of the event; this page folds them into courses)'); }
  }
  for (const n of def.nodes) {
    if (isNegative(n)) continue;  // W17: the store's rule for negative records is the page's (core.js negativeItems)
    const kind = stepKind(n);
    const mentions = state.freeText !== 'off';  // with coded records only, the page reads no letter mention
    if (kind === 'occurrence') { if (mentions) add('letter mentions'); add('record reconciliation'); }
    if (kind === 'medicine') { if (mentions) add('letter mentions'); add('medication records'); }
    if (kind === 'measure') add('measurement records');
    if (kind === 'measure' && relative(n.cond)) add('relative baseline');
    if (n.occ === 'count') add('count timing');
    if (derivedOcc(n)) add('occurrence envelope');
  }
  return [...out.values()];
}

/* Rendering */

function chip(status, cost, own = false) {
  const [shape, text] = own ? STATUS[status] : statusLabel(status);
  return `<span class="status ${status}">${shape} ${esc(status === 'relaxed' ? `${text} · cost ${cost}` : text)}</span>`;
}

// The store's unresolved is undecided for a named reason, not only a stopped search (D37).
const statusLabel = st => st === 'unresolved' && state.matcher === 'store' && state.storeMeta ? ['◌', 'Unresolved · undecided'] : STATUS[st];

function render() {
  renderContext();
  renderPeriod();
  renderTrajectory();
  renderMatches();
  renderDetail();
}

function renderContext() {
  const a = state.analysis, counts = count();
  const items = [['Dataset', `${state.data.dataset_id} · ${state.patients.size} patients`],
    ['Index period', windowText(state.def.window)],
    ['Trajectory', a.errors.length ? 'not valid yet' : `${a.shape} · ${state.def.nodes.length} steps · ${state.def.edges.length} constraints`],
    ['Matches', a.errors.length ? '—' : `${counts.exact || 0} exact · ${counts.possible || 0} possible · ${counts.relaxed || 0} relaxed`]];
  $('#context').innerHTML = items.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd title="${esc(v)}">${esc(v)}</dd></div>`).join('');
  document.querySelectorAll('[data-action="lens"]').forEach(b => b.setAttribute('aria-checked', String(b.dataset.lens === state.lens)));
}

function renderPeriod() {
  const w = state.def.window;
  const ref = state.results.filter(r => r.win && !r.win.reason).length;
  $('#period').innerHTML = `<div class="index-box">Every patient gets their own period, placed by the same rule. It anchors the trajectory: steps can be required to fall inside it or after it, and constraints can start from its start or end.
    ${boundEditor('start', w.start, w.end)}${boundEditor('end', w.end, w.start)}
    <div class="plain" style="margin-top:8px"><strong>Reads as:</strong> ${esc(windowText(w))}. Placed for ${ref} of ${state.patients.size} patients${state.matcher === 'store' && state.storeMeta?.index && !state.fallback ? ' by the store, over every time its records allow for the event' : ''}.</div>
    <div class="row" style="margin-top:8px"><span class="bound-label">Steps</span><select data-action="scope" aria-label="Where steps may fall">${Object.entries(SCOPES).map(([k, t]) => `<option value="${k}" ${state.def.scope === k ? 'selected' : ''}>must fall ${esc(t)}</option>`).join('')}</select></div></div>`;
}

/* The evidence options (D49: renamed by the owner; the values are unchanged). */
const EVIDENCE_OPTIONS = {
  off: 'Coded records only',
  present: 'Coded records + findings stated in clinical notes',
  possible: 'Coded records + uncertain findings in clinical notes (e.g. \'possible\', \'suspected\')',
};
const EVIDENCE_HINT = '"Coded records only" does not read clinical notes for any step: every step (first, last, Nth and counts included) '
  + 'is matched on coded records alone. Findings in letters and other clinical notes are read only under the other two options.';

function renderTrajectory() {
  const def = state.def, a = state.analysis;
  const shapeClass = a.shape === 'cycle' || a.errors.length ? 'bad' : a.shape.split(' ')[0];
  $('#shape').innerHTML = `<span class="shape-badge ${shapeClass}">${esc(a.errors.length ? 'not valid' : a.shape)}</span>`;
  $('#templates').innerHTML = 'Start from: ' + Object.entries(TEMPLATES).map(([k, t]) => `<button class="btn small" data-action="template" data-t="${k}" title="${esc(t.note)}">${esc(t.label)}</button>`).join('')
    + '<button class="btn small" data-action="template" data-t="blank">Blank</button>';
  $('#diagram').innerHTML = diagram(def, a, {counts: state.partial});
  const msgs = [...a.errors.map(e => `<li class="err">${esc(e)}</li>`), ...a.warnings.map(w => `<li class="warn">${esc(w)}</li>`)];
  $('#reading').innerHTML = (msgs.length ? `<ul class="tj-msgs">${msgs.join('')}</ul>` : '')
    + (reading(def, a) ? `<div class="plain"><strong>Reads as:</strong> ${esc(reading(def, a))}</div>` : '')
    + `<p class="hint">${esc(({sequence: 'A sequence: every step has at most one step before and one after.', tree: 'A tree: steps branch from one root; branches need no order between them.',
        'single step': 'One step: add steps and constraints to make a sequence, tree or graph.', cycle: 'A cycle cannot be matched.'})[a.shape]
        || (a.shape.startsWith('graph') ? 'A graph: at least one step must come after several others, so it is matched jointly, not branch by branch.' : ''))}</p>`;
  $('#nodes').innerHTML = `<table class="tj-table tj-steps"><thead><tr><th>Step</th><th>Event</th><th>Condition</th><th></th></tr></thead><tbody>${def.nodes.map((n, i) =>
    `<tr><td><span class="tj-id">${esc(n.id)}</span></td>
      <td>${combo({value: n.concept, kinds: STEP_KINDS, action: 'node-concept', data: {i}, placeholder: 'Search a finding, diagnosis, medicine, gene or measurement'})}${comboCodes(n.concept, 3)}${alternativesEditor(def, n, i)}</td>
      <td>${conditionEditor(n, i)}</td>
      <td><button class="btn small" data-action="remove-node" data-i="${i}" aria-label="Remove step ${esc(n.id)}">Remove</button></td></tr>`).join('')}</tbody></table>
    <div class="actions"><button class="btn small" data-action="add-node">Add step</button></div>
    <p class="hint">Search by name or by code in any terminology the table holds, for example <code>G40</code>, <code>84757009</code>, <code>HP:0001250</code> or <code>N03AF01</code>. A concept also matches its narrower concepts, through every coding.</p>`;
  const byIdUi = nodeById(def), hasStop = id => id in byIdUi && stepKind(byIdUi[id]) === 'medicine';
  const ends = [...def.nodes.map(n => [n.id, `${n.id} · ${nodeText(n)}`])];
  const froms = [...Object.entries(ANCHORS), ...ends];
  const sel = (list, value, i, f) => `<select data-action="edge-field" data-i="${i}" data-f="${f}">${list.map(([k, t]) => `<option value="${k}" ${k === value ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select>`;
  $('#edges').innerHTML = `<table class="tj-table"><thead><tr><th>Later step</th><th>Relation</th><th>Earlier step</th><th>Gap</th><th></th></tr></thead><tbody>${def.edges.map((e, i) => `<tr>
      <td>${sel(isAbsent(e) ? froms : ends, e.to, i, 'to')}${(e.rel === 'after' || isAbsent(e)) && hasStop(e.to) ? pointSelect(e, i, 'toPoint') : ''}</td>
      <td><select data-action="edge-field" data-i="${i}" data-f="rel">${relationOptions(e, hasStop(e.from))}</select></td>
      <td>${sel(froms, e.from, i, 'from')}${(e.rel === 'after' || isAbsent(e)) && hasStop(e.from) ? pointSelect(e, i, 'fromPoint') : ''}</td>
      <td>${isAbsent(e) ? absenceEditor(def, e, i) : e.rel === 'after' ? `<span class="inline"><input type="number" step="any" value="${e.min ?? ''}" data-action="edge-field" data-i="${i}" data-f="min" aria-label="Earliest gap">–<input type="number" step="any" value="${e.max ?? ''}" placeholder="∞" data-action="edge-field" data-i="${i}" data-f="max" aria-label="Latest gap">${unitSelect(e.unit || 'day', `data-action="edge-field" data-i="${i}" data-f="unit"`)}</span>`
        : `<span class="inline">or up to <input type="number" step="any" min="0" value="${e.grace ?? 0}" data-action="edge-field" data-i="${i}" data-f="grace" aria-label="Time after stopping">${unitSelect(e.unit || 'day', `data-action="edge-field" data-i="${i}" data-f="unit"`)} after stopping</span>`}</td>
      <td><button class="btn small" data-action="remove-edge" data-i="${i}" aria-label="Remove constraint ${i + 1}">Remove</button></td></tr>`).join('')}</tbody></table>
    <div class="actions"><button class="btn small" data-action="add-edge" ${def.nodes.length ? '' : 'disabled'}>Add constraint</button>
      <button class="btn small" data-action="add-absence" ${def.nodes.length && absenceEdges(def).length < absenceLimit() ? '' : 'disabled'}${absenceEdges(def).length < absenceLimit() ? '' : ' title="The most absences this server allows"'}>Add "not recorded"</button></div>
    <p class="hint">Leave the latest gap empty for no upper limit. A negative earliest gap allows the later step to start up to that many days before. Constraints from the index start or end tie a step to each patient's own period. For a medicine you can time from when it stopped (choose "stops"), or ask how long it lasted. "Meets (same day)" is the next step starting on the day the first stops (the server's own "meets" is the same instant, so this page sends the same day to it); "before" is a stop at least a day before the next start. A medicine still being taken has no recorded stop: this page assumes it continued to the last visit or later, while the store accepts any stop after its start, so the two can answer differently. A "not recorded" constraint says that no record of an event lies between two steps (or the index start or end): it speaks of what the sources record, never that the event did not happen.</p>`;
  $('#evidence-options').innerHTML = `<div class="options">${Object.entries(EVIDENCE_OPTIONS).map(([v, t]) =>
    `<label><input type="radio" name="freetext" value="${v}" data-action="freetext" ${state.freeText === v ? 'checked' : ''}><span>${esc(t)}</span></label>`).join('')}</div>
    <p class="hint">${esc(EVIDENCE_HINT)}</p>`;
}

/* Any, first, last, Nth or Nth from last; N is shared with "at least N times". */
// W5: which point of a medicine a relation reads (start by default), and the editor's relation choices.
const pointSelect = (e, i, f) => `<select data-action="edge-field" data-i="${i}" data-f="${f}" aria-label="${f === 'fromPoint' ? 'Earlier' : 'Later'} step: start or stop"><option value="start" ${e[f] !== 'end' ? 'selected' : ''}>starts</option><option value="end" ${e[f] === 'end' ? 'selected' : ''}>stops</option></select>`;
function relationOptions(e, medicineFirst) {
  const now = presetOf(e);
  const opts = [['after', 'starts after'], ['during', 'happens while taking'], ['absent', 'has no record between it and']];
  if (medicineFirst) opts.push(['meets', 'meets (same day)'], ['before', 'before (stops at least a day earlier)']);
  return opts.map(([k, text]) => `<option value="${k}" ${now === k ? 'selected' : ''}>${text}</option>`).join('');
}

// W6: the event an absence says is not recorded (a finding, diagnosis or medicine; "or" as on a step), in the Gap column.
function absenceEditor(def, e, i) {
  const group = KIND_GROUP_KINDS[conceptKind(e.concept)] || ABSENCE_KINDS;
  const limit = alternativesLimit();
  const used = def.nodes.reduce((sum, x) => sum + (hasOr(x) ? stepConcepts(x).length : 0), 0)
    + def.edges.reduce((sum, x) => sum + (isAbsent(x) && hasOr(x) ? absenceConcepts(x).length : 0), 0);
  const rows = (e.or || []).map((c, k) => `<div class="tj-or"><span class="hint">or</span> ${combo({value: c || null, kinds: group, action: 'edge-or', data: {i, k}, placeholder: 'Search an alternative'})}${c ? comboCodes(c, 2) : ''}
      <button class="btn small" data-action="edge-remove-or" data-i="${i}" data-k="${k}" aria-label="Remove alternative ${k + 2} of constraint ${i + 1}">Remove</button></div>`).join('');
  const room = absenceConcepts(e).length < limit.perStep && used + (hasOr(e) ? 1 : 2) <= limit.total;
  return `<span class="hint">of</span> ${combo({value: e.concept, kinds: ABSENCE_KINDS, action: 'edge-concept', data: {i}, placeholder: 'Search a finding, diagnosis or medicine'})}${e.concept ? comboCodes(e.concept, 2) : ''}${rows}
    <div class="actions"><button class="btn small" data-action="edge-add-or" data-i="${i}" ${room && e.concept ? '' : 'disabled'}${room ? '' : ' title="The most alternatives this server allows"'}>or…</button></div>`;
}

function occurrenceSelect(n, i, extra, noun = 'occurrence') {
  // An "or" step takes any, first or last: a count or an Nth beyond the first is refused, here and by the store.
  const options = hasOr(n) ? [['any', `any ${noun}`], ['first', `first ${noun}`], ['last', `last recorded ${noun}`]]
    : [['any', `any ${noun}`], ['first', `first ${noun}`], ['last', `last recorded ${noun}`], ['nth', `Nth ${noun}`], ['nth_last', `Nth-to-last ${noun}`], ...extra];
  const which = n.occ || 'any';
  return `<select data-action="node-field" data-i="${i}" data-f="occ" aria-label="Which ${noun}">${options.map(([k, t]) => `<option value="${k}" ${which === k ? 'selected' : ''}>${t}</option>`).join('')}</select>`
    + (['nth', 'nth_last', 'count'].includes(which) ? ` <span class="inline">N = <input type="number" min="1" step="1" value="${esc(n.n || 2)}" data-action="node-field" data-i="${i}" data-f="n" aria-label="N"></span>` : '')
    + (which === 'last' || which === 'nth_last' ? '<div class="hint">Last recorded moves as follow-up grows; a patient seen for longer can match differently.</div>' : '');
}

// The "or" control (W4): each further alternative is a combo restricted to the first one's kind group, with a remove button;
// "or" is offered for findings, diagnoses and medicines, up to what the engine (64) or a hosted copy (/api/limits) allows.
function alternativesEditor(def, n, i) {
  const group = KIND_GROUP_KINDS[stepKind(n)];
  if (!group || (isNegative(n) && !hasOr(n))) return '';  // W17: a documented absence names one event
  const limit = alternativesLimit();
  const used = def.nodes.reduce((sum, x) => sum + (hasOr(x) ? stepConcepts(x).length : 0), 0);
  const rows = (n.or || []).map((c, k) => `<div class="tj-or"><span class="hint">or</span> ${combo({value: c || null, kinds: group, action: 'node-or', data: {i, k}, placeholder: 'Search an alternative'})}${c ? comboCodes(c, 2) : ''}
      <button class="btn small" data-action="remove-or" data-i="${i}" data-k="${k}" aria-label="Remove alternative ${k + 2} of step ${esc(n.id)}">Remove</button></div>`).join('');
  const room = stepConcepts(n).length < limit.perStep && used + (hasOr(n) ? 1 : 2) <= limit.total;
  return `${rows}<div class="actions"><button class="btn small" data-action="add-or" data-i="${i}" ${room && n.concept ? '' : 'disabled'}${room ? '' : ' title="The most alternatives this server allows"'}>or…</button></div>`;
}

// W17: "recorded" (the default) or "documented absent", for a finding, a diagnosis, a medicine or a gene (plan, section 10).
const NEGATIVE_HELP = 'A documented absence is what a clinician or laboratory wrote on that date. It does not mean the event never happened, and a patient without such a statement is not counted as free of it.';
function polaritySelect(n, i) {
  const kind = stepKind(n);
  if (!['occurrence', 'medicine', 'gene'].includes(kind)) return '';
  const absent = kind === 'gene' ? 'no relevant variant documented' : 'documented absent';
  return `<select data-action="node-field" data-i="${i}" data-f="polarity" aria-label="Recorded or documented absent"><option value="present" ${isNegative(n) ? '' : 'selected'}>${kind === 'gene' ? 'variant reported' : 'recorded'}</option><option value="absent" ${isNegative(n) ? 'selected' : ''}>${absent}</option></select> `;
}
function negativeEditor(n, i) {
  const which = n.occ === 'first' || n.occ === 'last' ? n.occ : 'any';
  const opts = [['any', 'any statement'], ['first', 'first statement'], ['last', 'last recorded statement']];
  return polaritySelect(n, i) + `<select data-action="node-field" data-i="${i}" data-f="occ" aria-label="Which statement">${opts.map(([k, t]) => `<option value="${k}" ${which === k ? 'selected' : ''}>${t}</option>`).join('')}</select>`
    + `<div class="hint">${stepKind(n) === 'gene' ? 'A genetic result that states no relevant variant (or a benign or likely benign one) before any finding. ' : 'A letter that states the event is absent. '}${esc(NEGATIVE_HELP)}</div>`;
}

function conditionEditor(n, i) {
  const kind = stepKind(n);
  if (isNegative(n)) return negativeEditor(n, i);
  if (['occurrence', 'medicine', 'gene'].includes(kind)) return polaritySelect(n, i) + positiveEditor(n, i);
  return positiveEditor(n, i);
}
function positiveEditor(n, i) {
  const kind = stepKind(n);
  const field = (f, value, attrs = '') => `<input type="number" step="any" value="${esc(value)}" data-action="node-field" data-i="${i}" data-f="${f}" ${attrs}>`;
  if (kind === 'occurrence') {
    const occ = occurrenceSelect(n, i, [['count', 'at least N times']]);
    if (n.occ !== 'count') return occ;
    const w = n.within === 'period' ? 'period' : 'span';
    return `${occ}
      <span class="inline"><select data-action="node-field" data-i="${i}" data-f="within-kind" aria-label="Counted within"><option value="span" ${w === 'span' ? 'selected' : ''}>within</option><option value="period" ${w === 'period' ? 'selected' : ''}>in the index period</option></select>
      ${w === 'span' ? `${field('within-amount', n.within.amount, 'aria-label="Span"')}${unitSelect(n.within.unit, `data-action="node-field" data-i="${i}" data-f="within-unit"`)}` : ''}</span>
      <div class="hint">The step happens when the count is reached, at the Nth event.</div>`;
  }
  if (kind === 'medicine') {
    const l = n.lasts || {};
    // W5: how long the course lasted (a course, stopped or ongoing; a single dispensing or letter mention is not one).
    return occurrenceSelect(n, i, [], 'start') + ` <span class="inline">lasting ${field('lasts-min', l.min ?? '', 'min="0" placeholder="any" aria-label="Shortest duration"')}–${field('lasts-max', l.max ?? '', 'min="0" placeholder="any" aria-label="Longest duration"')}${unitSelect(l.unit || 'day', `data-action="node-field" data-i="${i}" data-f="lasts-unit"`)}</span>`;
  }
  if (kind === 'gene') return '<span class="hint">first report that is not negative</span>';
  if (kind === 'measure') {
    return `<select data-action="node-field" data-i="${i}" data-f="cond" aria-label="Condition">${Object.entries(CONDITIONS).map(([k, t]) => `<option value="${k}" ${n.cond === k ? 'selected' : ''}>${esc(t.replace(/[×÷]$/, '').trim())}${relative(k) ? (k === 'rise' ? ' × previous' : ' ÷ previous') : ''}</option>`).join('')}</select>
      ${field('param', n.param, 'aria-label="Value"')} <span class="hint">${relative(n.cond) ? 'times the mean of the one or two measurements before' : esc(MEASURE_UNIT[n.concept] || '')}</span>`;
  }
  return '';
}

// D61: `view.counts` is the partial answer (a count under each step); `view.marks` a patient's steps (found solid, missing hollow).
function diagram(def, a, view = {}) {
  if (!def.nodes.length) return '<p class="hint">No steps yet.</p>';
  const byId = nodeById(def), depth = {};
  const order = a.errors.length ? def.nodes.map(n => n.id) : a.order;
  for (const id of order) {
    const parents = def.edges.filter(e => !isAbsent(e) && e.to === id && !isAnchor(e.from) && e.from in byId && e.from !== id).map(e => depth[e.from]).filter(d => d != null);
    depth[id] = parents.length ? Math.max(...parents) + 1 : 0;
  }
  const anchors = Object.keys(ANCHORS).filter(k => def.edges.some(e => !isAbsent(e) && e.from === k));
  const shift = anchors.length ? 1 : 0;
  const W = 134, GX = 58, GY = 16, P = 8, H = view.counts ? 58 : 46;
  const cols = {};
  const pos = {};
  anchors.forEach((k, i) => { pos[k] = {x: P, y: P + i * (H + GY)}; });
  for (const id of order) {
    const c = depth[id] + shift;
    cols[c] = (cols[c] || 0) + 1;
    pos[id] = {x: P + c * (W + GX), y: P + (cols[c] - 1) * (H + GY)};
  }
  const width = Math.max(...Object.values(pos).map(p => p.x)) + W + P, height = Math.max(...Object.values(pos).map(p => p.y)) + H + P;
  const out = [`<svg viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" role="img" aria-label="Trajectory diagram"><defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="#475569"/></marker></defs>`];
  def.edges.forEach(e => {
    const s = pos[e.from], t = pos[e.to];
    if (!s || !t || e.from === e.to) return;
    const x1 = s.x + W, y1 = s.y + H / 2, x2 = t.x, y2 = t.y + H / 2, mx = (x1 + x2) / 2;
    const u = unitShort(e.unit || 'day');
    const none = isAbsent(e);
    const text = none ? `no ${absenceConcepts(e).map(c => c ? label(c).toLowerCase() : '…').join(' or ')}` : e.rel === 'during' ? `during${+e.grace ? ` +${e.grace} ${u}` : ''}` : `${finite(e.min) ? e.min : '−∞'}…${finite(e.max) ? e.max : '∞'} ${u}`;
    const lw = text.length * 5.4 + 12;
    out.push(`<path d="M${x1} ${y1}C${mx} ${y1} ${mx} ${y2} ${x2 - 2} ${y2}" fill="none" stroke="${none ? '#B42318' : e.rel === 'during' ? '#126B5D' : '#475569'}" stroke-width="1.6" ${none ? 'stroke-dasharray="2 3"' : e.rel === 'during' ? 'stroke-dasharray="5 3"' : ''} marker-end="url(#arrow)"/>`,
             `<rect x="${mx - lw / 2}" y="${(y1 + y2) / 2 - 9}" width="${lw}" height="16" rx="8" fill="#fff" stroke="#D9E1E8"/><text x="${mx}" y="${(y1 + y2) / 2 + 3}" font-size="10" text-anchor="middle" fill="#334155">${esc(text)}</text>`);
  });
  for (const [id, p] of Object.entries(pos)) {
    const anchor = isAnchor(id);
    const n = byId[id];
    const title = anchor ? ANCHORS[id] : nodeText(n);
    const sub = anchor ? 'each patient\'s period' : n.concept ? KIND_LABEL[state.concepts[n.concept].kind] : 'no event yet';
    const color = anchor ? '#174EA6' : {occurrence: '#174EA6', medicine: '#126B5D', gene: '#68449A', measure: '#C2410C'}[stepKind(n)] || '#8592A0';
    const mark = !anchor && view.marks ? view.marks[id] : null, hollow = mark === 'missing', own = mark === 'own' || (!anchor && stepIsOwn(view.counts, id));
    const count = !anchor && view.counts ? stepCountText(view.counts, id) : '';
    const sub2 = own ? PERIOD_OWN_EVENT : sub;
    out.push(`<g><rect x="${p.x}" y="${p.y}" width="${W}" height="${H}" rx="8" fill="${anchor ? '#E8EFFB' : '#fff'}" stroke="${color}" stroke-width="${mark === 'found' ? 2.6 : 1.6}" ${anchor || hollow || own ? `stroke-dasharray="${hollow ? '2 3' : '4 3'}"` : ''}/>`,
             anchor ? '' : hollow ? `<rect x="${p.x}" y="${p.y}" width="22" height="${H}" rx="8" fill="#fff" stroke="${color}" stroke-dasharray="2 3"/><text x="${p.x + 11}" y="${p.y + H / 2 + 4}" font-size="12" font-weight="700" fill="${color}" text-anchor="middle">${esc(id)}</text>`
               : `<rect x="${p.x}" y="${p.y}" width="22" height="${H}" rx="8" fill="${color}"/><rect x="${p.x + 14}" y="${p.y}" width="8" height="${H}" fill="${color}"/><text x="${p.x + 11}" y="${p.y + H / 2 + 4}" font-size="12" font-weight="700" fill="#fff" text-anchor="middle">${esc(id)}</text>`,
             `<text x="${p.x + (anchor ? 10 : 30)}" y="${p.y + 19}" font-size="11.5" font-weight="650" fill="#172B3A">${esc(title.length > 19 ? title.slice(0, 18) + '…' : title)}</text>`,
             `<text x="${p.x + (anchor ? 10 : 30)}" y="${p.y + 34}" font-size="10" fill="#6B7A89">${esc(sub2.length > 22 ? sub2.slice(0, 21) + '…' : sub2)}</text>`,
             count ? `<text x="${p.x + 30}" y="${p.y + 50}" font-size="10.5" font-weight="650" fill="#172B3A">${esc(count)}</text>` : '',
             `<title>${esc(`${anchor ? '' : id + ': '}${title}${own ? ` (${PERIOD_OWN_EVENT})` : ''}${count ? ` · ${count}: ${STEP_COUNT_TIP}` : ''}`)}</title></g>`);
  }
  out.push('</svg>');
  return out.join('');
}

function count() {
  const c = {};
  state.results.forEach(r => { c[groupOf(r)] = (c[groupOf(r)] || 0) + 1; });
  return c;
}

function bindingChips(r) {
  if (!r.best) return '';
  return `<div class="tj-binding">${[...r.best.bind].map(([id, c]) => `<span class="pair-chip"><strong>${esc(id)}</strong> ${timeText(c)}</span>`).join('')}</div>`;
}

// A bound event's recorded range as ages; a store-derived point by its witness time, if any.
function timeText(c) {
  if (c.derived) return c.at != null ? `${esc(ageText(c.at))} (witness)` : '— (a derived point)';
  if (!Number.isFinite(c.e)) return '—';
  return esc(ageText(c.e)) + (c.l - c.e > 2 ? '–' + esc(ageText(c.l)) : '');
}

// Which backend answered this query, and what that means (D37).
function backendBanner() {
  const pageBy = state.engine && state.matcher !== 'browser' && !state.engineError ? 'the engine on this page\'s candidates' : 'this page\'s own search';
  if (state.matcher === 'store' && state.fallback) {
    const f = state.fallback;
    return `<div class="backend fallback" role="status"><strong>In-browser fallback: ${esc(f.code)}</strong>
      <span>${esc((typeof STORE_REFUSAL[f.code] === 'function' ? STORE_REFUSAL[f.code]() : STORE_REFUSAL[f.code]) || (f.by === 'the store' ? 'the store refused the query by name' : `${f.by} could not answer`))}${f.detail && f.detail !== f.code ? ` (${esc(f.detail)})` : ''}. Matched by ${esc(pageBy)} instead.</span></div>`;
  }
  if (state.matcher === 'store' && state.storeMeta) {
    const s = state.storeMeta;
    return `<div class="backend store" role="status"><strong>Answered by the execution store</strong>
      <span>snapshot <code title="${esc(s.snapshot)}">${esc(s.snapshot.slice(0, 12))}…</code> · ${esc(s.store)}${s.conditions ? ` · ${esc(s.conditions.replace('execution-store-', ''))}` : ''} · ${s.ms} ms</span>
      <span class="hint">${state.freeText === 'off' ? 'Under "Coded records only" the store reads no clinical note: it reads every coded record as its own event' : 'The store reads every record and letter mention as its own event'}, counts recorded events, and says <em>not comparable</em> where no source covers a step. This page's own search merges records by a stated rule that reads no synthetic truth (same concept, overlapping times; D47), builds medication courses and times letter mentions from their wording, so the two can differ; each difference has a declared cause (README). ${s.point ? `Index period placed at the anchor's recorded time; uncertainty in the anchor's time is not accounted for (${STORE_POINT_REASON[s.point.reason] || s.point.reason}; ${s.point.reason}): the store's answer holds for that period.` : s.index ? 'The index period is placed by the store from its own records of the period\'s event, over every time those records allow (D52): a patient is matched only over the periods that end by the last contact, and listed as having no index period only when the store holds no such event or no possible period ends by then. A gap measured from the period\'s start is measured from the event plus its offset, even where that falls before birth; steps still fall no earlier than birth.' : 'Index periods are placed by this page over the same grouping, and sent to the store as exact times: the store\'s answer holds for that period, though the event that places it may be known only within a range.'}</span></div>`;
  }
  return `<div class="backend page" role="status"><strong>Matched by ${esc(state.matcher === 'browser' ? 'this page\'s own search' : pageBy)}</strong></div>`;
}

function renderMatches() {
  const a = state.analysis;
  if (a.errors.length || !state.def.nodes.length) {
    $('#summary').innerHTML = '<p class="hint">Fix the trajectory on the left to see matches.</p>';
    $('#list').innerHTML = '';
    return;
  }
  const c = count();
  const choices = [...(state.store ? [['store', 'the execution store']] : []), ...(state.engine ? [['engine', 'the engine on this page\'s candidates']] : []), ['browser', 'this page alone']];
  const matcher = state.engine || state.store
    ? `<div class="tj-filters" role="group" aria-label="Match with"><span class="hint">Match with</span>${choices.map(([m, t]) =>
        `<button class="tj-filter" aria-pressed="${state.matcher === m}" data-action="matcher" data-m="${m}">${esc(t)}</button>`).join('')}</div>`
    : '<p class="hint">Matched in this page: no server is reachable here. Serve the mockups with <code>demos/mockups/server.py</code> to match in the execution store.</p>';
  const notice = (state.engineError ? `<p class="hint">The engine could not answer (${esc(state.engineError)}); matched in this page instead.</p>` : '')
    + (state.engine && !state.store && state.storeError ? `<p class="hint">The execution store is not available here: ${esc(STORE_UNAVAILABLE[state.storeError] || 'the server said so')} (${esc(state.storeError)}). Matching with the engine on this page's candidates or with this page alone.</p>` : '');
  if (state.pending) {
    $('#summary').innerHTML = `${matcher}<p class="hint">Matching every patient ${state.matcher === 'store' && !state.fallback ? 'in the execution store' : 'with the engine'}…</p>`;
    $('#list').innerHTML = '';
    return;
  }
  $('#summary').innerHTML = `${matcher}${backendBanner()}${notice}<p class="hint">Every patient is searched; there is no reference patient here. Each step is bound to one of the patient's events, and the constraints are checked jointly over the recorded time ranges.</p>
    <div class="tj-filters" role="group" aria-label="Show results">${ORDER.map(st => `<button class="tj-filter${HIDDEN_BY_DEFAULT.includes(st) ? ' tj-filter-none' : ''}" aria-pressed="${state.filter.has(st)}" data-action="filter" data-s="${st}">${statusLabel(st)[0]} ${statusLabel(st)[1]} · ${c[st] || 0}${st === 'part' ? stoppedText(stoppedCount(state.results)) : ''}</button>`).join('')}</div>
    ${partialNotice()}${state.def.nodes.some(isNegative) ? `<p class="hint">${esc(NEGATIVE_HELP)}</p>` : ''}
    <p class="hint">Select several result types to see them together. <em>No recorded match</em> and <em>No index period</em> are hidden until selected; <em>No recorded match</em> is shown only on its own. ${state.matcher === 'store' && state.storeMeta ? '<em>Unresolved</em> patients are undecided in the store, for the reason given (a stopped search, record times that leave a count or condition uncertain, or excluded records), and may still match.' : '<em>Unresolved</em> patients were not fully searched and may still match.'}</p>`;
  const rows = state.results.filter(r => state.filter.has(groupOf(r)));
  $('#list').innerHTML = rows.map(r => {
    const p = state.patients.get(r.pid);
    const note = r.group === 'part' ? '' : noPartNote(r);
    return `<div class="cand${state.selected === r.pid ? ' active' : ''}" tabindex="0" role="button" data-action="open" data-pid="${r.pid}">
      <div class="rank">${statusLabel(groupOf(r))[0]}</div>
      <div><div class="who">${r.pid} <small>· ${p.sex === 'F' ? 'female' : 'male'}${r.win && !r.win.reason ? ` · ${r.indexed ? 'periods between' : 'period'} ${esc(spanText(r.win))}` : ''}</small></div>
        ${rowChips(r)}${state.lens === 'truth' ? ` <span class="hint">truth: ${esc(GROUP_LABEL[p.truth.condition_group])}</span>` : ''}
        ${r.relaxations?.length ? `<div class="hint">relaxed: ${esc(r.relaxations.join('; '))}</div>` : ''}${r.reason ? `<div class="hint">${esc(r.reason)}</div>` : ''}${r.truncated ? `<div class="hint">search stopped early; ${STOPPED_NOTE[r.status]}</div>` : ''}
        ${note ? `<div class="hint">${esc(note)}</div>` : ''}${r.group === 'part' ? partialSteps(r) : ''}
        ${bindingChips(r)}</div>
      <div class="right"></div></div>`;
  }).join('') || `<p class="hint">${state.filter.size ? 'No patients with the selected results.' : 'Select at least one result type.'}</p>`;
}

// W6: one absence's verdict for a bound result: no record can lie in the period in any recorded time, or only in some.
const absenceVerdictText = v => v && v.exact ? '<span class="status exact">■ no such record for every recorded time</span>'
  : '<span class="status possible">◧ no such record only for some times in the recorded ranges</span>';

// W5: a step whose end is read and whose bound course has no recorded stop. The two matchers read it differently.
function stopNotes(def, bind, store) {
  const ended = endRead(def), out = [];
  for (const [id, c] of bind) if (ended.has(id) && !c.point && c.fl === Infinity)
    out.push(store ? `Step ${id}: the stop is not recorded, so the store allows any stop after the start; a result that rests on it is at best possible.`
      : `Step ${id}: the stop is not recorded (still taking it at the last contact). This page assumed the medicine continued to the last visit or later; the store would allow any stop after the start.`);
  return out;
}

function renderDetail() {
  const drawer = $('#detail');
  const r = state.results.find(x => x.pid === state.selected);
  if (!r) { drawer.hidden = true; return; }
  drawer.hidden = false;
  const view = evidenceFor(r.pid), def = state.def;
  $('#h-detail').textContent = `${r.pid} · ${statusLabel(r.status)[1]}`;
  const highlight = new Map(), markers = [];
  const shown = r.best || partialBest(r);  // D61: the largest part's binding, drawn as a match's is
  if (shown) for (const [id, c] of shown.bind) {
    // W17: a documented absence is no event on the timeline: it is marked at its statement's time, as a measurement is
    if (c.measure || c.item?.negative) { const e = c.at ?? c.e, l = c.at ?? c.l; if (Number.isFinite(e)) markers.push({e, l, tag: id}); } else highlight.set(c.item.id, id);
  }
  const width = $('#detail-body').clientWidth || drawer.clientWidth - 36;
  const hullShown = r.indexed && r.hullOnly && r.win && !r.win.reason;
  const svg = timelineSVG(r.pid, {width, minDay: 0, maxDay: Math.max(view.snapshot, 400), window: hullShown ? r.win : r.indexed ? r.period : r.win && !r.win.reason ? r.win : null,
                                  lens: state.lens, highlight, markers, title: `Timeline for ${r.pid}`});
  // D52: the store's period is one possible period (the witness's), not the period; D52c: or, where the store bound no
  // record as the period's event, the hull of the periods its records allow.
  const out = [hullShown ? svg.replace(/>window (start|end) · /g, '>periods\' hull, $1 · ')
               : r.indexed ? svg.replace(/>window (start|end) · /g, '>one possible period, $1 · ') : svg];
  out.push(`<p>${chip(r.status, r.cost)} ${r.status === 'relaxed' ? esc(`by ${r.relaxations.join('; ')}${r.certainty === 'possible' ? '; times still uncertain' : ''}`) : esc(r.backend === 'store' ? '' : r.reason || '')}</p>`);
  if (r.backend === 'store') out.push(storeDetail(r));
  else if (r.best) {
    const {bind, net} = r.best;
    out.push('<table class="tj-table"><thead><tr><th>Step</th><th>Bound to</th><th>When</th></tr></thead><tbody>'
      + def.nodes.map(n => { const c = bind.get(n.id); return `<tr><td><span class="tj-id">${esc(n.id)}</span> ${esc(nodeText(n))}</td><td>${esc(c?.what || '—')}</td><td>${c ? esc(ageText(c.e)) + (c.l - c.e > 2 ? '–' + esc(ageText(c.l)) : '') : ''}</td></tr>`; }).join('')
      + '</tbody></table>');
    const verdict = tag => {
      const cs = net.cons.filter(c => c.tag === tag);
      return cs.length && cs.every(c => certainCon(net, c)) ? '<span class="status exact">■ holds for every recorded time</span>' : '<span class="status possible">◧ holds only for some times in the recorded ranges</span>';
    };
    out.push('<table class="tj-table"><thead><tr><th>Constraint</th><th>Verdict</th></tr></thead><tbody>'
      + def.edges.map((e, k) => `<tr><td>${constraintLabel(e)}${r.relaxKeys?.has(`edge:${k}`) ? ' <em>(relaxed)</em>' : ''}</td><td>${isAbsent(e) ? absenceVerdictText(absenceVerdicts(view, def, r.win, bind).find(x => x.k === k)) : verdict(k)}</td></tr>`).join('')
      + (def.scope !== 'any' ? `<tr><td>Every step falls ${esc(SCOPES[def.scope])}</td><td>${verdict('scope')}</td></tr>` : '')
      + '</tbody></table>');
  }
  if (r.best && r.backend !== 'store') for (const note of stopNotes(def, r.best.bind, false)) out.push(`<p class="hint">${esc(note)}</p>`);
  if (r.backend !== 'store') for (const note of timeNotes(r)) out.push(`<p class="hint">${esc(note)}</p>`);
  if (r.backend !== 'store') for (const note of hintNotes(view, r)) out.push(`<p class="hint">${esc(note)}</p>`);
  out.push(`<div class="actions"><a class="btn" href="../patient-first/">Open the record view</a></div>`);
  $('#detail-body').innerHTML = out.join('');
}

// The drawer for a store result: the store's status and reason as given, the records it bound and its witness times,
// and this page's own answer beside it when they differ, with the declared causes that can explain it (D37).
function storeDetail(r) {
  const sentence = text => text ? text[0].toUpperCase() + text.slice(1) : '';
  const out = [`<p class="hint">Answered by the execution store: <strong>${esc(r.store.status)}</strong>${r.store.certainty ? ` (${esc(r.store.certainty)})` : ''}.${r.reason ? ` ${esc(sentence(r.reason))}.` : ''}</p>`];
  if (r.best) {
    const {bind} = r.best;
    const which = r.status !== 'unresolved' ? '' : r.unverified ? ' (unverified match)' : ' (relaxed match)';
    out.push(`<table class="tj-table"><thead><tr><th>Step</th><th>Store record${which}</th><th>Recorded</th><th>Witness</th></tr></thead><tbody>`
      + state.def.nodes.map(n => {
        const c = bind.get(n.id);
        const recorded = !c ? '' : c.derived ? '— (no record holds this point)' : timeText(c);
        return `<tr><td><span class="tj-id">${esc(n.id)}</span> ${esc(nodeText(n))}</td><td>${esc(c?.what || '—')}</td><td>${recorded}</td><td>${c && c.at != null ? esc(ageText(c.at)) : ''}</td></tr>`;
      }).join('')
      + '</tbody></table>');
    for (const note of stopNotes(state.def, bind, true)) out.push(`<p class="hint">${esc(note)}</p>`);
    out.push(`<p class="hint">Recorded is each record's own time range in the store (a letter mention ranges from birth to its letter); an Nth occurrence is a point the store derives, which no record holds, so it has only a witness; a gene step is the time its result's first report that is not negative was recorded. The witness is one choice of times that satisfies every constraint. The store decides certainty over every choice of times; this page does not re-check it. On the timeline, a bound record is marked on this page\'s own event that holds it, at this page\'s time for that event, which can differ from the store\'s range.${r.unverified ? ' An unverified match is a binding the search found whose standing the store could not settle (which event is first or last, or an Nth occurrence shared with another step, is uncertain), so the status stays undecided.' : ''}</p>`);
  }
  if (r.indexed) {
    // D52: the period the store placed.
    const rows = r.anchor && r.anchor.size ? [...r.anchor].map(([id, c]) => `<tr><td>${id === '@index_end' ? 'The period\'s end event' : 'The period\'s event'}</td><td>${esc(c.what || '—')}</td><td>${c.derived ? '— (no record holds this point)' : timeText(c)}</td><td>${c.at != null ? esc(ageText(c.at)) : ''}</td></tr>`).join('') : '';
    const records = [state.def.window.start, state.def.window.end].some(b => b.kind === 'event' && ['medication', 'drug_class'].includes(state.concepts[b.event]?.kind)
      && !(b.which === 'first' || (b.which === 'nth' && Math.max(1, +b.n || 1) === 1)));
    out.push(`<p class="hint">Index period, placed by the store: the periods its records allow run between ${esc(spanText(r.win))}${r.period ? `; one possible period, in the witness's choice of times, ${esc(spanText(r.period))}` : ''}.${r.hullOnly ? ' The store decided this match over every time its records allow for the period\'s first event without binding one record as that event, so the timeline shows the hull of the periods, not one period.' : ''}${records ? ' For a medicine, the store counts its records: the last (or Nth) start is the last (or Nth) order or dispensing, often a refill, not the start of a course.' : ''}</p>`
      + (rows ? `<table class="tj-table"><thead><tr><th>Index</th><th>Store record</th><th>Recorded</th><th>Witness</th></tr></thead><tbody>${rows}</tbody></table>` : ''));
  }
  if (r.partial) {
    // D61: what part of the expression this patient does match, step by step and relation by relation.
    const p = r.partial, marks = {};
    for (const id of Object.keys(p.steps)) marks[id] = p.steps[id] === 'found' ? 'found' : 'missing';
    for (const id of p.anchor || []) marks[id] = 'own';
    out.push(`<p class="hint"><strong>${r.group === 'part' ? esc(`Matches part: ${partialRowText(p)}`) : esc(noPartNote(r) || 'No part recorded')}.</strong> ${esc(PARTIAL_RULE_SENTENCE[0].toUpperCase() + PARTIAL_RULE_SENTENCE.slice(1))}.${p.largest ? ` Largest part: ${esc(p.largest.steps.join(', '))} (${esc(p.largest.certainty)}).` : ''}</p>`,
      `<div style="overflow:auto">${diagram(state.def, state.analysis, {marks})}</div>`, partialTable(r, state.def));
  } else if (noPartNote(r)) out.push(`<p class="hint">${esc(sentence(noPartNote(r)))}.</p>`);
  const page = pageAnswerFor(r.pid);
  const key = x => [x.status, x.certainty || '', x.relaxKeys ? [...x.relaxKeys].sort().join('+') : ''].join(' ');
  if (key(page) !== key(r)) {
    const certainty = page.certainty && page.certainty !== page.status ? ` <span class="hint">(${esc(page.certainty)})</span>` : '';
    out.push(`<div class="backend note"><strong>This page's own search gives ${chip(page.status, page.cost, true)}${certainty}${page.status === 'relaxed' && page.relaxations?.length ? ` <span class="hint">by ${esc(page.relaxations.join('; '))}</span>` : ''}</strong>
      <span class="hint">The store's answer is the one shown. Declared differences that can explain this: ${esc(declaredCauses(r, page).join('; '))}.</span></div>`);
  }
  return out.join('');
}

/* Interaction */

function nextId(def) {
  const used = new Set(def.nodes.map(n => n.id));
  return 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('').find(c => !used.has(c));
}

function freshNode(concept, id, previous) {
  const n = {id, concept};
  const kind = stepKind(n);
  if (previous && stepKind(previous) === kind) return {...previous, id, concept};
  if (kind === 'occurrence') Object.assign(n, {occ: 'first', n: 3, within: {amount: 1, unit: 'month'}});
  if (kind === 'medicine') n.occ = 'first';
  if (kind === 'measure') Object.assign(n, concept === 'seizure_frequency' ? {cond: 'rise', param: 2} : {cond: 'above', param: 10});
  return n;
}

function handle(action, el) {
  const def = state.def;
  const i = +el.dataset.i;
  switch (action) {
    case 'lens': state.lens = el.dataset.lens; return render();
    case 'filter': {
      const st = el.dataset.s, f = state.filter;
      if (st === 'none') state.filter = f.has('none') && f.size === 1 ? new Set(DEFAULT_FILTER) : new Set(['none']);
      else if (f.has('none')) state.filter = new Set([st]);
      else f.has(st) ? f.delete(st) : f.add(st);
      return render();
    }
    case 'open': state.selected = el.dataset.pid; return render();
    case 'close-detail': state.selected = null; return render();
    case 'template': {
      const t = el.dataset.t === 'blank' ? clone(BLANK) : clone(TEMPLATES[el.dataset.t]);
      def.nodes = t.nodes; def.edges = t.edges;
      break;
    }
    case 'add-node': if (nextId(def)) def.nodes.push({id: nextId(def), concept: null}); break;
    case 'remove-node': {
      const id = def.nodes[i].id;
      def.nodes.splice(i, 1);
      def.edges = def.edges.filter(e => e.from !== id && e.to !== id);
      break;
    }
    case 'node-concept': def.nodes[i] = freshNode(el.value, def.nodes[i].id, def.nodes[i]); break;
    case 'add-or': {
      const n = def.nodes[i];
      n.or = [...(n.or || []), null];
      if (['nth', 'nth_last', 'count'].includes(n.occ)) n.occ = 'first';   // "or" takes any, first or last
      break;
    }
    case 'node-or': {
      const n = def.nodes[i], k = +el.dataset.k;
      n.or = n.or.map((c, j) => j === k ? el.value : c);
      break;
    }
    case 'remove-or': {
      const n = def.nodes[i];
      n.or = n.or.filter((c, j) => j !== +el.dataset.k);
      if (!n.or.length) delete n.or;
      break;
    }
    case 'node-field': {
      const n = def.nodes[i], f = el.dataset.f;
      if (f === 'within-kind') n.within = el.value === 'period' ? 'period' : {amount: 1, unit: 'month'};
      else if (f === 'within-amount') n.within.amount = Math.max(0, +el.value || 0);
      else if (f === 'within-unit') n.within.unit = el.value;
      else if (f === 'polarity') {
        // W17: a documented absence keeps any, first or last, and drops what it cannot have (alternatives, a count, a duration).
        if (el.value === 'absent') {
          n.polarity = 'absent';
          delete n.or; delete n.lasts; delete n.within;
          if (!['any', 'first', 'last'].includes(n.occ || 'any')) n.occ = n.occ === 'nth_last' ? 'last' : 'first';
        } else delete n.polarity;
      }
      else if (f === 'occ') { n.occ = el.value; n.n = n.n || 2; if (n.occ === 'count' && !n.within) n.within = {amount: 1, unit: 'month'}; }
      else if (f === 'n') n.n = Math.max(1, Math.round(+el.value || 1));
      else if (f === 'lasts-min' || f === 'lasts-max') {
        n.lasts = {unit: 'day', ...n.lasts, [f.slice(6)]: el.value === '' ? null : +el.value};
        if (n.lasts.min == null && n.lasts.max == null) delete n.lasts;
      } else if (f === 'lasts-unit') n.lasts = {...n.lasts, unit: el.value};
      else if (f === 'cond') { n.cond = el.value; n.param = relative(n.cond) ? 2 : (n.param || 10); }
      else n[f] = +el.value || 0;
      break;
    }
    case 'add-edge': {
      const last = def.nodes[def.nodes.length - 1], prev = def.nodes[def.nodes.length - 2];
      def.edges.push({from: prev ? prev.id : 'START', to: last.id, rel: 'after', min: 0, max: 12, unit: 'month'});
      break;
    }
    case 'add-absence': {
      const last = def.nodes[def.nodes.length - 1], prev = def.nodes[def.nodes.length - 2];
      def.edges.push({from: prev ? prev.id : 'START', to: last.id, rel: 'absent', concept: 'antiseizure'});
      break;
    }
    case 'edge-concept': { const e = def.edges[i]; e.concept = el.value; if (conceptKind(e.concept) !== conceptKind((e.or || [])[0])) delete e.or; break; }
    case 'edge-add-or': def.edges[i].or = [...(def.edges[i].or || []), null]; break;
    case 'edge-or': { const e = def.edges[i], k = +el.dataset.k; e.or = e.or.map((c, j) => j === k ? el.value : c); break; }
    case 'edge-remove-or': { const e = def.edges[i]; e.or = e.or.filter((c, j) => j !== +el.dataset.k); if (!e.or.length) delete e.or; break; }
    case 'remove-edge': def.edges.splice(i, 1); break;
    case 'edge-field': {
      const e = def.edges[i], f = el.dataset.f;
      if (f === 'rel' && (el.value === 'meets' || el.value === 'before')) {
        // W5: the ready-made timings are ordinary `after` edges from the stop to the next start.
        for (const k of ['grace', 'concept', 'or']) delete e[k];
        Object.assign(e, {rel: 'after'}, el.value === 'meets' ? MEETS : BEFORE);
      } else if (f === 'rel') {
        e.rel = el.value;
        if (e.rel === 'absent') { e.concept = e.concept || 'antiseizure'; for (const k of ['min', 'max', 'grace', 'unit']) delete e[k]; }
        else { delete e.concept; delete e.or; }
        if (e.rel === 'during') { e.grace = e.grace ?? 0; delete e.fromPoint; delete e.toPoint; }
        else if (e.rel === 'after') { e.min = e.min ?? 0; e.max = e.max ?? 12; e.unit = e.unit || 'day'; delete e.fromPoint; delete e.toPoint; }
      }
      else if (f === 'fromPoint' || f === 'toPoint') { if (el.value === 'end') e[f] = 'end'; else delete e[f]; }
      else if (f === 'min' || f === 'max') e[f] = el.value === '' ? null : +el.value;
      else if (f === 'grace') e.grace = Math.max(0, +el.value || 0);
      else if (f === 'unit') e.unit = el.value;
      else e[f] = el.value;
      break;
    }
    case 'bound-kind': {
      const which = el.dataset.which, other = which === 'start' ? 'end' : 'start';
      def.window[which] = freshBound(el.value, which);
      if (el.value === 'span' && def.window[other].kind === 'span') def.window[other] = which === 'start' ? freshBound('age', 'end') : freshBound('birth', 'start');
      break;
    }
    case 'bound-field': {
      const b = def.window[el.dataset.which], f = el.dataset.field;
      b[f] = ['date', 'event', 'unit', 'which'].includes(f) ? el.value : f === 'n' ? Math.max(1, Math.round(+el.value || 1)) : (+el.value || 0);
      break;
    }
    case 'scope': def.scope = el.value; break;
    case 'matcher': state.matcher = el.dataset.m; state.engineError = null; break;
    case 'freetext': state.freeText = el.value; break;
    default: return;
  }
  run();
  render();
}

function wire() {
  document.addEventListener('click', e => {
    const el = e.target.closest('[data-action]');
    if (el && !['SELECT', 'INPUT'].includes(el.tagName)) handle(el.dataset.action, el);
  });
  document.addEventListener('change', e => {
    const el = e.target.closest('[data-action]');
    if (el && ['SELECT', 'INPUT'].includes(el.tagName)) handle(el.dataset.action, el);
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && state.selected) { handle('close-detail', e.target); return; }
    if ((e.key === 'Enter' || e.key === ' ') && e.target.closest('.cand')) { e.preventDefault(); e.target.closest('.cand').click(); }
  });
  wireCombos((action, el) => handle(action, el));
  const tip = $('#tooltip');
  document.addEventListener('mouseover', e => {
    const t = e.target.closest('[data-tip]');
    if (!t) { tip.hidden = true; return; }
    tip.textContent = t.dataset.tip;
    tip.hidden = false;
  });
  document.addEventListener('mousemove', e => {
    if (tip.hidden) return;
    const below = e.clientY + 16 + tip.offsetHeight < innerHeight - 8;
    tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + 'px';
    tip.style.top = (below ? e.clientY + 16 : e.clientY - tip.offsetHeight - 12) + 'px';
  });
  let timer;
  addEventListener('resize', () => { clearTimeout(timer); timer = setTimeout(render, 150); });
}

async function main() {
  try {
    await loadData();
  } catch (error) {
    $('#workspace').innerHTML = `<p class="loading">Could not load the synthetic dataset (${esc(error.message)}). Serve the <code>demos/mockups/</code> directory over HTTP.</p>`;
    return;
  }
  // /api/limits is fetched once, beside /api/health (shared/limits.js reads the same promise for its banner).
  const limitsRequest = window.ptmLimits || (window.ptmLimits = fetch('../api/limits').then(r => r.ok ? r.json() : null).catch(() => null));
  try {
    const health = await fetch('../api/health');
    if (health.ok) { state.engine = (await health.json()).profile; state.matcher = 'engine'; }
  } catch (error) { /* static hosting: match in the browser */ }
  if (state.engine) {
    // D37: with the store, the page matches there by default.
    try {
      const status = await fetch('../api/trajectory-store/status');
      const value = status.ok ? await status.json() : {error: `HTTP ${status.status}`};
      if (value.available) { state.store = value; state.matcher = 'store'; } else state.storeError = value.error;
    } catch (error) { state.storeError = 'STORE_UNREACHABLE'; }
  }
  {
    const v = await limitsRequest;
    if (v && v.hosted) state.limits = v;
    else if (!v && state.engine) state.limitsFailed = true;  // a served copy that cannot say: keep the hosted figures
  }
  state.def = defaultDef();
  run();
  wire();
  render();
}

main();
