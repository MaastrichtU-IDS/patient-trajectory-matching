/* W6: the grid of page definitions with an absence ("no X recorded between A and B"), the census of what the page can send with
   it. A sibling of option_sweep.js, alternatives_sweep.js and endpoint_sweep.js (all untouched, so the earlier censuses do not
   move): plain script text evaluated in a page context (shared/core.js, trajectory/app.js and the translator, with the cohort in
   `state`). The page model (W6 plan 2.8): an edge `rel: 'absent'` with `concept` (and W4's list in `or`), `from`, `to` (a step or
   an anchor) and W5's points (`fromPoint`, `toPoint`).
   - absenceSweepDefinitions() lists {name, def} for every definition `analyse` accepts:
     (a) for each census definition (the option sweep's, the page's templates and Blank) with two steps the page lets an absence
         join: "no <X> between <A> and <B>", X rotating over ABSENCE_CONCEPTS (every fifth an "or" list);
     (b) each of the four templates with an absence ('<t> template with an absence | ...');
     (c) anchor absences on a window from birth to 2 years (no index block): from START to a step, from a step to END, the
         first-own shape (an absence of a `first` step's own concept from START to it), a `last` step to END;
     (d) two absences; an absence reading a medicine's stop (W5's end point); an "or" list as X; an absence beside an Nth step,
         a count step and a rise elsewhere (N1, S6), and 18 more beside an Nth step with an X the cohorts record often (S6's floor);
     (e) index-window shapes (the default window, placed by an event) with an absence between two user steps (30);
     (f) absences that read a stopped course's end (36).
   - absenceRejectedDefinitions() lists {name, def, errors} for the shapes `analyse` refuses (an absence on a conditioned
     endpoint, three absences under the hosted limits, an anchor absence under an index window: B3), so that the census can
     hold that none reaches the translator, with
     (g) anchor absences under the default index window (30), aimed at the page plant index_rewrite_drops_offset (its refusal
         lifted, each is translated: 30 census requests changed). */
const ABSENCE_CONCEPTS = ['status_epilepticus', 'midazolam', 'valproate', 'febrile_seizure', 'levetiracetam'];
const ABSENCE_LISTS = [['status_epilepticus', 'seizure_cluster'], ['midazolam', 'clobazam']];
const ABSENCE_POINT_WINDOW = {start: {kind: 'birth'}, end: {kind: 'age', amount: 2, unit: 'year'}};

const absenceAccepted = def => !analyse({...defaultDef(), ...def}).errors.length;
const absenceEdge = (from, to, x, extra = {}) => ({from, to, rel: 'absent', ...(Array.isArray(x) ? {concept: x[0], or: x.slice(1)} : {concept: x}), ...extra});
const absenceX = k => (k % 5 === 4 ? ABSENCE_LISTS[(k / 5 | 0) % ABSENCE_LISTS.length] : ABSENCE_CONCEPTS[k % ABSENCE_CONCEPTS.length]);
const absenceXName = x => (Array.isArray(x) ? x.join(' or ') : x);

function absenceJoin(def, x) {
  // the first pair of steps (in the definition's order) the page accepts an absence between, or null
  const ids = def.nodes.map(n => n.id);
  for (let i = 0; i < ids.length; i++) for (let j = i + 1; j < ids.length; j++) {
    const v = clone(def);
    v.edges.push(absenceEdge(ids[i], ids[j], x));
    if (absenceAccepted(v)) return {def: v, from: ids[i], to: ids[j]};
  }
  return null;
}

function absenceCensusSources() {
  const sources = [];
  const w = defaultDef().window;
  for (const [t, tpl] of Object.entries({...TEMPLATES, blank: BLANK}))
    sources.push({name: `template ${t}`, def: {window: clone(w), scope: 'from_start', nodes: clone(tpl.nodes), edges: clone(tpl.edges)}});
  for (const {name, def} of optionSweepDefinitions()) sources.push({name: `sweep: ${name}`, def});
  return sources;
}

