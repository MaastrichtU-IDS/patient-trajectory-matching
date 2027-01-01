/* W6 (plan v3 S7, N3): every JavaScript site of the page tree that compares or writes a relation's kind is a reviewed site. The
   scanner (re-check N3's `js_kind_sites.cjs`, its patterns unchanged) finds each line under demos/mockups that tests a relation's
   kind (`.rel`, `.kind`, `rel:`/`kind:`, destructured, in ===/!==/==/!=, ternary, switch/case, includes/indexOf or a dispatch
   table) against 'after', 'during' or 'absent'. Each site is pinned below by its file and its text (line numbers excluded), with
   its class:
     names-absent        the line names 'absent' itself
     writer              builds a relation of a fixed kind (no branch)
     after-only          acts only when the kind is 'after' (any other kind, an absence included, is left alone)
     during-only         acts only when the kind is 'during'
     binary              two ways, 'after' or else 'during' (or the reverse): a third kind falls into one of them (sound only
                         while the page has no third kind)
     guarded             a binary site an absence never reaches: reviewed, the guard named in the pin's fourth field
     fixture             a generator, census or test file (it builds requests; no page behaviour)
   The test fails when a site is new or changed (not in the pin: classify it), when a pinned site is gone (re-pin), and, once the
   page's matcher names 'absent' (trajectory/app.js holds an absent branch), when a page site is still `binary`.

     node demos/mockups/test_relation_kinds.cjs            (the test)
     node demos/mockups/test_relation_kinds.cjs --list     (the scanned sites, for re-pinning)
*/
const assert = require('node:assert');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = __dirname;
const LIT = /(['"`])(after|during|absent)\1/;
const KEYED = [
  /\b(rel|kind)\s*(===|!==|==|!=)\s*['"`](after|during|absent)['"`]/,
  /['"`](after|during|absent)['"`]\s*(===|!==|==|!=)\s*[\w.\]\[]*\b(rel|kind)\b/,
  /\bcase\s+['"`](after|during|absent)['"`]\s*:/,
  /\[[^\]]*['"`](after|during|absent)['"`][^\]]*\]\s*\.\s*(includes|indexOf)\s*\(\s*[\w.]*\b(rel|kind)\b/,
  /\b(rel|kind)\s*:\s*['"`](after|during|absent)['"`]/,
  /\{\s*(after|during|absent)\s*:|[,{]\s*['"`]?(after|during)['"`]?\s*:\s*[^,}]*\b(rel|kind)\b/,
];
const CLASSES = ['names-absent', 'writer', 'after-only', 'during-only', 'binary', 'guarded', 'fixture'];
const PAGE = /^(trajectory|store-query|shared)\//;

function scan() {
  const files = [];
  (function walk(d) {
    for (const e of fs.readdirSync(d, {withFileTypes: true})) {
      if (e.name === 'node_modules' || e.name.startsWith('.')) continue;
      const p = path.join(d, e.name);
      if (e.isDirectory()) walk(p);
      else if (/\.(c|m)?js$/.test(e.name) && p !== __filename) files.push(p);     // not this file (its pin quotes every site)
    }
  })(ROOT);
  const out = [];
  for (const f of files.sort()) {
    fs.readFileSync(f, 'utf8').split('\n').forEach(t => {
      if (LIT.test(t) && KEYED.some(r => r.test(t))) out.push({file: path.relative(ROOT, f).split(path.sep).join('/'), text: t.trim()});
    });
  }
  return out;
}

const digest = sites => crypto.createHash('sha256').update(sites.map(s => `${s.file}: ${s.text}`).join('\n')).digest('hex');

// The reviewed sites: [file, text, class, guard?]. Pinned on W6's merge base (a256d16) with W6's own generators; re-pinned at the
// rebase onto the page commit, each changed or new site classified by review.
const PIN = [
  ["absence_sweep.js", "`state`). The page model (W6 plan 2.8): an edge `rel: 'absent'` with `concept` (and W4's list in `or`), `from`, `to` (a step or", "names-absent"],
  ["absence_sweep.js", "const absenceEdge = (from, to, x, extra = {}) => ({from, to, rel: 'absent', ...(Array.isArray(x) ? {concept: x[0], or: x.slice(1)} : {concept: x}), ...extra});", "names-absent"],
  ["absence_sweep.js", "const day = (from, to, min, max) => ({from, to, rel: 'after', unit: 'day', ...(min === null ? {} : {min}), ...(max === null ? {} : {max})});", "fixture"],
  ["absence_sweep.js", "edges: [{from: 'A', to: 'B', rel: 'after', min: 90, unit: 'day', fromPoint: 'end'}, absenceEdge('A', 'B', 'seizure', {fromPoint: 'end'})]}});", "fixture"],
  ["absence_sweep.js", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, unit: 'day', fromPoint: 'end'}, absenceEdge('A', 'B', 'seizure')]}});", "fixture"],
  ["absence_sweep.js", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}, absenceEdge('A', 'B', x)]}});", "fixture"],
  ["absence_sweep.js", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, unit: 'day', fromPoint: 'end'}, absenceEdge('A', 'B', x, {fromPoint: 'end'})]}});", "fixture"],
  ["absence_sweep.js", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, unit: 'day', toPoint: 'end'}, absenceEdge('A', 'B', x, {toPoint: 'end'})]}});", "fixture"],
  ["absence_sweep.js", "const order = {from: 'A', to: 'B', rel: 'after', min: 0, unit: 'day'};", "fixture"],
  ["absence_sweep.js", "[{from: 'A', to: 'C', rel: 'after', min: 0, unit: 'day'}, absenceEdge('A', 'C', 'status_epilepticus')]),", "fixture"],
  ["absence_sweep.js", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}, absenceEdge(from, to, x)]}]);", "fixture"],
  ["alternatives_sweep.js", "'then a febrile seizure within 12 months': () => ({nodes: [{id: 'B', concept: 'febrile_seizure', occ: 'any'}], edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}]}),", "fixture"],
  ["alternatives_sweep.js", "'and a seizure while taking it, or 30 days after': () => ({nodes: [{id: 'B', concept: 'seizure', occ: 'any'}], edges: [{from: 'A', to: 'B', rel: 'during', grace: 30, unit: 'day'}]}),", "fixture"],
  ["alternatives_sweep.js", "'within 6 months of the period start': () => ({nodes: [], edges: [{from: 'START', to: 'A', rel: 'after', min: 0, max: 6, unit: 'month'}]}),", "fixture"],
  ["alternatives_sweep.js", "'within a year either side of the period end': () => ({nodes: [], edges: [{from: 'END', to: 'A', rel: 'after', min: -12, max: 12, unit: 'month'}]}),", "fixture"],
  ["alternatives_sweep.js", "'after the first blocker, within 60 days': () => ({nodes: [{id: 'B', concept: 'sodium_channel_blocker', occ: 'first'}], edges: [{from: 'B', to: 'A', rel: 'after', min: 0, max: 60, unit: 'day'}]}),", "fixture"],
  ["alternatives_sweep.js", "edges: [{from: 'A', to: 'B', rel: 'after', min: -12, max: 36, unit: 'month'}]});", "fixture"],
  ["alternatives_sweep.js", "if (i) edges.push(rel === 'during' && isMedicine === false", "fixture"],
  ["alternatives_sweep.js", "? {from: 'ABCDEF'[i - 1], to: 'ABCDEF'[i], rel: 'during', grace: 30, unit: 'day'}", "fixture"],
  ["alternatives_sweep.js", ": {from: 'ABCDEF'[i - 1], to: 'ABCDEF'[i], rel: 'after', min: 0, max: 24, unit: 'month'});", "fixture"],
  ["coded_default.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}]},", "fixture"],
  ["coded_default.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 60, unit: 'day'}]},", "fixture"],
  ["d52_anchor.cjs", "var CROSS_PROBES = {'alone': [], 'within 6 months of the period start': [{from: 'START', to: 'A', rel: 'after', min: 0, max: 6, unit: 'month'}],", "fixture"],
  ["d52_anchor.cjs", "'within a year either side of the period end': [{from: 'END', to: 'A', rel: 'after', min: -12, max: 12, unit: 'month'}]};", "fixture"],
  ["d52_anchor.cjs", "if (scope === 'from_start' || scope === 'within') relations.push({id: `index:scope:${n.id}`, kind: 'after', from: 'START', to: n.id, min: 0});", "fixture"],
  ["d52_anchor.cjs", "if (scope === 'within') relations.push({id: `index:scope-end:${n.id}`, kind: 'after', from: n.id, to: 'END', min: 0});", "fixture"],
  ["d52_anchor.cjs", "if (scope === 'after') relations.push({id: `index:scope-end:${n.id}`, kind: 'after', from: 'END', to: n.id, min: 0});", "fixture"],
  ["endpoint_sweep.js", "const from = def.edges.findIndex(e => e.from === id && e.rel === 'after');", "fixture"],
  ["endpoint_sweep.js", "const to = def.edges.findIndex(e => e.to === id && e.rel === 'after' && !isAnchor(e.from));", "fixture"],
  ["endpoint_sweep.js", "const e = tpl.edges.find(x => x.rel === 'after' && x[side] === id && !isAnchor(x.from));", "fixture"],
  ["endpoint_sweep.js", "edges.push({from: prev, to: id, rel: 'after', min: 0, unit: 'day'});", "fixture"],
  ["endpoint_sweep.js", "edges.push({from: prev, to: id, rel: 'after', max: 0, unit: 'day', fromPoint: 'end'});", "fixture"],
  ["endpoint_sweep.js", "edges.push({from: prev, to: id, rel: 'after', min: 0, max: 6, unit: 'month', fromPoint: 'end'});", "fixture"],
  ["endpoint_sweep.js", "edges.push({from: prev, to: id, rel: 'after', min: 0, max: 24, unit: 'month'});", "fixture"],
  ["endpoint_sweep.js", "const day = (from, to, min, max, fromPoint, toPoint) => ({from, to, rel: 'after', unit: 'day',", "fixture"],
  ["endpoint_sweep.js", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 0, unit: 'day', fromPoint: 'end'},", "fixture"],
  ["endpoint_sweep.js", "{from: 'B', to: 'C', rel: 'after', min: 0, max: 3, unit: 'month'}]};", "fixture"],
  ["endpoint_sweep.js", "[{from: 'A', to: 'B', rel: 'after', min: 0, unit: 'day', fromPoint: 'end'}]),", "fixture"],
  ["endpoint_sweep.js", "[{from: 'START', to: 'A', rel: 'after', min: 0, unit: 'day', fromPoint: 'end'}]),", "fixture"],
  ["endpoint_sweep.js", "[{from: 'A', to: 'B', rel: 'after', min: 0, unit: 'day', fromPoint: 'end'}]),", "fixture"],
  ["option_sweep.js", "'then a febrile seizure within 12 months': () => ({nodes: [{id: 'B', concept: 'febrile_seizure', occ: 'any'}], edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}]}),", "fixture"],
  ["option_sweep.js", "'then a febrile seizure at least a day later': () => ({nodes: [{id: 'B', concept: 'febrile_seizure', occ: 'any'}], edges: [{from: 'A', to: 'B', rel: 'after', min: 1, max: null, unit: 'day'}]}),", "fixture"],
  ["option_sweep.js", "'and a febrile seizure up to 2 years either side': () => ({nodes: [{id: 'B', concept: 'febrile_seizure', occ: 'any'}], edges: [{from: 'A', to: 'B', rel: 'after', min: -24, max: 24, unit: 'month'}]}),", "fixture"],
  ["option_sweep.js", "'and a seizure while taking it, or 30 days after': () => ({nodes: [{id: 'B', concept: 'seizure', occ: 'any'}], edges: [{from: 'A', to: 'B', rel: 'during', grace: 30, unit: 'day'}]}),", "fixture"],
  ["option_sweep.js", "'within 6 months of the period start': () => ({nodes: [], edges: [{from: 'START', to: 'A', rel: 'after', min: 0, max: 6, unit: 'month'}]}),", "fixture"],
  ["option_sweep.js", "'within a year either side of the period end': () => ({nodes: [], edges: [{from: 'END', to: 'A', rel: 'after', min: -12, max: 12, unit: 'month'}]}),", "fixture"],
  ["option_sweep.js", "'after the first blocker, within 60 days': () => ({nodes: [{id: 'B', concept: 'sodium_channel_blocker', occ: 'first'}], edges: [{from: 'B', to: 'A', rel: 'after', min: 0, max: 60, unit: 'day'}]}),", "fixture"],
  ["store-query/app.js", "relations: [{from: 'A', to: 'B', kind: 'after', min: '0', max: '6', unit: 'hour'}]}},", "writer"],
  ["store-query/app.js", "relations: [{from: 'A', to: 'B', kind: 'during', grace: '0', unit: 'hour'}]}},", "writer"],
  ["store-query/app.js", "relations: [{from: 'A', to: 'B', kind: 'after', min: '0', max: '4', unit: 'hour', extend: {on: true, value: '8', cost: '0.25'}}]}},", "writer"],
  ["store-query/app.js", "if (r.kind === 'during') return `${r.to} while ${r.from} is running${+r.grace ? ` or up to ${r.grace} ${r.unit}s after it stops` : ''}`;", "during-only"],
  ["store-query/app.js", "if (r.kind === 'after') {", "guarded", "store-query has no absent kind: its definitions come only from EXAMPLES and its editor's after/during select"],
  ["store-query/app.js", "if (r.kind === 'during') {", "during-only"],
  ["store-query/app.js", "const out = {kind: 'during', from: r.from, to: r.to, grace: amount(r.grace)};", "writer"],
  ["store-query/app.js", "const out = {kind: 'after', from: r.from, to: r.to};", "writer"],
  ["store-query/app.js", "return r.kind === 'during' ? `${r.from}→${r.to}: up to ${r.extend.value} ${r.unit}s after it stops` : `${r.from}→${r.to}: latest gap up to ${r.extend.value} ${r.unit}s`;", "guarded", "store-query has no absent kind: its definitions come only from EXAMPLES and its editor's after/during select"],
  ["store-query/app.js", "<td><select data-rel=\"${k}\" data-f=\"kind\" aria-label=\"Relation\"><option value=\"after\" ${r.kind === 'after' ? 'selected' : ''}>starts between … after</option><option value=\"during\" ${r.kind === 'during' ? 'selected' : ''}>happens while</option></select></td>", "guarded", "store-query has no absent kind: its definitions come only from EXAMPLES and its editor's after/during select"],
  ["store-query/app.js", "<td>${r.kind === 'after' ? `${num(r.min, k, 'min', 'Earliest gap')} – ${num(r.max, k, 'max', 'Latest gap', '∞')} ${units(r.unit, k)}`", "guarded", "store-query has no absent kind: its definitions come only from EXAMPLES and its editor's after/during select"],
  ["store-query/app.js", "<td><label><input type=\"checkbox\" data-rel=\"${k}\" data-f=\"extend.on\" ${r.extend.on ? 'checked' : ''} ${r.kind === 'after' && r.max === '' ? 'disabled' : ''}> ${r.kind === 'after' ? 'latest up to' : 'grace up to'}</label>", "guarded", "store-query has no absent kind: its definitions come only from EXAMPLES and its editor's after/during select"],
  ["store-query/app.js", "def.relations.push(normalise({steps: [], relations: [{from: def.steps[n - 2].id, to: def.steps[n - 1].id, kind: 'after', min: '0', max: '6', unit: 'hour'}]}).relations[0]);", "writer"],
  ["test_absence_page.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: rand() < 0.3 ? 15 : null, unit: 'day', ...(rand() < 0.4 ? {fromPoint: 'end'} : {})},", "fixture"],
  ["test_absence_page.cjs", "{from: 'A', to: 'B', rel: 'absent', concept: 'antiseizure', ...(rand() < 0.3 ? {fromPoint: 'end'} : {}), ...(rand() < 0.2 ? {toPoint: 'end'} : {})},", "fixture"],
  ["test_absence_page.cjs", "...(two ? [{from: 'B', to: 'C', rel: 'absent', concept: 'valproate'}] : []), ...(rand() < 0.15 ? [{from: 'START', to: 'END', rel: 'absent', concept: 'valproate'}] : [])]};", "fixture"],
  ["test_absence_page.cjs", "const none = (from, to, extra) => ({from, to, rel: 'absent', concept: 'antiseizure', ...extra});", "fixture"],
  ["test_absence_page.cjs", "const after = (from, to, extra) => ({from, to, rel: 'after', min: 0, max: '', unit: 'day', ...extra});", "fixture"],
  ["test_absence_page.cjs", "const after = {from: 'A', to: 'B', rel: 'after', min: 0, max: '', unit: 'day'};", "fixture"],
  ["test_absence_page.cjs", "return {forwards: count(mk([after, {from: 'A', to: 'B', rel: 'absent', concept: 'antiseizure'}])), backwards: count(mk([after, {from: 'B', to: 'A', rel: 'absent', concept: 'antiseizure'}]))};", "fixture"],
  ["test_absence_page.cjs", "const after = {from: 'A', to: 'B', rel: 'after', min: 0, max: '', unit: 'day'};", "fixture"],
  ["test_absence_page.cjs", "const on = statuses(mk([A, B], [after, {from: 'A', to: 'B', rel: 'absent', concept: x}])), off = statuses(mk([A, B], [after]));", "fixture"],
  ["test_absence_page.cjs", "assert.deepEqual(statuses(mk([A, B], [after, {from: 'A', to: 'B', rel: 'absent', concept: 'nusinersen'}])), statuses(mk([A, B], [after])));", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 24, unit: 'month'}, {from: 'B', to: 'C', rel: 'after', min: 0, max: 1, unit: 'day'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 1, max: 24, unit: 'month'}, {from: 'B', to: 'C', rel: 'after', min: 1, max: 24, unit: 'month'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 1, max: 24, unit: 'month'}, {from: 'B', to: 'C', rel: 'after', min: 1, max: 24, unit: 'month'}]},", "fixture"],
  ["test_engine_parity.cjs", "{id: 'B', concept: 'valproate', or: ['levetiracetam'], occ: 'first'}], edges: [{from: 'A', to: 'B', rel: 'after', min: -24, max: 36, unit: 'month'}]},", "fixture"],
  ["test_engine_parity.cjs", "{id: 'B', concept: 'sodium_channel_blocker', or: ['stiripentol'], occ: 'any'}], edges: [{from: 'B', to: 'A', rel: 'after', min: -12, max: 36, unit: 'month'}]},", "fixture"],
  ["test_engine_parity.cjs", "{id: 'B', concept: 'seizure', occ: 'any'}], edges: [{from: 'A', to: 'B', rel: 'during', grace: 30, unit: 'day'}]},", "fixture"],
  ["test_engine_parity.cjs", "'any of three, alone': {nodes: [{id: 'A', concept: 'status_epilepticus', or: ['febrile_seizure', 'dravet'], occ: 'any'}], edges: [{from: 'START', to: 'A', rel: 'after', min: 0, max: 24, unit: 'month'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 30, unit: 'day'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 12, unit: 'month'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', toPoint: 'end', min: 0, max: 36, unit: 'month'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', toPoint: 'end', min: 0, max: 24, unit: 'month'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 36, unit: 'month'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 36, unit: 'month'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'START', to: 'A', rel: 'after', min: 0, max: 18, unit: 'year'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', toPoint: 'start', min: 0, max: 0, unit: 'day'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', toPoint: 'start', min: 1, max: null, unit: 'day'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: -6, max: 24, unit: 'month'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 12, unit: 'month'}, {from: 'C', to: 'B', rel: 'during', grace: 30, unit: 'day'}]},", "fixture"],
  ["test_engine_parity.cjs", "var none = (from, to, concept, extra) => ({from, to, rel: 'absent', concept, ...extra});", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}, none('A', 'B', 'antiseizure')]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}, none('START', 'A', 'antiseizure'), none('A', 'B', 'antiseizure')]},", "fixture"],
  ["test_engine_parity.cjs", "'no seizure between any seizure and status epilepticus': {nodes: [seizure('A'), seizure('B')], edges: [{from: 'A', to: 'B', rel: 'after', min: 1, max: 60, unit: 'month'}, none('A', 'B', 'status_epilepticus')]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}, none('A', 'B', 'sodium_channel_blocker', {or: ['valproate']})]},", "fixture"],
  ["test_engine_parity.cjs", "'no valproate in the window': {nodes: [seizure('A')], edges: [{from: 'START', to: 'A', rel: 'after', min: 0, max: 36, unit: 'month'}, none('START', 'END', 'valproate')]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 24, unit: 'month'}, none('A', 'B', 'status_epilepticus', {fromPoint: 'end'})]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}, none('A', 'B', 'lamotrigine')]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 36, unit: 'month'}, none('A', 'B', 'phenytoin')]},", "fixture"],
  ["test_engine_parity.cjs", "const def = {...defaultDef(), ...clone(def0)}, twin = {...def, edges: def.edges.filter(e => e.rel !== 'absent')};", "fixture"],
  ["test_page_time.cjs", "const def = {window: W10, scope: 'any', nodes: [first, {id: 'D', concept: 'dravet', occ: 'any'}], edges: [{from: 'A', to: 'D', rel: 'after', min: 0, max: null, unit: 'day'}]};", "fixture"],
  ["test_page_time.cjs", "edges: [{from: 'A', to: 'D', rel: 'after', min: 0, max: null, unit: 'day'}]};", "fixture"],
  ["test_page_time.cjs", "edges: [{from: 'A', to: 'D', rel: 'after', min: 0, max: null, unit: 'day'}]};", "fixture"],
  ["test_page_time.cjs", "edges: [{from: 'S', to: 'D', rel: 'after', min: 0, max: 40, unit: 'day'}]};  // 50 days apart: 1.5 x 40 reaches it", "fixture"],
  ["test_page_time.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 1, max: 30, unit: 'day'}]};", "fixture"],
  ["test_query_surface.cjs", "const after = (from, to, max, unit = 'month', min = 0) => ({from, to, rel: 'after', min, max: max ?? '', unit});", "fixture"],
  ["test_query_surface.cjs", "'Q4|': {on: def([scb, seizure()], [{from: 'B', to: 'A', rel: 'during', grace: 0, unit: 'day'}]), off: {d: def([scb, seizure()])}},", "fixture"],
  ["test_query_surface.cjs", "'Q25|': {on: def([seizure('first'), {id: 'B', concept: 'status_epilepticus', occ: 'any'}], [after('A', 'B'), {from: 'A', to: 'B', rel: 'absent', concept: 'antiseizure'}]),", "fixture"],
  ["test_query_surface.cjs", "page.context.__def = def([seizure(), scb], [{from: 'A', to: 'B', rel: 'during', grace: 0, unit: 'day'}]);", "fixture"],
  ["test_query_surface.cjs", "page.context.__def = def([scb, seizure()], [{from: 'B', to: 'A', rel: 'during', grace: 0, unit: 'day'}]);", "fixture"],
  ["test_query_surface.cjs", "assert.ok(endErrors([cbz], [{from: 'START', to: 'A', rel: 'after', min: 0, max: 12, unit: 'month', fromPoint: 'end'}]).some(e => e.includes('has no stop')));", "fixture"],
  ["test_query_surface.cjs", "const absentEdge = (from, to, extra = {}) => ({from, to, rel: 'absent', concept: 'antiseizure', ...extra});", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}, {from: 'A', to: 'C', rel: 'after', min: 0, max: 18, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'during', grace: 30, unit: 'day'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: -24, max: 24, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 36, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'START', to: 'A', rel: 'after', min: 0, max: 6, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 1, max: 24, unit: 'month'}, {from: 'B', to: 'C', rel: 'after', min: 1, max: 24, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 60, unit: 'day'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: -12, max: 12, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: -24, max: 36, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 36, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'START', to: 'A', rel: 'after', min: 0, max: 6, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: -12, max: 36, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'during', grace: 30, unit: 'day'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 60, unit: 'day'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 30, unit: 'day'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 12, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', toPoint: 'end', min: 0, max: 36, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 36, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 36, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', toPoint: 'start', min: 0, max: 0, unit: 'day'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', toPoint: 'start', min: 1, max: null, unit: 'day'}]},", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: -6, max: 24, unit: 'month'}]},", "fixture"],
  ["test_store_parity.cjs", "var none = (from, to, concept, extra) => ({from, to, rel: 'absent', concept, ...extra});", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}, none('A', 'B', 'antiseizure')]};", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}, none('A', 'B', 'antiseizure')]};", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}, none('A', 'B', 'sodium_channel_blocker', {or: ['valproate']})]};", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 24, unit: 'month'}, none('A', 'B', 'status_epilepticus', {fromPoint: 'end'})]};", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'START', to: 'A', rel: 'after', min: 0, max: 36, unit: 'month'}, none('START', 'END', 'valproate')]};", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'during', grace: 0, unit: 'day'}]};", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'absent', concept: 'antiseizure'}]}, 'off'),", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'absent', concept: 'antiseizure'}]}, 'off'),", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'absent', concept: 'antiseizure'}]}, 'off'),", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'absent', concept: 'gene:SCN1A'}]}, 'off'),", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'absent', concept: 'weight'}]}, 'off'),", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'absent', concept: 'antiseizure'}]}, 'off'),", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'START', to: 'A', rel: 'absent', concept: 'antiseizure'}]}, 'off'),", "fixture"],
  ["test_store_parity.cjs", "edges: [{from: 'A', to: 'B', rel: 'absent', concept: 'antiseizure'}]}, 'off'),", "fixture"],
  ["test_store_parity.cjs", "nodes: [{id: 'A', concept: 'seizure', occ: 'first'}], edges: [{from: 'START', to: 'A', rel: 'absent', concept: 'antiseizure'}]}, 'off'),", "fixture"],
  ["test_store_parity.cjs", "[{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 30, unit: 'day'}]), 'off'),", "fixture"],
  ["test_store_parity.cjs", "[{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 30, unit: 'day'}]), 'off'),", "fixture"],
  ["test_store_parity.cjs", "[{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 30, unit: 'day'}]), 'off'),", "fixture"],
  ["test_store_parity.cjs", "[{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 30, unit: 'day'}]), 'off'),", "fixture"],
  ["test_store_parity.cjs", "stop: req([A, B], [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', min: 0, max: 30, unit: 'day'}]),", "fixture"],
  ["test_store_parity.cjs", "toStop: req([B, {...A, id: 'C'}], [{from: 'B', to: 'C', rel: 'after', toPoint: 'end', min: 0, max: 3, unit: 'month'}]),", "fixture"],
  ["test_store_parity.cjs", "meets: req([A, L], [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', toPoint: 'start', min: 0, max: 0, unit: 'day'}]),", "fixture"],
  ["test_store_parity.cjs", "notMeets: req([A, L], [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', toPoint: 'start', min: 0, max: 1, unit: 'day'}]),", "fixture"],
  ["test_store_parity.cjs", "startToStart: req([A, L], [{from: 'A', to: 'B', rel: 'after', min: 0, max: 0, unit: 'day'}]),", "fixture"],
  ["test_store_parity.cjs", "before: req([A, L], [{from: 'A', to: 'B', rel: 'after', fromPoint: 'end', toPoint: 'start', min: 1, max: null, unit: 'day'}]),", "fixture"],
  ["test_store_parity.cjs", "plain: req([A, B], [{from: 'A', to: 'B', rel: 'after', min: 0, max: 30, unit: 'day'}]),", "fixture"],
  ["test_store_parity.cjs", "/* W6: the translator writes an absence as `{kind: 'absent', from, to, concept, from_point?, to_point?}`, its concept a list only", "fixture"],
  ["test_store_parity.cjs", "const after = {from: 'A', to: 'B', rel: 'after', min: 0, max: 30, unit: 'day'};", "fixture"],
  ["test_store_parity.cjs", "plain: req([A, B], [after, {from: 'A', to: 'B', rel: 'absent', concept: 'antiseizure'}]),", "fixture"],
  ["test_store_parity.cjs", "list: req([A, B], [{from: 'A', to: 'B', rel: 'absent', concept: 'valproate', or: ['carbamazepine']}]),", "fixture"],
  ["test_store_parity.cjs", "twice: req([A, B], [{from: 'A', to: 'B', rel: 'absent', concept: 'valproate', or: ['valproate']}]),", "fixture"],
  ["test_store_parity.cjs", "stop: req([{id: 'A', concept: 'carbamazepine', occ: 'any'}, B], [{from: 'A', to: 'END', rel: 'absent', concept: 'seizure', fromPoint: 'end'}]),", "fixture"],
  ["test_store_parity.cjs", "anchors: req([A], [{from: 'START', to: 'END', rel: 'absent', concept: 'valproate'}]),", "fixture"],
  ["test_store_parity.cjs", "const nones = x => x.relations.filter(r => r.kind === 'absent');", "fixture"],
  ["test_store_parity.cjs", "assert.deepEqual(nones(W6_T.plain), [{id: 'edge:1', kind: 'absent', from: 'A', to: 'B', concept: 'antiseizure'}]);", "fixture"],
  ["test_store_parity.cjs", "assert.deepEqual(nones(W6_T.stop), [{id: 'edge:0', kind: 'absent', from: 'A', to: 'END', concept: 'seizure', from_point: 'end'}]);", "fixture"],
  ["test_store_parity.cjs", "assert.deepEqual(nones(W6_T.anchors), [{id: 'edge:0', kind: 'absent', from: 'START', to: 'END', concept: 'valproate'}]);", "fixture"],
  ["test_store_parity.cjs", "console.log('W6 translation: an absence is {kind: \"absent\", from, to, concept, from_point?, to_point?}; a list only with two distinct alternatives; none without one.');", "fixture"],
  ["trajectory/app.js", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}, {from: 'B', to: 'C', rel: 'after', min: 0, max: 60, unit: 'day'}],", "writer"],
  ["trajectory/app.js", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 2, unit: 'year'}, {from: 'A', to: 'C', rel: 'after', min: 0, max: 12, unit: 'month'},", "writer"],
  ["trajectory/app.js", "{from: 'C', to: 'D', rel: 'after', min: 0, max: 60, unit: 'day'}],", "writer"],
  ["trajectory/app.js", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 12, unit: 'month'}, {from: 'B', to: 'C', rel: 'during', grace: 30, unit: 'day'},", "writer"],
  ["trajectory/app.js", "{from: 'C', to: 'D', rel: 'after', min: 0, max: 18, unit: 'month'}, {from: 'E', to: 'D', rel: 'after', min: 0, max: 18, unit: 'month'}],", "writer"],
  ["trajectory/app.js", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 6, unit: 'month'}],", "writer"],
  ["trajectory/app.js", "...def.edges.filter(e => e.rel === 'after').flatMap(e => [edgePoint(e, 'from') === 'end' && !isAnchor(e.from) ? e.from : null, edgePoint(e, 'to') === 'end' ? e.to : null]),", "after-only"],
  ["trajectory/app.js", "/* W6: an absence, \"no X recorded between A and B\". An edge `{from, to, rel: 'absent', concept, or?, fromPoint?, toPoint?}`: `from`", "names-absent"],
  ["trajectory/app.js", "const isAbsent = e => e.rel === 'absent';", "names-absent"],
  ["trajectory/app.js", "const presetOf = e => e.rel !== 'after' || edgePoint(e, 'from') !== 'end' || edgePoint(e, 'to') !== 'start' ? e.rel", "after-only"],
  ["trajectory/app.js", "const isMeets = e => e.rel === 'after' && presetOf(e) === 'meets';", "after-only"],
  ["trajectory/app.js", "if (e.rel === 'during' && (isAnchor(e.from) || stepKind(byId[e.from] || {}) !== 'medicine')) errors.push(`${name}: \"while taking\" needs a medicine as its first step, because only a medicine has an end.`);", "during-only"],
  ["trajectory/app.js", "if (e.rel === 'after' && finite(e.max) && finite(e.min) && +e.max < +e.min) errors.push(`${name}: the latest gap is smaller than the earliest.`);", "after-only"],
  ["trajectory/app.js", "if (e.rel === 'after' || isAbsent(e)) for (const [id, side] of [[e.from, 'from'], [e.to, 'to']]) {", "names-absent"],
  ["trajectory/app.js", "if (e.rel === 'during') return `while taking ${e.from}${+e.grace ? ` (or within ${gapText(e, e.grace)} after it stops)` : ''}`;", "during-only"],
  ["trajectory/app.js", "parts.push(e.rel === 'during' ? `then, while taking ${id}, ${e.to} (${nodeText(byId[e.to])})`", "guarded", "walks `positive`, the edges with isAbsent filtered out"],
  ["trajectory/app.js", "if (e.rel === 'after') {", "guarded", "the forEach returns first on isAbsent(e) (an absence is no constraint)"],
  ["trajectory/app.js", "const forced = new Set(def.edges.filter(e => e.rel === 'after' && finite(e.min) && +e.min >= 0).map(e => [e.to, side(e, 'to'), e.from, side(e, 'from')].join('|')));", "after-only"],
  ["trajectory/app.js", "const within = e.rel === 'after' ? (finite(e.max) ? toDays(e.max, e.unit) : 365) : (Number.isFinite(p.fl) ? p.fl - p.e : 365) + toDays(+e.grace || 0, e.unit);", "guarded", "the edge filter keeps only !isAbsent(x)"],
  ["trajectory/app.js", "if (e.rel === 'after' && finite(e.max) && !(isMeets(e) && +e.max === 0)) out.push({key: `edge:${k}`, cost: 0.25, text: `${e.from}→${e.to} up to ${gapText(e, +(+e.max * 1.5).toFixed(1))}`});", "after-only"],
  ["trajectory/app.js", "if (e.rel === 'during') out.push({key: `edge:${k}`, cost: 0.25, text: `${e.from}→${e.to} up to 30 more days after stopping`});", "during-only"],
  ["trajectory/app.js", "? {id: `edge:${k}`, kind: 'absent', from: e.from, to: e.to, concept: `absent:${k}`,", "names-absent"],
  ["trajectory/app.js", ": e.rel === 'after'", "guarded", "engineRequest's isAbsent(e) branch comes first"],
  ["trajectory/app.js", "? {id: `edge:${k}`, kind: 'after', from: e.from, to: e.to,", "writer"],
  ["trajectory/app.js", ": {id: `edge:${k}`, kind: 'during', from: e.from, to: e.to, grace: toGrid(toDays(+e.grace || 0, e.unit))});", "writer"],
  ["trajectory/app.js", "return e.rel === 'after'", "guarded", "relaxOptions offers edge keys only for after or during edges"],
  ["trajectory/app.js", "const within = e.rel === 'after' ? (finite(e.max) ? toDays(e.max, e.unit) : 365) : (Number.isFinite(p.fl) ? p.fl - p.e : 365) + toDays(+e.grace || 0, e.unit);", "guarded", "the edge filter keeps only !isAbsent(x)"],
  ["trajectory/app.js", "<td>${sel(isAbsent(e) ? froms : ends, e.to, i, 'to')}${(e.rel === 'after' || isAbsent(e)) && hasStop(e.to) ? pointSelect(e, i, 'toPoint') : ''}</td>", "names-absent"],
  ["trajectory/app.js", "<td>${sel(froms, e.from, i, 'from')}${(e.rel === 'after' || isAbsent(e)) && hasStop(e.from) ? pointSelect(e, i, 'fromPoint') : ''}</td>", "names-absent"],
  ["trajectory/app.js", "<td>${isAbsent(e) ? absenceEditor(def, e, i) : e.rel === 'after' ? `<span class=\"inline\"><input type=\"number\" step=\"any\" value=\"${e.min ?? ''}\" data-action=\"edge-field\" data-i=\"${i}\" data-f=\"min\" aria-label=\"Earliest gap\">–<input type=\"number\" step=\"any\" value=\"${e.max ?? ''}\" placeholder=\"∞\" data-action=\"edge-field\" data-i=\"${i}\" data-f=\"max\" aria-label=\"Latest gap\">${unitSelect(e.unit || 'day', `data-action=\"edge-field\" data-i=\"${i}\" data-f=\"unit\"`)}</span>`", "names-absent"],
  ["trajectory/app.js", "const text = none ? `no ${absenceConcepts(e).map(c => c ? label(c).toLowerCase() : '…').join(' or ')}` : e.rel === 'during' ? `during${+e.grace ? ` +${e.grace} ${u}` : ''}` : `${finite(e.min) ? e.min : '−∞'}…${finite(e.max) ? e.max : '∞'} ${u}`;", "guarded", "none = isAbsent(e) is tested first"],
  ["trajectory/app.js", "out.push(`<path d=\"M${x1} ${y1}C${mx} ${y1} ${mx} ${y2} ${x2 - 2} ${y2}\" fill=\"none\" stroke=\"${none ? '#B42318' : e.rel === 'during' ? '#126B5D' : '#475569'}\" stroke-width=\"1.6\" ${none ? 'stroke-dasharray=\"2 3\"' : e.rel === 'during' ? 'stroke-dasharray=\"5 3\"' : ''} marker-end=\"url(#arrow)\"/>`,", "guarded", "none = isAbsent(e) is tested first"],
  ["trajectory/app.js", "def.edges.push({from: prev ? prev.id : 'START', to: last.id, rel: 'after', min: 0, max: 12, unit: 'month'});", "writer"],
  ["trajectory/app.js", "def.edges.push({from: prev ? prev.id : 'START', to: last.id, rel: 'absent', concept: 'antiseizure'});", "names-absent"],
  ["trajectory/app.js", "Object.assign(e, {rel: 'after'}, el.value === 'meets' ? MEETS : BEFORE);", "writer"],
  ["trajectory/app.js", "if (e.rel === 'absent') { e.concept = e.concept || 'antiseizure'; for (const k of ['min', 'max', 'grace', 'unit']) delete e[k]; }", "names-absent"],
  ["trajectory/app.js", "if (e.rel === 'during') { e.grace = e.grace ?? 0; delete e.fromPoint; delete e.toPoint; }", "during-only"],
  ["trajectory/app.js", "else if (e.rel === 'after') { e.min = e.min ?? 0; e.max = e.max ?? 12; e.unit = e.unit || 'day'; delete e.fromPoint; delete e.toPoint; }", "after-only"],
  ["trajectory/store_request.js", "const storeEndRead = def => new Set([...def.edges.filter(e => e.rel === 'after')", "after-only"],
  ["trajectory/store_request.js", "...def.edges.filter(e => e.rel === 'absent')", "names-absent"],
  ["trajectory/store_request.js", "/* W6: an absence is `{kind: 'absent', from, to, concept, from_point?, to_point?}`, its `concept` a list only when at least", "names-absent"],
  ["trajectory/store_request.js", "const storeAbsences = def => def.edges.flatMap((e, k) => e.rel === 'absent' ? [{e, k}] : []);", "names-absent"],
  ["trajectory/store_request.js", "if (derivedOcc(n) && kind !== 'measure' && def.edges.some(e => e.rel === 'during' && e.from === n.id))", "during-only"],
  ["trajectory/store_request.js", "for (const r of q.relations) if (r.kind === 'after' && r.from_point === 'end' && r.to_point === undefined && r.min === 0 && r.max === 0) r.max = SAME_DAY;", "after-only"],
  ["trajectory/store_request.js", "for (const r of q.relations) if (r.kind === 'absent') r.concept = storeAbsenceConcept(def.edges[+r.id.split(':')[1]]);", "names-absent"],
  ["trajectory/store_request.js", "const after = (id, from, to, min, max) => ({id, kind: 'after', from, to, ...(min !== undefined ? {min} : {}), ...(max !== undefined ? {max} : {})});", "writer"],
  ["w4_rule_requests.cjs", "if (i > 0) edges.push(during && i === 1 ? {from: 'A', to: 'B', rel: 'during', grace: 30, unit: 'day'}", "fixture"],
  ["w4_rule_requests.cjs", ": {from: 'ABCDE'[i - 1], to: 'ABCDE'[i], rel: 'after', min: 0, max: 24, unit: 'month'});", "fixture"],
  ["w4_rule_requests.cjs", "def.edges.push({from: 'D', to: 'F', rel: 'after', min: 0, max: 12, unit: 'month'});", "fixture"],
  ["w5_rule_requests.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 0, unit: 'day', fromPoint: 'end'}]}),", "fixture"],
  ["w5_rule_requests.cjs", "edges.push({from: prev, to: id, rel: 'after', min: 0, unit: 'day'});", "fixture"],
  ["w5_rule_requests.cjs", "edges.push({from: prev, to: id, rel: 'after', max: 0, unit: 'day', fromPoint: 'end'});", "fixture"],
  ["w5_rule_requests.cjs", "} else edges.push({from: prev, to: id, rel: 'after', min: 0, max: 24, unit: 'month'});", "fixture"],
  ["w6_cases.cjs", "edges: [{from: 'B', to: 'C', rel: 'after', min: 10}, {from: 'B', to: 'A', rel: 'after', min: 5, toPoint: 'end'},", "fixture"],
  ["w6_cases.cjs", "{from: 'B', to: 'C', rel: 'absent', recs: ['A']}],", "fixture"],
  ["w6_cases.cjs", "edges: [{from: 'P1', to: 'P2', rel: 'absent', recs: ['x']}, {from: 'P3', to: 'P4', rel: 'absent', recs: ['x']}],", "fixture"],
  ["w6_cases.cjs", "edges: [{from: 'A', to: 'END', rel: 'absent', fromPoint: 'end', recs: ['y']}],", "fixture"],
  ["w6_cases.cjs", "edges: [{from: 'P1', to: 'P2', rel: 'absent', recs: ['r1', 'r2', 'r3']}],", "fixture"],
  ["w6_cases.cjs", "edges: [{from: 'P1', to: 'P2', rel: 'absent', recs: ['r1']}],", "fixture"],
  ["w6_cases.cjs", "edges: [{from: 'P1', to: 'P2', rel: 'absent', recs: ['x', 'y']}],", "fixture"],
  ["w6_cases.cjs", "if (e.rel === 'absent') {", "fixture"],
  ["w6_cases.cjs", "relations.push({id: `edge:${k}`, kind: 'absent', from: e.from, to: e.to, concept: `absent:${k}`, ...pts});", "fixture"],
  ["w6_cases.cjs", "} else relations.push({id: `edge:${k}`, kind: 'after', from: e.from, to: e.to, min: grid(e.min), ...pts});", "fixture"],
  ["w6_requests.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, unit: 'day', fromPoint: 'end'}, absenceEdge('A', 'B', 'seizure')]}),", "fixture"],
  ["w6_requests.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 365, unit: 'day'}, {from: 'B', to: 'C', rel: 'after', min: 0, max: 365, unit: 'day'},", "fixture"],
  ["w6_requests.cjs", "edges: [{from: 'A', to: 'B', rel: 'after', min: 0, max: 365, unit: 'day'}, absenceEdge('A', 'B', x)]}));", "fixture"],
  ["w6_requests.cjs", "const within = (days, from, to) => ({from, to, rel: 'after', min: 0, max: days, unit: 'day'});", "fixture"],
  // W17 (the page commit): the negative step's refusals and its tests.
  ["test_engine_parity.cjs", "edges: [{from: 'N', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'N', rel: 'after', min: 0, max: 12, unit: 'month'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'N', to: 'B', rel: 'after', min: 0, max: 36, unit: 'month'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'N', to: 'B', rel: 'after', min: 0, max: null, unit: 'day'}]},", "fixture"],
  ["test_engine_parity.cjs", "edges: [{from: 'A', to: 'N', rel: 'during', grace: 0, unit: 'day'}]},", "fixture"],
  ["test_negatives_page.cjs", "['while taking from it', d([neg('N', 'valproate'), seiz], [{from: 'N', to: 'P', rel: 'during', grace: 0, unit: 'day'}]), 'NEGATIVE_STEP_HAS_NO_END', true],", "fixture"],
  ["test_negatives_page.cjs", "['its stop', d([neg('N', 'valproate'), seiz], [{from: 'N', to: 'P', rel: 'after', fromPoint: 'end', min: 0, unit: 'day'}]), 'NEGATIVE_STEP_HAS_NO_END', true],", "fixture"],
  ["test_negatives_page.cjs", "['a positive gene step beside it (the gene bracket)', d([neg('N', 'gene:SCN1A'), {id: 'P', concept: 'gene:SCN1A'}], [{from: 'N', to: 'P', rel: 'after', min: 0, unit: 'day'}]),", "fixture"],
  ["test_negatives_page.cjs", "assert.equal(refusal(d([neg('N', 'gene:SCN1A'), {id: 'P', concept: 'seizure'}], [{from: 'N', to: 'END', rel: 'absent', concept: 'seizure'}])), null);", "fixture"],
  ["test_negatives_page.cjs", "assert.equal(pageErrors(d([neg('N', 'gene:SCN1A'), {id: 'P', concept: 'seizure'}], [{from: 'N', to: 'END', rel: 'absent', concept: 'seizure'}])), '');", "fixture"],
  ["test_negatives_page.cjs", "const b1 = body(d([neg('N', 'dev_regression', 'first'), {id: 'P', concept: 'febrile_seizure', occ: 'any'}], [{from: 'N', to: 'P', rel: 'after', min: 0, max: 12, unit: 'month'}]));", "fixture"],
  ["test_negatives_page.cjs", "const after = (from, to) => ({from, to, rel: 'after', min: 0, unit: 'day'});", "fixture"],
  ["test_negatives_page.cjs", "'a negative endpoint of an absence': x => ({nodes: [neg('N', x)], edges: [{from: 'N', to: 'END', rel: 'absent', concept: x.startsWith('gene:') ? 'seizure' : x}]}),", "fixture"],
  ["test_polarity_sites.cjs", "[\"trajectory/app.js\", \"if (e.rel === 'during' && (isAnchor(e.from) || stepKind(byId[e.from] || {}) !== 'medicine')) errors.push(`${name}: \\\"while taking\\\" needs a medicine as its first step, because only a medicine has an end.`);\", \"same-both\"],", "fixture"],
  ["test_query_surface.cjs", "has(NO_CODES['Q26|end-read'], [cbzN, seizureB], [{from: 'N', to: 'B', rel: 'during', grace: 0, unit: 'day'}]);", "fixture"],
  ["trajectory/app.js", "if ((e.rel === 'during' && neg(e.from)) || ((e.rel === 'after' || isAbsent(e)) && ((edgePoint(e, 'from') === 'end' && neg(e.from)) || (edgePoint(e, 'to') === 'end' && neg(e.to)))))", "guarded", "W17: names isAbsent(e) on the line beside after and during, so every kind is handled"],
  ["trajectory/store_request.js", "if (ended.has(n.id) || def.edges.some(e => e.rel === 'during' && e.from === n.id)) throw new StoreRefusal('NEGATIVE_STEP_HAS_NO_END', n.id);", "during-only"],
  ["test_negatives_page.cjs", "{__d: d([neg('N', 'gene:SCN1A')], [{from: 'N', to: 'END', rel: 'absent', concept: 'seizure'}]),", "fixture"],
  ["test_negatives_page.cjs", "__m: d([{id: 'A', concept: 'seizure', occ: 'any'}, {id: 'M', concept: 'weight', cond: 'above', param: 10}], [{from: 'A', to: 'M', rel: 'after', min: 0, unit: 'day'}])});", "fixture"],
  ["test_negatives_page.cjs", "'the first statement as an endpoint of an absence': x => ({nodes: [neg('N', x, 'first')], edges: [{from: 'N', to: 'END', rel: 'absent', concept: x.startsWith('gene:') ? 'seizure' : x}]}),", "fixture"],
];

