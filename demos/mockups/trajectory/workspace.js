/* W8: the trajectory workspace. Three additions to the trajectory page, loaded after app.js, which it never edits:

   (a) Search bridge. With the execution store, the concept search also asks the server's concept table
       (GET ../api/trajectory-store/concepts, profile ptm-concept-search-1.0), which ranks exactly as searchConcepts
       does and lists narrower concepts as the store's closure holds them (a medicine under its classes). The local
       list shows first; the server's list replaces it when it arrives. A 503 (index or store building, busy) is
       transient: that search stays local and the next one asks the server again. Any other failure (a refusal, a
       missing route, a malformed answer, a network error or a timeout) switches back to local search for the
       session. Labels and codes always come from the page's own concept table, never from the answer.
   (b) "Compare two patients", after the list: per step, what each patient's binding holds; per record, rule
       pairwise_v2 over the items the page's own index-window rule counts (usable), in each patient's own index period.
   (c) Evidence for each bound event, in the drawer: source, record kinds, how precisely the time is known, the time as
       written, when it was recorded, and its status. A letter mention bound by the store is described by the store's
       placement, never by the letter's date.

   It reads only the recorded data: no generator field that describes what really happened, and no data-quality
   annotation. Its own state is `ws`. If a global it needs is missing, it does nothing. */