function absenceTemplates() {
  // (b): each template with an absence between two of its steps (frequency: its blocker to END, on the point window)
  const out = [];
  for (const [t, tpl0] of Object.entries(TEMPLATES)) {
    const tpl = clone(tpl0);
    const x = t === 'sequence' ? 'midazolam' : 'status_epilepticus';
    let got = absenceJoin({...defaultDef(), nodes: tpl.nodes, edges: tpl.edges}, x);
    if (!got) {
      const v = {...defaultDef(), window: clone(ABSENCE_POINT_WINDOW), nodes: tpl.nodes, edges: [...tpl.edges]};
      const last = tpl.nodes.filter(n => n.occ !== 'count' && !n.cond && !String(n.concept).startsWith('gene:')).pop();
      if (last) v.edges.push(absenceEdge(last.id, 'END', x));
      if (last && absenceAccepted(v)) got = {def: v, from: last.id, to: 'END'};
    }
    if (!got) throw new Error(`absence_sweep: the ${t} template takes no absence`);
    out.push({name: `${t} template with an absence | no ${absenceXName(x)} between ${got.from} and ${got.to}`, def: got.def});
  }
  return out;
}

function absenceVariants(sources) {
  // (a): one absence per census definition, X rotating
  const out = [];
  sources.forEach(({name, def}, k) => {
    const x = absenceX(k);
    const got = absenceJoin(def, x);
    if (got) out.push({name: `no ${absenceXName(x)} between ${got.from} and ${got.to}: ${name}`, def: got.def});
  });
  return out;
}

function absenceAnchors() {
  // (c): anchor absences, on the point window (no index block: an anchor absence under an index window is refused, B3)
  const base = (nodes, edges) => ({...defaultDef(), window: clone(ABSENCE_POINT_WINDOW), scope: 'any', nodes, edges});
  const out = [];
  for (const [a, x] of [['febrile_seizure', 'seizure'], ['seizure', 'status_epilepticus'], ['valproate', 'midazolam'],
                        ['levetiracetam', 'valproate']]) {
    for (const occ of ['first', 'any', 'last']) {
      out.push({name: `from the start, no ${x} before ${a} (${occ})`, def: base([{id: 'A', concept: a, occ}], [absenceEdge('START', 'A', x)])});
      out.push({name: `no ${x} after ${a} (${occ}) to the end`, def: base([{id: 'A', concept: a, occ}], [absenceEdge('A', 'END', x)])});
    }
    out.push({name: `first-own: no earlier ${a} before the first ${a}`, def: base([{id: 'A', concept: a, occ: 'first'}],
                                                                                  [absenceEdge('START', 'A', a)])});
    out.push({name: `no ${a} after the last ${a}`, def: base([{id: 'A', concept: a, occ: 'last'}], [absenceEdge('A', 'END', a)])});
  }
  return out;
}

