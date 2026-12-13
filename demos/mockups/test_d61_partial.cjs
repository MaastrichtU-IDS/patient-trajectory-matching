'use strict';
/* D61: the page's partial-match view, from canned answers (d61_partial.cjs): the second request and when it is made, the
   group "Matches part", its labels, ranking and wording, the sentence on the rows that stay in "No recorded match", the
   per-step counts, the inspector's table, and the fallback ("part not computed").

   node demos/mockups/test_d61_partial.cjs */
const assert = require('node:assert/strict');
const {pageContext, useSequence, partialOf, result, answerOf, setResults, renderList, rowHtml, NC} = require('./d61_partial.cjs');

let passed = 0;
const test = (name, fn) => { try { fn(); passed += 1; } catch (error) { console.error(`FAIL ${name}`); throw error; } };
const tick = () => new Promise(resolve => setImmediate(resolve));

const page = pageContext({script: () => [500, {}]});
useSequence(page);
const PIDS = page.run('[...state.patients.keys()]').slice(0, 14);
const [P1, P2, P3, P4, P5, P6, P7, P8, P9, P10, P11] = PIDS;
const stub = (pid, status, over) => result(pid, status, over);
const results = () => [
  stub(P1, 'none'), stub(P2, 'none'), stub(P3, 'incomparable'), stub(P4, 'none'), stub(P5, 'none'), stub(P6, 'none'),
  stub(P7, 'none'), stub(P8, 'none'), stub(P9, 'incomparable'), stub(P10, 'exact'), stub(P11, 'none')];
const PARTIALS = () => ({
  [P1]: partialOf({k: 2, relations: {'edge:0': 'holds'}}),
  [P2]: partialOf({k: 1, complete: false, steps: {A: 'found', B: 'undecided', C: 'absent'}, largest: {steps: ['A'], certainty: 'exact', binding: {}}, relations: {}}),
  [P3]: partialOf({k: 2, complete: false, steps: {A: 'found', B: 'found', C: 'not_comparable'}, not_comparable: {C: NC('NO_SOURCE_COVERAGE')}}),
  [P4]: partialOf({k: 2, complete: false, steps: {A: 'found', B: 'found', C: 'not_comparable'}, not_comparable: {C: NC('ADMISSION_EXCLUDED_RECORDS')},
                   relations: {'edge:0': 'holds', 'A+C': 'unrelated'}}),
  [P5]: partialOf({k: 2, complete: false, stopped: true}),
  [P6]: partialOf({k: 0, class: 'nothing', steps: {A: 'absent', B: 'absent', C: 'absent'}, largest: null, relations: {}}),
  [P7]: partialOf({k: 0, class: 'undecided', complete: false, steps: {A: 'undecided', B: 'absent', C: 'absent'}, largest: null, relations: {}}),
  [P8]: partialOf({k: 0, class: 'undecided', complete: false, period: 'absent', steps: {A: 'undecided', B: 'absent', C: 'absent'}, largest: null, relations: {}}),
  [P9]: partialOf({k: 0, class: 'nothing (not comparable)', period: 'absent', steps: {A: 'absent', B: 'not_comparable', C: 'absent'}, largest: null, relations: {}}),
});
function apply(partials = PARTIALS(), over = {}) {
  setResults(page, results());
  page.context.__a = answerOf(partials, over);
  page.run('applyPartial(__a)');
  return page.run('state.results');
}
const group = pid => page.run(`groupOf(state.results.find(r => r.pid === ${JSON.stringify(pid)}))`);

test('group membership: none and not-comparable results with a part, nothing else', () => {
  apply();
  for (const pid of [P1, P2, P3, P4, P5]) assert.equal(group(pid), 'part', pid);
  assert.equal(group(P6), 'none');
  assert.equal(group(P7), 'none');
  assert.equal(group(P8), 'none');
  assert.equal(group(P9), 'incomparable');   // a not-comparable result with no part keeps its group
  assert.equal(group(P10), 'exact');
  assert.equal(group(P11), 'none');
  // the store's own status is never changed
  assert.equal(page.run(`state.results.find(r => r.pid === ${JSON.stringify(P3)}).status`), 'incomparable');
});

