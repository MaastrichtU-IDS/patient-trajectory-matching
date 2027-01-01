"""Every artifact digest a committed report binds must still describe the file.

Reports record which implementation files produced them. That binding is only worth
something if something checks it, and most of it was checked by nothing: three reports
carrying over a hundred bindings between them had no reader at all, so they drifted
through several releases without a single test noticing. A binding that cannot fail is
decoration.

This walks every tracked report, finds the maps from repository-relative paths to
sha256 digests, and requires each one to still match its file -- and to still exist.

A map is recognized by the shape of its keys, not by whether the files are present.
An earlier version only accepted a map when every key was an existing file, so moving
one file made its whole map invisible and the gate passed with fewer bindings: moving
`demo/` would have dropped 863 of them in silence. A path that a report names and the
tree no longer has is now a failure like any stale digest.

Two digest conventions are in use across the repository -- some producers hash the
file's bytes, others hash `read_text()`, which normalizes CRLF -- so a digest matching
either is accepted. That is deliberately permissive: this gate exists to catch stale
provenance, and it must not fail a report whose producer simply chose the other
convention. Unifying them is a separate change, recorded as R4 in docs/issues.md.

A report may also bind its build phase by a runtime record (D34): `{"rule": "runtime_record_v1",
"modules": {path: digest}, "files": {path: digest}, "versions": {...}, "root": ...}`, every
repository file the build processes loaded or read (`patterns/build_record.py`). Its maps are artifact
maps, so each digest is recomputed and each path must still exist, as for any binding; the record's
rule and keys are checked too, so an unknown rule (the earlier static fingerprint included) fails.
"""
import hashlib
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

