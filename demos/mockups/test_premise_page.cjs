/* E5b: the page's opt-in "assume complete coding" (trajectory/premise.js), against the page's own files in a node:vm context.

   - Every global of app.js and store_request.js that premise.js wraps exists and is a function.
   - Off is the page's own: with premise.js loaded and the control off, the translator writes byte-identical requests for the
     568 census definitions under the page's three settings, and the list, summary and inspector render the same strings.
   - On adds only the field `mention_premise: coding_completeness_v1`, and only under "findings stated in clinical notes"
     (`present`); the control starts off, is not persisted, goes back off whenever the evidence option changes, and is shown only
     under `present` when the store offers it.
   - The labels: the chip suffix and tooltip, the inspector, and the banner's first sentence appear for qualified results only,
     including a result whose only difference is a narrowed window and an excluded one; the fallback texts; the exact wording.
   - premise.js reads no environment, URL or storage key.
   Run after demos/mockups/synthetic/generate.py. Synthetic data only. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const here = __dirname;
const read = rel => fs.readFileSync(path.join(here, rel), 'utf8');
const cohortText = read('data/synthetic-paediatric-rare.json');

const WORDING = {
  label: 'Assume complete coding: date a stated finding from the one coded episode it can refer to',
  hint: 'Off by default. When a letter states a finding such as a seizure, and the patient has exactly one coded episode of that finding up to the letter\'s date, this takes the letter to mean that episode and takes the finding to have happened no earlier than it. That is right only if every episode of the finding was coded: an episode a letter describes but no record holds would be given the wrong time, and results marked "assumes complete coding" may then be wrong. Unmarked results hold either way.',
  suffix: '· assumes complete coding',
  fallback: 'The assumption of complete coding was not applied to this answer.',
};
const decode = html => html.replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&');

function pageContext({withPremise, fetchImpl}) {
  const elements = {};
  const el = sel => (elements[sel] ||= {innerHTML: '', hidden: false, textContent: '', clientWidth: 0, style: {}, dataset: {},
                                         addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }});
  const stub = {addEventListener() {}, querySelector: el, querySelectorAll() { return []; }};
  const context = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, performance, DATA: cohortText,
                                    fetch: fetchImpl || (async () => { throw new Error('no network in this test'); }),
                                    POST: () => { throw new Error('the page engine is not called'); }, setTimeout, clearTimeout, innerWidth: 1200, innerHeight: 800});
  const app = read('trajectory/app.js').replace(/\nmain\(\);\s*$/, '\n');
  vm.runInContext(read('shared/core.js') + '\n' + app + '\n' + read('trajectory/store_request.js') + `
    state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
    for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
    for (const p of state.data.patients) state.patients.set(p.patient_id, p);
    state.freeText = 'present';
    state.def = defaultDef();
    var pageWindow = defaultDef().window;
    var shape = t => ({scope: 'from_start', window: clone(pageWindow), nodes: clone(t.nodes), edges: clone(t.edges)});
    var TEMPLATE_DEFS = {'sequence': shape(TEMPLATES.sequence), 'tree': shape(TEMPLATES.tree), 'graph': shape(TEMPLATES.graph),
                         'event frequency': shape(TEMPLATES.frequency), 'blank': shape(BLANK)};
    var CONTINUITY_DEFS = {'tree without its gene step': withoutNodes(shape(TEMPLATES.tree), new Set(['B'])),
                           'graph without its gene step': withoutNodes(shape(TEMPLATES.graph), new Set(['E']))};
    var translateOne = (def, freeText) => {
      const before = state.freeText;
      state.freeText = freeText;
      try { return storeRequest({...defaultDef(), ...def}, freeText, [...state.patients.keys()], {}); }
      catch (e) { if (e instanceof StoreRefusal) return {refused: e.code}; throw e; }
      finally { state.freeText = before; }
    };
  `, context);
  vm.runInContext(read('option_sweep.js'), context);
  if (withPremise) vm.runInContext(read('trajectory/premise.js'), context);
  return {context, elements, el, run: code => vm.runInContext(code, context),
          json: code => JSON.parse(vm.runInContext(`JSON.stringify(${code})`, context))};
}

const definitions = ctx => ({...ctx.json('TEMPLATE_DEFS'), ...ctx.json('CONTINUITY_DEFS'),
                             ...Object.fromEntries(ctx.json('optionSweepDefinitions()').map(({name, def}) => ['sweep: ' + name, def]))});
const requestsOf = (ctx, defs) => Object.entries(defs).flatMap(([name, def]) => ['off', 'present', 'possible'].map(setting =>
  [`${name} | ${setting}`, ctx.json(`translateOne(${JSON.stringify(def)}, ${JSON.stringify(setting)})`)]));

const plain = pageContext({withPremise: false});
const layered = pageContext({withPremise: true});
const tests = [];
const test = (name, fn) => tests.push([name, fn]);

test('every wrapped name exists and is a function, and the layer defines only its own state', () => {
  const names = ['storeRequest', 'postStore', 'fromStore', 'handle', 'renderTrajectory', 'renderMatches', 'renderDetail', 'storeDetail',
                 'backendBanner', 'chip', 'run', 'render'];
  for (const n of names) {
    assert.equal(plain.run(`typeof ${n}`), 'function', n);
    assert.equal(layered.run(`typeof ${n}`), 'function', n);
  }
  assert.equal(layered.run('premiseOptIn.on'), false);
  assert.equal(layered.run('premiseOptIn.premise'), 'coding_completeness_v1');
  assert.equal(layered.run('premiseOptIn.field'), 'mention_premise');
  assert.equal(plain.run('typeof premiseOptIn'), 'undefined');
  for (const [key, value] of Object.entries(WORDING)) assert.equal(layered.run(`premiseOptIn.${{fallback: 'notApplied'}[key] || key}`), value, key);
  for (const n of ['STATUS', 'STORE_STATUS', 'statusLabel', 'esc']) assert.ok(layered.run(`typeof ${n}`) !== 'undefined', n);
});

test('off: every census request is byte-identical with the layer loaded (568 definitions x 3 settings)', () => {
  const defs = definitions(plain);
  assert.equal(Object.keys(defs).length, 568);
  const a = requestsOf(plain, defs), b = requestsOf(layered, definitions(layered));
  assert.equal(a.length, 568 * 3);
  assert.equal(JSON.stringify(b), JSON.stringify(a));
  assert.ok(a.some(([, q]) => q.query), 'some requests are written');
  assert.ok(b.every(([, q]) => !('mention_premise' in q)));
});

test('on: only the field is added, and only under "present"', () => {
  const defs = definitions(layered), base = requestsOf(plain, definitions(plain));
  layered.run('premiseOptIn.on = true');
  try {
    const on = requestsOf(layered, defs);
    let withField = 0;
    for (let i = 0; i < base.length; i++) {
      const [name, q0] = base[i], [, q1] = on[i];
      if (name.endsWith('| present') && q0.query) {
        assert.equal(q1.mention_premise, 'coding_completeness_v1', name);
        const {mention_premise, ...rest} = q1;
        assert.equal(JSON.stringify(rest), JSON.stringify(q0), name);
        withField++;
      } else assert.equal(JSON.stringify(q1), JSON.stringify(q0), name);   // coded only, refused ("possible") and the rest: unchanged
    }
    assert.ok(withField > 100, `${withField} requests carry the field`);
  } finally { layered.run('premiseOptIn.on = false'); }
});

test('the control starts off, is not persisted, and goes back off when the evidence option changes', () => {
  const ctx = pageContext({withPremise: true});
  assert.equal(ctx.run('premiseOptIn.on'), false);
  ctx.run('state.store = {available: true, mention_premise: {available: true}}');   // matcher stays 'browser': nothing is sent
  ctx.run("handle('premise', {checked: true, dataset: {}})");
  assert.equal(ctx.run('premiseOptIn.on'), true);
  ctx.run("handle('freetext', {value: 'off', dataset: {}})");
  assert.equal(ctx.run('premiseOptIn.on'), false);
  assert.equal(ctx.run('state.freeText'), 'off');
  ctx.run("handle('premise', {checked: true, dataset: {}})");
  ctx.run("handle('freetext', {value: 'present', dataset: {}})");
  assert.equal(ctx.run('premiseOptIn.on'), false);
  const fresh = pageContext({withPremise: true});
  assert.equal(fresh.run('premiseOptIn.on'), false);                                // a new load is off
  const source = read('trajectory/premise.js');
  assert.ok(!/localStorage|sessionStorage|location\.|URLSearchParams|document\.cookie|process\.env|indexedDB/.test(source));
});

test('the control is shown only under "present", when the store offers it, with the exact wording', () => {
  const ctx = pageContext({withPremise: true});
  ctx.run('state.analysis = analyse(state.def)');
  const shown = () => { ctx.run('renderTrajectory()'); return ctx.el('#evidence-options').innerHTML; };
  assert.ok(!decode(shown()).includes(WORDING.label), 'no store: no control');
  ctx.run('state.store = {available: true, mention_premise: {available: false, error: "PREMISE_STORE_FAILED"}}');
  assert.ok(!decode(shown()).includes(WORDING.label), 'a failed premise build: no control');
  ctx.run('state.store = {available: true, mention_premise: {available: true}}');
  const html = decode(shown());
  assert.ok(html.includes(WORDING.label) && html.includes(WORDING.hint));
  assert.ok(!/premise-optin[^>]*>\s*<label><input type="checkbox"[^>]*checked/.test(html), 'unchecked');
  assert.ok(html.indexOf('freetext') < html.indexOf(WORDING.label), 'under the three evidence options');
  ctx.run("state.freeText = 'off'");
  assert.ok(!decode(shown()).includes(WORDING.label));
  ctx.run("state.freeText = 'present'");
  ctx.run('premiseOptIn.on = true');
  assert.ok(/<input type="checkbox" data-action="premise" checked>/.test(shown()));
});

// A store answer, as the server writes it (store_premise.annotate), for four patients of the page's cohort.
const pids = [...layered.json('[...state.patients.keys()]')].slice(0, 6);
const answerOf = (extra = {}, results = null) => ({
  snapshot_id: 'a'.repeat(64), context_id: 'c', conditions_profile: 'execution-store-conditions-1.2', store_profile: 'execution-store-1.0',
  elapsed_ms: 12, counts: {},
  results: results || [
    {patient_id: pids[0], status: 'exact', certainty: 'exact', premise: {name: 'coding_completeness_v1', without: {status: 'possible', certainty: 'possible'}, differs: ['status', 'binding']}},
    {patient_id: pids[1], status: 'exact', certainty: 'exact'},
    {patient_id: pids[2], status: 'possible', certainty: 'possible', premise: {name: 'coding_completeness_v1', without: {status: 'possible', certainty: 'possible'}, differs: ['window']}},
    {patient_id: pids[3], status: 'possible', certainty: 'possible'},
    {patient_id: pids[4], status: 'excluded', reason: 'NO_INDEX_WINDOW', premise: {name: 'coding_completeness_v1', without: {status: 'possible', certainty: 'possible'}, differs: ['status', 'window', 'index_reason']}},
  ],
  premise: {name: 'coding_completeness_v1', rule: 'phenotype_contained_v1', statement: 's', default_snapshot_id: 'd', results_relying: 3, results: 5}, ...extra,
});

async function storeRun(ctx, answers, {filter = ['exact', 'possible', 'excluded']} = {}) {
  const sent = [];
  ctx.context.fetch = async (url, options) => {
    const body = JSON.parse(options.body);
    sent.push(body);
    const next = answers.shift();
    return next.error ? {ok: false, status: 400, json: async () => ({error: next.error, by: 'server'})} : {ok: true, status: 200, json: async () => next};
  };
  ctx.run(`state.matcher = 'store'; state.store = {available: true, mention_premise: {available: true}};
           state.filter = new Set(${JSON.stringify(filter)}); state.def = defaultDef(); state.selected = null;`);
  ctx.run('run(); render()');
  for (let i = 0; i < 5; i++) await new Promise(r => setTimeout(r, 0));
  return sent;
}

test('on: the answer is labelled: banner sentence, chip suffix and tooltip on qualified rows only (window-only and excluded included)', async () => {
  const ctx = pageContext({withPremise: true});
  ctx.run('premiseOptIn.on = true');
  const sent = await storeRun(ctx, [answerOf()]);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].mention_premise, 'coding_completeness_v1');
  const summary = decode(ctx.el('#summary').innerHTML), list = decode(ctx.el('#list').innerHTML);
  assert.ok(summary.includes('Assumption in force: complete coding. 3 of 5 results depend on it and are marked "assumes complete coding"; the others hold without it.'));
  assert.ok(summary.indexOf('Assumption in force') < summary.indexOf('Answered by the execution store'), 'first sentence');
  assert.ok(!summary.includes('phenotype_contained'), 'no internal rule name');
  assert.ok(!list.includes('phenotype_contained') && !summary.includes('coding_completeness_v1'));
  const rows = Object.fromEntries(list.split('<div class="cand').slice(1).map(h => [h.match(/data-pid="([^"]+)"/)[1], h]));
  const chipOf = h => h.match(/<span[^>]*class="status [^>]*>[^<]*<\/span>/)[0];
  assert.match(chipOf(rows[pids[0]]), /■ Exact match · assumes complete coding<\/span>/);
  assert.ok(chipOf(rows[pids[0]]).includes("data-tip=\"Without this assumption the store's answer is: Possible · times uncertain\""));
  assert.equal(chipOf(rows[pids[1]]), '<span class="status exact">■ Exact match</span>');
  assert.match(chipOf(rows[pids[2]]), /◧ Possible · times uncertain · assumes complete coding<\/span>/);   // only the window narrowed
  assert.ok(chipOf(rows[pids[2]]).includes("store's answer is: Possible · times uncertain. With it, the patient's search window is narrower; the answer itself is the same.\""));
  assert.equal(chipOf(rows[pids[3]]), '<span class="status possible">◧ Possible · times uncertain</span>');
  assert.match(chipOf(rows[pids[4]]), /– No index period · assumes complete coding<\/span>/);              // excluded because of it
  assert.equal((list.match(/assumes complete coding/g) || []).length, 3);
  assert.equal(list.split('<div class="cand').length - 1, 5);
  // The inspector: the chip, the tooltip's sentence and a note, for a qualified result only.
  ctx.run(`state.selected = ${JSON.stringify(pids[0])}; renderDetail()`);
  const detail = decode(ctx.el('#detail-body').innerHTML);
  assert.match(detail, /■ Exact match · assumes complete coding<\/span>/);
  assert.ok(detail.includes("Without this assumption the store's answer is: Possible · times uncertain"));
  ctx.run(`state.selected = ${JSON.stringify(pids[1])}; renderDetail()`);
  const other = decode(ctx.el('#detail-body').innerHTML);
  assert.ok(!other.includes('assumes complete coding') && !other.includes('Without this assumption'));
});

test('on: a window narrowed past every source says so in the tooltip, in words and without internal names', async () => {
  const ctx = pageContext({withPremise: true});
  ctx.run('premiseOptIn.on = true');
  const lost = [{patient_id: pids[0], status: 'not_comparable', reason: 'NO_SOURCE_COVERAGE',
                 premise: {name: 'coding_completeness_v1', without: {status: 'none', certainty: null, complete: true}, differs: ['complete', 'reason', 'status', 'window']}}];
  await storeRun(ctx, [answerOf({premise: {name: 'coding_completeness_v1', rule: 'r', statement: 's', default_snapshot_id: 'd', results_relying: 1, results: 1}}, lost)],
                 {filter: ['incomparable', 'none']});
  const list = decode(ctx.el('#list').innerHTML);
  assert.ok(list.includes("Without this assumption the store's answer is: No recorded match (complete). With it, the narrowed window falls where no source covers, so it is not comparable."), list.slice(0, 800));
  assert.ok(list.includes('assumes complete coding') && !list.includes('phenotype_contained') && !list.includes('coding_completeness_v1'));
});

test('off: with an unmarked answer the list, summary and inspector are the page\'s own strings', async () => {
  const unmarked = () => answerOf({premise: undefined}, answerOf().results.map(({premise, ...r}) => r));
  const a = pageContext({withPremise: false}), b = pageContext({withPremise: true});
  const sentA = await storeRun(a, [unmarked()]), sentB = await storeRun(b, [unmarked()]);
  assert.equal(JSON.stringify(sentA), JSON.stringify(sentB));
  assert.ok(!('mention_premise' in sentB[0]));
  for (const id of ['#summary', '#list']) assert.equal(b.el(id).innerHTML, a.el(id).innerHTML, id);
  assert.ok(!b.el('#summary').innerHTML.includes('Assumption in force'));
  for (const ctx of [a, b]) ctx.run(`state.selected = ${JSON.stringify(pids[0])}; renderDetail()`);
  assert.equal(b.el('#detail-body').innerHTML, a.el('#detail-body').innerHTML);
});

test('a store that cannot serve the opt-in is asked again without the field, and the banner says it was not applied', async () => {
  const ctx = pageContext({withPremise: true});
  ctx.run('premiseOptIn.on = true');
  const sent = await storeRun(ctx, [{error: 'MENTION_PREMISE_UNAVAILABLE'}, answerOf({premise: undefined}, answerOf().results.map(({premise, ...r}) => r))]);
  assert.equal(sent.length, 2);
  assert.equal(sent[0].mention_premise, 'coding_completeness_v1');
  assert.ok(!('mention_premise' in sent[1]));
  const summary = decode(ctx.el('#summary').innerHTML);
  assert.ok(summary.includes(WORDING.fallback));
  assert.ok(!summary.includes('Assumption in force'));
  assert.ok(!decode(ctx.el('#list').innerHTML).includes('assumes complete coding'));
  assert.ok(summary.includes('Answered by the execution store'), 'the default store answer is still shown');
});

test('any other refusal falls back as today, and the fallback banner adds that the assumption was not applied', async () => {
  const ctx = pageContext({withPremise: true});
  ctx.run('premiseOptIn.on = true');
  await storeRun(ctx, [{error: 'REQUEST_FIELDS'}]);
  const summary = decode(ctx.el('#summary').innerHTML);
  assert.ok(summary.includes('In-browser fallback: REQUEST_FIELDS'));
  assert.ok(summary.includes(WORDING.fallback));
  assert.ok(!decode(ctx.el('#list').innerHTML).includes('assumes complete coding'));
  const off = pageContext({withPremise: true});
  await storeRun(off, [{error: 'REQUEST_FIELDS'}]);
  assert.ok(!decode(off.el('#summary').innerHTML).includes(WORDING.fallback), 'not asked: nothing added');
});

(async () => {
  let failed = 0;
  for (const [name, fn] of tests) {
    try { await fn(); console.log('ok   ' + name); } catch (error) { failed++; console.log('FAIL ' + name + '\n' + (error.stack || error)); }
  }
  console.log(`${tests.length - failed} of ${tests.length} passed`);
  process.exit(failed ? 1 : 0);
})();