module.exports = {scan, digest, PIN, CLASSES};

if (require.main === module) {
  const sites = scan();
  if (process.argv.includes('--list')) {
    for (const s of sites) console.log(`${s.file}: ${s.text}`);
    console.log(`# ${sites.length} sites; sha256 ${digest(sites)}`);
    process.exit(0);
  }
  const key = (f, t) => `${f}\u0000${t}`;
  const pinned = new Map();
  for (const [file, text, cls, guard] of PIN) {
    assert.ok(CLASSES.includes(cls), `${file}: unknown class ${cls}`);
    assert.ok(cls !== 'guarded' || guard, `${file}: a guarded site names its guard: ${text}`);
    pinned.set(key(file, text), (pinned.get(key(file, text)) || 0) + 1);
  }
  const seen = new Map();
  for (const s of sites) seen.set(key(s.file, s.text), (seen.get(key(s.file, s.text)) || 0) + 1);
  const fresh = sites.filter(s => (seen.get(key(s.file, s.text)) || 0) > (pinned.get(key(s.file, s.text)) || 0));
  const gone = PIN.filter(([f, t]) => (pinned.get(key(f, t)) || 0) > (seen.get(key(f, t)) || 0));
  assert.deepStrictEqual(fresh.map(s => `${s.file}: ${s.text}`), [], 'new or changed relation-kind sites: classify each in PIN');
  assert.deepStrictEqual(gone.map(([f, t]) => `${f}: ${t}`), [], 'pinned sites no longer present: re-pin');
  const appNamesAbsent = /(rel|kind)\s*(===|!==)\s*['"`]absent['"`]/.test(fs.readFileSync(path.join(ROOT, 'trajectory/app.js'), 'utf8'));
  if (appNamesAbsent) {
    const unsafe = PIN.filter(([f, , cls]) => PAGE.test(f) && cls === 'binary');
    assert.deepStrictEqual(unsafe.map(([f, t]) => `${f}: ${t}`), [],
                           'the page names absent, so no page site may be binary: name absent there or guard it (reviewed)');
  }
  console.log(`test_relation_kinds: ${sites.length} sites, every one reviewed${appNamesAbsent ? ', no page site binary' : ''}; `
              + `sha256 ${digest(sites).slice(0, 16)}`);
}