test('the group sits between Unresolved and No recorded match, shown by default', () => {
  assert.deepEqual(page.run('ORDER'), ['exact', 'possible', 'relaxed', 'incomparable', 'unresolved', 'part', 'none', 'excluded']);
  assert.ok(page.run("DEFAULT_FILTER.includes('part')"));
  assert.ok(!page.run("DEFAULT_FILTER.includes('none')"));
});

test('ranking: by k, then by the relations that hold, then the page\'s own order', () => {
  apply();
  const order = page.run("state.results.filter(r => r.group === 'part').map(r => r.pid)");
  // k = 2: P4 (1 relation holds, an unrelated pair), P1, P3, P5 hold one each; ties by cost then patient id; k = 1 last
  assert.equal(order.at(-1), P2);
  assert.deepEqual(order.slice(0, 4), [P1, P3, P4, P5].sort());
  // a part with more relations that hold ranks above one with fewer at the same k
  const more = {...PARTIALS(), [P5]: partialOf({k: 2, relations: {'edge:0': 'holds', 'edge:1': 'holds'}})};
  apply(more);
  assert.equal(page.run("state.results.filter(r => r.group === 'part')[0].pid"), P5);
  // a larger k ranks above any number of relations
  apply({...PARTIALS(), [P2]: partialOf({k: 3, complete: true, class: 'part', relations: {}})});
  assert.equal(page.run("state.results.filter(r => r.group === 'part')[0].pid"), P2);
});

const label = pid => page.run(`partialLabel(state.results.find(r => r.pid === ${JSON.stringify(pid)}).partial)`);
test('labels: k of n, coverage gaps, excluded records, incomplete, stopped', () => {
  apply();
  assert.equal(label(P1), '2 of 3');
  assert.equal(label(P2), 'at least 1 of 3');
  assert.equal(label(P3), '2 of 3 (1 not comparable)');
  assert.equal(label(P4), 'at least 2 of 3 (excluded admission records)');
  assert.equal(label(P5), 'matches at least 2 of 3 (search stopped)');
  // NO_SOURCE_RECORDS_CONCEPT is a coverage gap too; a mix with excluded records is "at least"
  const mixed = {C: NC('NO_SOURCE_RECORDS_CONCEPT'), B: NC('ADMISSION_EXCLUDED_RECORDS')};
  assert.equal(page.run(`partialLabel(${JSON.stringify(partialOf({not_comparable: {C: NC('NO_SOURCE_RECORDS_CONCEPT')}}))})`), '2 of 3 (1 not comparable)');
  assert.equal(page.run(`partialLabel(${JSON.stringify(partialOf({not_comparable: mixed, complete: false}))})`), 'at least 2 of 3 (excluded admission records)');
});

test('rows: a secondary chip, "steps matched", never "close" or "similar"', () => {
  apply();
  const list = renderList(page);
  assert.deepEqual(list.rows.filter(pid => [P1, P2, P3, P4, P5].includes(pid)).sort(), [P1, P2, P3, P4, P5].sort());
  assert.deepEqual(list.rows.filter(pid => ![P1, P2, P3, P4, P5].includes(pid)).sort(), [P9, P10].sort(), 'exact and not comparable keep their groups');
  assert.match(rowHtml(list, P1), /2 of 3 steps matched/);
  assert.match(rowHtml(list, P1), /no full match/);
  assert.match(rowHtml(list, P3), /not comparable as a whole/);
  assert.match(rowHtml(list, P3), /2 of 3 \(1 not comparable\) steps matched/);
  assert.match(rowHtml(list, P5), /matches at least 2 of 3 \(search stopped\)/);
  assert.match(rowHtml(list, P1), /steps matched: A, B · not matched: C/);
  assert.doesNotMatch(list.html + list.summary, /\b(close|similar)\b/i);
  assert.ok(!list.rows.includes(P6) && !list.rows.includes(P11), 'No recorded match is not shown by default');
});

