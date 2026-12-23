/* W5: the grid of page definitions that time from a medicine's stop, or ask how long it lasted (end points and durations), the
   census of what the page can send with them. A sibling of option_sweep.js and alternatives_sweep.js (both untouched, so the 994
   census requests and W4's alternatives census do not move): plain script text evaluated in a page context (shared/core.js,
   trajectory/app.js and the translator, with the cohort in `state`). The page model (W5 plan 2.7): an edge's `fromPoint` and
   `toPoint` ('start' by default, or 'end'); a medicine node's `lasts: {min, max, unit}`.
   - endpointSweepDefinitions() lists {name, def} for every definition `analyse` accepts:
     (a) for each census definition (the option sweep's, the page's templates and Blank) with a medicine step: "a relation from its
         stop", "a relation to its stop", "lasting at least 30 days", "lasting at most 90 days" and "meets (same day)";
     (b) each of the four templates with an end point on its medicine step ('<t> template with an end point on <step>');
     (c) Blank-based chains of 1 to 6 steps, a medicine every other step, "while taking" via its start and stop or "after it
         stops", first and last ('blank chain of <k> steps / ...');
     (d) the presets ("meets (same day)", "before") and the acyclic Allen forms between two medicines;
     (e) index-window shapes (the default window, placed by the first seizure) with an end point on a user step, and the
         same-concept and two-medicine switches.
   - endpointRejectedDefinitions() lists {name, def, errors} for the shapes `analyse` refuses (an end point on a finding, on an
     anchor, a duration on a finding, an end point or a duration on a medicine count step, a duration with min above max), so
     that the census can hold that none reaches the translator. */
const ENDPOINT_STOPPED = ['carbamazepine', 'lamotrigine', 'prednisolone', 'phenytoin'];     // the page cohort's stopped courses
const ENDPOINT_MEDICINES = ['carbamazepine', 'valproate', 'lamotrigine', 'sodium_channel_blocker', 'levetiracetam', 'prednisolone'];

const endpointIsMedicine = n => stepKind(n) === 'medicine';
const endpointAccepted = def => !analyse({...defaultDef(), ...def}).errors.length;

function endpointVariants(name, def) {
  const out = [];
  const at = def.nodes.findIndex(endpointIsMedicine);
  if (at < 0) return out;
  const id = def.nodes[at].id;
  const from = def.edges.findIndex(e => e.from === id && e.rel === 'after');
  const to = def.edges.findIndex(e => e.to === id && e.rel === 'after' && !isAnchor(e.from));
  const variant = (label, change) => {
    const v = clone(def);
    change(v);
    out.push({name: `${label}: ${name}`, def: v});
  };
  if (from >= 0) variant('a relation from its stop', v => { v.edges[from].fromPoint = 'end'; });
  if (to >= 0) variant('a relation to its stop', v => { v.edges[to].toPoint = 'end'; });
  variant('lasting at least 30 days', v => { v.nodes[at].lasts = {min: 30, unit: 'day'}; });
  variant('lasting at most 90 days', v => { v.nodes[at].lasts = {max: 90, unit: 'day'}; });
  if (from >= 0) variant('meets (same day)', v => { Object.assign(v.edges[from], {fromPoint: 'end', min: 0, max: 0, unit: 'day'}); });
  return out;
}

function endpointCensusSources() {
  const sources = [];
  const w = defaultDef().window;
  for (const [t, tpl] of Object.entries({...TEMPLATES, blank: BLANK}))
    sources.push({name: `template ${t}`, def: {window: clone(w), scope: 'from_start', nodes: clone(tpl.nodes), edges: clone(tpl.edges)}});
  for (const {name, def} of optionSweepDefinitions()) sources.push({name: `sweep: ${name}`, def});
  return sources;
}

function endpointTemplates() {
  // (b): each template with an end point on its medicine step: a relation from (or to) the medicine's stop.
  const where = {sequence: ['B', 'from'], tree: ['C', 'from'], graph: ['D', 'to'], frequency: ['B', 'to']};
  const out = [];
  for (const [t, [id, side]] of Object.entries(where)) {
    const tpl = clone(TEMPLATES[t]);
    const e = tpl.edges.find(x => x.rel === 'after' && x[side] === id && !isAnchor(x.from));
    if (!e) throw new Error(`endpoint_sweep: the ${t} template has no relation ${side} ${id}`);
    e[side === 'from' ? 'fromPoint' : 'toPoint'] = 'end';
    out.push({name: `${t} template with an end point on ${id}`, def: {...defaultDef(), nodes: tpl.nodes, edges: tpl.edges}});
  }
  return out;
}

function endpointBlankChains() {
  const findings = ['seizure', 'febrile_seizure', 'status_epilepticus'];
  const out = [];
  for (let k = 1; k <= 6; k++) for (const occ of ['first', 'last']) for (const how of ['while taking', 'after it stops']) {
    const nodes = [], edges = [];
    for (let i = 0; i < k; i++) {
      const id = 'ABCDEF'[i], isMedicine = i % 2 === 0;
      nodes.push({id, concept: isMedicine ? ENDPOINT_STOPPED[(i >> 1) % ENDPOINT_STOPPED.length] : findings[(i >> 1) % findings.length], occ});
      if (!i) continue;
      const prev = 'ABCDEF'[i - 1];
      if (!isMedicine && how === 'while taking') {       // after the medicine's start, and before its stop: one direction
        edges.push({from: prev, to: id, rel: 'after', min: 0, unit: 'day'});
        edges.push({from: prev, to: id, rel: 'after', max: 0, unit: 'day', fromPoint: 'end'});
      } else if (!isMedicine) {
        edges.push({from: prev, to: id, rel: 'after', min: 0, max: 6, unit: 'month', fromPoint: 'end'});
      } else {
        edges.push({from: prev, to: id, rel: 'after', min: 0, max: 24, unit: 'month'});
      }
    }
    if (k === 1) nodes[0].lasts = {min: 30, unit: 'day'};
    const def = {...defaultDef(), scope: 'any', nodes, edges};
    if (!endpointAccepted(def)) continue;
    out.push({name: `blank chain of ${k} step${k > 1 ? 's' : ''} / ${occ} / ${how}`, def});
  }
  return out;
}

