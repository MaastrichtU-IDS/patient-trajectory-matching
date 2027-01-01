'use strict';
/* The query surface (roadmap W2a), column BR: the page's own matcher (trajectory/app.js matchPatient and search, with
   shared/core.js) against the composition table in docs/query-surface.md.

   The page's code is loaded into a node:vm context with the page cohort and a stub DOM (d61_partial.cjs's pageContext, with a
   fetch that always fails, so nothing reaches a server). Column BR is read from the doc's grid, and every BR triple is checked:
   - `A`: a page definition with the feature; matchPatient answers every patient without throwing, with a status in ORDER, and
     differs on at least one patient from the same definition without the feature (or the triple is in NO_EFFECT_ON_COHORT,
     with a reason). The page's relaxations are not written by the user: relaxOptions offers them from the definition, so a
     relaxation row's definition without the feature is the same definition with those options withheld;
   - `NO`: the editor does not offer it (CONDITIONS holds exactly rise, fall, above and below; analyse refuses a "while taking"
     from a step that is not a medicine, and an "or" step (W4) that is a gene or a measurement, a count or an Nth beyond the first);
   - `NC`: a two-step definition answered by the page's own search says "part not computed" on its non-matching rows;
   - `—`: in NOT_RUN, with the reason the doc gives in that row's evidence.

     node demos/mockups/test_query_surface.cjs

   Synthetic data only. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {pageContext} = require('./d61_partial.cjs');

const here = __dirname;
const DOC = fs.readFileSync(path.join(here, '../../docs/query-surface.md'), 'utf8');
const COLUMNS = ['B', 'RF', 'C', 'G', 'GC', 'CNT', 'PT', 'IX', 'BR'];
const VERDICT = /^(A↑|A|S|D|NC|NO(?::[A-Z][A-Z0-9_]*)?|—|F[1-9]|R:[A-Z][A-Z0-9_]*)(?:@([a-z0-9.-]+))?$/;

/* {`row|case`: verdict} of column BR, from the grid between the doc's markers (case '' for a cell's first verdict). A `NO:CODE`
   is a `NO` whose code the page's analyse names (W6): the codes are in `NO_CODES`, {`row|case`: code}. */
const NO_CODES = {};
function brColumn(text) {
  const start = '<!-- composition:start -->', end = '<!-- composition:end -->';
  assert.equal(text.split(start).length, 2);
  const grid = text.split(start)[1].split(end)[0];
  const out = {};
  for (const line of grid.split('\n')) {
    if (!/^\| Q\d+ \|/.test(line)) continue;
    const parts = line.trim().replace(/^\||\|$/g, '').split('|').map(s => s.trim());
    assert.equal(parts.length, 2 + COLUMNS.length, line);
    parts[2 + COLUMNS.indexOf('BR')].split(' · ').forEach((token, i) => {
      const m = VERDICT.exec(token.trim());
      assert.ok(m && (m[2] === undefined) === (i === 0), `${parts[0]} BR ${token}`);
      const verdict = m[1].startsWith('NO:') ? 'NO' : m[1];
      if (verdict !== m[1]) NO_CODES[`${parts[0]}|${m[2] || ''}`] = m[1].slice(3);
      out[`${parts[0]}|${m[2] || ''}`] = verdict;
    });
  }
  return out;
}

/* Each row's evidence block in the doc (for the reasons of NOT_RUN and NO_EFFECT_ON_COHORT). */
function evidence(text) {
  const body = text.split('<!-- evidence:start -->')[1].split('<!-- evidence:end -->')[0];
  const out = {};
  for (const block of ('\n' + body).split(/\n(?=\*\*Q\d+,)/)) {
    const m = /^\*\*(Q\d+),/.exec(block.trim());
    if (m) out[m[1]] = block;
  }
  return out;
}

const page = pageContext({script: () => [500, {}]});
page.run(`state.matcher = 'browser'; state.store = null; var __drop = new Set();
  var __relaxOptions = relaxOptions;
  relaxOptions = def => __relaxOptions(def).filter(o => !__drop.has(o.key.split(':')[0] + ':') && !__drop.has(o.key));`);
const PIDS = page.run('[...state.patients.keys()]');
const ORDER = page.run('ORDER');

const WINDOW = {start: {kind: 'birth'}, end: {kind: 'age', amount: 4, unit: 'year'}};
const TWO_YEARS = {start: {kind: 'birth'}, end: {kind: 'age', amount: 2, unit: 'year'}};
const def = (nodes, edges = [], over = {}) => ({window: WINDOW, scope: 'any', nodes, edges, ...over});
const after = (from, to, max, unit = 'month', min = 0) => ({from, to, rel: 'after', min, max: max ?? '', unit});

/* {pid: status} of the page's own matcher over every patient; `drop` withholds relaxOptions keys (or `prefix:`), `freeText`
   sets the evidence setting. */