# Superseded release manifests describe the tree as it stood at that release, which is
# the point of keeping them. `check_manifest.py` makes the same exemption for the same
# reason; this list is not a place to park a report that has merely gone stale.
HISTORICAL = {'verification/v24-release-manifest.json', 'verification/v25-release-manifest.json',
              # D32 froze two closed records of earlier decisions, each produced on a tree whose
              # `patterns/execution_store.py` D32 then changed. Regenerating either on later code would
              # change what it records, not refresh it:
              # - D30's attribution of every moved result to a stage, produced on the D31 tree (7f5930e);
              #   a closed record, superseded by nothing;
              # - D31's paired latency verdict, produced on the D31 tree (7f5930e); superseded for the
              #   current tree by `verification/d32-paired-verdict.json`.
              'verification/d30-attribution-report.json', 'verification/d31-paired-verdict.json',
              # D34 froze a third, a departure from its rule 2 signed off by the owner's delegate and
              # following the D30 and D31 precedent: D32's paired latency verdict, produced on the D32
              # branch (against main at 7f5930e), binds `tools/benchmark_execution_store.py`, which D34's
              # build record changed. It records D32's decision; for the current tree the matcher report's
              # `paired_confirmation` supersedes it.
              'verification/d32-paired-verdict.json',
              # D39 froze a fourth, on the same precedent, for the coordinator's sign-off: D38's paired latency
              # verdict binds `patterns/store_conditions.py`, the one entry point, into which D39 added its route
              # (profile 1.3), as D38 had provided. It records D38's decision on the D38 tree (against main at
              # e682817); for the current tree `verification/d39-paired-verdict.json` supersedes it.
              'verification/d38-paired-verdict.json',
              # D41 froze a fifth and a sixth, on the same precedent, for the coordinator's sign-off: D36's and D39's
              # paired latency verdicts bind `tools/benchmark_execution_store.py` and `tools/benchmark_matcher.py`, whose
              # queries D41 moved to the engine's default search budget. Each records its decision, measured with the
              # generator's drawn budgets (1, 40, 300) on its own tree (D36 against main at 81e812c, D39 against main
              # at 24cd863). Their code verdicts (each ratio against the main before it) stand as recorded; for the
              # current tree the matcher report's paired run and confirmation, at realistic budgets, supersede only
              # their absolute figures (the D21 target's p95, maximum and memory).
              # D42 changed three more files D39's verdict binds (`patterns/store_conditions.py`,
              # `store_conditions_gene.py`, `store_conditions_coded.py`: the joint profile's route and the shared hooks);
              # for the current tree `verification/d42-paired-verdict.json` supersedes it there too (coordinator's
              # sign-off as delegate).
              'verification/d36-paired-verdict.json', 'verification/d39-paired-verdict.json',
              # D43 did not ship (its paired verdict missed as written), so its code is not in the tree; its two reports
              # are kept as frozen records of that decision (coordinator's sign-off as delegate). Both bind
              # `patterns/store_conditions_counts.py` and the dispatcher with D43's hook, as at the retry base 6888d1e.
              'verification/d43-paired-verdict.json', 'verification/d43-coded-usefulness-report.json',
              # D43b, D43's retry, did not ship either (its count-request latency rule missed as written), so its code is
              # not in the tree; its two reports are kept as frozen records of that decision (coordinator's sign-off as
              # delegate). Both bind `patterns/store_conditions_counts.py`, the dispatcher with the hook, the parity
              # replay and the count-latency tool as at the retry base 0253f87.
              'verification/d43b-count-latency-verdict.json', 'verification/d43b-coded-usefulness-report.json',
              # D43c, the second retry, puts the hook back into `patterns/store_conditions.py` (and the post-pass into
              # `demos/mockups/store_parity.py`'s replay and `coded_usefulness.cjs`'s bindings), so it freezes the three
              # reports D43 and D43b froze while the hook was in the tree, on their precedent (signed off by the
              # coordinator as delegate at D43c's code checkpoint): D39's coded-only usefulness report (D39's decision
              # on the D39 tree, main at 24cd863), and D42's paired verdict and joint usefulness report (D42's decision
              # on the D42 tree, against main at f99e4f9). D43c's own reports supersede them for the current tree. Undone if the hook is removed.
              'verification/d39-coded-usefulness-report.json',
              'verification/d42-paired-verdict.json', 'verification/d42-gene-coded-usefulness-report.json',
              # D44 did not ship (its count-request latency rule, 6.2, missed as written), so its code is not in the
              # tree; its two latency verdicts are kept as frozen records of that decision (coordinator's sign-off as
              # delegate). Both bind `patterns/execution_store.py`, `patterns/store_conditions_counts.py` and D44's
              # tools as at the retry base 4218110.
              'verification/d44-count-latency-verdict.json', 'verification/d44-exclusions-latency-verdict.json',
              # D44b puts D44's code back into `patterns/execution_store.py`, which D43c's count-latency verdict binds;
              # it is frozen as historical (D43c's decision on the D43c tree, against main at a28c324), superseded for
              # the current tree by `verification/d44b-count-latency-verdict.json` (coordinator's sign-off as delegate).
              # Undone if D44b is reverted.
              'verification/d43c-count-latency-verdict.json',
              # D46 places the trajectory page's index periods without the generator's truth (`shared/core.js`, rule
              # reconcile_v1), so every usefulness report that measures over the page's windows and binds `core.js` and
              # `trajectory/app.js` would record other figures if regenerated. Four are frozen as historical records of
              # their decisions on truth-grouped windows, each superseded for the current tree by
              # `verification/d46-window-usefulness-report.json` (coordinator's sign-off as delegate, D46's D3): D36's
              # rise usefulness, D38's gene usefulness, D43c's coded usefulness and D45's coded-default usefulness, each as
              # last regenerated on main at 28a3cbf. D45's page report is regenerated instead. Undone if D46 is reverted.
              'verification/d36-rise-usefulness-report.json', 'verification/d38-gene-usefulness-report.json',
              'verification/d43c-coded-usefulness-report.json', 'verification/d45-coded-default-usefulness-report.json',
              # D49 turns both constants of `trajectory/store_request.js` on (the owner's decision on D45's verdict). D45's
              # page report assessed that flip by loading the translator with the constants substituted from `= false`, a
              # file its tool (`coded_default.cjs`) refuses once they are true; it records D45's assessment of the
              # pre-flip page, as last regenerated on main at 0a17003 (D48b), superseded for the current tree by
              # `verification/d49-flip-census-report.json` (coordinator's sign-off as delegate, D49's checkpoint).
              'verification/d45-coded-default-page-report.json',
              # E0 did not ship (its rule 1 missed as written: four misses, each a truth id the generator reuses, which the
              # scorer resolved to the wrong event), so its code is not in the tree; its three reports are kept as frozen
              # records of that measurement, as at the retry base e53ac3b (coordinator's sign-off as delegate, option (a)).
              # Each binds `tools/e0_measure.py`, `patterns/mention_time.py` and `patterns/synthetic_mentions.py` as there.
              'verification/e0-mention-time-soundness-report.json', 'verification/e0-mention-time-defects-report.json',
              'verification/e0-mention-time-arms-report.json',
              # D53 changes `shared/core.js` and `trajectory/app.js`, which D49's flip census binds. Its rule 2.1 is a
              # point-in-time claim against D49's base 0a17003 (no file under `patterns/` changed since), which E0b's three
              # added files (`patterns/mention_time.py`, `synthetic_mentions.py`, `test_synthetic_mentions.py`) make false on
              # any later tree. D53's regeneration showed every other figure equal. Kept as D49's record of its own tree, as
              # committed on main at 34af272 (coordinator's sign-off as delegate, D53, under the conflicting-provisions rule).
              'verification/d49-flip-census-report.json',
              # D52 did not ship (rule 6, its latency rule, missed as written), so its code is not in the tree; its six
              # reports are kept as frozen records of that decision, measured on the retry base f783bd0 (branch
              # d52-retry-base), whose translator, server narrowing (`index_hull.py`) and tools they bind (coordinator's
              # sign-off as delegate). D52b retries it.
              'verification/d52-anchor-worlds-report.json', 'verification/d52-anchor-defects-report.json',
              'verification/d52-anchor-reference-report.json', 'verification/d52-anchor-census-report.json',
              'verification/d52-anchor-usefulness-report.json', 'verification/d52-anchor-latency-verdict.json',
              # D52b, D52 retried with the server's narrowing cached, did not ship either (rule 6, its latency rule, missed
              # as written), so its code is not in the tree; its six reports are kept as frozen records of that decision,
              # measured on the retry base 309c1b0 (branch d52b-retry-base), whose translator, cached narrowing and tools
              # they bind (coordinator's sign-off as delegate).
              'verification/d52b-anchor-worlds-report.json', 'verification/d52b-anchor-defects-report.json',
              'verification/d52b-anchor-reference-report.json', 'verification/d52b-anchor-census-report.json',
              'verification/d52b-anchor-usefulness-report.json', 'verification/d52b-anchor-latency-verdict.json',
              # D52c, D52b retried with the hidden step simplified after the narrowing and the cache filled at the server's
              # start, did not ship either (rule 3, the census's identity check, missed as written by its class text; every
              # other rule met), so its code is not in the tree; its six reports are kept as frozen records of that
              # decision, measured on the retry base (branch d52c-retry-base), whose translator, narrowing, simplification and
              # tools they bind (coordinator's sign-off as delegate, 2026-11-21). D52d retries it.
              'verification/d52c-anchor-worlds-report.json', 'verification/d52c-anchor-defects-report.json',
              'verification/d52c-anchor-reference-report.json', 'verification/d52c-anchor-census-report.json',
              'verification/d52c-anchor-usefulness-report.json', 'verification/d52c-anchor-latency-verdict.json',
              # D52d changes `demos/mockups/store_trajectory.py` (D52c's code: the `index` block, the cached narrowing and
              # `index_simplify_v1`; a request without it takes the same path, by a call counter), which D45's coded-default
              # latency verdict binds. It records D45's verdict, last re-measured and met under D48b on 2026-11-20; for the
              # current tree `verification/d52d-anchor-latency-verdict.json` supersedes it, its reference arm being the
              # requests that verdict timed (coordinator's sign-off as delegate at D52c's checkpoint, carried to D52d).
              'verification/d45-coded-default-latency-verdict.json',
              # D55 fixes the count-latency tool (`tools/benchmark_count_requests.py`: a bar whose request was not run is
              # not applicable, and per-run records are flushed as they are measured), which three verdicts bind. Each is a
              # historical measurement of its own increment, as committed on main at 8ecbbcd: tool changed by the subset
              # fix; the verdict stands as measured (coordinator's sign-off as delegate, D55's brief). No benchmark re-run.
              'verification/d44b-count-latency-verdict.json', 'verification/d51-count-investigation.json',
              'verification/d52d-anchor-latency-verdict.json',
              # D60 changes `shared/core.js` (rule reconcile_v2: every stop is paired with an order by the store's own
              # algorithm, and an item's end is clamped as the store's exposure end). D53's three reports compare the page
              # with main at 34af272 and rule that every result under stated and hedged findings is byte-identical to that
              # base's, and that at least one item reads a note under "Coded records only" (rule 3.4: C026's prednisolone
              # course); on v2 C026's course gains its active order, so a regenerated D53 census would fail D53's own rule
              # 3.4. Each is a claim fixed against base 34af272: D53's verdict stands as measured (coordinator's sign-off as
              # delegate, D60, following D48b and D55). D53's removal check lives on in `test_engine_parity.cjs`.
              'verification/d53-coded-start-census-report.json', 'verification/d53-coded-start-trace-report.json',
              'verification/d53-coded-start-usefulness-report.json',
              # D54's figure-equality report pins, in its artifacts map, the digests of the 16 reports that bind
              # `shared/core.js`; D60's regeneration of 13 of them makes it stale. It records D54's verdict as measured
              # (coordinator's sign-off as delegate, D60, review B3).
              'verification/d54-figure-equality-report.json',
              # E3d switches the served store to `linked_v1` (`store_trajectory.STORE_LINK`, edited), which E5a's two reports bind.
              # They record E5a's ruled measurement on the pre-E3d tree, as committed on main at b3d78f0. E5a's fidelity rule
              # compares its G arm with the server, so on the current tree (the server serves GK) a regenerated report would
              # read `fidelity_to_the_server: met false`: true of the new tree, not a refresh of E5a's record. Kept as E5a's
              # record of its own tree; for the current tree `verification/e3d-fidelity-report.json` supersedes it (coordinator's
              # sign-off as delegate, E3d's brief, decision (a), following D39's freeze of D38).
              'verification/e5a-anchored-arms-report.json', 'verification/e5a-fidelity-page-report.json',
              # E0d times the served store's letter mentions under `normalised_v2` before `linked_v1`
              # (`store_trajectory.STORE_TIME`, `store_served.build(..., time=)`, edited), which E3d's and E0c's reports bind.
              # Five are frozen as records of their own increments (coordinator's sign-off as delegate, E0d plan section 4.2,
              # decision (a)); the other seven are regenerated with results equal:
              # - E3d's fidelity report compares `'linked_v1'` with the served store, which now serves K2, so regenerated it
              #   would read `met: false`, true of the new tree, not a refresh of E3d's record (E5a's precedent); superseded by
              #   `verification/e0d-fidelity-report.json`;
              # - E3d's latency verdict patches `STORE_LINK` on the served class, which now also applies `STORE_TIME` (and
              #   refuses a time without a link), so it would no longer measure E3d's sides; superseded by
              #   `verification/e0d-latency-verdict.json`;
              # - E0c's letters report, fidelity report and ruled verdict need the frozen held-out letter set and the leakage
              #   audit, a one-time record; re-reading a spent held-out set is the owner's call, not a refresh. The verdict
              #   records E0c's decision, with rule 11 read as met. Whoever next regenerates E0c's fidelity report must first fix
              #   its record-list conjunct (E0c's entry). Each as committed on main at e928342.
              'verification/e3d-fidelity-report.json', 'verification/e3d-latency-verdict.json',
              'verification/e0c-letters-report.json', 'verification/e0c-fidelity-report.json',
              'verification/e0c-ruled-verdict.json',
              # D61 changes `demos/mockups/store_trajectory.py` and `trajectory/app.js`, which 29 live reports bind; 27 are
              # regenerated with results equal (plan 6.2). Two are frozen as records of E0d's own measurement
              # (coordinator's sign-off as delegate, D61 plan section 6.2):
              # - E0d's latency verdict was measured on the served store before the partial's flag and the page's second
              #   request; a regenerated verdict would measure D61's request mix, not E0d's (D52d froze
              #   `d45-coded-default-latency-verdict` on the same grounds, D55 three latency verdicts); D61's own latency report
              #   (`verification/d61-latency-report.json`) measures the new path;
              # - E0d's regeneration report is the record of E0d's own regeneration (D54's figure-equality report is the
              #   precedent): regenerating it would record D61's run as E0d's.
              'verification/e0d-latency-verdict.json', 'verification/e0d-regeneration-report.json',
              # D61b: D61's regeneration report records the run of D61's `regenerate` (27 reports, 6,840 s) with D61's
              # `d61_measure.py` on D61's tree. Binding it to D61b's file digests without re-running it would be provenance it
              # does not have, and re-running it would refresh nothing, since D61b changes no file those 27 reports bind (as
              # `verification/e0d-regeneration-report.json` above and D54's figure-equality report).
              'verification/d61-regeneration-report.json',
              # D61c: D61b's comparison report records D61b's comparison against D61b's merge base by D61b's tool (`ruled_b`, the
              # precedent of `d61-regeneration-report` above); D61c writes its own, bound (`verification/d61c-compare-report.json`).
              'verification/d61b-compare-report.json',
              # W4 (plan 3.4; the coordinator's route-4 sign-off in the log):
              # - E1d's challenge set is a spent held-out letter set; re-reading it is the owner's call, not a refresh. As
              #   committed at 8e84ea6.
              'verification/e1d-challenge-report.json', 'verification/e1d-fidelity-report.json',
              # - D61c's comparison report records D61c's comparison against D61c's merge base by D61c's tool (`ruled_c`); the
              #   precedent of `d61b-compare-report` and `d61-regeneration-report`. W4 compares with `ruled_w4` and writes no
              #   compare report.
              'verification/d61c-compare-report.json',
              # W5 (plan 3.3; the coordinator's route-4 sign-off in the log, the owner's OK 2026-12-23): four of W4's own records time
              # or count against W4's merge base (8e84ea6) with W4's tool, so no rerun can reproduce them. As committed at 41eb70b.
              # - w4-speed: L1/L2 against W4's merge-base yardstick; w4-defects: W4's plants against W4's code; w4-census: the census
              #   against W4's merge base, with G1 nested in failure_total; w4-regeneration: W4's B2 record of its own reruns.
              'verification/w4-speed-report.json', 'verification/w4-defects-report.json', 'verification/w4-census-report.json',
              'verification/w4-regeneration-report.json',
              # W6 (plan 3.3, the owner's OK to plan v3 2026-12-25; as W5 froze W4's): four of W5's own records time or count against W5's merge base (41eb70b)
              #   with W5's tool, so no rerun can reproduce them. As committed at a256d16.
              # - w5-speed: L1/L2 against W5's merge-base yardstick; w5-defects: W5's plants against W5's code; w5-census: the census
              #   against W5's merge base; w5-regeneration: W5's B2 record of its own reruns.
              'verification/w5-speed-report.json', 'verification/w5-defects-report.json', 'verification/w5-census-report.json',
              'verification/w5-regeneration-report.json',
              # W17 (plan 7.2, route 4; the owner's OK; as W6 froze W5's): five of W6's own records, which no rerun can reproduce.
              #   As committed at 2c7f61b.
              # - w6-speed: L1/L2 timed against W6's merge-base yardstick; w6-defects: its speed yardstick; w6-census: pins
              #   schema 1.3.0 (`w6_measure.py:101, 3795`); w6-regeneration: W6's B2 record of its own reruns; w6-exclusions: the
              #   coordinator's decision (Q3), it records W6's 18 evaluator failures, which a rerun would reproduce.
              'verification/w6-speed-report.json', 'verification/w6-defects-report.json', 'verification/w6-census-report.json',
              'verification/w6-regeneration-report.json', 'verification/w6-exclusions-report.json',
              # W18 (plan v2.1 7.2, route 4; the owner's OK to D-6, 2027-01-01; as W17 froze W6's): four of W17's own records, which
              #   no rerun can reproduce. As committed at 905ef31.
              # - w17-speed: L1/L2/L3 timed against W17's merge base; w17-defects: its page plants are exact-line swaps on W17's
              #   page (`w17_measure.PAGE_SWAPS`), whose lines W18 rewrites; w17-regeneration: W17's B2 record of its own reruns;
              #   w17-scope: G against W17's base, which at W18's head would list W18's files.
              'verification/w17-speed-report.json', 'verification/w17-defects-report.json', 'verification/w17-regeneration-report.json',
              'verification/w17-scope-report.json',
              # D62 requires every bound report to bind its producer's code (`tools/check_report_closure.py`). Five reports are
              # frozen instead (coordinator as the owner's delegate, D62 plan finding 4), each with its reason:
              # - d44b-exclusions-latency-verdict: paired verdict against a reference commit (D48b era); D55 precedent; frozen by
              #   the coordinator as owner delegate, D62;
              # - d48b-search-latency-verdict: paired verdict against a reference commit (D48b era); D55 precedent; frozen by the
              #   coordinator as owner delegate, D62;
              # - matcher-comparison-report: paired verdict against a reference commit (D48b era); D55 precedent; frozen by the
              #   coordinator as owner delegate, D62;
              # - claim-projection-report: no producer in the tree;
              # - local-claim-projection-report: no producer in the tree.
              'verification/d44b-exclusions-latency-verdict.json', 'verification/d48b-search-latency-verdict.json',
              'verification/matcher-comparison-report.json',
              'verification/claim-projection-report.json', 'verification/local-claim-projection-report.json'}


