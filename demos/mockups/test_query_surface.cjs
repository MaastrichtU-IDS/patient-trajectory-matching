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
     from a step that is not a medicine; no step lists alternatives yet, W4);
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
const VERDICT = /^(A↑|A|S|D|NC|NO|—|F[1-9]|R:[A-Z][A-Z0-9_]*)(?:@([a-z0-9.-]+))?$/;

/* {`row|case`: verdict} of column BR, from the grid between the doc's markers (case '' for a cell's first verdict). */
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
      out[`${parts[0]}|${m[2] || ''}`] = m[1];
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
  'Q6|': {on: def([seizure('first'), asm], [after('A', 'B', 7, 'day')]),
          off: {d: def([seizure('first'), asm], [after('A', 'B', 7, 'day')]), drop: ['edge:']}},
  'Q8|': {on: def([seizure(), weight('above', 20)], [after('A', 'M')]), off: {d: def([seizure(), weight('above', 0)], [after('A', 'M')])}},
  'Q9|': {on: def([seizure(), weight('above', 20)], [after('A', 'M')]),
          off: {d: def([seizure(), weight('above', 20)], [after('A', 'M')]), drop: ['node:M']}},
  'Q10|': {on: def([seizure('nth', {n: 3}), scb], [after('A', 'B')]), off: {d: def([seizure(), scb], [after('A', 'B')])}},
  'Q11|': {on: def([seizure('count', {n: 3, within: {amount: 1, unit: 'month'}}), scb], [after('A', 'B')]),
           off: {d: def([seizure(), scb], [after('A', 'B')])}},
  'Q12|': {on: def([seizure('count', {n: 5, within: 'period'}), scb], [after('A', 'B')]), off: {d: def([seizure(), scb], [after('A', 'B')])}},
  'Q13|': {on: def([seizure('count', {n: 4, within: 'period'}), scb], [after('A', 'B')]),
           off: {d: def([seizure('count', {n: 4, within: 'period'}), scb], [after('A', 'B')]), drop: ['count:']}},
  'Q14|': {on: def([asm, freq('rise', 2)], [after('B', 'M')]), off: {d: def([asm, freq('above', 0)], [after('B', 'M')])}},
  'Q15|': {on: def([asm, freq('rise', 3)], [after('B', 'M')]), off: {d: def([asm, freq('rise', 3)], [after('B', 'M')]), drop: ['node:M']}},
  'Q16|': {on: def([seizure('first'), {id: 'G', concept: 'gene:SCN1A'}], [after('A', 'G', 5, 'year')]), off: {d: def([seizure('first')])}},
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
  assert.deepEqual(by('NO'), ['Q22|', 'Q4|from-non-medicine', 'Q8|eq-gt-lt']);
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

test('Q22| NO: the editor offers no step alternatives yet (roadmap W4 adds the "or" control in P6)', () => {
  assert.equal(page.run('typeof stepConcepts'), 'undefined');
  assert.ok(!/\bn\.or\b/.test(fs.readFileSync(path.join(here, 'trajectory/app.js'), 'utf8')));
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

console.log(`test_query_surface.cjs: ${passed} checks passed (column BR of docs/query-surface.md)`);