function statuses(d, {drop = [], freeText = 'present'} = {}) {
  page.context.__def = d;
  page.context.__dropped = drop;
  page.context.__free = freeText;
  return page.run(`(() => {
    __drop = new Set(__dropped); const before = state.freeText; state.freeText = __free;
    try {
      const a = analyse(__def);
      if (a.errors.length) throw new Error('the page refuses the definition: ' + a.errors.join(' '));
      return Object.fromEntries([...state.patients.keys()].map(pid => [pid, matchPatient(pid, __def, a).status]));
    } finally { state.freeText = before; __drop = new Set(); }
  })()`);
}

const seizure = (occ = 'any', more = {}) => ({id: 'A', concept: 'seizure', occ, ...more});
const scb = {id: 'B', concept: 'sodium_channel_blocker', occ: 'any'};
const asm = {id: 'B', concept: 'antiseizure', occ: 'any'};
const cbz = {id: 'A', concept: 'carbamazepine', occ: 'any'};
const seizureB = {id: 'B', concept: 'seizure', occ: 'any'};
const weight = (cond, param) => ({id: 'M', concept: 'weight', cond, param});
const freq = (cond, param) => ({id: 'M', concept: 'seizure_frequency', cond, param});

/* Column BR's `A` triples: the definition with the feature (`on`), and without it (`off`, with its options). `off` null: the
   feature cannot be removed without making another row's definition. */
const CELLS = {
  'Q1|': {on: def([seizure()]), off: null},
  'Q2|': {on: def([seizure('first'), asm], [after('A', 'B', 1)]), off: {d: def([seizure(), asm], [after('A', 'B', 1)])}},
  'Q3|': {on: def([{id: 'A', concept: 'febrile_seizure', occ: 'any'}, scb], [after('A', 'B', 1)]),
          off: {d: def([{id: 'A', concept: 'febrile_seizure', occ: 'any'}, scb])}},
  'Q4|': {on: def([scb, seizure()], [{from: 'B', to: 'A', rel: 'during', grace: 0, unit: 'day'}]), off: {d: def([scb, seizure()])}},
  'Q5|': {on: def([seizure(), {id: 'B', concept: 'dravet', occ: 'any'}], [after('A', 'B')], {scope: 'within', window: TWO_YEARS}),
          off: {d: def([seizure(), {id: 'B', concept: 'dravet', occ: 'any'}], [after('A', 'B')], {window: TWO_YEARS})}},
  // W18 (T2): under stated findings every page patient's first seizure is uncertain (a mention is its own item, possibly
  // earlier than the first record), so no answer there rests on the 7-day gap; the witness is coded records only, where 40
  // page patients have a certain first seizure.
  'Q6|': {on: def([seizure('first'), asm], [after('A', 'B', 7, 'day')]), freeText: 'off',
          off: {d: def([seizure('first'), asm], [after('A', 'B', 7, 'day')]), drop: ['edge:'], freeText: 'off'}},
  'Q8|': {on: def([seizure(), weight('above', 20)], [after('A', 'M')]), off: {d: def([seizure(), weight('above', 0)], [after('A', 'M')])}},
  'Q9|': {on: def([seizure(), weight('above', 20)], [after('A', 'M')]),
          off: {d: def([seizure(), weight('above', 20)], [after('A', 'M')]), drop: ['node:M']}},
  'Q10|': {on: def([seizure('nth', {n: 3}), scb], [after('A', 'B')]), off: {d: def([seizure(), scb], [after('A', 'B')])}},
  'Q11|': {on: def([seizure('count', {n: 3, within: {amount: 1, unit: 'month'}}), scb], [after('A', 'B')]),
           off: {d: def([seizure(), scb], [after('A', 'B')])}},
  'Q12|': {on: def([seizure('count', {n: 5, within: 'period'}), scb], [after('A', 'B')]), off: {d: def([seizure(), scb], [after('A', 'B')])}},
  // W18 (T2's reasoning, proposed for Q13|): under stated findings no run of 4 seizures in the period is sure (a mention may be
  // one of the recorded seizures), so the count relaxation changes no page patient; the witness is coded records only.
  'Q13|': {on: def([seizure('count', {n: 4, within: 'period'}), scb], [after('A', 'B')]), freeText: 'off',
           off: {d: def([seizure('count', {n: 4, within: 'period'}), scb], [after('A', 'B')]), drop: ['count:'], freeText: 'off'}},
  'Q14|': {on: def([asm, freq('rise', 2)], [after('B', 'M')]), off: {d: def([asm, freq('above', 0)], [after('B', 'M')])}},
  'Q15|': {on: def([asm, freq('rise', 3)], [after('B', 'M')]), off: {d: def([asm, freq('rise', 3)], [after('B', 'M')]), drop: ['node:M']}},
  'Q16|': {on: def([seizure('first'), {id: 'G', concept: 'gene:SCN1A'}], [after('A', 'G', 5, 'year')]), off: {d: def([seizure('first')])}},
  // W4: a step that lists alternatives (the first Dravet diagnosis or febrile seizure), against its first alternative alone.
  'Q22|': {on: def([{id: 'A', concept: 'dravet', or: ['febrile_seizure'], occ: 'first'}, scb], [after('A', 'B', 36)]),
           off: {d: def([{id: 'A', concept: 'dravet', occ: 'first'}, scb], [after('A', 'B', 36)])}},
  // W5: a seizure within 3 months after carbamazepine stops, against the same gap read from its start; carbamazepine lasting
  // at most 90 days, against any course.
  'Q23|': {on: def([cbz, seizureB], [{...after('A', 'B', 3), fromPoint: 'end'}]), off: {d: def([cbz, seizureB], [after('A', 'B', 3)])}},
  'Q24|': {on: def([{...cbz, lasts: {max: 90, unit: 'day'}}, seizureB], [after('A', 'B', 36)]), off: {d: def([cbz, seizureB], [after('A', 'B', 36)])}},
  // W6: no anti-seizure medicine recorded between the first seizure and status epilepticus, against the same two steps without it.
  'Q25|': {on: def([seizure('first'), {id: 'B', concept: 'status_epilepticus', occ: 'any'}], [after('A', 'B'), {from: 'A', to: 'B', rel: 'absent', concept: 'antiseizure'}]),
           off: {d: def([seizure('first'), {id: 'B', concept: 'status_epilepticus', occ: 'any'}], [after('A', 'B')])}},
  // W17: no developmental regression documented absent before a seizure, against the seizure alone.
  'Q26|': {on: def([{id: 'N', concept: 'dev_regression', polarity: 'absent', occ: 'any'}, seizureB], [after('N', 'B')]), off: {d: def([seizureB])}},
  'Q17|': {on: def([{id: 'A', concept: 'dravet', occ: 'first'}, {id: 'B', concept: 'seizure', occ: 'any'}], [after('A', 'B')]), freeText: 'off',
           off: {d: def([{id: 'A', concept: 'dravet', occ: 'first'}, {id: 'B', concept: 'seizure', occ: 'any'}], [after('A', 'B')])}},
};
// Column BR's `A` triples whose difference the cohort cannot show: {triple: reason}, each reason repeated in the doc.
const NO_EFFECT_ON_COHORT = {};
// Column BR's `—` triples: {triple: reason}, each reason repeated in the doc's evidence for that row.
const NOT_RUN = {
  'Q7|': 'the page uses its own fixed search budget',
  'Q18|': 'the page places its own windows',
  'Q19|': 'the page places the period with `windowFor`',
  'Q20|': 'the in-browser matcher never reads it',
};