function endpointAllen() {
  // (d): two medicines A and B; every pair of relations in one direction (analyse's cycle rule), the acyclic orientation.
  const day = (from, to, min, max, fromPoint, toPoint) => ({from, to, rel: 'after', unit: 'day',
    ...(min === null ? {} : {min}), ...(max === null ? {} : {max}), ...(fromPoint ? {fromPoint} : {}), ...(toPoint ? {toPoint} : {})});
  const forms = {
    'before (preset: stops at least a day before the next starts)': [day('A', 'B', 1, null, 'end', null)],
    'meets (preset: same day)': [day('A', 'B', 0, 0, 'end', null)],
    'overlaps': [day('A', 'B', 1, null), day('A', 'B', null, -1, 'end', null), day('A', 'B', 1, null, 'end', 'end')],
    'starts': [day('A', 'B', 0, 0), day('A', 'B', 1, null, 'end', 'end')],
    'during': [day('B', 'A', 1, null), day('B', 'A', null, -1, 'end', 'end')],
    'finishes': [day('B', 'A', 1, null), day('B', 'A', 0, 0, 'end', 'end')],
    'equals': [day('A', 'B', 0, 0), day('A', 'B', 0, 0, 'end', 'end')],
  };
  const pairs = [['carbamazepine', 'lamotrigine'], ['sodium_channel_blocker', 'prednisolone'], ['valproate', 'carbamazepine']];
  const out = [];
  for (const [a, b] of pairs) for (const occ of ['any', 'first']) for (const [form, edges] of Object.entries(forms)) {
    const def = {...defaultDef(), scope: 'any', nodes: [{id: 'A', concept: a, occ}, {id: 'B', concept: b, occ: 'any'}], edges: clone(edges)};
    if (endpointAccepted(def)) out.push({name: `allen ${form} / ${a} then ${b} / A ${occ}`, def});
  }
  return out;
}

function endpointSwitches() {
  // (e): "switch": the second medicine starts the day the first stops (two medicines; the same-concept switch is disclosed only).
  const out = [];
  for (const [a, b] of [['carbamazepine', 'lamotrigine'], ['lamotrigine', 'levetiracetam'], ['prednisolone', 'valproate']]) {
    const def = {...defaultDef(), nodes: [{id: 'A', concept: a, occ: 'first'}, {id: 'B', concept: b, occ: 'first'},
                                          {id: 'C', concept: 'seizure', occ: 'any'}],
                 edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 0, unit: 'day', fromPoint: 'end'},
                         {from: 'B', to: 'C', rel: 'after', min: 0, max: 3, unit: 'month'}]};
    if (endpointAccepted(def)) out.push({name: `switch from ${a} to ${b}, then a seizure within 3 months`, def});
  }
  return out;
}

function endpointSweepDefinitions() {
  const out = [], seen = new Set();
  const add = ({name, def}) => {
    const key = JSON.stringify(def);
    if (seen.has(key) || !endpointAccepted(def)) return;
    seen.add(key);
    out.push({name, def});
  };
  for (const x of endpointTemplates()) add(x);      // first, so that a variant equal to a template keeps the template's name
  for (const {name, def} of endpointCensusSources()) for (const v of endpointVariants(name, def)) add(v);
  for (const x of [...endpointBlankChains(), ...endpointAllen(), ...endpointSwitches()]) add(x);
  return out;
}

function endpointRejectedDefinitions() {
  const base = (nodes, edges) => ({...defaultDef(), nodes, edges});
  const shapes = {
    'an end point on a finding': base([{id: 'A', concept: 'seizure', occ: 'first'}, {id: 'B', concept: 'dravet', occ: 'any'}],
                                      [{from: 'A', to: 'B', rel: 'after', min: 0, unit: 'day', fromPoint: 'end'}]),
    'an end point on an anchor': base([{id: 'A', concept: 'carbamazepine', occ: 'first'}],
                                      [{from: 'START', to: 'A', rel: 'after', min: 0, unit: 'day', fromPoint: 'end'}]),
    'a duration on a finding': base([{id: 'A', concept: 'seizure', occ: 'first', lasts: {min: 1, unit: 'day'}}], []),
    'count step with an end point': base([{id: 'A', concept: 'carbamazepine', occ: 'count', n: 2, within: {amount: 6, unit: 'month'}},
                                          {id: 'B', concept: 'seizure', occ: 'any'}],
                                         [{from: 'A', to: 'B', rel: 'after', min: 0, unit: 'day', fromPoint: 'end'}]),
    'count step with a duration': base([{id: 'A', concept: 'carbamazepine', occ: 'count', n: 2, within: {amount: 6, unit: 'month'},
                                         lasts: {min: 30, unit: 'day'}}], []),
    'a duration with min above max': base([{id: 'A', concept: 'carbamazepine', occ: 'first', lasts: {min: 90, max: 30, unit: 'day'}}], []),
  };
  return Object.entries(shapes).map(([name, def]) => ({name, def, errors: analyse(def).errors}));
}
