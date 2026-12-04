/* E5b: the opt-in "assume complete coding", as a layer over the trajectory page (loaded after app.js; app.js, store_request.js and
   core.js are not edited, so the reports that measure the page as it opens stay current).

   Off by default and never a default: the control is not persisted, starts off on every page load and goes back off whenever the
   evidence option changes; the request field `mention_premise` is sent only while the control is on and the evidence option is
   "Coded records + findings stated in clinical notes" (`present`). Nothing here reads an environment, a URL parameter or a storage
   key. The server answers a request with the field from a second snapshot whose phenotype mentions are timed "no earlier than the
   coded episode", and marks each result that differs from its default answer (`result.premise`) and the answer (`answer.premise`).

   This file labels what the store marked: the status chip, its tooltip, the inspector and the banner. It wraps these globals of
   app.js (each a function declaration): storeRequest (store_request.js), postStore, fromStore, handle, renderTrajectory,
   renderMatches, renderDetail, storeDetail, backendBanner, and `chip` while a list or the inspector renders. A node test pins every
   name and that, with the control off, every request and every rendered string is the page's own. */
var premiseOptIn = {
  field: 'mention_premise',
  premise: 'coding_completeness_v1',
  on: false,          // the control; never persisted
  answer: null,       // the answer-level block of the current store answer, or null
  resent: false,      // the server could not serve the opt-in and the request was sent again without it
  label: 'Assume complete coding: date a stated finding from the one coded episode it can refer to',
  hint: 'Off by default. When a letter states a finding such as a seizure, and the patient has exactly one coded episode of that finding up to the letter\'s date, this takes the letter to mean that episode and takes the finding to have happened no earlier than it. That is right only if every episode of the finding was coded: an episode a letter describes but no record holds would be given the wrong time, and results marked "assumes complete coding" may then be wrong. Unmarked results hold either way.',
  suffix: '· assumes complete coding',
  notApplied: 'The assumption of complete coding was not applied to this answer.',
};

(function () {
  const P = premiseOptIn;
  const asked = () => P.on && state.freeText === 'present';
  const offered = () => state.freeText === 'present' && !!state.store && !!(state.store.mention_premise && state.store.mention_premise.available);
  const qualified = r => !!(r && r.store && r.store.premise) && !!P.answer && state.matcher === 'store' && !state.fallback;
  const withoutText = r => {
    const w = r.store.premise.without;
    const key = w ? (STORE_STATUS[w.status] || w.status) : null;
    return key && STATUS[key] ? statusLabel(key)[1] + (w.status === 'none' && w.complete ? ' (complete)' : '') : 'not answered';
  };
  // What differs, when the status alone does not say: a narrower window, or a window narrowed past every source's coverage.
  const whatDiffers = r => {
    const p = r.store.premise, w = p.without, d = p.differs || [];
    if (r.store.status === 'not_comparable' && r.store.reason === 'NO_SOURCE_COVERAGE' && w && w.status === 'none') {
      return 'With it, the narrowed window falls where no source covers, so it is not comparable.';
    }
    if (d.length && d.every(k => k === 'window' || k === 'index_reason')) return "With it, the patient's search window is narrower; the answer itself is the same.";
    return '';
  };
  const tip = r => `Without this assumption the store's answer is: ${withoutText(r)}${whatDiffers(r) ? `. ${whatDiffers(r)}` : ''}`;
  const marked = (html, r) => html.replace('<span class="status', `<span data-tip="${esc(tip(r))}" class="status`)
    .replace(/<\/span>$/, ` ${esc(P.suffix)}</span>`);

  const baseStoreRequest = storeRequest;
  storeRequest = function (def, freeText, pids, options = {}) {
    P.answer = null;
    P.resent = false;
    const req = baseStoreRequest(def, freeText, pids, options);
    return P.on && freeText === 'present' ? {...req, [P.field]: P.premise} : req;
  };

  const basePostStore = postStore;
  postStore = async function (body) {
    try {
      return await basePostStore(body);
    } catch (error) {
      if (body && body[P.field] && error && error.code === 'MENTION_PREMISE_UNAVAILABLE') {
        const {[P.field]: dropped, ...rest} = body;  // the opt-in is not served: ask again without it and say so
        P.resent = true;
        return basePostStore(rest);
      }
      throw error;
    }
  };

  const baseFromStore = fromStore;
  fromStore = function (answer, def) {
    P.answer = answer && answer.premise ? answer.premise : null;
    return baseFromStore(answer, def);
  };

  const baseHandle = handle;
  handle = function (action, el) {
    if (action === 'premise') { P.on = !!el.checked; run(); render(); return undefined; }
    if (action === 'freetext') P.on = false;
    return baseHandle(action, el);
  };

  const baseRenderTrajectory = renderTrajectory;
  renderTrajectory = function () {
    const out = baseRenderTrajectory();
    if (offered()) {
      $('#evidence-options').innerHTML += `<div class="options premise-optin"><label><input type="checkbox" data-action="premise" ${P.on ? 'checked' : ''}><span>${esc(P.label)}</span></label></div>
    <p class="hint">${esc(P.hint)}</p>`;
    }
    return out;
  };

  // The chip is called once per listed row, in the order of the rows shown, and once for the inspector's own result.
  const withChip = (mark, run_) => {
    const real = chip;
    chip = mark(real);
    try { return run_(); } finally { chip = real; }
  };

  const baseRenderMatches = renderMatches;
  renderMatches = function () {
    if (!(P.answer && state.matcher === 'store' && !state.fallback)) return baseRenderMatches();
    const rows = state.results.filter(r => state.filter.has(r.status));
    let i = 0;
    return withChip(real => (status, cost, own) => {
      const r = rows[i++], html = real(status, cost, own);
      return qualified(r) ? marked(html, r) : html;
    }, baseRenderMatches);
  };

  const baseRenderDetail = renderDetail;
  renderDetail = function () {
    const r = state.results.find(x => x.pid === state.selected);
    if (!qualified(r)) return baseRenderDetail();
    let first = true;
    return withChip(real => (status, cost, own) => {
      const html = real(status, cost, own);
      if (own || !first) return html;
      first = false;
      return marked(html, r);
    }, baseRenderDetail);
  };

  const baseStoreDetail = storeDetail;
  storeDetail = function (r) {
    const note = qualified(r) ? `<div class="backend note premise-note"><strong>Assumes complete coding.</strong> <span class="hint">${esc(tip(r))}</span></div>` : '';
    return note + baseStoreDetail(r);
  };

  const baseBackendBanner = backendBanner;
  backendBanner = function () {
    const html = baseBackendBanner();
    if (state.matcher !== 'store') return html;
    if (state.fallback) return asked() ? html.replace(/<\/span><\/div>$/, ` ${esc(P.notApplied)}</span></div>`) : html;
    if (!state.storeMeta) return html;
    if (P.answer) {
      const first = `Assumption in force: complete coding. ${P.answer.results_relying} of ${P.answer.results} results depend on it and are marked "assumes complete coding"; the others hold without it.`;
      return html.replace('<strong>Answered by the execution store</strong>', `<strong class="premise-banner">${esc(first)}</strong> <strong>Answered by the execution store</strong>`);
    }
    return P.resent ? html.replace('<strong>Answered by the execution store</strong>', `<strong>Answered by the execution store</strong> <span class="hint">${esc(P.notApplied)}</span>`) : html;
  };
})();