let passed = 0;
const test = (name, fn) => { try { fn(); passed += 1; } catch (error) { console.error(`FAIL ${name}`); throw error; } };
const column = brColumn(DOC);
const blocks = evidence(DOC);

test('the BR triples are the cells, the editor checks, NC and the ones not run', () => {
  const by = v => Object.keys(column).filter(k => column[k] === v).sort();
  assert.deepEqual(by('A'), Object.keys(CELLS).sort());
  assert.deepEqual(by('—'), Object.keys(NOT_RUN).sort());
  assert.deepEqual(by('NO'), ['Q22|count-or-nth', 'Q22|gene-or-measure', 'Q23|count-step', 'Q23|non-medicine', 'Q24|count-step', 'Q24|non-medicine',
                                'Q25|anchor-endpoint-under-index', 'Q25|conditioned-endpoint', 'Q26|alternatives', 'Q26|condition-on-step',
                                'Q26|end-read', 'Q26|event-window', 'Q4|from-non-medicine', 'Q8|eq-gt-lt']);
  assert.deepEqual(by('NC'), ['Q21|']);
  assert.deepEqual(Object.keys(column).filter(k => !['A', '—', 'NO', 'NC'].includes(column[k])), [], 'a BR verdict this test does not run');
  for (const [k, reason] of [...Object.entries(NOT_RUN), ...Object.entries(NO_EFFECT_ON_COHORT)]) {
    assert.ok(blocks[k.split('|')[0]].replace(/\s+/g, ' ').includes(reason), `${k}: the doc's evidence does not give the reason "${reason}"`);
  }
});