function absenceComposed() {
  // (d): two absences, a W5 end point, an "or" list, and absences beside an Nth step, a count and a rise elsewhere
  const day = (from, to, min, max) => ({from, to, rel: 'after', unit: 'day', ...(min === null ? {} : {min}), ...(max === null ? {} : {max})});
  const out = [];
  const window = clone(ABSENCE_POINT_WINDOW);
  for (const [a, b] of [['seizure', 'valproate'], ['febrile_seizure', 'levetiracetam'], ['valproate', 'seizure'], ['carbamazepine', 'seizure']]) {
    for (const occ of ['any', 'first', 'last']) {
      const nodes = [{id: 'A', concept: a, occ}, {id: 'B', concept: b, occ: 'any'}];
      const edges = [day('A', 'B', 0, 365)];
      out.push({name: `two absences / ${a} (${occ}) then ${b}`, def: {...defaultDef(), window: clone(window), scope: 'any', nodes: clone(nodes),
        edges: [...clone(edges), absenceEdge('A', 'B', 'status_epilepticus'), absenceEdge('B', 'END', 'midazolam')]}});
      out.push({name: `an or list as X / ${a} (${occ}) then ${b}`, def: {...defaultDef(), window: clone(window), scope: 'any', nodes: clone(nodes),
        edges: [...clone(edges), absenceEdge('A', 'B', ABSENCE_LISTS[0])]}});
    }
  }
  for (const m of ENDPOINT_STOPPED) {
    out.push({name: `no seizure after ${m} stops, for 90 days`, def: {...defaultDef(), window: clone(window), scope: 'any',
      nodes: [{id: 'A', concept: m, occ: 'first'}, {id: 'B', concept: 'seizure', occ: 'any'}],
      edges: [{from: 'A', to: 'B', rel: 'after', min: 90, unit: 'day', fromPoint: 'end'}, absenceEdge('A', 'B', 'seizure', {fromPoint: 'end'})]}});
    out.push({name: `no seizure from the start of ${m} to a febrile seizure after it stops`, def: {...defaultDef(), window: clone(window),
      scope: 'any', nodes: [{id: 'A', concept: m, occ: 'any'}, {id: 'B', concept: 'febrile_seizure', occ: 'any'}],
      edges: [{from: 'A', to: 'B', rel: 'after', min: 0, unit: 'day', fromPoint: 'end'}, absenceEdge('A', 'B', 'seizure')]}});
  }
  const beside = [
    ['an Nth step elsewhere', {id: 'C', concept: 'seizure', occ: 'nth', n: 2}],
    ['a count step elsewhere', {id: 'C', concept: 'seizure', occ: 'count', n: 3, within: {amount: 6, unit: 'month'}}],
    ['a rise elsewhere', {id: 'C', concept: 'seizure_frequency', cond: 'rise', param: 2}],
    ['a gene step elsewhere', {id: 'C', concept: 'gene:SCN1A'}],
  ];
  for (const [what, c] of beside) for (const [a, b] of [['febrile_seizure', 'valproate'], ['seizure', 'levetiracetam']]) {
    out.push({name: `${what} / no status epilepticus between ${a} and ${b}`, def: {...defaultDef(), scope: 'any',
      nodes: [{id: 'A', concept: a, occ: 'first'}, {id: 'B', concept: b, occ: 'first'}, clone(c)],
      edges: [day('A', 'B', 0, 730), day('B', 'C', 0, 365), absenceEdge('A', 'B', 'status_epilepticus')]}});
  }
  // S6's Nth floor: an Nth step elsewhere beside an absence of an X the cohorts record often (the status epilepticus above is rare)
  for (const x of ['midazolam', 'antiseizure', 'febrile_seizure']) for (const n of [2, 3])
    for (const [a, b] of [['febrile_seizure', 'valproate'], ['seizure', 'levetiracetam'], ['febrile_seizure', 'sodium_channel_blocker']]) {
      out.push({name: `an Nth step elsewhere (n = ${n}) / no ${x} between ${a} and ${b}`, def: {...defaultDef(), scope: 'any',
        nodes: [{id: 'A', concept: a, occ: 'first'}, {id: 'B', concept: b, occ: 'any'}, {id: 'C', concept: 'seizure', occ: 'nth', n}],
        edges: [day('A', 'B', 0, 730), day('B', 'C', 0, 365), absenceEdge('A', 'B', x)]}});
    }
  return out;
}

function absenceIndexShapes() {
  // (e): the default window (placed by an event) with an absence between two user steps; at least 30, aimed at the page plant
  // index_rewrite_drops_offset (the coordinator's ruling on item 9: 30 census requests per page plant)
  const out = [];
  for (const [a, b] of [['febrile_seizure', 'sodium_channel_blocker'], ['seizure', 'valproate'], ['valproate', 'seizure'],
                        ['seizure', 'levetiracetam'], ['febrile_seizure', 'valproate']]) {
    for (const x of ['status_epilepticus', 'midazolam']) {
      for (const occ of ['first', 'any', 'last']) {
        out.push({name: `index window / no ${x} between ${a} (${occ}) and ${b}`, def: {...defaultDef(),
          nodes: [{id: 'A', concept: a, occ}, {id: 'B', concept: b, occ: 'any'}],
          edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}, absenceEdge('A', 'B', x)]}});
      }
    }
  }
  return out;
}

