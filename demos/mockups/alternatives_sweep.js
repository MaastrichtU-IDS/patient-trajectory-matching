/* W4: the grid of page definitions that use "or" within a step (alternatives), the census of what the page can send with it.
   A sibling of option_sweep.js (which stays untouched, so the 994 census requests do not move): plain script text evaluated in a
   page context (shared/core.js, trajectory/app.js and the translator, with the cohort in `state`):
   - alternativesSweepDefinitions() lists {name, def} for every definition `analyse` accepts (the evidence setting is not part of a
     definition: alternativesSweepCases runs each under "stated findings" and "coded only", and w4_requests.cjs under all three, so
     no request is sent twice): alternative sets (findings
     and diagnoses; medicines, drug classes and both) as the first, the second or both steps of a sequence, with any, first or last,
     each relation, each evidence setting, and the page's templates with an "or" on one step;
   - alternativesRejectedDefinitions() lists {name, def, errors} for the shapes `analyse` refuses (mixed kinds, a duplicate, an unset
     alternative, a gene, a measurement, a count, an Nth beyond the first, a gene or measurement beside), so the test can hold
     that none reaches the translator;
   - alternativesSweepCases(options) translates each with the context's own `storeRequest`, as optionSweepCases does. */
function alternativesSweepSets() {
  return {
    'seizure or febrile seizure': ['seizure', 'febrile_seizure'],            // one alternative narrower than the other
    'Dravet or febrile seizure': ['dravet', 'febrile_seizure'],
    'status epilepticus, febrile seizure or Dravet': ['status_epilepticus', 'febrile_seizure', 'dravet'],
    'valproate or levetiracetam': ['valproate', 'levetiracetam'],
    'blocker class or stiripentol': ['sodium_channel_blocker', 'stiripentol'],   // a class and a medication
    'valproate, carbamazepine or the blocker class': ['valproate', 'carbamazepine', 'sodium_channel_blocker'],
  };
}
const alternativesOf = (set, occ) => ({concept: set[0], or: set.slice(1), occ});

function alternativesSweepDefinitions() {
  const sets = alternativesSweepSets();
  const occurrence = ['seizure or febrile seizure', 'Dravet or febrile seizure', 'status epilepticus, febrile seizure or Dravet'];
  const medicine = ['valproate or levetiracetam', 'blocker class or stiripentol', 'valproate, carbamazepine or the blocker class'];
  const relations = {
    'alone': () => ({nodes: [], edges: []}),
    'then a febrile seizure within 12 months': () => ({nodes: [{id: 'B', concept: 'febrile_seizure', occ: 'any'}], edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}]}),
    'and a seizure while taking it, or 30 days after': () => ({nodes: [{id: 'B', concept: 'seizure', occ: 'any'}], edges: [{from: 'A', to: 'B', rel: 'during', grace: 30, unit: 'day'}]}),
    'within 6 months of the period start': () => ({nodes: [], edges: [{from: 'START', to: 'A', rel: 'after', min: 0, max: 6, unit: 'month'}]}),
    'within a year either side of the period end': () => ({nodes: [], edges: [{from: 'END', to: 'A', rel: 'after', min: -12, max: 12, unit: 'month'}]}),
    'after the first blocker, within 60 days': () => ({nodes: [{id: 'B', concept: 'sodium_channel_blocker', occ: 'first'}], edges: [{from: 'B', to: 'A', rel: 'after', min: 0, max: 60, unit: 'day'}]}),
  };
  const out = [];
  const add = (name, def) => { if (!analyse(def).errors.length) out.push({name, def}); };
  for (const name of [...occurrence, ...medicine]) for (const occ of ['any', 'first', 'last']) for (const [r, rel] of Object.entries(relations)) {
    const extra = rel();
    // "while taking" needs a medicine first, and an "or" medicine first is the shape worth sending
    add([name, occ, r].join(' / '), {...defaultDef(), nodes: [{id: 'A', ...alternativesOf(sets[name], occ)}, ...extra.nodes], edges: extra.edges});
  }
  // Two "or" steps, in a sequence, either way round
  for (const [x, y] of [['Dravet or febrile seizure', 'valproate or levetiracetam'], ['seizure or febrile seizure', 'blocker class or stiripentol']])
    for (const occ of ['first', 'last'])
      add(['two "or" steps', x, y, occ].join(' / '), {...defaultDef(), nodes: [{id: 'A', ...alternativesOf(sets[x], occ)}, {id: 'B', ...alternativesOf(sets[y], occ)}],
          edges: [{from: 'A', to: 'B', rel: 'after', min: -12, max: 36, unit: 'month'}]});
  // The page's templates with an "or" on one step (the four that have one to give)
  const onStep = (template, id, set) => {
    const t = clone(TEMPLATES[template]);
    t.nodes = t.nodes.map(n => n.id === id ? {...n, ...alternativesOf(sets[set], n.occ || 'any')} : n);
    return {...defaultDef(), nodes: t.nodes, edges: t.edges};
  };
  const templates = [['sequence', 'A', 'Dravet or febrile seizure'], ['sequence', 'B', 'blocker class or stiripentol'],
                     ['tree', 'A', 'seizure or febrile seizure'], ['tree', 'C', 'valproate or levetiracetam'],
                     ['graph', 'B', 'blocker class or stiripentol'], ['graph', 'D', 'valproate or levetiracetam'],
                     ['frequency', 'B', 'blocker class or stiripentol']];
  for (const [t, id, set] of templates) add(`${t} template with ${id} as ${set}`, onStep(t, id, set));
  return out;
}