for (const [k, cell] of Object.entries(CELLS)) {
  test(`${k} A: answered on every patient, and the feature changes the answer`, () => {
    const on = statuses(cell.on, {freeText: cell.freeText});
    assert.deepEqual(Object.keys(on).sort(), [...PIDS].sort());
    for (const [pid, status] of Object.entries(on)) assert.ok(ORDER.includes(status), `${pid}: ${status}`);
    if (cell.off === null) return;
    const off = statuses(cell.off.d, {drop: cell.off.drop || [], freeText: cell.off.freeText || 'present'});
    const changed = PIDS.filter(pid => on[pid] !== off[pid]);
    if (k in NO_EFFECT_ON_COHORT) assert.deepEqual(changed, [], 'it differs now: drop it from NO_EFFECT_ON_COHORT');
    else assert.ok(changed.length > 0, `${k}: removing the feature changes no patient`);
  });
}

test('Q4|from-non-medicine NO: the editor refuses a "while taking" from a step that is not a medicine', () => {
  page.context.__def = def([seizure(), scb], [{from: 'A', to: 'B', rel: 'during', grace: 0, unit: 'day'}]);
  const errors = page.run('analyse(__def).errors');
  assert.ok(errors.some(e => e.includes('"while taking" needs a medicine')), JSON.stringify(errors));
  page.context.__def = def([scb, seizure()], [{from: 'B', to: 'A', rel: 'during', grace: 0, unit: 'day'}]);
  assert.deepEqual(page.run('analyse(__def).errors'), []);
});

test('Q8|eq-gt-lt NO: the editor offers rise, fall, above and below only (above is ge, below is le)', () => {
  assert.deepEqual(page.run('Object.keys(CONDITIONS)'), ['rise', 'fall', 'above', 'below']);
});

const endErrors = (...nodes) => { page.context.__def = def(nodes[0], nodes[1] || []); return page.run('analyse(__def).errors'); };

test('Q23|non-medicine, Q24|non-medicine NO: only a medicine has a stop or a duration', () => {
  const stopFrom = (x, extra = {}) => endErrors([x, seizureB], [{...after('A', 'B', 3), fromPoint: 'end', ...extra}]);
  assert.ok(stopFrom(seizure()).some(e => e.includes('only a medicine has a stop')));
  assert.ok(endErrors([{...seizure(), lasts: {max: 90, unit: 'day'}}]).some(e => e.includes('only a medicine has a duration')));
  const cbzB = {...cbz, id: 'B'};
  assert.deepEqual(endErrors([seizure(), cbzB], [{...after('A', 'B', 3), toPoint: 'end'}]), [], 'a medicine can be timed to its stop');
  assert.ok(endErrors([seizure(), cbzB], [{...after('A', 'B', 3), fromPoint: 'end'}]).some(e => e.includes('only a medicine has a stop')), 'a seizure has no stop');
  // an anchor has no stop; a backwards or negative duration is refused
  assert.ok(endErrors([cbz], [{from: 'START', to: 'A', rel: 'after', min: 0, max: 12, unit: 'month', fromPoint: 'end'}]).some(e => e.includes('has no stop')));
  assert.ok(endErrors([{...cbz, lasts: {min: 5, max: 2, unit: 'day'}}]).some(e => e.includes('the longest duration is smaller')));
  assert.ok(endErrors([{...cbz, lasts: {min: -1, unit: 'day'}}]).some(e => e.includes('cannot be negative')));
});

test('Q23|count-step, Q24|count-step NO: a count has no single course to read a stop or a duration from', () => {
  const count = {id: 'A', concept: 'seizure', occ: 'count', n: 3, within: {amount: 1, unit: 'month'}};
  assert.ok(endErrors([{...count, lasts: {min: 1, unit: 'day'}}]).length > 0);
  assert.ok(endErrors([{...cbz, occ: 'count', lasts: {min: 1, unit: 'day'}}]).some(e => e.includes('no single course')));
  assert.ok(endErrors([{...cbz, occ: 'count'}, seizureB], [{...after('A', 'B', 3), fromPoint: 'end'}]).some(e => e.includes('no single course')));
});

// W6: an absence's refusals in `analyse`: the codes the doc's NO:CODE cells name.
const absentEdge = (from, to, extra = {}) => ({from, to, rel: 'absent', concept: 'antiseizure', ...extra});
const sa = {id: 'A', concept: 'seizure', occ: 'first'}, sb = {id: 'B', concept: 'status_epilepticus', occ: 'any'};
const absenceErrors = (nodes, edges, over = {}) => { page.context.__def = def(nodes, edges, over); return page.run('analyse(__def).errors'); };
const EVENT_WINDOW = {start: {kind: 'event', event: 'seizure', which: 'first', n: 1, offset: 0, unit: 'month'}, end: {kind: 'span', amount: 24, unit: 'month'}};