# D61b: a tracked, non-historical report that binds nothing (no artifact map the gate recognises and no build record) used to be
# skipped before it was counted: D61's six reports were silent that way until 2026-12-14 (found by the D61b plan). It now fails
# unless it is named here with the reason it binds nothing. A new report that binds nothing is a finding, not an addition to this
# set: give it an `artifacts` map. Each entry is checked the other way too: one that now binds something is stale here.
UNBOUND = {
    'verification/completion-register.json': ('its `evidence` entries are lists of paths (`README.md`, ...), not digest maps, so the '
                                              'gate does not see them; `tools/check_completion.py` re-hashes the requirements source '
                                              'and the evidence at its own run and writes the digests in its own report'),
    'verification/exact-interval-report.json': 'a test-suite pass record (counts and scope), no file is hashed',
    'verification/mimic-demo-inputevents-report.json': 'binds external pins (published checksums and the source URL), not repository files',
    'verification/pro-solid-run/evidence.json': 'a run record of the PRO/SOLID demo, hashes a graph and snapshot id, not repository files',
    'verification/pro-solid-run/match.json': 'a run record of the PRO/SOLID demo (one match answer), no file is hashed',
    'verification/pro-solid-run/matcher-case.json': 'the input case of the PRO/SOLID demo run, no file is hashed',
    'verification/reference-report.json': 'the oracle cases and properties pass record, no file is hashed',
    'verification/structural-report.json': 'schema and example validation counts, no file is hashed',
    'verification/test-count-report.json': 'suite totals, kept equal to docs/status.md by `tools/check_test_counts.py`, no file is hashed',
    'verification/unique-claim-review-synthetic-report.json': 'hashes a review file and a package context id, not repository paths',
    'verification/v21-additions-report.json': 'a specification-addition consistency record, no file is hashed',
    'verification/v22-additions-report.json': 'a specification-addition consistency record, no file is hashed',
    'verification/v23-additions-report.json': 'a specification-addition consistency record, no file is hashed',
    'verification/v24-pro-solid-report.json': 'a test-suite pass record (counts, python version), no file is hashed'}
