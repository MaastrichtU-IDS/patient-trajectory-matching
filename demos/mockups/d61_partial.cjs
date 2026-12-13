/* D61: the page's partial-match view, driven from a canned answer.

   The page's code (trajectory/app.js: applyPartial, partialLabel, noPartNote, groupOf, sortResults, stepCountText, the group's
   row and filter button, the inspector's table) is loaded into a node:vm context with the cohort of the page's own tests and
   a stub DOM, as test_store_parity.cjs does; this file builds canned store answers and drives those functions. Nothing here
   reaches a server; test_d61_partial.cjs holds the checks.

     (library) pageContext, defOf, canned, result, partialOf, answerOf, setResults, elements, renderList: used by
     test_d61_partial.cjs.

   Synthetic data only (the generator's patient ids). */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const here = __dirname;
const COHORT = path.join(here, 'data/synthetic-paediatric-rare.json');
const FETCH_LOG = [];

/* A context holding core.js, app.js (without its `main()` call) and the translator, with the cohort loaded and the store
   chosen, over a DOM whose elements keep what the page writes to them (`elements`). `fetch` is the test's: `script(body)`
   returns [status, value] for one POST. */
function pageContext({script} = {}) {
  const elements = {};
  const element = sel => elements[sel] || (elements[sel] = {innerHTML: '', hidden: false, clientWidth: 600, textContent: '', dataset: {},
    setAttribute() {}, classList: {add() {}, remove() {}, toggle() {}}, addEventListener() {}, querySelectorAll: () => []});
  const document = {addEventListener() {}, querySelector: element, querySelectorAll: () => []};
  const fetch = async (url, init) => {
    const body = JSON.parse(init.body);
    FETCH_LOG.push(body);
    const [status, value] = script(body);
    return {ok: status === 200, status, json: async () => value};
  };
  const context = vm.createContext({document, addEventListener() {}, console, structuredClone, fetch, DATA: fs.readFileSync(COHORT, 'utf8')});
  const page = fs.readFileSync(path.join(here, 'trajectory/app.js'), 'utf8').replace(/\nmain\(\);\s*$/, '\n');
  const translator = fs.readFileSync(path.join(here, 'trajectory/store_request.js'), 'utf8');
  vm.runInContext(fs.readFileSync(path.join(here, 'shared/core.js'), 'utf8') + '\n' + page + '\n' + translator + `
    state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
    for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
    for (const p of state.data.patients) state.patients.set(p.patient_id, p);
    state.freeText = 'present'; state.matcher = 'store'; state.store = {available: true};
  `, context);
  return {context, elements, fetchLog: FETCH_LOG, // plain data comes back as this realm's objects (assert compares prototypes)
          run: code => { const v = vm.runInContext(code, context); return v !== null && typeof v === 'object' ? JSON.parse(JSON.stringify(v)) : v; }};
}

// The sequence template (A, then B, then C; edge:0 is A to B, edge:1 is B to C) with the default window.
function useSequence(page) {
  page.run(`state.def = {...defaultDef(), nodes: clone(TEMPLATES.sequence.nodes), edges: clone(TEMPLATES.sequence.edges)};
            state.analysis = analyse(state.def); state.selected = null; state.filter = new Set(DEFAULT_FILTER);`);
}

const NC = reason => ({reason, ...(reason === 'ADMISSION_EXCLUDED_RECORDS' ? {excluded_steps: ['C']} : {uncovered_steps: ['C']})});
/* A store partial (the served `partial` object) with the fields the page reads; `over` replaces any of them. */
function partialOf(over = {}) {
  const base = {rule: 'induced_subpattern_v1', n: 3, k: 2, complete: true, class: 'part', anchor: [],
    steps: {A: 'found', B: 'found', C: 'absent'}, not_comparable: {},
    largest: {steps: ['A', 'B'], certainty: 'exact', binding: {}}, relations: {'edge:0': 'holds'}, stopped: false, period: 'found'};
  return {...base, ...over};
}
// A page result as fromStore makes it, enough for grouping: a store status, a window, the patient's id.
const result = (pid, status, over = {}) => ({pid, win: {start: 0, end: 400}, backend: 'store', store: {status}, status, truncated: false, ...over});
function answerOf(partials, over = {}) {
  return {context_id: 'ctx-1', partial_rule: 'induced_subpattern_v1', partial_counts: {part: 0, nothing: 0, nothing_not_comparable: 0, undecided: 0, stopped: 0},
    partial_requests: 7, partial_ms: 40, partial_steps: ['A', 'B', 'C'], partial_anchor: [],
    step_counts: {A: 21, B: 9, C: 4}, step_counts_undecided: {A: 0, B: 0, C: 0}, step_counts_complete: true, anchor_counts: {}, anchor_counts_undecided: {},
    results: Object.entries(partials).map(([pid, partial]) => ({patient_id: pid, status: 'none', ...(partial ? {partial} : {})})), ...over};
}
function setResults(page, results) {
  page.context.__r = results;
  page.run('state.results = __r; state.pending = false; state.storeMeta = {snapshot: "0".repeat(64), context: "ctx-1", store: "store", ms: 5, index: false, point: null};');
}
// The list the page draws: the rows' patient ids in order, and the summary's html.
function renderList(page) {
  page.run('renderMatches()');
  const rows = [...page.elements['#list'].innerHTML.matchAll(/data-pid="([^"]+)"/g)].map(m => m[1]);
  return {rows, html: page.elements['#list'].innerHTML, summary: page.elements['#summary'].innerHTML};
}
const rowHtml = (list, pid) => {
  const parts = list.html.split('<div class="cand');
  return parts.find(p => p.includes(`data-pid="${pid}"`)) || '';
};

module.exports = {pageContext, useSequence, partialOf, result, answerOf, setResults, renderList, rowHtml, NC, COHORT};