// W17: a step's documented absence (the page commit): the codes the doc's NO:CODE cells name, from `analyse`.
const negN = (concept, more = {}) => ({id: 'N', concept, polarity: 'absent', occ: 'any', ...more});
test('Q26|condition-on-step, Q26|end-read, Q26|alternatives, Q26|event-window NO: the editor refuses them by the store\'s codes', () => {
  const has = (code, nodes, edges = [], over = {}) => assert.ok(absenceErrors(nodes, edges, over).some(e => e.includes(code)), code);
  const cbzN = negN('carbamazepine');
  has(NO_CODES['Q26|condition-on-step'], [negN('seizure', {occ: 'nth', n: 2}), scb], [after('N', 'B')]);
  has(NO_CODES['Q26|condition-on-step'], [negN('seizure', {occ: 'count', n: 3, within: {amount: 1, unit: 'month'}}), scb], [after('N', 'B')]);
  has(NO_CODES['Q26|end-read'], [cbzN, seizureB], [{...after('N', 'B', 3), fromPoint: 'end'}]);
  has(NO_CODES['Q26|end-read'], [cbzN, seizureB], [{from: 'N', to: 'B', rel: 'during', grace: 0, unit: 'day'}]);
  has(NO_CODES['Q26|alternatives'], [negN('dravet', {or: ['febrile_seizure']}), scb], [after('N', 'B')]);
  has(NO_CODES['Q26|event-window'], [negN('dev_regression')], [], {window: EVENT_WINDOW});
  // answered where none applies: first and last, the window by ages
  for (const occ of ['any', 'first', 'last']) assert.deepEqual(absenceErrors([negN('dev_regression', {occ}), seizureB], [after('N', 'B')]), []);
});

test('Q25|anchor-endpoint-under-index NO: an absence cannot start or end at the window\'s edge when the window is set from an event', () => {
  assert.equal(NO_CODES['Q25|anchor-endpoint-under-index'], 'INDEX_WINDOW_ABSENCE_UNSUPPORTED');
  const code = NO_CODES['Q25|anchor-endpoint-under-index'];
  for (const edges of [[absentEdge('START', 'A')], [absentEdge('A', 'END')], [absentEdge('START', 'END')]])
    assert.ok(absenceErrors([sa, sb], edges, {window: EVENT_WINDOW}).some(e => e.includes(code)), JSON.stringify(edges));
  // by name only where it applies: a window set by ages, and an absence that names steps only, are answered
  assert.deepEqual(absenceErrors([sa, sb], [absentEdge('START', 'A')]), []);
  assert.deepEqual(absenceErrors([sa, sb], [absentEdge('A', 'B')], {window: EVENT_WINDOW}), []);
});

test('Q25|conditioned-endpoint NO: an absence cannot start or end at a step with a condition of its own', () => {
  const code = 'ABSENCE_ON_CONDITIONED_STEP';
  const count = {id: 'A', concept: 'seizure', occ: 'count', n: 3, within: {amount: 1, unit: 'month'}};
  const nth = {id: 'A', concept: 'seizure', occ: 'nth', n: 2};
  for (const [name, a] of [['a count', count], ['a 2nd occurrence', nth], ['a measurement', weight('above', 20)], ['a gene', {id: 'A', concept: 'gene:SCN1A'}]]) {
    const node = a.id === 'A' ? a : {...a, id: 'A'};
    assert.ok(absenceErrors([node, sb], [absentEdge('A', 'B')]).some(e => e.includes(code)), `${name} as the first end`);
    assert.ok(absenceErrors([sb, node].map((n, i) => i ? node : {...n, id: 'B'}), [absentEdge('B', 'A')]).some(e => e.includes(code)), `${name} as the last end`);
  }
  // the Nth-1 step is the engine's first: no condition entry
  assert.deepEqual(absenceErrors([{id: 'A', concept: 'seizure', occ: 'nth', n: 1}, sb], [absentEdge('A', 'B')]), []);
});

test('Q25| A: what X may be, the cap, and the page\'s wording', () => {
  assert.ok(absenceErrors([sa, sb], [absentEdge('A', 'B', {concept: 'gene:SCN1A'})]).some(e => e.includes('only a finding, a diagnosis or a medicine')));
  assert.ok(absenceErrors([sa, sb], [absentEdge('A', 'B', {concept: 'weight'})]).some(e => e.includes('only a finding, a diagnosis or a medicine')));
  assert.ok(absenceErrors([sa, sb], [absentEdge('A', 'B', {concept: null})]).length > 0);
  assert.ok(absenceErrors([sa, sb], [absentEdge('A', 'B', {or: ['antiseizure']})]).some(e => e.includes('same event twice')));
  assert.ok(absenceErrors([sa, sb], [absentEdge('A', 'B', {or: ['seizure']})]).some(e => e.includes('one kind')));
  // the local cap is 8, hosted 2 (TOO_MANY_ABSENCES)
  const many = n => Array.from({length: n}, () => absentEdge('A', 'B'));
  assert.deepEqual(absenceErrors([sa, sb], many(8)), []);
  assert.ok(absenceErrors([sa, sb], many(9)).some(e => e.includes('TOO_MANY_ABSENCES')));
  page.run('state.limits = {hosted: true}');
  try { assert.ok(absenceErrors([sa, sb], many(3)).some(e => e.includes('TOO_MANY_ABSENCES'))); assert.deepEqual(absenceErrors([sa, sb], many(2)), []); }
  finally { page.run('state.limits = null'); }
  // an absence orders nothing: "A then B, and no X between A and B" is not a cycle
  page.context.__def = def([sa, sb], [after('A', 'B'), absentEdge('A', 'B'), absentEdge('B', 'A')]);
  assert.equal(page.run('analyse(__def).shape'), 'sequence');
  const text = page.run('reading(__def, analyse(__def))');
  assert.ok(/No antiseizure medication recorded between A and B\./.test(text), text);
  assert.ok(!/did not happen/.test(text), 'the page never says an event did not happen');
});