PENDING = {name for name, reason in UNBOUND.items() if reason.startswith('PENDING')}


def digests(path):
    """Both conventions, so a producer's choice is never mistaken for staleness."""
    raw = (ROOT / path).read_bytes()
    answers = {hashlib.sha256(raw).hexdigest()}
    try:
        answers.add(hashlib.sha256((ROOT / path).read_text().encode('utf-8')).hexdigest())
    except (UnicodeDecodeError, ValueError):
        pass
    return answers


HEX = set('0123456789abcdef')

# Roots of files that live outside this repository but are bound by digest: the pinned
# MIMIC-IV demo layout. Listing them, rather than inferring repository paths from what
# git tracks today, is deliberate. Inferring failed exactly when it mattered: once a
# whole top-level folder moved, its old name was no longer tracked, so every binding
# under it stopped looking like a repository path and was skipped again. An unknown
# external root now fails the gate loudly instead, and belongs on this list.
EXTERNAL_ROOTS = {'icu', 'hosp'}
# Repository files whose conventional names carry no suffix. Without this, a map binding one of them (E1c binds
# `tools/extraction/data/medspacy/LICENSE`) failed the shape test and the WHOLE map was silently skipped, so the
# report went unchecked (found 2026-12-01).
SUFFIXLESS_FILES = {'LICENSE', 'NOTICE', 'COPYING', 'Makefile', 'Dockerfile'}
# ...and their dash-qualified forms (LICENSE-CLDR, NOTICE-ICU): one such key once hid a whole map again (E0c, 2026-12-08).