function alternativesRejectedDefinitions() {
  const sets = alternativesSweepSets();
  const base = n => ({...defaultDef(), nodes: [n], edges: []});
  const alt = (set, extra = {}) => ({id: 'A', ...alternativesOf(sets[set], 'first'), ...extra});
  const shapes = {
    'findings and a medicine': base({id: 'A', concept: 'seizure', or: ['valproate'], occ: 'first'}),
    'a diagnosis and a gene': base({id: 'A', concept: 'seizure', or: ['gene:SCN1A'], occ: 'first'}),
    'the same event twice': base({id: 'A', concept: 'seizure', or: ['seizure'], occ: 'first'}),
    'an alternative not yet set': base({id: 'A', concept: 'seizure', or: [null], occ: 'first'}),
    'a gene step with an alternative': base({id: 'A', concept: 'gene:SCN1A', or: ['gene:SCN1A'], occ: 'first'}),
    'a measurement with an alternative': base({id: 'A', concept: 'weight', or: ['height'], cond: 'above', param: 10}),
    'a count': base(alt('Dravet or febrile seizure', {occ: 'count', n: 3, within: {amount: 6, unit: 'month'}})),
    'the 2nd': base(alt('Dravet or febrile seizure', {occ: 'nth', n: 2})),
    'the 2nd-to-last': base(alt('valproate or levetiracetam', {occ: 'nth_last', n: 2})),
  };
  return Object.entries(shapes).map(([name, def]) => ({name, def, errors: analyse(def).errors}));
}

function alternativesSweepCases(options) {
  const pids = [...state.patients.keys()];
  const runs = [];
  for (const {name, def} of alternativesSweepDefinitions()) for (const freeText of ['present', 'off']) runs.push({name: `${name} / ${freeText}`, def, freeText});
  return runs.map(({name, def, freeText}) => {
    const before = state.freeText;
    state.freeText = freeText;
    try {
      const {query, conditions, windows, index} = storeRequest(def, freeText, pids, options);
      return {name, query, conditions, windows, ...(index ? {index} : {})};
    } catch (e) {
      return {name, refused: e instanceof StoreRefusal ? e.code : 'UNNAMED: ' + e.message};
    } finally { state.freeText = before; }
  });
}