const orErrors = (...nodes) => { page.context.__def = def(nodes); return page.run('analyse(__def).errors'); };

test('Q22|gene-or-measure NO: the editor offers "or" for findings, diagnoses and medicines only', () => {
  assert.deepEqual(orErrors({id: 'A', concept: 'gene:SCN1A', or: ['gene:SCN1A']}).filter(e => e.includes('"or" is not offered for a gene')).length, 1);
  assert.ok(orErrors({id: 'A', concept: 'weight', or: ['height'], cond: 'above', param: 10}).some(e => e.includes('"or" is not offered for a measurement')));
  // the control itself: no "or" button for a gene or a measurement step, one for an occurrence and a medicine
  for (const [concept, group] of [['gene:SCN1A', undefined], ['weight', undefined], ['seizure', 'occurrence'], ['valproate', 'medicine']])
    page.run(`(() => { const n = {id: 'A', concept: ${JSON.stringify(concept)}}; globalThis.__group = KIND_GROUP_KINDS[stepKind(n)] ? stepKind(n) : undefined; })()`),
    assert.equal(page.run('__group'), group, concept);
});

test('Q22|count-or-nth NO: an "or" step takes any, first or last, never a count or an Nth beyond the first', () => {
  const alt = (more) => ({id: 'A', concept: 'dravet', or: ['febrile_seizure'], occ: 'first', ...more});
  assert.deepEqual(orErrors(alt()), []);
  for (const occ of ['any', 'last']) assert.deepEqual(orErrors(alt({occ})), [], occ);
  const refused = e => e.includes('"or" cannot be combined with a count or an Nth occurrence');
  assert.ok(orErrors(alt({occ: 'count', n: 3, within: {amount: 6, unit: 'month'}})).some(refused));
  assert.ok(orErrors(alt({occ: 'nth', n: 2})).some(refused));
  assert.ok(orErrors(alt({occ: 'nth_last', n: 3})).some(refused));
  // the same checks on the rest of the shape: one kind group, distinct, every alternative set
  assert.ok(orErrors({id: 'A', concept: 'seizure', or: ['valproate'], occ: 'first'}).some(e => e.includes('must be of one kind')));
  assert.ok(orErrors({id: 'A', concept: 'seizure', or: ['seizure'], occ: 'first'}).some(e => e.includes('the same event twice')));
  assert.ok(orErrors({id: 'A', concept: 'seizure', or: [null], occ: 'first'}).some(e => e.includes('no event yet')));
  // medication and drug class may mix; findings and diagnoses may mix
  assert.deepEqual(orErrors({id: 'A', concept: 'valproate', or: ['sodium_channel_blocker'], occ: 'first'}), []);
  assert.deepEqual(orErrors({id: 'A', concept: 'seizure', or: ['dravet'], occ: 'first'}), []);
});