def repository_path(key):
    """Whether a key names a file in this repository, present or not.

    Decided by shape: relative, inside the tree, with a file suffix, and not under a
    known external root.
    """
    if not isinstance(key, str) or not key or key.startswith('/') or '://' in key:
        return False
    path = pathlib.PurePosixPath(key)
    return ('..' not in path.parts and (bool(path.suffix) or path.name in SUFFIXLESS_FILES
                                        or path.name.split('-', 1)[0] in SUFFIXLESS_FILES)
            and path.parts[0] not in EXTERNAL_ROOTS)


def is_digest(value):
    return isinstance(value, str) and len(value) == 64 and set(value) <= HEX


# W4: maps a report records on purpose as a *reference* to files at a fixed earlier commit, not as the files its run
# used. Each is pinned by the digest of its exact content (canonical JSON), so any other map, or this one with a single
# digest changed, is still an artifact map and is checked. Keep this list short; each entry needs its reason.
REFERENCE_MAPS = {
    # e0d-fidelity's F3 (b') recompute (W4 plan, F3): E3d's builder artifacts as committed at 835e975
    # (patterns/execution_store.py and schemas/execution-store-manifest.schema.json), with which the served K2 snapshot's
    # id is recomputed as E3d built it (`tools/e0d_measure.py` E3D_BUILDER). The run's own files are bound by the report's
    # `artifacts` map.
    'dfd447f6bc39fb807ac7add4e32d7bb49d38b836f783267e9fcf4ab7e6e8e0df',
}