function absenceEndPoints() {
  // (f): an absence that reads a stopped course's end, at least 30, aimed at the page plant page_absence_end_not_read: from the
  // course's stop to a later seizure, and from a febrile seizure to the course's stop
  const out = [];
  const window = clone(ABSENCE_POINT_WINDOW);
  for (const m of ENDPOINT_STOPPED) {
    for (const x of ['seizure', 'status_epilepticus', 'febrile_seizure']) {
      for (const occ of ['first', 'last']) {
        out.push({name: `end point / no ${x} from the stop of ${m} (${occ}) to a seizure`, def: {...defaultDef(), window: clone(window),
          scope: 'any', nodes: [{id: 'A', concept: m, occ}, {id: 'B', concept: 'seizure', occ: 'any'}],
          edges: [{from: 'A', to: 'B', rel: 'after', min: 0, unit: 'day', fromPoint: 'end'}, absenceEdge('A', 'B', x, {fromPoint: 'end'})]}});
      }
      out.push({name: `end point / no ${x} from a febrile seizure to the stop of ${m}`, def: {...defaultDef(), window: clone(window),
        scope: 'any', nodes: [{id: 'A', concept: 'febrile_seizure', occ: 'first'}, {id: 'B', concept: m, occ: 'any'}],
        edges: [{from: 'A', to: 'B', rel: 'after', min: 0, unit: 'day', toPoint: 'end'}, absenceEdge('A', 'B', x, {toPoint: 'end'})]}});
    }
  }
  return out;
}

function absenceSweepDefinitions() {
  const out = [], seen = new Set();
  const add = ({name, def}) => {
    const key = JSON.stringify(def);
    if (seen.has(key) || !absenceAccepted(def)) return;
    seen.add(key);
    out.push({name, def});
  };
  for (const x of absenceTemplates()) add(x);      // first, so that a variant equal to a template keeps the template's name
  for (const x of [...absenceVariants(absenceCensusSources()), ...absenceAnchors(), ...absenceComposed(), ...absenceIndexShapes(),
                        ...absenceEndPoints()]) add(x);
  return out;
}

function absenceRejectedDefinitions() {
  const base = (nodes, edges, window) => ({...defaultDef(), ...(window ? {window} : {}), nodes, edges});
  const two = [{id: 'A', concept: 'seizure', occ: 'first'}, {id: 'B', concept: 'valproate', occ: 'any'}];
  const order = {from: 'A', to: 'B', rel: 'after', min: 0, unit: 'day'};
  const shapes = {
    'an absence on a count step': base([{id: 'A', concept: 'seizure', occ: 'count', n: 2, within: {amount: 6, unit: 'month'}}, two[1]],
                                       [order, absenceEdge('A', 'B', 'status_epilepticus')]),
    'an absence on a rise': base([two[0], {id: 'C', concept: 'seizure_frequency', cond: 'rise', param: 2}],
                                 [{from: 'A', to: 'C', rel: 'after', min: 0, unit: 'day'}, absenceEdge('A', 'C', 'status_epilepticus')]),
    'three absences': base(clone(two), [order, absenceEdge('A', 'B', 'status_epilepticus'), absenceEdge('A', 'B', 'midazolam'),
                                        absenceEdge('B', 'END', 'clobazam')], clone(ABSENCE_POINT_WINDOW)),
    'an anchor absence under an index window': base(clone(two), [order, absenceEdge('START', 'A', 'status_epilepticus')]),
  };
  const hosted = new Set(['three absences']);   // TOO_MANY_ABSENCES is a hosted cap: read under the hosted limits
  const errorsOf = (name, def) => {
    if (!hosted.has(name)) return analyse(def).errors;
    const before = state.limitsFailed;
    state.limitsFailed = true;
    try { return analyse(def).errors; } finally { state.limitsFailed = before; }
  };
  return [...Object.entries(shapes), ...absenceIndexAnchors()].map(([name, def]) => ({name, def, errors: errorsOf(name, def)}));
}

function absenceIndexAnchors() {
  // (g): an anchor absence under the default window (placed by an event), from START to a step, from a step to END, and from
  // START to the later step: 5 pairs x 2 X x 3 = 30, each refused by `analyse` (B3)
  const out = [];
  for (const [a, b] of [['febrile_seizure', 'sodium_channel_blocker'], ['seizure', 'valproate'], ['valproate', 'seizure'],
                        ['seizure', 'levetiracetam'], ['febrile_seizure', 'valproate']]) {
    for (const x of ['status_epilepticus', 'midazolam']) {
      for (const [from, to] of [['START', 'A'], ['B', 'END'], ['START', 'B']]) {
        out.push([`index window anchor / no ${x} from ${from} to ${to} (${a} then ${b})`, {...defaultDef(),
          nodes: [{id: 'A', concept: a, occ: 'first'}, {id: 'B', concept: b, occ: 'any'}],
          edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}, absenceEdge(from, to, x)]}]);
      }
    }
  }
  return out;
}