test('Q22| the readers that need a string keep reading n.concept, and the label names every alternative', () => {
  page.context.__def = def([{id: 'A', concept: 'valproate', or: ['levetiracetam'], occ: 'first'}, {id: 'B', concept: 'dravet', or: ['febrile_seizure'], occ: 'any'}]);
  assert.deepEqual(page.run('__def.nodes.map(n => [stepKind(n), typeof n.concept, stepConcepts(n).length])'), [['medicine', 'string', 2], ['occurrence', 'string', 2]]);
  assert.deepEqual(page.run('__def.nodes.map(nodeText)'), ['first start of valproic acid or levetiracetam', 'dravet syndrome or febrile seizure']);
  // no node: relaxation is offered on an "or" step, and the step's own kind is unchanged by it
  assert.deepEqual(page.run('relaxOptions(__def).filter(o => o.key.startsWith("node:"))'), []);
  assert.ok(page.run('relaxOptions({...__def, nodes: [{id: "A", concept: "carbamazepine", occ: "first"}], edges: []}).some(o => o.key === "node:A")'));
  assert.deepEqual(page.run('relaxOptions({...__def, nodes: [{id: "A", concept: "carbamazepine", or: ["stiripentol"], occ: "first"}, {id: "B", concept: "febrile_seizure", or: ["dravet"]}], edges: []}).filter(o => o.key.startsWith("node:"))'), []);
  assert.ok(page.run('relaxOptions({...__def, nodes: [{id: "B", concept: "febrile_seizure", occ: "first"}], edges: []}).some(o => o.key === "node:B")'));
  // the translator writes the sorted list, and only it does
  const sent = page.run(`(() => { const r = storeRequest({...defaultDef(), ...__def, edges: []}, 'off', [...state.patients.keys()]); return r.query.steps.map(s => s.concept); })()`);
  assert.deepEqual(sent, [['levetiracetam', 'valproate'], ['dravet', 'febrile_seizure']]);
  assert.ok(page.run('__def.nodes.every(n => typeof n.concept === "string")'));
  // the translator itself keeps a step with fewer than two distinct alternatives a string, whatever it is handed
  const guarded = page.run(`(() => { const r = storeRequest({...defaultDef(), nodes: [{id: 'A', concept: 'dravet', or: ['dravet'], occ: 'first'}, {id: 'B', concept: 'valproate', or: ['valproate'], occ: 'first'}, {id: 'C', concept: 'seizure', or: ['dravet', 'dravet'], occ: 'first'}], edges: []}, 'off', [...state.patients.keys()]); return r.query.steps.filter(s => !s.id.startsWith('@')).map(s => s.concept); })()`);
  assert.deepEqual(guarded, ['dravet', 'valproate', ['dravet', 'seizure']]);
});

test('Q21| NC: a two-step definition answered by the page itself says "part not computed" on its non-matching rows', () => {
  page.context.__def = def([seizure('first'), asm], [after('A', 'B', 1)]);
  page.run(`state.def = __def; state.analysis = analyse(__def);
    state.results = [...state.patients.keys()].map(pid => matchPatient(pid, __def, state.analysis));
    state.pending = false; state.partial = null; state.storeMeta = null;`);
  const notes = page.run("state.results.filter(r => ['none', 'incomparable'].includes(r.status)).map(r => noPartNote(r))");
  assert.ok(notes.length > 0);
  assert.ok(notes.every(n => n === 'part not computed'), JSON.stringify([...new Set(notes)]));
  assert.ok(page.run("state.results.filter(r => r.status === 'exact').every(r => noPartNote(r) === '')"));
  // one step alone has no part to compute
  page.context.__def = def([seizure('first')]);
  page.run('state.def = __def; state.results = [...state.patients.keys()].map(pid => matchPatient(pid, __def, analyse(__def)));');
  assert.ok(page.run("state.results.filter(r => r.status === 'none').every(r => noPartNote(r) === '')"));
});