def canonical_digest(mapping):
    return hashlib.sha256(json.dumps(mapping, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def artifact_maps(node, found):
    """Every dict that maps repository paths to 64-hex digests, whether or not each
    path still exists, except a pinned reference map (`REFERENCE_MAPS`).

    Recognized by shape rather than by key name, because producers call these
    `artifacts`, `mapping_files`, `fixture_sha256` and more; keying off a name would
    quietly skip whichever one gets added next.
    """
    if isinstance(node, dict):
        keys = list(node)
        if (keys and all(repository_path(k) and is_digest(node[k]) for k in keys)
                and canonical_digest(node) not in REFERENCE_MAPS):
            found.append(node)
        for value in node.values():
            artifact_maps(value, found)
    elif isinstance(node, list):
        for value in node:
            artifact_maps(value, found)
    return found


RECORD_RULE = 'runtime_record_v1'
RECORD_KEYS = {'rule', 'modules', 'files', 'versions', 'root', 'settings'}


def build_records(report, found):
    """The build record of a report (D34): its top-level `build_provenance`, named explicitly. Its `modules` and
    `files` are maps of repository paths to digests, checked by `artifact_maps` like any other; this returns the
    record so that its shape can be checked too."""
    record = report.get('build_provenance') if isinstance(report, dict) else None
    if record is not None:
        found.append(record if isinstance(record, dict) else {'rule': None})
    return found


def record_problems(record):
    """Why a build record is not one the gate can check, as strings: an unknown rule (the earlier static fingerprint
    included) or key, or a `modules` or `files` that is not a non-empty map of repository paths to digests."""
    if record.get('rule') != RECORD_RULE:
        return [f'a build record has an unknown rule {record.get("rule")!r}']
    if set(record) != RECORD_KEYS:
        return [f'a build record has keys {sorted(record)}, not {sorted(RECORD_KEYS)}']
    problems = []
    for key in ('modules', 'files'):
        value = record[key]
        if not (isinstance(value, dict) and value and all(repository_path(k) and is_digest(v) for k, v in value.items())):
            problems.append(f'a build record\'s {key} is not a map of repository paths to digests')
    return problems


def records_failure(report):
    """Whether a report is an account of a run that did not succeed.

    Several producers deliberately overwrite a stale success with a failure record, so
    that a previous VERIFIED report cannot sit there implying the current state is good.
    That is the right call, and it leaves this gate a problem: the stub's artifact
    digests are computed fresh at the moment of failure, so every binding matches and a
    digest comparison reports the report as current. The profiler's stub carries a full
    map of 73 bindings, so it is not merely skipped -- it is counted as healthy, and the
    gate falls silent about the measurement that was just replaced.

    Recognized by shape rather than by one producer's vocabulary, like artifact_maps
    above: a status naming a failure, an explicit `passed: False`, or a populated
    failure field. A report that merely carries `failure: None` has not failed.
    """
    if not isinstance(report, dict):
        return False
    status = report.get('status')
    if isinstance(status, str) and 'FAIL' in status.upper():
        return True
    if report.get('passed') is False:
        return True
    return any(report.get(key) for key in ('failure', 'failure_code'))


def loaded(name):
    """The parsed report, or None when it is not readable JSON."""
    try:
        return json.loads((ROOT / name).read_text())
    except (ValueError, UnicodeDecodeError):
        return None


def tracked_reports():
    listing = subprocess.run(['git', 'ls-files', 'verification'], cwd=ROOT,
                             capture_output=True, text=True, check=True)
    return sorted(name for name in listing.stdout.split() if name.endswith('.json'))


def main():
    problems, checked, bound = [], 0, 0
    for name in tracked_reports():
        if name in HISTORICAL:
            continue
        report = loaded(name)
        if report is None:      # D61b C1: a tracked report that is not readable JSON is no less silent than an unbound one
            problems.append(f'{name}: is not readable JSON, so nothing it binds can be checked')
            checked += 1
            continue
        # Checked before the digests, and independently of whether this report binds
        # anything: a failure stub's bindings are fresh by construction, so comparing
        # them proves only that the failure was recorded recently.
        if records_failure(report):
            problems.append(f'{name}: records a failed run and is not current verification')
            checked += 1
            continue
        maps = artifact_maps(report, [])
        records = build_records(report, [])
        if not maps and not records:
            if name not in UNBOUND:
                problems.append(f'{name}: binds no artifact and is not listed in UNBOUND (a gate that skips it is silent about it)')
                checked += 1
            continue
        if name in UNBOUND:
            problems.append(f'{name}: is listed in UNBOUND but now binds artifacts; remove it from UNBOUND')
        checked += 1
        for mapping in maps:
            for path, recorded in mapping.items():
                bound += 1
                if not (ROOT / path).is_file():
                    problems.append(f'{name}: {path} is bound but no longer in the repository')
                elif recorded not in digests(path):
                    problems.append(f'{name}: {path} no longer matches its recorded digest')
        for record in records:
            problems.extend(f'{name}: {problem}' for problem in record_problems(record))
    for problem in sorted(set(problems)):
        print(f'::error::{problem}')
    print(f'report provenance: {checked} reports, {bound} bindings, '
          f'{len(set(problems))} stale')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