(function () {
  'use strict';
  const NEEDED = [typeof render, typeof searchConcepts, typeof evidenceFor, typeof usable, typeof windowFor,
                  typeof searchIndex, typeof chip, typeof timeText];
  if (NEEDED.some(t => t !== 'function') || typeof state !== 'object' || !state) return;

  const SERVER_KINDS = ['phenotype', 'diagnosis', 'medication', 'drug_class', 'gene', 'measurement'];
  const MAX_QUERY = 64, LIMIT = 10, DEBOUNCE_MS = 200, TIMEOUT_MS = 2000, MAX_SHARED = 30;
  const PRECISION_TEXT = {minute: 'to the minute', day: 'to the day', month: 'to the month', approximate: 'approximate'};
  const QUIET_STATUS = new Set(['final', 'active', 'stopped', 'ordered', null, undefined]);
  const SEARCH_HINT = 'Searched in the store\'s concept table; narrower concepts as the store matches them.';
  const PLACED = 'from the letter\'s wording or a linked record';
  const localSearch = searchConcepts, pageRender = render;
  const ws = {cache: new Map(), searchFailed: false, timer: null, wanted: null, inflight: null, dropped: 0, fetches: 0, transient: 0,
              pair: null};

  /* (a) Search bridge */

  const printable = q => /^[\x20-\x7e]+$/.test(q);

  function validAnswer(v) {
    if (!v || typeof v !== 'object' || !Array.isArray(v.results)) return false;
    return v.results.every(r => r && typeof r.id === 'string' && typeof r.score === 'number' && Number.isFinite(r.score)
      && Array.isArray(r.narrower) && r.narrower.every(x => typeof x === 'string')
      && (r.hit === null || (typeof r.hit === 'object' && typeof r.hit.system === 'string' && typeof r.hit.code === 'string')));
  }

  function fail() {
    ws.searchFailed = true;
    clearTimeout(ws.timer);
    ws.timer = null;
    ws.inflight = null;
  }

  function fetchNow(want) {
    if (ws.searchFailed || typeof fetch !== 'function') return fail();
    const url = `../api/trajectory-store/concepts?q=${encodeURIComponent(want.q)}&kinds=${want.kinds.join(',')}&limit=${LIMIT}`;
    const token = {};
    ws.inflight = token;
    ws.fetches++;
    let settled = false;
    const expire = setTimeout(() => { if (!settled) { settled = true; fail(); } }, TIMEOUT_MS);
    const settle = () => { if (settled) return false; settled = true; clearTimeout(expire); return true; };
    Promise.resolve().then(() => fetch(url, {headers: {Accept: 'application/json'}})).then(response => {
      // A 503 (INDEX_BUILDING, STORE_BUILDING, BUSY) is transient: local for this search, the server again on the next.
      if (response && response.status === 503) throw Object.assign(new Error('transient'), {transient: true});
      if (!response || !response.ok) throw new Error('refused');
      return response.json();
    }).then(value => {
      if (!settle()) return;
      if (!validAnswer(value)) return fail();
      ws.cache.set(want.key, value.results);
      if (ws.inflight === token) ws.inflight = null;
      const el = typeof document !== 'undefined' ? document.activeElement : null;
      if (el && typeof el.matches === 'function' && el.matches('.combo-input') && el.value.trim().toLowerCase() === want.q.toLowerCase()
          && typeof Event === 'function') el.dispatchEvent(new Event('input', {bubbles: true}));
    }).catch(error => {
      if (!settle()) return;
      if (error && error.transient) { ws.transient++; if (ws.inflight === token) ws.inflight = null; return; }
      fail();  // any other refusal, a missing route, a malformed answer or a network error: local for the session
    });
  }

  function schedule(want) {
    ws.wanted = want;
    clearTimeout(ws.timer);
    ws.timer = setTimeout(() => { ws.timer = null; if (!ws.cache.has(ws.wanted.key)) fetchNow(ws.wanted); }, DEBOUNCE_MS);
  }

  // The server's entries as searchConcepts' entries (the page's own concept, the store's narrower list), with the local
  // special entries that match, sorted and cut exactly as searchConcepts sorts and cuts.
  function merge(answer, query, kinds) {
    const index = new Map(searchIndex().map(e => [e.id, e]));
    const out = [];
    for (const s of answer) {
      const e = index.get(s.id);
      if (!e || e.kind === 'special' || !kinds.includes(e.kind)) { ws.dropped++; continue; }
      const hit = s.hit ? e.codings.find(c => c.system === s.hit.system && c.code === s.hit.code) || null : null;
      out.push({e: {...e, narrower: s.narrower.filter(id => Object.hasOwn(state.concepts, id))}, hit, score: s.score});
    }
    if (kinds.includes('special')) out.push(...localSearch(query, ['special']));
    return out.sort((a, b) => b.score - a.score || a.e.label.localeCompare(b.e.label)).slice(0, 10);
  }

  function bridged(query, kinds) {
    const local = localSearch(query, kinds);
    if (!state.store || ws.searchFailed || typeof query !== 'string' || !Array.isArray(kinds)) return local;
    const q = query.trim();
    if (!q || q.length > MAX_QUERY || !printable(q)) return local;
    const asked = kinds.filter(k => k !== 'special');
    if (!asked.length || asked.some(k => !SERVER_KINDS.includes(k))) return local;
    const key = `${q.toLowerCase()}|${asked.join(',')}`;
    const cached = ws.cache.get(key);
    if (cached) return merge(cached, query, kinds);
    schedule({q, kinds: asked, key});
    return local;
  }

  /* (b) Compare two patients: rule pairwise_v2 */

  // A concept and everything above it in the page's concept table: its ancestors and their classes (the store's closure).
  const upMemo = new Map();
  function up(c) {
    if (!upMemo.has(c)) {
      const out = new Set(ancestors(c));
      for (const a of [...out]) for (const k of classesOf(a)) out.add(k);
      upMemo.set(c, out);
    }
    return upMemo.get(c);
  }
  const byLabel = (x, y) => label(x).localeCompare(label(y)) || (x < y ? -1 : x > y ? 1 : 0);
  const mostSpecific = set => [...set].filter(x => ![...set].some(y => y !== x && up(y).has(x))).sort(byLabel);
  // D-W17-4: no relevant variant, benign and likely benign are passed over, as app.js's gene rule does.
  const geneFinding = (item, end) => item.gene.history.find(x => x.recorded <= end && !GENE_NEGATIVE.includes(x.classification));

  // One patient's side: the concepts its counted items hold, each with its first time, and its tests without a finding.
  function recordSide(pid, def = state.def, freeText = state.freeText) {
    const view = evidenceFor(pid), q = {freeText, knownByIndex: false};
    const win = windowFor(view, {...q, window: def.window});
    if (win.reason) return {pid, reason: win.reason};
    const first = new Map(), tests = [];
    const note = (c, e, l) => { const f = first.get(c); if (!f || e < f.e) first.set(c, {e, l}); };
    for (const i of usable(view, q, win)) {
      if (i.kind === 'genetic') {
        const h = geneFinding(i, win.end);
        if (!h) continue;
        for (const c of up(i.concept)) note(c, h.recorded, h.recorded);
        continue;
      }
      const t = i.kind === 'medication' ? i.med.start : i.time.env;
      for (const c of up(i.concept)) note(c, t.e, t.l);
    }
    // Tests known by the period's end without a counted finding: listed, never counted.
    for (const i of searchable(view, q)) {
      if (i.kind !== 'genetic' || !i.concept || first.has(i.concept)) continue;
      const known = knownResult(i, win.end, q), ordered = i.time.best && i.time.best.e <= win.end;
      if (!known && !ordered) continue;
      if (known && geneFinding(i, win.end)) continue;
      if (i.freeTextOnly) { tests.push(`${i.gene.gene}: mentioned in a letter, no test result recorded`); continue; }
      const result = known ? `result: ${known.classification || 'no classification recorded'}` : 'no result recorded';
      tests.push(`${i.gene.gene} test (${result})`);
    }
    return {pid, win, first, tests: [...new Set(tests)].sort()};
  }

  function orderOf(side, x, y) {
    const a = side.first.get(x), b = side.first.get(y);
    if (a.l < b.e) return 'x';
    if (b.l < a.e) return 'y';
    return 'undecided';
  }

  function compare(pidA, pidB, def = state.def, freeText = state.freeText) {
    const a = recordSide(pidA, def, freeText), b = recordSide(pidB, def, freeText);
    if (a.reason || b.reason) return {a, b, rule: 'pairwise_v2'};
    const sa = new Set(a.first.keys()), sb = new Set(b.first.keys());
    const shared = mostSpecific(new Set([...sa].filter(c => sb.has(c))));
    const onlyA = mostSpecific(new Set([...sa].filter(c => !sb.has(c))));
    const onlyB = mostSpecific(new Set([...sb].filter(c => !sa.has(c))));
    const ordered = shared.slice(0, MAX_SHARED), pairs = [];
    for (let i = 0; i < ordered.length; i++) for (let j = i + 1; j < ordered.length; j++) {
      const x = ordered[i], y = ordered[j], oa = orderOf(a, x, y), ob = orderOf(b, x, y);
      const verdict = oa === 'undecided' || ob === 'undecided' ? 'undecided' : oa === ob ? 'same' : 'opposite';
      pairs.push({x, y, a: oa, b: ob, verdict});
    }
    return {a, b, rule: 'pairwise_v2', shared, onlyA, onlyB, pairs, cut: Math.max(0, shared.length - MAX_SHARED)};
  }

  const rangeText = t => t ? esc(ageText(t.e)) + (t.l - t.e > 2 ? '–' + esc(ageText(t.l)) : '') : '';
  const resultOf = pid => state.results.find(r => r.pid === pid);
  // The binding a row shows: a match's, else the largest part's (as the drawer shows it), computed here without caching.
  function bindingOf(r) {
    if (!r) return null;
    if (r.best) return r.best;
    if (r.partBest) return r.partBest;
    const l = r.partial && r.partial.largest;
    if (!l || typeof storeBest !== 'function') return null;
    const shown = storeBest(evidenceFor(r.pid), l.binding, l.witness, l.certainty);
    if (shown && typeof INDEX_STEP === 'function') for (const id of [...shown.bind.keys()]) if (INDEX_STEP(id)) shown.bind.delete(id);
    return shown;
  }

  const ORDER_TEXT = {same: 'first recorded in the same order', opposite: 'first recorded in opposite orders',
                      undecided: 'order not decided by the recorded times'};
  const sideOrder = (o, x, y) => o === 'x' ? `${label(x)} first` : o === 'y' ? `${label(y)} first` : 'undecided';

  function pairHTML(pidA, pidB, def = state.def, freeText = state.freeText) {
    const out = [];
    const ra = resultOf(pidA), rb = resultOf(pidB), ba = bindingOf(ra), bb = bindingOf(rb);
    out.push(`<p>${esc(pidA)} ${ra ? chip(ra.status, ra.cost) : ''} · ${esc(pidB)} ${rb ? chip(rb.status, rb.cost) : ''}</p>`);
    out.push(`<table class="tj-table"><thead><tr><th>Step</th><th>${esc(pidA)}</th><th>${esc(pidB)}</th><th>Bound</th></tr></thead><tbody>`
      + def.nodes.map(n => {
        const ca = ba && ba.bind.get(n.id), cb = bb && bb.bind.get(n.id);
        const both = (ca && cb ? 'both' : ca ? `only ${pidA}` : cb ? `only ${pidB}` : 'neither')
          + (n.polarity === 'absent' && (ca || cb) ? ' (a documented absence: what was written, not that it never happened)' : '');
        const cell = c => c ? `${esc(c.what || '—')} · ${timeText(c)}` : '—';
        return `<tr><td><span class="tj-id">${esc(n.id)}</span> ${esc(nodeText(n))}</td><td>${cell(ca)}</td><td>${cell(cb)}</td><td>${esc(both)}</td></tr>`;
      }).join('') + '</tbody></table>');
    const cmp = compare(pidA, pidB, def, freeText);
    const reasons = [cmp.a, cmp.b].filter(s => s.reason);
    if (reasons.length) {
      out.push(reasons.map(s => `<p class="hint">${esc(s.pid)}: no index period (${esc(s.reason)}), so no records are compared.</p>`).join(''));
      return out.join('');
    }
    const list = (ids, title, sides) => `<h4>${esc(title)}</h4>` + (ids.length
      ? `<ul>${ids.map(c => `<li>${esc(label(c))} <small>${sides.map(s => `${esc(s.pid)} ${rangeText(s.first.get(c))}`).join(' · ')}</small></li>`).join('')}</ul>`
      : '<p class="hint">None.</p>');
    out.push(`<p class="hint">Records counted in each patient's own index period by the page's rule (findings inside it, diagnoses established by its end, medicines taken during it, gene findings recorded by its end; a test without a finding is listed, not counted). Times are first recorded times, as recorded ranges. Rule ${cmp.rule}.</p>`);
    out.push(list(cmp.shared, 'Recorded for both', [cmp.a, cmp.b]), list(cmp.onlyA, `Recorded only for ${pidA}`, [cmp.a]),
             list(cmp.onlyB, `Recorded only for ${pidB}`, [cmp.b]));
    for (const s of [cmp.a, cmp.b]) if (s.tests.length) out.push(`<p class="hint">${esc(s.pid)}, tests without a finding: ${esc(s.tests.join('; '))}.</p>`);
    if (cmp.pairs.length) {
      const counts = {same: 0, opposite: 0, undecided: 0};
      cmp.pairs.forEach(p => counts[p.verdict]++);
      out.push(`<p class="hint">Order of the concepts recorded for both, in pairs: ${counts.opposite} ${esc(ORDER_TEXT.opposite)}, ${counts.same} ${esc(ORDER_TEXT.same)}, ${counts.undecided} with the ${esc(ORDER_TEXT.undecided)}.${cmp.cut ? ` Only the first ${MAX_SHARED} shared concepts by name are paired (${cmp.cut} more not paired).` : ''}</p>`);
      out.push(`<table class="tj-table"><thead><tr><th>Pair</th><th>${esc(pidA)}</th><th>${esc(pidB)}</th><th>Verdict</th></tr></thead><tbody>`
        + cmp.pairs.map(p => `<tr><td>${esc(label(p.x))} · ${esc(label(p.y))}</td><td>${esc(sideOrder(p.a, p.x, p.y))}</td><td>${esc(sideOrder(p.b, p.x, p.y))}</td><td>${esc(ORDER_TEXT[p.verdict])}</td></tr>`).join('')
        + '</tbody></table>');
    }
    return out.join('');
  }

  /* (c) Evidence for each bound event */

  const days = minutes => minutes / GRID;
  const widthText = w => `${w.toFixed(1)} days`;
  const recordOf = (p, id) => id ? p.records.find(x => x.record_id === id) || null : null;
  const rangeMinutes = (p, rec) => [Math.round(dayOf(p, rec.occurred.earliest) * GRID), Math.round(dayOf(p, rec.occurred.latest) * GRID)];
  const sameRange = (a, b) => a[0] === b[0] && a[1] === b[1];
  const late = (from, to, what) => to - from > 1 ? `${what} ${Math.round(to - from)} days after ${what === 'recorded' ? 'its latest possible time' : 'recording'}` : '';
  const statusText = list => [...new Set(list.filter(s => !QUIET_STATUS.has(s)))].join(', ');

  // W17: a documented absence's row: the statement, its source and its time (the letter's own date, or the report's recording).
  function negativeRow(p, x) {
    const gene = x.kind === 'genetic_result', rec = recordOf(p, x.record_id), notes = [];
    const width = days(x.start[1] - x.start[0]);
    const row = {source: `${SOURCE_SHORT[x.source] || x.source} (documented absence)`, kinds: gene ? 'genetic_result' : 'note',
                 certainty: gene ? 'at its report\'s recording' : `the letter's own date (${widthText(width)})`,
                 written: gene ? (x.classification || '') : (x.as_written || ''), recorded: '', status: rec ? statusText([rec.status]) : '', notes};
    if (gene) notes.push(`report ${x.report_record_id || x.record_id}${x.method ? ` (${x.method})` : ''}: ${x.classification || 'no classification'}; no relevant ${label(x.concept)} variant documented`);
    else notes.push(`stated: '${x.display || ''}'`);
    if (rec && rec.recorded_at && rec.available_at) row.recorded = late(dayOf(p, rec.recorded_at), dayOf(p, rec.available_at), 'available');
    return row;
  }

  function storeRow(pid, c) {
    const p = state.patients.get(pid), d = c.store, notes = [];
    if (d.derived) return {source: '', kinds: '', certainty: c.what || '', written: '', recorded: '', status: '', notes};
    if (d.polarity === 'absent') return negativeRow(p, d);
    const rec = recordOf(p, d.record_id);
    const row = {source: SOURCE_SHORT[d.source] || d.source, kinds: d.record_kind || d.kind, written: '', recorded: '', status: '', notes};
    const width = days(d.start[1] - d.start[0]);
    if (d.kind === 'mention') {
      row.source += ' (mention)';
      row.certainty = width <= 1 ? `placed by the store to the day (${PLACED})` : `placed by the store within ${widthText(width)} (${PLACED})`;
      const dated = rec && rec.occurred ? rec.occurred.as_written : d.as_written;
      if (dated) notes.push(`letter dated ${dated}`);
      if (!rec || !rec.occurred || !sameRange(d.start, rangeMinutes(p, rec))) {
        const st = state.store || {};
        notes.push(`the store placed this mention by its wording or a linked record (${st.mention_time || 'rule not stated'}, ${st.mention_link || 'rule not stated'}, from the store's status)`);
      }
      if (rec) {
        row.recorded = late(dayOf(p, rec.recorded_at), dayOf(p, rec.available_at), 'available');
        row.status = statusText([rec.status]);
      }
      return row;
    }
    const precision = rec && rec.occurred ? PRECISION_TEXT[rec.occurred.precision] || rec.occurred.precision : null;
    row.certainty = `${precision ? precision + ', ' : ''}${widthText(width)}`;
    row.written = rec && rec.occurred ? rec.occurred.as_written || '' : d.as_written || '';
    if (rec) {
      if (rec.occurred && !sameRange(d.start, rangeMinutes(p, rec))) notes.push('the store\'s range differs from the record\'s');
      row.recorded = [rec.occurred ? late(dayOf(p, rec.occurred.latest), dayOf(p, rec.recorded_at), 'recorded') : '',
                      late(dayOf(p, rec.recorded_at), dayOf(p, rec.available_at), 'available')].filter(Boolean).join('; ');
      row.status = statusText([rec.status]);
    }
    return row;
  }

  function pageRow(pid, c, freeText) {
    const p = state.patients.get(pid), notes = [];
    if (c.item && c.item.negative) {  // W17: this page's own negative item, described as the store describes one
      const x = c.item, toGrid = d => Math.round(d * GRID);
      return negativeRow(p, {kind: x.kind, source: x.source, record_id: x.record_id, concept: x.concept, start: [toGrid(x.e), toGrid(x.l)],
                             classification: x.classification, report_record_id: x.report && x.report.record_id, method: x.method,
                             as_written: x.as_written, display: x.mention && x.mention.text});
    }
    if (!c.item) {
      const rec = recordOf(p, c.record_id);
      if (!rec) return {source: '', kinds: '', certainty: c.what || '', written: '', recorded: '', status: '', notes};
      return recordsRow(p, [rec], [], notes);
    }
    const item = freeText === 'off' ? codedOf(c.item) || c.item : c.item;
    const mentions = freeText === 'off' ? [] : item.mentions;
    if (freeText === 'off' && c.item.mentions.length) notes.push(`${c.item.mentions.length} letter mention${c.item.mentions.length === 1 ? '' : 's'} not read under this setting`);
    const row = recordsRow(p, item.recs, mentions, notes);
    if (item.time && item.time.conflicting) notes.push('sources disagree on the time');
    return row;
  }

  function recordsRow(p, recs, mentions, notes) {
    const sources = [...new Set(recs.map(r => SOURCE_SHORT[r.source] || r.source))];
    if (mentions.length) sources.push('clinic letter (mention)');
    const timed = recs.filter(r => r.occurred).sort((a, b) => PRECISION[a.occurred.precision] - PRECISION[b.occurred.precision]
      || dayOf(p, a.occurred.earliest) - dayOf(p, b.occurred.earliest));
    const best = timed[0];
    const row = {source: sources.join(', '), kinds: [...new Set([...recs.map(r => r.kind), ...(mentions.length ? ['note'] : [])])].join(', '),
                 certainty: '', written: '', recorded: '', status: statusText(recs.map(r => r.status)), notes};
    if (best) {
      const w = dayOf(p, best.occurred.latest) - dayOf(p, best.occurred.earliest);
      row.certainty = `${PRECISION_TEXT[best.occurred.precision] || best.occurred.precision}, ${widthText(w)}`;
      row.written = best.occurred.as_written || '';
      row.recorded = [late(dayOf(p, best.occurred.latest), dayOf(p, best.recorded_at), 'recorded'),
                      late(dayOf(p, best.recorded_at), dayOf(p, best.available_at), 'available')].filter(Boolean).join('; ');
    } else if (mentions.length) row.certainty = 'from a letter\'s wording';
    return row;
  }

  function evidenceRow(pid, c, freeText = state.freeText) {
    return c.store ? storeRow(pid, c) : pageRow(pid, c, freeText);
  }

  function evidenceHTML(r, def = state.def, freeText = state.freeText) {
    const shown = bindingOf(r);
    if (!shown) return '';
    const rows = def.nodes.filter(n => shown.bind.has(n.id)).map(n => [n, evidenceRow(r.pid, shown.bind.get(n.id), freeText)]);
    if (!rows.length) return '';
    return '<h3>Evidence for each bound event</h3><table class="tj-table"><thead><tr><th>Step</th><th>Source</th><th>Record kinds</th><th>Timing certainty</th><th>As written</th><th>Recorded</th><th>Status</th><th>Notes</th></tr></thead><tbody>'
      + rows.map(([n, x]) => `<tr><td><span class="tj-id">${esc(n.id)}</span></td><td>${esc(x.source)}</td><td>${esc(x.kinds)}</td><td>${esc(x.certainty)}</td><td>${esc(x.written)}</td><td>${esc(x.recorded)}</td><td>${esc(x.status)}</td><td>${esc(x.notes.join('; '))}</td></tr>`).join('')
      + '</tbody></table>';
  }

  /* Rendering, after the page's own render */

  function element(id, after, tag, attrs) {
    if (typeof document === 'undefined' || typeof document.getElementById !== 'function') return null;
    let el = document.getElementById(id);
    if (!el) {
      const anchor = document.getElementById(after);
      if (!anchor || typeof anchor.insertAdjacentHTML !== 'function') return null;
      anchor.insertAdjacentHTML('afterend', `<${tag} id="${id}" ${attrs}></${tag}>`);
      el = document.getElementById(id);
    }
    return el;
  }

  function panelHTML() {
    const a = state.analysis;
    if (!state.def || !a || a.errors.length || !state.def.nodes.length || state.pending || state.results.length < 2) return '';
    const pids = state.results.map(r => r.pid);
    const visible = state.results.filter(r => state.filter.has(typeof groupOf === 'function' ? groupOf(r) : r.status)).map(r => r.pid);
    const defaults = (visible.length >= 2 ? visible : pids).slice(0, 2);
    const pair = ws.pair && ws.pair.every(x => pids.includes(x)) ? ws.pair : defaults;
    const options = sel => pids.map(x => `<option value="${esc(x)}"${x === sel ? ' selected' : ''}>${esc(x)}</option>`).join('');
    return `<h3>Compare two patients</h3><div class="actions"><label>Patient <select data-ws="0" aria-label="First patient">${options(pair[0])}</select></label>
      <label>Patient <select data-ws="1" aria-label="Second patient">${options(pair[1])}</select></label></div>${pairHTML(pair[0], pair[1])}`;
  }

  function afterRender() {
    const hint = element('ws-search-hint', 'reading', 'p', 'class="hint"');
    if (hint) { hint.textContent = SEARCH_HINT; hint.hidden = !state.store || ws.searchFailed; }
    const panel = element('ws-compare', 'list', 'div', 'class="tj-compare"');
    if (panel) {
      panel.innerHTML = panelHTML();
      if (!panel.dataset.wsWired && typeof panel.addEventListener === 'function') {
        panel.dataset.wsWired = '1';
        panel.addEventListener('change', e => {
          const k = e.target && e.target.dataset ? e.target.dataset.ws : undefined;
          if (k !== '0' && k !== '1') return;
          const current = [...panel.querySelectorAll('select[data-ws]')].map(s => s.value);
          ws.pair = current.length === 2 ? current : null;
          panel.innerHTML = panelHTML();
        });
      }
    }
    const r = state.selected != null ? resultOf(state.selected) : null;
    const body = r && typeof document !== 'undefined' && typeof document.getElementById === 'function' ? document.getElementById('detail-body') : null;
    if (body && typeof body.insertAdjacentHTML === 'function') body.insertAdjacentHTML('beforeend', evidenceHTML(r));
  }

  searchConcepts = bridged;
  render = function () {
    const value = pageRender.apply(this, arguments);
    afterRender();
    return value;
  };
  globalThis.ptmWorkspace = {ws, bridged, merge, compare, recordSide, pairHTML, panelHTML, evidenceRow, evidenceHTML, up,
                             localSearch, afterRender};
  if (state.def) afterRender();
})();