test('Q22| the editor: the "or" control, its combos and its caps (what the step editor does, without a browser)', () => {
  page.run(`var __run = run, __render = render; run = () => {}; render = () => {};
    state.def = {window: defaultDef().window, scope: 'any', edges: [], nodes: [{id: 'A', concept: 'dravet', occ: 'nth', n: 3}, {id: 'B', concept: 'weight', cond: 'above', param: 10}, {id: 'C', concept: 'gene:SCN1A'}]};
    var __act = (action, i, extra = {}) => handle(action, {dataset: {i: String(i), ...extra}, value: extra.value});`);
  try {
    const html = i => page.run(`alternativesEditor(state.def, state.def.nodes[${i}], ${i})`);
    // a gene or a measurement step has no "or" control; an occurrence step has one
    assert.equal(html(1), ''); assert.equal(html(2), '');
    assert.ok(html(0).includes('data-action="add-or"') && !html(0).includes('disabled'));
    // adding one resets an Nth/count to "first", adds an empty alternative combo restricted to the first one's kind group
    page.run(`__act('add-or', 0)`);
    assert.deepEqual(page.run('state.def.nodes[0].or'), [null]);
    assert.equal(page.run('state.def.nodes[0].occ'), 'first');
    assert.ok(page.run('analyse(state.def).errors').some(e => e.includes('no event yet')), 'an unset alternative is refused');
    const withCombo = html(0);
    assert.ok(withCombo.includes('data-combo-action="node-or"') && withCombo.includes('data-kinds="phenotype,diagnosis"') && withCombo.includes('data-k="0"'));
    // no Nth or count option is offered on an "or" step
    const editor = page.run('conditionEditor(state.def.nodes[0], 0)');
    assert.ok(!/value="nth"|value="count"|value="nth_last"/.test(editor), editor);
    page.run(`__act('node-or', 0, {k: '0', value: 'febrile_seizure'})`);
    assert.deepEqual(page.run('state.def.nodes[0].or'), ['febrile_seizure']);
    assert.deepEqual(page.run('analyse(state.def).errors.filter(e => e.startsWith("Step A"))'), []);
    // the first concept keeps the "or" while its kind group stays, and loses it when the kind changes
    page.run(`__act('node-concept', 0, {value: 'seizure'})`);
    assert.deepEqual(page.run('state.def.nodes[0].or'), ['febrile_seizure']);
    page.run(`__act('node-concept', 0, {value: 'valproate'})`);
    assert.equal(page.run('state.def.nodes[0].or'), undefined);
    // a medicine step takes medicines and classes
    page.run(`__act('add-or', 0)`);
    assert.ok(html(0).includes('data-kinds="medication,drug_class"'));
    // removing the last alternative leaves a plain step
    page.run(`__act('remove-or', 0, {k: '0'})`);
    assert.equal(page.run('state.def.nodes[0].or'), undefined);
    assert.equal(page.run('hasOr(state.def.nodes[0])'), false);
    // the caps: the engine's 64 locally, and what /api/limits says hosted (8 a step, 16 in a request)
    assert.equal(page.run('alternativesLimit().perStep'), 64);
    assert.equal(page.run('alternativesLimit().total === Infinity'), true);
    page.run(`state.limits = {hosted: true, max_alternatives_per_step: 3, max_alternatives: 5}`);
    page.run(`state.def.nodes[0].or = ['levetiracetam']`);
    assert.ok(!html(0).includes('disabled'), 'two of three');
    page.run(`state.def.nodes[0].or = ['levetiracetam', 'carbamazepine']`);
    assert.ok(html(0).includes('disabled'), 'three of three');
    page.run(`state.def.nodes[0].or = ['levetiracetam']; state.def.nodes.push({id: 'D', concept: 'seizure', or: ['dravet', 'febrile_seizure'], occ: 'first'})`);
    assert.ok(html(0).includes('disabled'), 'five in the request is the cap');
    // analyse enforces the caps too, naming the numbers (a definition loaded or edited past the editor's button)
    const capErrors = () => page.run('analyse(state.def).errors.filter(e => e.includes("alternatives"))');
    assert.deepEqual(capErrors(), []);
    page.run(`state.def.nodes[3].or = ['dravet', 'febrile_seizure', 'status_epilepticus']`);
    assert.deepEqual(capErrors(), ['Step D lists 4 alternatives; this server allows at most 3 in a step.']);
    page.run(`state.def.nodes[3].or = ['dravet', 'febrile_seizure']; state.def.nodes[0].or = ['levetiracetam', 'carbamazepine']`);
    assert.deepEqual(capErrors(), ['The steps list 6 alternatives in all; this server allows at most 5 in a query.']);
    assert.match(page.run('STORE_REFUSAL.TOO_MANY_ALTERNATIVES()'), /at most 3 alternatives in a step and 5 in a query/);
    // hosted, but /api/limits unavailable (a served copy that cannot say): the hosted defaults, 8 and 16, not 64
    page.run(`state.limits = null; state.limitsFailed = true`);
    assert.deepEqual(page.run('alternativesLimit()'), {perStep: 8, total: 16});
    assert.deepEqual(capErrors(), []);
    // real concepts of each kind group, so only the caps speak
    page.run(`var __occ = Object.keys(state.concepts).filter(c => conceptKind(c) === 'occurrence'), __med = Object.keys(state.concepts).filter(c => conceptKind(c) === 'medicine')`);
    assert.ok(page.run('__occ.length >= 20 && __med.length >= 10'));
    const setSteps = (...sizes) => page.run(`state.def.nodes = ${JSON.stringify(sizes)}.map((k, i) => ({id: 'S' + i, concept: __occ[0], or: __occ.slice(1, k), occ: 'first'})); state.def.edges = [];`);
    setSteps(9);
    assert.deepEqual(capErrors(), ['Step S0 lists 9 alternatives; this server allows at most 8 in a step.']);
    setSteps(8, 8);
    assert.deepEqual(capErrors(), [], 'sixteen in all is the cap');
    setSteps(8, 8, 2);
    assert.deepEqual(capErrors(), ['The steps list 18 alternatives in all; this server allows at most 16 in a query.']);
    assert.match(page.run('STORE_REFUSAL.TOO_MANY_ALTERNATIVES()'), /at most 8 alternatives in a step and 16 in a query/);
    // a served copy that answers /api/limits as not hosted keeps the engine's 64
    page.run(`state.limitsFailed = false`);
    assert.equal(page.run('alternativesLimit().perStep'), 64);
  } finally {
    page.run('state.limits = null; state.limitsFailed = false; run = __run; render = __render;');
  }
});

console.log(`test_query_surface.cjs: ${passed} checks passed (column BR of docs/query-surface.md)`);