test('the group header counts stopped searches and the rule is stated', () => {
  apply();
  const {summary} = renderList(page);
  assert.match(summary, /Matches part · k of n steps · 5 · 1 search stopped/);
  assert.match(summary, /a part is some of the steps with every constraint among them, no relaxation; an order implied only through a missing step is not part of it/);
  apply({...PARTIALS(), [P1]: partialOf({stopped: true}), [P2]: partialOf({stopped: true, k: 1})});
  assert.match(renderList(page).summary, /3 searches stopped/);
  apply(PARTIALS(), {partial_stopped: 'DEADLINE', partial_stopped_level: 2});
  assert.match(renderList(page).summary, /stopped \(DEADLINE\)/);
});

const note = pid => page.run(`noPartNote(state.results.find(r => r.pid === ${JSON.stringify(pid)}))`);
test('No recorded match: no part, part undecided, and the period sentence leading', () => {
  apply();
  assert.equal(note(P6), 'no part recorded in the period');
  assert.equal(note(P7), 'part undecided');
  assert.equal(note(P8), "the period's own event does not meet the request's constraints");   // class undecided, period absent
  assert.equal(note(P9), "the period's own event does not meet the request's constraints");   // class nothing (not comparable)
  // period absent leads even over class nothing
  apply({...PARTIALS(), [P6]: partialOf({k: 0, class: 'nothing', period: 'absent', steps: {A: 'absent', B: 'absent', C: 'absent'}, largest: null, relations: {}})});
  assert.match(note(P6), /^the period's own event does not meet/);
  page.run("state.filter = new Set(['none'])");
  const list = renderList(page);
  assert.deepEqual(list.rows.sort(), [P6, P7, P8, P11].sort());
  assert.match(rowHtml(list, P7), /part undecided/);
  assert.match(rowHtml(list, P8), /the period&#39;s own event does not meet/);
  page.run('state.filter = new Set(DEFAULT_FILTER)');
});

test('not computed: a failed answer marks the none and not-comparable rows, and moves nothing', () => {
  setResults(page, results());
  page.run('applyPartial(null)');
  assert.equal(page.run('state.partial'), null);
  assert.equal(note(P1), 'part not computed');
  assert.equal(note(P3), 'part not computed');
  assert.equal(note(P10), '');
  assert.equal(page.run("state.results.filter(r => r.group).length"), 0);
  page.run("state.filter = new Set(['none'])");
  assert.match(rowHtml(renderList(page), P1), /part not computed/);
  page.run('state.filter = new Set(DEFAULT_FILTER)');
  // the browser fallback: rows of the page's own search say so too
  setResults(page, [result(P1, 'none', {backend: undefined, store: undefined})]);
  assert.equal(note(P1), 'part not computed');
});

test('per-step counts: "21 patients", "≥ 21" when not complete, the period\'s own event for an anchor-identical step', () => {
  apply();
  assert.equal(page.run("stepCountText(state.partial, 'A')"), '21 patients');
  assert.equal(page.run("stepCountText(state.partial, 'C')"), '4 patients');
  apply(PARTIALS(), {step_counts_complete: false});
  assert.equal(page.run("stepCountText(state.partial, 'A')"), '≥ 21 patients');
  apply(PARTIALS(), {partial_anchor: ['A'], anchor_counts: {A: 30}, step_counts: {B: 9, C: 4}});
  assert.equal(page.run("stepCountText(state.partial, 'A')"), '30 patients');
  assert.ok(page.run("stepIsOwn(state.partial, 'A')") && !page.run("stepIsOwn(state.partial, 'B')"));
  const svg = page.run('diagram(state.def, state.analysis, {counts: state.partial})');
  assert.match(svg, /30 patients/);
  assert.match(svg, /the period&#39;s own event/);
  assert.match(svg, /patients with this step, its own conditions, in the period; other steps ignored/);
  assert.equal(page.run("stepCountText(null, 'A')"), '');
  assert.doesNotMatch(page.run('diagram(state.def, state.analysis, {})'), /patients/);
  apply();
});

test('inspector: solid found steps, hollow missing, relations hold or are not related, the reasons of a not-comparable single', () => {
  apply();
  const p = pid => page.run(`partialTable(state.results.find(r => r.pid === ${JSON.stringify(pid)}), state.def)`);
  assert.match(p(P1), /● found/);
  assert.match(p(P1), /○ missing/);
  assert.match(p(P1), /■ holds/);
  assert.match(p(P1), /not in this part \(C missing\)/);
  assert.match(p(P4), /not related in this part/);
  assert.match(p(P4), /excluded admission records could change this \(C\)/);
  assert.match(p(P3), /the period or the step is not covered \(C\)/);
  const marks = {A: 'found', B: 'missing', C: 'own'};
  {
    const svg = page.run(`diagram(state.def, state.analysis, {marks: ${JSON.stringify(marks)}})`);
    assert.match(svg, /stroke-dasharray="2 3"/);          // the hollow step
    assert.match(svg, /stroke-width="2.6"/);               // the solid one
    assert.match(svg, /the period&#39;s own event/);
  }
  // the largest part's binding is drawn on the timeline as a match's: the detail opens without a full binding
  page.run(`state.selected = ${JSON.stringify(P1)}`);
  page.run('renderDetail()');
  const html = page.elements['#detail-body'].innerHTML;
  assert.match(html, /Matches part: 2 of 3 steps matched/);
  assert.match(html, /a part is some of the steps/i);
  assert.match(html, /<svg/);
});

test('inspector, Tree: a relation to the anchor-identical step holds when the other end is in the part, and names a missing end', () => {
  page.run(`state.def = {...defaultDef(), nodes: clone(TEMPLATES.tree.nodes), edges: clone(TEMPLATES.tree.edges)}`);
  try {
    const table = partial => {
      page.context.__r = {partial};
      return page.run('partialTable(__r, state.def)');
    };
    const tree = {n: 4, anchor: ['A'], steps: {A: 'found', B: 'found', C: 'found', D: 'absent'},
                  largest: {steps: ['B', 'C'], certainty: 'exact', binding: {}}, relations: {}, k: 2};
    const rows = html => html.split('<tr>').filter(r => /<td>/.test(r)).map(r => r.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim());
    let html = table(partialOf(tree));
    assert.doesNotMatch(html, /\( missing\)/);
    assert.equal(rows(html).filter(r => /holds/.test(r)).length, 2, 'A-B and A-C hold: the anchor step is fixed and the other end is in the part');
    assert.match(html, /not in this part \(D missing\)/);          // C-D: D is not in the part
    html = table(partialOf({...tree, largest: {steps: ['B'], certainty: 'exact', binding: {}}, k: 1}));
    assert.doesNotMatch(html, /\( missing\)/);
    assert.match(html, /not in this part \(C missing\)/);           // A-C: C is not in the part
    assert.match(html, /not in this part \(C, D missing\)/);        // C-D: both ends missing
  } finally {
    useSequence(page);
  }
});

test('a not-comparable nothing has its own note, and an anchor count is at least when a single is undecided', () => {
  apply({...PARTIALS(), [P6]: partialOf({k: 0, class: 'nothing (not comparable)', steps: {A: 'absent', B: 'not_comparable', C: 'absent'}, largest: null, relations: {}})});
  assert.equal(note(P6), 'no part recorded; some steps not comparable');
  assert.equal(note(P7), 'part undecided');
  apply(PARTIALS(), {partial_anchor: ['A'], anchor_counts: {A: 30}, anchor_counts_undecided: 2, step_counts: {B: 9, C: 4}});
  assert.equal(page.run("stepCountText(state.partial, 'A')"), '≥ 30 patients');
  assert.equal(page.run("stepCountText(state.partial, 'B')"), '9 patients');       // the counted steps follow step_counts_complete
  apply(PARTIALS(), {partial_anchor: ['A'], anchor_counts: {A: 30}, anchor_counts_undecided: 0, step_counts: {B: 9, C: 4}});
  assert.equal(page.run("stepCountText(state.partial, 'A')"), '30 patients');
  apply();
});

test('the largest part\'s binding is the timeline\'s highlight and markers, without the hidden steps', () => {
  const binding = {A: {derived: true, id: 'derived-step:x'}, '@index_start': {derived: true, id: 'derived-step:y'}};
  apply({...PARTIALS(), [P1]: partialOf({largest: {steps: ['A', 'B'], certainty: 'exact', binding, witness: {A: 600}}})});
  const best = page.run(`partialBest(state.results.find(r => r.pid === ${JSON.stringify(P1)}))`);
  assert.deepEqual(page.run(`[...partialBest(state.results.find(r => r.pid === ${JSON.stringify(P1)})).bind.keys()]`), ['A']);
  assert.ok(best);
  assert.equal(page.run(`partialBest(state.results.find(r => r.pid === ${JSON.stringify(P6)}))`), null);
});

const REQ = {query: {steps: [{id: '@index_start', concept: 'seizure', occurrence: 'first'}, {id: 'A', concept: 'seizure', occurrence: 'first'},
                              {id: 'B', concept: 'valproate', occurrence: 'first'}, {id: 'C', concept: 'febrile_seizure', occurrence: 'any'}], relations: [], relaxations: []}};
test('counted steps: anchor-identical steps are not counted; a condition or relaxation keeps a step counted', () => {
  const counted = req => page.run(`countedSteps(${JSON.stringify(req)})`);
  assert.deepEqual(counted(REQ), ['B', 'C']);
  assert.deepEqual(counted({...REQ, conditions: {steps: {A: {}}}}), ['A', 'B', 'C']);
  assert.deepEqual(counted({...REQ, query: {...REQ.query, relaxations: [{id: 'x', step: 'A'}]}}), ['A', 'B', 'C']);
  assert.deepEqual(counted({query: {steps: [{id: 'A', concept: 'seizure', occurrence: 'first'}], relations: []}}), ['A']);
  const wants = (req, status) => { page.context.__w = [result(P1, status)]; return page.run(`wantsPartial(${JSON.stringify(req)}, __w)`); };
  assert.equal(wants(REQ, 'none'), true);
  assert.equal(wants(REQ, 'exact'), false);        // nothing outside exact
  assert.equal(wants(REQ, 'excluded'), false);     // not windowed
  assert.equal(wants({query: {steps: [REQ.query.steps[1], REQ.query.steps[2]], relations: []}}, 'none'), true);
  assert.equal(wants({query: {steps: [REQ.query.steps[0], REQ.query.steps[1]], relations: []}}, 'none'), false);   // one counted step
});

/* The second request, end to end through runStore: the same body plus the flag, used only for the same context. */
async function runWith(script, setup = '') {
  const p = pageContext({script});
  useSequence(p);
  p.run(setup + 'void 0');
  p.run('render = () => {}');
  p.run('run()');
  await tick(); await tick(); await tick();
  return p;
}
(async () => {
  const pids = pageContext({script: () => [500, {}]}).run('[...state.patients.keys()]');
  const body = status => ({snapshot_id: 'a'.repeat(64), context_id: 'ctx-1', conditions_profile: 'execution-store-conditions-1.2', store_profile: 'store', elapsed_ms: 4,
    results: pids.map((pid, i) => ({patient_id: pid, status: i === 0 ? status : 'exact'}))});
  const withPartial = (b, ctx = 'ctx-1') => ({...answerOf({[pids[0]]: partialOf()}, {context_id: ctx}), ...b, context_id: ctx,
    results: b.results.map(r => r.patient_id === pids[0] ? {...r, partial: partialOf()} : r)});

  let posts = [];
  const script = (mode, ctx) => req => {
    posts.push(req);
    if (!req.partial) return [200, body('none')];
    if (mode === 'refused') return [400, {error: 'PARTIAL_TOO_MANY_STEPS'}];
    if (mode === 'throw') throw new Error('network');
    return [200, withPartial(body('none'), ctx)];
  };
  // sets the sequence template's request (three steps, nothing anchor-identical): the second request follows the first
  let p = await runWith(script('ok', 'ctx-1'));
  assert.equal(posts.length, 2, 'two POSTs');
  assert.equal(posts[0].partial, undefined);
  assert.equal(posts[1].partial, true);
  assert.deepEqual({...posts[1], partial: undefined}, {...posts[0], partial: undefined}, 'the same body plus the flag');
  assert.equal(p.run("state.results.find(r => r.pid === " + JSON.stringify(pids[0]) + ").group"), 'part');
  assert.deepEqual(p.run('state.partial.counts'), {A: 21, B: 9, C: 4});
  passed += 1;

  posts = [];
  p = await runWith(script('ok', 'ctx-OTHER'));
  assert.equal(posts.length, 2);
  assert.equal(p.run('state.partial'), null, 'another context is not used');
  assert.equal(p.run("state.results.find(r => r.status === 'none').partialNotComputed"), true);
  passed += 1;

  for (const mode of ['refused', 'throw']) {
    posts = [];
    p = await runWith(script(mode, 'ctx-1'));
    assert.equal(posts.length, 2);
    assert.equal(p.run('state.partial'), null);
    assert.equal(p.run('state.partialPending'), false);
    assert.equal(p.run("state.results.find(r => r.status === 'none').partialNotComputed"), true, mode);
    assert.equal(p.run('state.results.length') > 0, true, 'the main answer is unaffected');
    assert.equal(p.run("state.results.find(r => r.status === 'none').status"), 'none');
    passed += 1;
  }

  // no second request when every windowed patient matches exactly, or when the request has fewer than two counted steps
  posts = [];
  p = await runWith(req => { posts.push(req); return [200, {...body('exact')}]; });
  assert.equal(posts.length, 1, 'all exact: one POST');
  passed += 1;
  posts = [];
  p = pageContext({script: req => { posts.push(req); return [200, body('none')]; }});
  useSequence(p);
  p.run("state.def.nodes = [state.def.nodes[0]]; state.def.edges = []; state.analysis = analyse(state.def); render = () => {}; run()");
  await tick(); await tick(); await tick();
  assert.equal(posts.length, 1, 'one counted step: one POST');
  passed += 1;

  // a newer query makes the first one's answers stale: the partial request of the old query is not used
  posts = [];
  p = pageContext({script: req => { posts.push(req); return [200, req.partial ? withPartial(body('none')) : body('none')]; }});
  useSequence(p);
  p.run('render = () => {}; run(); run()');
  await tick(); await tick(); await tick();
  assert.equal(p.run('state.partialPending'), false);
  assert.equal(posts.filter(x => !x.partial).length, 2);
  assert.equal(posts.filter(x => x.partial).length, 1, 'the replaced query asks for no partial answer');
  passed += 1;

  // the translator is not changed by the flag: store_request.js never mentions it
  assert.ok(!/partial/.test(require('node:fs').readFileSync(require('node:path').join(__dirname, 'trajectory/store_request.js'), 'utf8').replace(/partial(ly)? /g, '')));
  passed += 1;

  console.log(`d61 page: ${passed} checks passed`);
})().catch(error => { console.error(error); process.exit(1); });
