"""D62: every bound report binds the code its producing tool loads, and the debt can only shrink.

`tools/check_report_provenance.py` (the gate) fails when a file a report binds changes. But a report's maps list only what its
tool's hand-written `ARTIFACTS` named, and at D62's base 76 of the 79 audited reports missed repository code their producer
loads (1,229 pairs; `patterns/series_values.py` alone in 36). A change to such a file staled the report silently.

This check closes that, without rewriting any report or tool:
- `PRODUCERS` names each bound report's producing tool (`path`, or `path::handler` for one subcommand of a multi-subcommand
  tool), and `tools/report_closure.py` computes its closure: the repository code it loads;
- a report binds its closure through its own artifact maps (and build record), or through its entry in
  `verification/closure-bindings.json` (the ledger), which the gate reads as an artifact map like any other;
- a ledger entry is only valid if the bound files are provably those of the run (`ledger_problems`, rule 5);
- what is not bound yet is pending (`CLOSURE_PENDING`), with an `until` date, and may only shrink against the merge base.

Functions, each returning a list of problem strings (D62 rules):
  producer_problems    rule 2: every bound report has exactly one declared, plausible producer
  exempt_problems      rule 3: exemptions are few, justified and live
  coverage_problems    rule 4 (and 1(c), 1(d)): no bound report misses a file of its producer's closure, unless pending
  ledger_problems      rule 5: every ledger entry names its producing commit, and its identity is proved per file
  pending_problems     rule 4: the burn-down, against the merge base's tables (parsed, never imported)
  ci_problems          rules 5 and 7: the CI steps this relies on exist as named
  scope_d62            rule 8: the D62 branch's scope (run by the coordinator: `--scope`)

`main` needs the repository's history: on a shallow clone it exits 2 with HISTORY_REQUIRED and no verdict (neither a pass nor
a staleness claim). Otherwise it prints the pending line and the counts, and exits 1 on any problem, 0 otherwise.

What this check silently skips is listed in `tools/report_closure.py` (rule 1): libraries, paths built at run time, Python
embedded in JS strings, data reads (advisory), reads at a ref, and tree-state observations. HISTORICAL and UNBOUND reports are
the gate's, by design.
"""
import ast
import datetime
import fnmatch
import hashlib
import importlib.util
import json
import pathlib
import re
import shlex
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import check_report_provenance as gate  # noqa: E402  (HISTORICAL, UNBOUND, artifact_maps, tracked_reports: read, never edited)
from tools.report_closure import DYNAMIC, Repo  # noqa: E402

LEDGER = 'verification/closure-bindings.json'
LEDGER_RULE = 'closure_bind_v1'
THIS = 'tools/check_report_closure.py'
CONTRACTS = '.github/workflows/contracts.yml'
CLOSURE_STEP = "Committed reports bind their producers' code (D62)"
RULE7_STEP = 'D62 rule 7: R1 verifiers reproduce their committed reports'
SEMANTIC_LOCK = 'patterns/requirements-semantic.lock.txt'
HISTORY_REQUIRED = 'HISTORY_REQUIRED'
OWNER_RULING_DAYS = 28
# Route 3 (docs/design.md, principle 7): a pending entry is "at most four weeks out". Enforced for every entry new against
# the merge base (review F7, D62a), on top of the owner-ruling bound above.
NEW_PENDING_DAYS = 28

# Rule 2. Each bound report's producer: `entries` (specs), `how` it was established, and an optional `writer` (a file the
# entry calls to write the report, through which the report's profile is plausible). `how`: 'table' (a tool's own table of
# the reports it writes), 'writes' (the tool writes that path), 'profile' (the report's profile or schema is set in the tool),
# or per subcommand (D62 plan, finding 6: e0c, e0d, e3d and d61, cut only inside their own file).
PRODUCERS = {
    'verification/authored-retrieval-scale.json': {'entries': ['tools/evaluate_retrieval.py'], 'how': 'writes'},
    'verification/clinical-source-preflight-demo-report.json': {'entries': ['patterns/verify_clinical_source_preflight.py'], 'how': 'profile'},
    'verification/concept-measure-benchmark.json': {'entries': ['tools/evaluate_concept_measures.py'], 'how': 'writes'},
    'verification/configured-pressure-workload-report.json': {'entries': ['demos/presentation/benchmark_configured_pressure.py'], 'how': 'profile'},
    'verification/d46-window-census-report.json': {'entries': ['demos/mockups/d46_windows.cjs'], 'how': 'table'},
    'verification/d46-window-reference-report.json': {'entries': ['demos/mockups/d46_windows.cjs'], 'how': 'table'},
    'verification/d46-window-usefulness-report.json': {'entries': ['demos/mockups/d46_windows.cjs'], 'how': 'table'},
    'verification/d47-page-census-report.json': {'entries': ['demos/mockups/d47_page.cjs'], 'how': 'table'},
    'verification/d47-page-reference-report.json': {'entries': ['demos/mockups/d47_page.cjs'], 'how': 'table'},
    'verification/d47-page-usefulness-report.json': {'entries': ['demos/mockups/d47_page.cjs'], 'how': 'table'},
    'verification/d49-flip-usefulness-report.json': {'entries': ['demos/mockups/d49_flip.cjs'], 'how': 'table'},
    'verification/d52d-anchor-census-report.json': {'entries': ['demos/mockups/d52_anchor.cjs'], 'how': 'table'},
    'verification/d52d-anchor-defects-report.json': {'entries': ['tools/d52_measure.py'], 'how': 'profile'},
    'verification/d52d-anchor-reference-report.json': {'entries': ['demos/mockups/d52_anchor.cjs'], 'how': 'table'},
    'verification/d52d-anchor-usefulness-report.json': {'entries': ['demos/mockups/d52_anchor.cjs'], 'how': 'table'},
    'verification/d52d-anchor-worlds-report.json': {'entries': ['tools/d52_measure.py'], 'how': 'profile'},
    'verification/d54-generator-census-report.json': {'entries': ['tools/d54_census.py'], 'how': 'profile'},
    'verification/d54-generator-timing-report.json': {'entries': ['tools/d54_census.py'], 'how': 'profile'},
    'verification/d60-stop-grouping-census-report.json': {'entries': ['demos/mockups/d60_stop_grouping.cjs'], 'how': 'profile'},
    'verification/d61-arms-report.json': {'entries': ['tools/d61_measure.py::ruled_c', 'tools/d61_measure.py::ruled_w4', 'tools/d61_measure.py::ruled_w5', 'tools/d61_measure.py::ruled_w6',
                                                     'tools/d61_measure.py::ruled_w17',
                                                     'tools/d61_measure.py::ruled_w18'],
                                          'how': 'table, per subcommand (D62 plan, finding 6); W4 reruns it by ruled_w4, W5 by ruled_w5, W6 by ruled_w6, W17 by ruled_w17, W18 by ruled_w18'},
    'verification/d61-census-report.json': {'entries': ['tools/d61_measure.py::ruled_c', 'tools/d61_measure.py::ruled_w4', 'tools/d61_measure.py::ruled_w5', 'tools/d61_measure.py::ruled_w6',
                                                     'tools/d61_measure.py::ruled_w17',
                                                     'tools/d61_measure.py::ruled_w18'],
                                          'how': 'table, per subcommand (D62 plan, finding 6); W4 reruns it by ruled_w4, W5 by ruled_w5, W6 by ruled_w6, W17 by ruled_w17, W18 by ruled_w18'},
    'verification/d61-defects-report.json': {'entries': ['tools/d61_measure.py::ruled_c', 'tools/d61_measure.py::ruled_w4', 'tools/d61_measure.py::ruled_w5', 'tools/d61_measure.py::ruled_w6',
                                                     'tools/d61_measure.py::ruled_w17',
                                                     'tools/d61_measure.py::ruled_w18'],
                                          'how': 'table, per subcommand (D62 plan, finding 6); W4 reruns it by ruled_w4, W5 by ruled_w5, W6 by ruled_w6, W17 by ruled_w17, W18 by ruled_w18'},
    'verification/d61-latency-report.json': {'entries': ['tools/d61_measure.py::ruled_c', 'tools/d61_measure.py::ruled_w4', 'tools/d61_measure.py::ruled_w5', 'tools/d61_measure.py::ruled_w6',
                                                     'tools/d61_measure.py::ruled_w17',
                                                     'tools/d61_measure.py::ruled_w18'],
                                          'how': 'table, per subcommand (D62 plan, finding 6); W4 reruns it by ruled_w4, W5 by ruled_w5, W6 by ruled_w6, W17 by ruled_w17, W18 by ruled_w18'},
    'verification/d61-worlds-report.json': {'entries': ['tools/d61_measure.py::ruled_c', 'tools/d61_measure.py::ruled_w4', 'tools/d61_measure.py::ruled_w5', 'tools/d61_measure.py::ruled_w6',
                                                     'tools/d61_measure.py::ruled_w17',
                                                     'tools/d61_measure.py::ruled_w18'],
                                          'how': 'table, per subcommand (D62 plan, finding 6); W4 reruns it by ruled_w4, W5 by ruled_w5, W6 by ruled_w6, W17 by ruled_w17, W18 by ruled_w18'},
    'verification/e0b-mention-time-arms-report.json': {'entries': ['tools/e0_measure.py'], 'how': 'table'},
    'verification/e0b-mention-time-defects-report.json': {'entries': ['tools/e0_measure.py'], 'how': 'table'},
    'verification/e0b-mention-time-soundness-report.json': {'entries': ['tools/e0_measure.py'], 'how': 'table'},
    'verification/e0c-arms-report.json': {'entries': ['tools/e0c_measure.py::arms'], 'how': 'table, per subcommand (D62 plan, finding 6)'},
    'verification/e0c-defects-report.json': {'entries': ['tools/e0c_measure.py::defects'], 'how': 'table, per subcommand (D62 plan, finding 6)'},
    'verification/e0c-soundness-report.json': {'entries': ['tools/e0c_measure.py::soundness'], 'how': 'table, per subcommand (D62 plan, finding 6)'},
    'verification/e0d-arms-report.json': {'entries': ['tools/e0d_measure.py::arms'], 'how': 'table, per subcommand (D62 plan, finding 6)'},
    'verification/e0d-census-report.json': {'entries': ['tools/e0d_measure.py::census'], 'how': 'table, per subcommand (D62 plan, finding 6)'},
    'verification/e0d-defects-report.json': {'entries': ['tools/e0d_measure.py::defects'], 'how': 'table, per subcommand (D62 plan, finding 6)'},
    'verification/e0d-fidelity-report.json': {'entries': ['tools/e0d_measure.py::fidelity'], 'how': 'table, per subcommand (D62 plan, finding 6)'},
    'verification/e0d-worlds-report.json': {'entries': ['tools/e0d_measure.py::worlds'], 'how': 'table, per subcommand (D62 plan, finding 6)'},
    'verification/e1a-mention-layer-report.json': {'entries': ['tools/e1_gold_layer.py'], 'how': 'writes'},
    'verification/e1b-extraction-report.json': {'entries': ['tools/e1_evaluate.py'], 'how': 'writes'},
    'verification/e1b2-extraction-report.json': {'entries': ['tools/e1b2_evaluate.py'], 'how': 'writes'},
    'verification/e1c-arms-report.json': {'entries': ['tools/e1_measure.py'], 'how': 'table'},
    'verification/e3a-linker-report.json': {'entries': ['tools/e3_evaluate.py'], 'how': 'profile'},
    'verification/e3b-arms-report.json': {'entries': ['tools/e3_measure.py'], 'how': 'table'},
    'verification/e3d-arms-report.json': {'entries': ['tools/e3d_measure.py::arms'], 'how': 'table, per subcommand (D62 plan, finding 6)'},
    'verification/e3d-census-report.json': {'entries': ['tools/e3d_measure.py::census'], 'how': 'table, per subcommand (D62 plan, finding 6)'},
    'verification/e3d-defects-report.json': {'entries': ['tools/e3d_measure.py::defects'], 'how': 'table, per subcommand (D62 plan, finding 6)'},
    'verification/e3d-worlds-report.json': {'entries': ['tools/e3d_measure.py::worlds'], 'how': 'table, per subcommand (D62 plan, finding 6)'},
    'verification/execution-store-mimic-demo-report.json': {'entries': ['patterns/verify_mimic_store_ingest.py'], 'how': 'profile'},
    'verification/execution-store-scaling-report.json': {'entries': ['tools/benchmark_execution_store.py'], 'how': 'profile'},
    'verification/indexed-source-windows-demo-report.json': {'entries': ['patterns/verify_indexed_source_windows.py'], 'how': 'profile'},
    'verification/integrated-recorded-evaluation.json': {'entries': ['tools/evaluate_integrated_recorded.py'], 'how': 'writes'},
    'verification/live-pressure-demo-report.json': {'entries': ['demos/presentation/benchmark_prepared_pressure.py'], 'how': 'profile'},
    'verification/mapped-pressure-synthetic-report.json': {'entries': ['demos/presentation/benchmark_mapped_pressure.py'], 'how': 'profile'},
    'verification/measurement-claim-report.json': {'entries': ['patterns/verify_measurement_claims.py'], 'how': 'profile'},
    'verification/measurement-source-catalogue-report.json': {'entries': ['patterns/verify_measurement_source_catalogue.py'], 'how': 'profile'},
    'verification/mimic-claim-import-demo-report.json': {'entries': ['patterns/verify_mimic_claim_import.py'], 'how': 'profile'},
    'verification/mimic-record-query-demo-report.json': {'entries': ['patterns/verify_mimic_record_query.py'], 'how': 'profile'},
    'verification/mixed-record-query-report.json': {'entries': ['patterns/verify_mixed_record_query.py'], 'how': 'profile'},
    'verification/partitioned-window-demo-report.json': {'entries': ['patterns/verify_partitioned_windows.py'], 'how': 'profile'},
    'verification/prepared-measurement-session-report.json': {'entries': ['patterns/verify_prepared_measurement_session.py'], 'how': 'profile'},
    'verification/prepared-pressure-arterial-report.json': {'entries': ['demos/presentation/benchmark_prepared_pressure.py'], 'how': 'profile'},
    'verification/prepared-pressure-synthetic-report.json': {'entries': ['demos/presentation/benchmark_prepared_pressure.py'], 'how': 'profile'},
    'verification/pressure-cache-arterial-report.json': {'entries': ['demos/presentation/benchmark_pressure_cache.py'], 'how': 'profile'},
    'verification/pressure-cache-synthetic-report.json': {'entries': ['demos/presentation/benchmark_pressure_cache.py'], 'how': 'profile'},
    'verification/pressure-workload-memory-report.json': {'entries': ['tools/profile_pressure_workload.py'], 'how': 'writes'},
    'verification/public-demo-clinical-features.json': {'entries': ['tools/evaluate_demo_clinical_features.py'], 'how': 'profile'},
    'verification/recorded-workflow-evaluation.json': {'entries': ['tools/evaluate_recorded_workflow.py'], 'how': 'writes'},
    'verification/research-prototype-journey.json': {'entries': ['app/test_server.py'], 'how': 'writes'},
    'verification/reviewed-art-demo-report.json': {'entries': ['patterns/reviewed_source_query.py'], 'how': 'profile'},
    'verification/reviewed-arterial-demo-report.json': {'entries': ['patterns/reviewed_source_query.py'], 'how': 'profile'},
    'verification/reviewed-measurement-mappings-report.json': {'entries': ['patterns/verify_reviewed_measurement_mappings.py'], 'how': 'profile'},
    'verification/reviewed-noninvasive-demo-report.json': {'entries': ['patterns/reviewed_source_query.py'], 'how': 'profile'},
    'verification/reviewed-pressure-overlap-report.json': {'entries': ['patterns/verify_pressure_overlap.py'], 'how': 'profile'},
    'verification/reviewed-record-mappings-report.json': {'entries': ['patterns/verify_reviewed_record_mappings.py'], 'how': 'profile'},
    'verification/source-mixed-query-report.json': {'entries': ['patterns/verify_source_mixed_query.py'], 'how': 'profile'},
    # D62b: its writer, the CLI that writes it (`python -m patterns.source_record_catalogue`; D62a finding 4).
    'verification/source-record-catalogue-demo-report.json': {'entries': ['patterns/source_record_catalogue.py'], 'how': 'writes'},
    'verification/source-record-catalogue-synthetic-report.json': {'entries': ['patterns/verify_source_record_catalogue.py'], 'how': 'profile'},
    'verification/unique-claim-review-demo-report.json': {'entries': ['patterns/verify_unique_claim_review.py'], 'how': 'profile'},
    'verification/w18-defects-report.json': {'entries': ['tools/w18_measure.py'], 'how': 'table (W18: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w18-{k}-report.json', 'profile_template': 'w18-{k}-1.0'},
    'verification/w18-joins-report.json': {'entries': ['tools/w18_measure.py'], 'how': 'table (W18: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w18-{k}-report.json', 'profile_template': 'w18-{k}-1.0'},
    'verification/w18-order-report.json': {'entries': ['tools/w18_measure.py'], 'how': 'table (W18: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w18-{k}-report.json', 'profile_template': 'w18-{k}-1.0'},
    'verification/w18-parity-report.json': {'entries': ['tools/w18_measure.py'], 'how': 'table (W18: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w18-{k}-report.json', 'profile_template': 'w18-{k}-1.0'},
    'verification/w18-readings-report.json': {'entries': ['tools/w18_measure.py'], 'how': 'table (W18: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w18-{k}-report.json', 'profile_template': 'w18-{k}-1.0'},
    'verification/w18-regeneration-report.json': {'entries': ['tools/w18_measure.py'], 'how': 'table (W18: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w18-{k}-report.json', 'profile_template': 'w18-{k}-1.0'},
    'verification/w18-scope-report.json': {'entries': ['tools/w18_measure.py'], 'how': 'table (W18: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w18-{k}-report.json', 'profile_template': 'w18-{k}-1.0'},
    'verification/w18-soundness-report.json': {'entries': ['tools/w18_measure.py'], 'how': 'table (W18: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w18-{k}-report.json', 'profile_template': 'w18-{k}-1.0'},
    'verification/w18-speed-report.json': {'entries': ['tools/w18_measure.py'], 'how': 'table (W18: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w18-{k}-report.json', 'profile_template': 'w18-{k}-1.0'},
    'verification/w18-unresolved-report.json': {'entries': ['tools/w18_measure.py'], 'how': 'table (W18: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w18-{k}-report.json', 'profile_template': 'w18-{k}-1.0'},
    'verification/w18-views-report.json': {'entries': ['tools/w18_measure.py'], 'how': 'table (W18: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w18-{k}-report.json', 'profile_template': 'w18-{k}-1.0'},
    'verification/w4-coverage-report.json': {'entries': ['tools/w4_measure.py'], 'how': 'table (W4: REPORTS, one per subcommand)', 'path_template': 'verification/w4-{k}-report.json', 'profile_template': 'w4-{k}-1.0'},
    'verification/w4-differential-report.json': {'entries': ['tools/w4_measure.py'], 'how': 'table (W4: REPORTS, one per subcommand)', 'path_template': 'verification/w4-{k}-report.json', 'profile_template': 'w4-{k}-1.0'},
    'verification/w4-metamorphic-report.json': {'entries': ['tools/w4_measure.py'], 'how': 'table (W4: REPORTS, one per subcommand)', 'path_template': 'verification/w4-{k}-report.json', 'profile_template': 'w4-{k}-1.0'},
    'verification/w4-reference-report.json': {'entries': ['tools/w4_measure.py'], 'how': 'table (W4: REPORTS, one per subcommand)', 'path_template': 'verification/w4-{k}-report.json', 'profile_template': 'w4-{k}-1.0'},
    'verification/w4-served-report.json': {'entries': ['tools/w4_measure.py'], 'how': 'table (W4: REPORTS, one per subcommand)', 'path_template': 'verification/w4-{k}-report.json', 'profile_template': 'w4-{k}-1.0'},
    'verification/w4-unchanged-report.json': {'entries': ['tools/w4_measure.py'], 'how': 'table (W4: REPORTS, one per subcommand)', 'path_template': 'verification/w4-{k}-report.json', 'profile_template': 'w4-{k}-1.0'},
    'verification/w4-worlds-report.json': {'entries': ['tools/w4_measure.py'], 'how': 'table (W4: REPORTS, one per subcommand)', 'path_template': 'verification/w4-{k}-report.json', 'profile_template': 'w4-{k}-1.0'},
    'verification/w5-coverage-report.json': {'entries': ['tools/w5_measure.py'], 'how': 'table (W5: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w5-{k}-report.json', 'profile_template': 'w5-{k}-1.0'},
    'verification/w5-differential-report.json': {'entries': ['tools/w5_measure.py'], 'how': 'table (W5: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w5-{k}-report.json', 'profile_template': 'w5-{k}-1.0'},
    'verification/w5-metamorphic-report.json': {'entries': ['tools/w5_measure.py'], 'how': 'table (W5: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w5-{k}-report.json', 'profile_template': 'w5-{k}-1.0'},
    'verification/w5-pruning-report.json': {'entries': ['tools/w5_measure.py'], 'how': 'table (W5: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w5-{k}-report.json', 'profile_template': 'w5-{k}-1.0'},
    'verification/w5-reference-report.json': {'entries': ['tools/w5_measure.py'], 'how': 'table (W5: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w5-{k}-report.json', 'profile_template': 'w5-{k}-1.0'},
    'verification/w5-served-report.json': {'entries': ['tools/w5_measure.py'], 'how': 'table (W5: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w5-{k}-report.json', 'profile_template': 'w5-{k}-1.0'},
    'verification/w5-stress-report.json': {'entries': ['tools/w5_measure.py'], 'how': 'table (W5: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w5-{k}-report.json', 'profile_template': 'w5-{k}-1.0'},
    'verification/w5-unchanged-report.json': {'entries': ['tools/w5_measure.py'], 'how': 'table (W5: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w5-{k}-report.json', 'profile_template': 'w5-{k}-1.0'},
    'verification/w5-worlds-report.json': {'entries': ['tools/w5_measure.py'], 'how': 'table (W5: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w5-{k}-report.json', 'profile_template': 'w5-{k}-1.0'},
    'verification/w17-census-report.json': {'entries': ['tools/w17_measure.py'], 'how': 'table (W17: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w17-{k}-report.json', 'profile_template': 'w17-{k}-1.0'},
    'verification/w17-coverage-report.json': {'entries': ['tools/w17_measure.py'], 'how': 'table (W17: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w17-{k}-report.json', 'profile_template': 'w17-{k}-1.0'},
    'verification/w17-metamorphic-report.json': {'entries': ['tools/w17_measure.py'], 'how': 'table (W17: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w17-{k}-report.json', 'profile_template': 'w17-{k}-1.0'},
    'verification/w17-reference-report.json': {'entries': ['tools/w17_measure.py'], 'how': 'table (W17: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w17-{k}-report.json', 'profile_template': 'w17-{k}-1.0'},
    'verification/w17-served-report.json': {'entries': ['tools/w17_measure.py'], 'how': 'table (W17: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w17-{k}-report.json', 'profile_template': 'w17-{k}-1.0'},
    'verification/w17-unresolved-report.json': {'entries': ['tools/w17_measure.py'], 'how': 'table (W17: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w17-{k}-report.json', 'profile_template': 'w17-{k}-1.0'},
    'verification/w17-worlds-report.json': {'entries': ['tools/w17_measure.py'], 'how': 'table (W17: REPORTS, one per subcommand; B2 by regenerate)', 'path_template': 'verification/w17-{k}-report.json', 'profile_template': 'w17-{k}-1.0'},
    'verification/w6-derived-report.json': {'entries': ['tools/w6_measure.py'], 'how': 'table (W6: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w6-{k}-report.json', 'profile_template': 'w6-{k}-1.0'},
    'verification/w6-metamorphic-report.json': {'entries': ['tools/w6_measure.py'], 'how': 'table (W6: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w6-{k}-report.json', 'profile_template': 'w6-{k}-1.0'},
    'verification/w6-reference-report.json': {'entries': ['tools/w6_measure.py'], 'how': 'table (W6: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w6-{k}-report.json', 'profile_template': 'w6-{k}-1.0'},
    'verification/w6-served-report.json': {'entries': ['tools/w6_measure.py'], 'how': 'table (W6: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w6-{k}-report.json', 'profile_template': 'w6-{k}-1.0'},
    'verification/w6-stress-report.json': {'entries': ['tools/w6_measure.py'], 'how': 'table (W6: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w6-{k}-report.json', 'profile_template': 'w6-{k}-1.0'},
    'verification/w6-unchanged-report.json': {'entries': ['tools/w6_measure.py'], 'how': 'table (W6: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w6-{k}-report.json', 'profile_template': 'w6-{k}-1.0'},
    'verification/w6-worlds-report.json': {'entries': ['tools/w6_measure.py'], 'how': 'table (W6: REPORTS, one per subcommand; U1 and U2 in census)', 'path_template': 'verification/w6-{k}-report.json', 'profile_template': 'w6-{k}-1.0'},
    'verification/w9-capture-report.json': {'entries': ['tools/w9_capture.py'], 'how': 'writes'},
}

# Rule 2: the bound reports with no producer in the tree, exactly these two.
NO_PRODUCER = {
    'verification/v26-release-manifest.json': 'the v26 release manifest: written at release by hand-run tooling, it binds the '
                                              'tree it releases',
    LEDGER: "D62's ledger itself: written by `tools/bind_closure.py`, checked by `ledger_problems`",
}
NO_PRODUCER_EXACTLY = frozenset({'verification/v26-release-manifest.json', LEDGER})

# Rule 7: reports whose producer CI re-runs and compares whole, so they need no ledger entry.
_R1 = 'D62 rule 7: R1 verifiers reproduce their committed reports'
VERIFIED_BY_CI = {
    'verification/measurement-claim-report.json': {
        'workflow': CONTRACTS, 'job': 'semantic-support', 'step': _R1, 'producer': 'patterns/verify_measurement_claims.py'},
    'verification/measurement-source-catalogue-report.json': {
        'workflow': CONTRACTS, 'job': 'semantic-support', 'step': _R1, 'producer': 'patterns/verify_measurement_source_catalogue.py'},
    'verification/mixed-record-query-report.json': {
        'workflow': CONTRACTS, 'job': 'semantic-support', 'step': _R1, 'producer': 'patterns/verify_mixed_record_query.py'},
    'verification/prepared-measurement-session-report.json': {
        'workflow': CONTRACTS, 'job': 'semantic-support', 'step': _R1, 'producer': 'patterns/verify_prepared_measurement_session.py'},
    'verification/research-prototype-journey.json': {
        # The real step's name (coordinator's amendment to rule 7, 2026-12-17: the plan's "Run research workflow tests" does
        # not exist; research-prototype.yml is unchanged). A discover step names its producer by `-s`/`-p` (see `_discovers`).
        'workflow': '.github/workflows/research-prototype.yml', 'job': 'research-workflow',
        'step': 'Verify the integrated research journey through HTTP', 'producer': 'app/test_server.py'},
    'verification/reviewed-measurement-mappings-report.json': {
        'workflow': CONTRACTS, 'job': 'semantic-support', 'step': _R1, 'producer': 'patterns/verify_reviewed_measurement_mappings.py'},
    'verification/reviewed-record-mappings-report.json': {
        'workflow': CONTRACTS, 'job': 'semantic-support', 'step': _R1, 'producer': 'patterns/verify_reviewed_record_mappings.py'},
    'verification/source-mixed-query-report.json': {
        'workflow': CONTRACTS, 'job': 'semantic-support', 'step': _R1, 'producer': 'patterns/verify_source_mixed_query.py'},
    'verification/source-record-catalogue-synthetic-report.json': {
        'workflow': CONTRACTS, 'job': 'semantic-support', 'step': _R1, 'producer': 'patterns/verify_source_record_catalogue.py'},
}

# Rule 3: edges cut from a producer's closure, exactly these six (W4: e1d's dropped with its freeze, W4's tool added). Each is tied to its from-file's blob: a change to the
# from-file fails the check until the argument is re-made and the blob updated (review F7).
_E0_REQUESTS = ('only requests_of (reached only from arms_seed, e0_measure.py:366,436,439,533) runs node; this tool calls '
                'neither')
_TREE_STATE = 'a tree-state observation: runs the gate as a pass/fail scope check (owner delegate grant at review, D62)'
_E0C_TREE_STATE = (
    '`ruled` (`e0c_measure.py:856`, the gate call at `:887`) runs the gate after `git add` and keeps only its exit status, as '
    "`evidence.stale_reports` in the frozen verdict. W4's change is to `fidelity_case` (with `record_fidelity`), which "
    'neither calls nor reads the gate. The edge is still a tree-state observation, and no rerun report\'s figure depends on '
    "the gate's code.")
_D61_TREE_STATE = (
    '`ruled_c` (`d61_measure.py:2321`, the gate call at `:2329`) and `rule_5_after` (`:2294`, the gate call at `:2301`, and the '
    'gate module loaded for `tracked_reports`, `HISTORICAL` and `UNBOUND` at `:2302-2305`) run the gate, and `rule_5_before` and '
    '`rule_5_after_of` read its output as pass/fail scope checks. `ruled_w4` runs no gate: its scope is `scope_w4` (in this '
    'file), which reads `git diff` and `git ls-files` only. W4\'s changes (`result_sha256`, `capture_main`, `scope_w4` and '
    "`ruled_w4`) touch no gate call. The gate's output enters only `d61c-compare-report`'s `rule_5_before_regeneration` (frozen in "
    "W4) and `rule_5_after`'s own output, which is no committed report. W5's changes (`scope_w5`, `ruled_w5`, and `ruled_w4`'s "
    '`profile` argument, whose default keeps W4\'s) touch no gate call either: `ruled_w5` is `ruled_w4` with `scope_w5`, which reads '
    '`git diff` and `git ls-files` only (re-made for W5, line references re-checked). W6\'s changes (`scope_w6_of`, `scope_w6`, '
    '`ruled_w6`, and the anchored harness\'s absence branch in `derived_question`, W6 plan v3 N4) touch no gate call either: '
    '`ruled_w6` is `ruled_w4` with `scope_w6`, which reads `git diff` and `git ls-files` only; the N4 branch reads a world\'s times '
    'only (re-made for W6: the line references above moved by 12 lines and are updated). W17\'s changes (`scope_w17_of`, '
    '`scope_w17`, `ruled_w17`, W17 plan 7.3, T39) touch no gate call either: `ruled_w17` is `ruled_w4` with `scope_w17`, which '
    'reads `git diff` and `git ls-files` only (appended after `ruled_w6`: the line references above do not move). W18\'s changes '
    '(`scope_w18_of`, `scope_w18`, `ruled_w18`, W18 plan 7.3) touch no gate call either: `ruled_w18` is `ruled_w4` with '
    '`scope_w18`, which reads `git diff` and `git ls-files` only (appended after `ruled_w17`: the line references above do not '
    'move). The edge is still a tree-state observation.')
_W4_D61_GATE = (
    'W4\'s rule tool imports `d61_measure` for its helpers only (`merge_base`, `median`, `replay`, `spec_of`, `scope_w4_of`, the '
    'regeneration tables and the like); it calls none of the functions that run or load the gate (`ruled_c`, `rule_5_after`, '
    '`rule_5_before`, `rule_5_after_of`; see `_D61_TREE_STATE`), and runs no gate itself. No W4 report\'s figure depends on the '
    'gate\'s code (W4, after its ruled run; the coordinator). Re-made for W17 (T39): W17 adds `scope_w17_of`, `scope_w17` and '
    '`ruled_w17` to `d61_measure`, none of which calls or loads the gate, and W4\'s tool is unchanged. Re-made for W18: W18 adds '
    '`scope_w18_of`, `scope_w18` and `ruled_w18`, none of which calls or loads the gate, and W4\'s tool is unchanged.')
EXEMPT = [
    {'producer': 'tools/e1_evaluate.py', 'from': 'tools/e0_measure.py', 'to': 'demos/mockups/e0_requests.cjs',
     'from_blob': 'da5570725cb3af066838bf54b58cd1fb4bce99a4', 'kind': 'run', 'reason': _E0_REQUESTS},
    {'producer': 'tools/e1b2_evaluate.py', 'from': 'tools/e0_measure.py', 'to': 'demos/mockups/e0_requests.cjs',
     'from_blob': 'da5570725cb3af066838bf54b58cd1fb4bce99a4', 'kind': 'run', 'reason': _E0_REQUESTS},
    {'producer': 'tools/e3_evaluate.py', 'from': 'tools/e0_measure.py', 'to': 'demos/mockups/e0_requests.cjs',
     'from_blob': 'da5570725cb3af066838bf54b58cd1fb4bce99a4', 'kind': 'run', 'reason': _E0_REQUESTS},
    {'producer': 'tools/e0c_measure.py', 'from': 'tools/e0c_measure.py', 'to': 'tools/check_report_provenance.py',
     'from_blob': 'feff596f639c6b391c9ce717e051ad2a34e6fe59', 'kind': 'run', 'reason': _E0C_TREE_STATE},
    {'producer': 'tools/d61_measure.py', 'from': 'tools/d61_measure.py', 'to': 'tools/check_report_provenance.py',
     'from_blob': 'e411b162c59486634495b6211063fcd1a8dcf03a', 'kind': 'function', 'reason': _D61_TREE_STATE},
    {'producer': 'tools/w4_measure.py', 'from': 'tools/d61_measure.py', 'to': 'tools/check_report_provenance.py',
     'from_blob': 'e411b162c59486634495b6211063fcd1a8dcf03a', 'kind': 'function', 'reason': _W4_D61_GATE},
]
EXEMPT_EXACTLY = frozenset({
    ('tools/e1_evaluate.py', 'tools/e0_measure.py', 'demos/mockups/e0_requests.cjs'),
    ('tools/e1b2_evaluate.py', 'tools/e0_measure.py', 'demos/mockups/e0_requests.cjs'),
    ('tools/e3_evaluate.py', 'tools/e0_measure.py', 'demos/mockups/e0_requests.cjs'),
    ('tools/e0c_measure.py', 'tools/e0c_measure.py', 'tools/check_report_provenance.py'),
    ('tools/d61_measure.py', 'tools/d61_measure.py', 'tools/check_report_provenance.py'),
    ('tools/w4_measure.py', 'tools/d61_measure.py', 'tools/check_report_provenance.py')})

# Rule 4: the only reports that may be pending without an owner ruling (d60, and the R2-R4 reruns), as at D62.
D62_PENDING_KEYS = frozenset({
    'verification/clinical-source-preflight-demo-report.json',
    'verification/configured-pressure-workload-report.json',
    'verification/d60-stop-grouping-census-report.json',
    'verification/indexed-source-windows-demo-report.json',
    'verification/integrated-recorded-evaluation.json',
    'verification/live-pressure-demo-report.json',
    'verification/mapped-pressure-synthetic-report.json',
    'verification/mimic-claim-import-demo-report.json',
    'verification/mimic-record-query-demo-report.json',
    'verification/partitioned-window-demo-report.json',
    'verification/prepared-pressure-arterial-report.json',
    'verification/prepared-pressure-synthetic-report.json',
    'verification/pressure-cache-arterial-report.json',
    'verification/pressure-cache-synthetic-report.json',
    'verification/pressure-workload-memory-report.json',
    'verification/public-demo-clinical-features.json',
    'verification/recorded-workflow-evaluation.json',
    'verification/reviewed-art-demo-report.json',
    'verification/reviewed-arterial-demo-report.json',
    'verification/reviewed-noninvasive-demo-report.json',
    'verification/reviewed-pressure-overlap-report.json',
    'verification/source-record-catalogue-demo-report.json',
    'verification/unique-claim-review-demo-report.json',
})

# Rule 4: what each pending report misses, exactly, with its deadline. An entry may only lose files against the merge base,
# and its `until` may not move later. A key outside D62_PENDING_KEYS needs `owner_ruling: {commit, quote}`.
CLOSURE_PENDING = {}

# Rule 8: the paths the D62 branch may change. The reports the coordinator reruns are allowed by exact path through their
# `rerun` ledger entries.
ALLOWED_D62 = frozenset({
    'tools/report_closure.py', THIS, 'tools/bind_closure.py', 'tools/test_report_closure.py', LEDGER, CONTRACTS,
    'tools/check_report_provenance.py', 'tools/test_report_provenance.py', 'tools/check_test_counts.py',
    'verification/test-count-report.json', 'docs/status.md', 'docs/decisions/engine-increment-log.md',
    'docs/design.md'})  # docs/design.md: provisional, the provenance section of the docs (coordinator to confirm)
UNTOUCHED_PREFIXES = ('patterns/', 'demos/', 'app/', 'services/')


# ---- small helpers ---------------------------------------------------------------------------------------------------
def git(root, *args, check=True):
    return subprocess.run(['git', *args], cwd=root, capture_output=True, text=True, check=check).stdout


def git_ok(root, *args):
    return subprocess.run(['git', *args], cwd=root, capture_output=True).returncode == 0


def at(root, rev, path):
    """The bytes of `path` at `rev`, or None when it does not exist there."""
    done = subprocess.run(['git', 'show', f'{rev}:{path}'], cwd=root, capture_output=True)
    return done.stdout if done.returncode == 0 else None


def rev(root, name):
    """The full commit id `name` resolves to, or None."""
    done = subprocess.run(['git', 'rev-parse', '--verify', '--quiet', f'{name}^{{commit}}'], cwd=root,
                          capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


def blob_at(root, commit, path):
    done = subprocess.run(['git', 'rev-parse', '--verify', '--quiet', f'{commit}:{path}'], cwd=root, capture_output=True,
                          text=True)
    return done.stdout.strip() if done.returncode == 0 else None


def tree_blobs(root, commit):
    """{path: blob id} of every file in `commit`'s tree (one `git ls-tree`)."""
    out = {}
    for line in git(root, 'ls-tree', '-r', '-z', '--full-tree', commit).split('\0'):
        if line:
            meta, _, path = line.partition('\t')
            out[path] = meta.split()[2]
    return out


def git_bytes(root, *args):
    return subprocess.run(['git', *args], cwd=root, capture_output=True, check=True).stdout


def conventions(data):
    """Both digest conventions of some bytes: the bytes, and `read_text()` (CRLF and CR normalised), as the gate accepts."""
    out = {hashlib.sha256(data).hexdigest()}
    try:
        text = data.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
        out.add(hashlib.sha256(text.encode('utf-8')).hexdigest())
    except UnicodeDecodeError:
        pass
    return out


def sha256(root, path):
    return hashlib.sha256((pathlib.Path(root) / path).read_bytes()).hexdigest()


def load_json(path):
    try:
        return json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def strip(node):
    """A report's content with its artifact maps replaced by '<map>' and every `build_provenance` dropped: what a run
    computed, as against what it bound (`content_rule`, `stated`)."""
    if isinstance(node, dict):
        keys = list(node)
        if keys and all(gate.repository_path(k) and gate.is_digest(node[k]) for k in keys):
            return '<map>'
        return {k: strip(v) for k, v in node.items() if k != 'build_provenance'}
    if isinstance(node, list):
        return [strip(v) for v in node]
    return node


def own_bound(report):
    """The repository paths a report binds itself: every artifact map the gate recognises, and its build record's
    `modules` and `files`."""
    keys = set()
    for mapping in gate.artifact_maps(report, []):
        keys |= set(mapping)
    for record in gate.build_records(report, []):
        for key in ('modules', 'files'):
            if isinstance(record.get(key), dict):
                keys |= set(record[key])
    return keys


def content_rule(root, report):
    """P for `content_rule`: the oldest commit of the leading run (in `--topo-order`) of commits touching the report whose
    stripped content equals the newest's."""
    current, chosen = None, None
    for commit in git(root, 'log', '--topo-order', '--format=%H', '--', report).split():
        raw = at(root, commit, report)
        if raw is None:
            break
        content = strip(json.loads(raw))
        current = content if current is None else current
        if content != current:
            break
        chosen = commit
    return chosen


def witness(root, report, p, recorded):
    """The run-tree witness: the files whose digest in the report's own maps, as the report stood at `recorded`, does not
    match the file at P under either convention (or which are absent at P). Blind to uncommitted edits in the newly bound
    files themselves."""
    raw = at(root, recorded, report)
    if raw is None:
        return [f'{report} is absent at {recorded[:12]}']
    bad = set()
    for mapping in gate.artifact_maps(json.loads(raw), []):
        for path, digest in mapping.items():
            data = at(root, p, path)
            if data is None:
                bad.add(f'{path} (absent at P)')
            elif digest not in conventions(data):
                bad.add(path)
    return sorted(bad)


def same_run(old, new, report):
    """D62b rule 2: two rerun entries for `report` describe the same run: the same producing commit, the same evidence and
    the same digest of the report. Their bound files may differ (an amendment); each file is proved at P separately."""
    return (isinstance(old, dict) and old.get('producing_commit') == new.get('producing_commit')
            and old.get('evidence') == new.get('evidence')
            and (old.get('artifacts') or {}).get(report) is not None
            and (old.get('artifacts') or {}).get(report) == (new.get('artifacts') or {}).get(report))


def introducing_commit(root, report, p, entry, head='HEAD'):
    """The commit that wrote the report's rerun entry: a non-merge commit in P..HEAD that changes the ledger, whose first
    parent is P and whose ledger holds an entry for the report describing the same run as `entry` (`same_run`: the same P,
    evidence and report digest; D62b lets a later commit amend the bound files); None when there is none."""
    for commit in git(root, 'rev-list', '--no-merges', f'{p}..{head}', '--', LEDGER).split():
        if first_parent(root, commit) != p:
            continue
        raw = at(root, commit, LEDGER)
        if raw is not None and same_run((json.loads(raw).get('reports') or {}).get(report), entry, report):
            return commit
    return None


def first_parent(root, commit):
    return rev(root, f'{commit}^1')


def merge_base(root):
    """(BASE, how): `git merge-base HEAD origin/main` when it exists, otherwise `HEAD^`."""
    done = subprocess.run(['git', 'merge-base', 'HEAD', 'origin/main'], cwd=root, capture_output=True, text=True)
    if done.returncode == 0 and done.stdout.strip():
        return done.stdout.strip(), 'git merge-base HEAD origin/main'
    return rev(root, 'HEAD^'), 'HEAD^ (no merge base with origin/main)'


def load_ledger(root):
    """The ledger's `reports`, or {} when there is no ledger. A malformed ledger raises."""
    path = pathlib.Path(root) / LEDGER
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    if data.get('rule') != LEDGER_RULE or not isinstance(data.get('reports'), dict):
        raise ValueError(f'{LEDGER}: not a {LEDGER_RULE} ledger')
    return data['reports']


def load_regenerated(root):
    """`d61_measure.REGENERATED` of the tree at `root`, or {} when the tool is absent."""
    path = pathlib.Path(root) / 'tools/d61_measure.py'
    if not path.exists():
        return {}
    spec = importlib.util.spec_from_file_location('_d62_d61_measure', path)
    module = importlib.util.module_from_spec(spec)
    saved = list(sys.path)
    try:
        spec.loader.exec_module(module)       # it puts its own folders on sys.path; put them back
    finally:
        sys.path[:] = saved
    return module.REGENERATED


# ---- workflows (a subset of YAML: block mappings, block sequences, scalars and literal blocks) -------------------------
class _Yaml:
    def __init__(self, text):
        self.lines = text.split('\n')
        self.i = 0

    def _skip(self):
        while self.i < len(self.lines) and (not self.lines[self.i].strip() or self.lines[self.i].lstrip().startswith('#')):
            self.i += 1

    def _indent(self):
        line = self.lines[self.i]
        return len(line) - len(line.lstrip(' '))

    def node(self, minimum):
        self._skip()
        if self.i >= len(self.lines) or self._indent() < minimum:
            return None
        ind = self._indent()
        return self.seq(ind) if self.lines[self.i].lstrip().startswith('-') else self.mapping(ind)

    def seq(self, ind):
        out = []
        while True:
            self._skip()
            if self.i >= len(self.lines) or self._indent() != ind or not self.lines[self.i].lstrip().startswith('-'):
                return out
            rest = self.lines[self.i].lstrip()[1:]
            if not rest.strip():
                self.i += 1
                out.append(self.node(ind + 1))
            else:
                self.lines[self.i] = ' ' * (ind + 1) + rest
                out.append(self.node(ind + 1))

    def mapping(self, ind):
        out = {}
        while True:
            self._skip()
            if self.i >= len(self.lines) or self._indent() != ind or self.lines[self.i].lstrip().startswith('- '):
                return out
            m = re.match(r'^([^:#][^:]*?):(?:\s+(.*))?$', self.lines[self.i].strip())
            if not m:
                raise ValueError(f'unparsed workflow line {self.i + 1}: {self.lines[self.i]!r}')
            key, value = m.group(1).strip(), (m.group(2) or '').strip()
            self.i += 1
            if value[:1] in ('|', '>'):
                block = []
                while self.i < len(self.lines) and (not self.lines[self.i].strip() or self._indent() > ind):
                    block.append(self.lines[self.i])
                    self.i += 1
                while block and not block[-1].strip():
                    block.pop()
                cut = min((len(b) - len(b.lstrip(' ')) for b in block if b.strip()), default=0)
                out[key] = '\n'.join(b[cut:] for b in block)
            elif value == '':
                self._skip()
                nested = self.i < len(self.lines) and (self._indent() > ind or (
                    self._indent() == ind and self.lines[self.i].lstrip().startswith('- ')))
                out[key] = self.node(ind if nested and self._indent() == ind else ind + 1) if nested else None
            else:
                if value[:1] not in ('"', "'") and ' #' in value:
                    value = value.split(' #', 1)[0].rstrip()
                if len(value) > 1 and value[0] == value[-1] and value[0] in ('"', "'"):
                    value = value[1:-1]
                out[key] = value


def parse_workflow(text):
    """A GitHub workflow file as nested dicts and lists (the YAML subset this repository's workflows use)."""
    return _Yaml(text).node(0) or {}


def workflow_steps(root, workflow, job):
    """The steps of `job` in `workflow` (a list of dicts), or None when either is missing."""
    path = pathlib.Path(root) / workflow
    if not path.exists():
        return None
    jobs = (parse_workflow(path.read_text()) or {}).get('jobs') or {}
    if job not in jobs or not isinstance(jobs[job], dict):
        return None
    return jobs[job].get('steps') or []


# ---- the state a check runs over -------------------------------------------------------------------------------------
class State:
    """The tables and the tree a check runs over. Tests pass copies of the tables, or a temporary tree (with the gate's ROOT
    patched to it, since the gate lists reports through its own ROOT)."""

    def __init__(self, root=None, producers=None, no_producer=None, verified=None, exempt=None, pending=None,
                 pending_keys=None, ledger=None, regenerated=None, today=None, dynamic=None):
        self.root = pathlib.Path(root or ROOT).resolve()
        self.producers = PRODUCERS if producers is None else producers
        self.no_producer = NO_PRODUCER if no_producer is None else no_producer
        self.verified = VERIFIED_BY_CI if verified is None else verified
        self.exempt = EXEMPT if exempt is None else exempt
        self.pending = CLOSURE_PENDING if pending is None else pending
        self.pending_keys = D62_PENDING_KEYS if pending_keys is None else pending_keys
        self.ledger = load_ledger(self.root) if ledger is None else ledger
        self._regenerated = regenerated
        self.today = today or datetime.date.today()
        self.dynamic = DYNAMIC if dynamic is None else dynamic
        self._repo, self._closures, self._bound = None, {}, None
        self.stats = {}

    @property
    def repo(self):
        if self._repo is None:
            self._repo = Repo(self.root, self.exempt, self.dynamic)
        return self._repo

    @property
    def regenerated(self):
        if self._regenerated is None:
            self._regenerated = load_regenerated(self.root)
        return self._regenerated

    def closure(self, report):
        """(files, reads, unresolved, exempt edges used) of the report's producer. Raises KeyError for a missing handler."""
        entries = tuple(self.producers[report]['entries'])
        if entries not in self._closures:
            try:
                self._closures[entries] = self.repo.closure(list(entries), entries[0].split('::')[0])
            except KeyError as exc:
                self._closures[entries] = exc
        got = self._closures[entries]
        if isinstance(got, KeyError):
            raise got
        return got

    def report(self, name):
        return load_json(self.root / name)

    def bound(self):
        """The reports the gate counts as bound: tracked, not HISTORICAL, readable, not a failure record, binding something,
        and not in UNBOUND."""
        if self._bound is None:
            out = []
            for name in gate.tracked_reports():
                if name in gate.HISTORICAL:
                    continue
                report = self.report(name)
                if report is None or gate.records_failure(report):
                    continue
                if (gate.artifact_maps(report, []) or gate.build_records(report, [])) and name not in gate.UNBOUND:
                    out.append(name)
            self._bound = out
        return self._bound

    def audited(self):
        return [name for name in self.bound() if name not in self.no_producer]


# ---- rule 2 ----------------------------------------------------------------------------------------------------------
def producer_problems(st=None):
    st = st or State()
    problems = []
    if set(st.no_producer) != NO_PRODUCER_EXACTLY:
        problems.append(f'NO_PRODUCER is {sorted(st.no_producer)}, not exactly {sorted(NO_PRODUCER_EXACTLY)}')
    audited = st.audited()
    for name in audited:
        if name not in st.producers:
            problems.append(f'{name}: bound, but has no PRODUCERS entry and is not in NO_PRODUCER')
    for name in sorted(st.producers):
        entry = st.producers[name]
        if name not in audited:
            problems.append(f'{name}: has a PRODUCERS entry but the gate does not count it as bound (a stale entry)')
            continue
        specs = entry.get('entries') or []
        if not specs:
            problems.append(f'{name}: its PRODUCERS entry names no entry file')
            continue
        texts = []
        for spec in specs:
            path, _, handler = spec.partition('::')
            if not (st.root / path).is_file():
                problems.append(f'{name}: entry file {path} does not exist')
                continue
            texts.append((st.root / path).read_text(encoding='utf-8', errors='replace'))
            if handler:
                try:
                    st.repo.file_edges(path, handler)
                except KeyError:
                    problems.append(f'{name}: entry {spec}: {path} has no handler {handler!r}')
        writer = entry.get('writer')
        if writer:
            if not (st.root / writer).is_file():
                problems.append(f'{name}: writer {writer} does not exist')
            else:
                texts.append((st.root / writer).read_text(encoding='utf-8', errors='replace'))
        report = st.report(name) or {}
        needles = [v for v in (report.get('profile'), report.get('schema')) if isinstance(v, str) and v]
        needles.append(pathlib.PurePosixPath(name).stem)
        template, profile_template = entry.get('path_template'), entry.get('profile_template')
        if template and profile_template:   # W4: paths and profiles built as f-strings over a tuple of quoted names
            m = re.fullmatch(re.escape(template).replace(re.escape('{k}'), '([a-z0-9_]+)'), name)
            if (m and report.get('profile') == profile_template.format(k=m.group(1))
                    and any(f"f'{template}'" in t and f"f'{profile_template}'" in t and f"'{m.group(1)}'" in t for t in texts)):
                needles.append(name)
                texts.append(name)
        if not any(n in t for n in needles for t in texts):
            problems.append(f'{name}: implausible producer: none of {needles} occurs in {specs}'
                            + (f' or its writer {writer}' if writer else ''))
    for key, (_, args, path) in sorted(st.regenerated.items()):
        if path not in st.producers:
            problems.append(f'{path}: in d61_measure.REGENERATED ({key}) but has no PRODUCERS entry')
            continue
        specs = [s.partition('::') for s in st.producers[path]['entries']]
        tool = args[0]
        files = [s[0] for s in specs]
        if tool not in files:
            problems.append(f'{path}: d61_measure.REGENERATED runs {tool}, but its PRODUCERS entry names {files}')
        elif tool in ('tools/e0c_measure.py', 'tools/e0d_measure.py', 'tools/e3d_measure.py'):
            handlers = [s[2] for s in specs if s[0] == tool]
            if args[1] not in handlers:
                problems.append(f'{path}: d61_measure.REGENERATED runs {tool} {args[1]}, but its PRODUCERS handler is {handlers}')
    return problems


# ---- rule 3 ----------------------------------------------------------------------------------------------------------
def exempt_problems(st=None):
    st = st or State()
    problems = []
    if len(st.exempt) != 6:
        problems.append(f'EXEMPT has {len(st.exempt)} entries, not exactly 6')
    triples = {(e.get('producer'), e.get('from'), e.get('to')) for e in st.exempt}
    if triples != EXEMPT_EXACTLY:
        for t in sorted(triples - EXEMPT_EXACTLY, key=str):
            problems.append(f'EXEMPT: {t[1]} -> {t[2]} (producer {t[0]}) is not one of the six granted exemptions')
        for t in sorted(EXEMPT_EXACTLY - triples):
            problems.append(f'EXEMPT: the granted {t[1]} -> {t[2]} (producer {t[0]}) is missing')
    for e in st.exempt:
        label = f"EXEMPT {e.get('from')} -> {e.get('to')} (producer {e.get('producer')})"
        if not e.get('reason'):
            problems.append(f'{label}: has no reason')
        src = e.get('from')
        if not src or not (st.root / src).is_file():
            problems.append(f'{label}: the from-file does not exist')
            continue
        kind = st.repo.edge_kind(src, e.get('to'))
        if kind == 'top':
            problems.append(f'{label}: a module-level import, which is never exemptable')
        elif kind is None:
            problems.append(f'{label}: no such edge')
        used = set()
        for name, entry in st.producers.items():
            if any(s.partition('::')[0] == e.get('producer') for s in entry['entries']):
                try:
                    used |= st.closure(name)[3]
                except KeyError:
                    pass
        if kind in ('function', 'run', 'read') and (src, e.get('to')) not in used:
            problems.append(f'{label}: not reachable from its producer')
        if e.get('from_blob') != st.repo.blob(src):
            problems.append(f"{label}: from_blob {e.get('from_blob')} is not {src}'s blob {st.repo.blob(src)}: the from-file "
                            'changed, so the argument must be re-made and the blob updated')
    return problems


# ---- rule 4 ----------------------------------------------------------------------------------------------------------
def coverage_problems(st=None):
    """Rule 4, per audited report: in VERIFIED_BY_CI, or nothing missing, or what is missing equals its pending set exactly.
    Also rule 1(c) (an unresolved load fails) and 1(d) (a closure is non-empty and holds its entry files). Counts go in
    `st.stats`."""
    st = st or State()
    problems = []
    checked = required_pairs = bound_pairs = reads = verified = 0
    for name in st.audited():
        if name not in st.producers:
            continue                                    # producer_problems names it
        checked += 1
        specs = st.producers[name]['entries']
        try:
            files, rd, unresolved, _ = st.closure(name)
        except KeyError as exc:
            problems.append(f'{name}: {exc.args[0]}')
            continue
        for site in unresolved:
            problems.append(f'{name}: unresolved dynamic load {site} (resolve it in report_closure.DYNAMIC)')
        if not files or any(s.partition('::')[0] not in files for s in specs):
            problems.append(f'{name}: the closure of {specs} is empty or lacks its entry files')
        if name in st.verified:
            verified += 1
            continue
        report = st.report(name) or {}
        own = own_bound(report)
        entry = st.ledger.get(name) or {}
        bound = own | (set(entry.get('artifacts') or {}) - {name})
        missing = files - bound
        required_pairs += len(files)
        bound_pairs += len(files & bound)
        reads += len(rd - own)
        if name in st.pending:
            want = set(st.pending[name].get('missing') or ())
            if not missing:
                problems.append(f'{name}: pending, but nothing is missing (a stale CLOSURE_PENDING entry: remove it)')
                continue
            for f in sorted(missing - want):
                problems.append(f'{name}: {f} is in its producer\'s closure, unbound, and not in its CLOSURE_PENDING set')
            for f in sorted(want - missing):
                problems.append(f'{name}: CLOSURE_PENDING lists {f}, which is bound or outside the closure (the set is too large)')
            continue
        for f in sorted(missing):
            problems.append(f'{name}: {f} is in its producer\'s closure ({" ".join(specs)}) but bound neither by the report '
                            'nor by the ledger')
    st.stats.update({'reports_checked': checked, 'verified_by_ci': verified, 'required_pairs': required_pairs,
                     'bound_pairs': bound_pairs, 'advisory_reads': reads})
    return problems


def _base_tables(root, base):
    """(base's CLOSURE_PENDING, base's D62_PENDING_KEYS, present), read by parsing `git show BASE:tools/check_report_closure.py`
    with `ast` (never imported). Absent at the base (the branch that introduces this check): ({}, None, False)."""
    raw = at(root, base, THIS) if base else None
    if raw is None:
        return {}, None, False
    pending, keys = None, None
    for node in ast.parse(raw.decode('utf-8')).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name, value = node.targets[0].id, node.value
            if name == 'CLOSURE_PENDING':
                pending = ast.literal_eval(value)
            elif name == 'D62_PENDING_KEYS':
                if isinstance(value, ast.Call) and getattr(value.func, 'id', None) == 'frozenset' and len(value.args) == 1:
                    value = value.args[0]
                keys = frozenset(ast.literal_eval(value))
    if pending is None or keys is None:
        raise ValueError(f'{THIS} at {base[:12]} has no literal CLOSURE_PENDING or D62_PENDING_KEYS')
    return pending, keys, True


def _date(text):
    try:
        return datetime.date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def pending_problems(base, st=None):
    """Rule 4's burn-down. Every pending entry has an `until`, and a run on or after it fails; keys stay within
    D62_PENDING_KEYS (the base's, or this file's on the branch that introduces it) unless an entry carries a quoted owner
    ruling; against the merge base, each report's pending set may only shrink and its `until` may not move later."""
    st = st or State()
    problems = []
    base_pending, base_keys, present = _base_tables(st.root, base)
    allowed = base_keys if present else st.pending_keys
    if present and not set(st.pending_keys) <= set(base_keys):
        problems.append(f'D62_PENDING_KEYS grows against the merge base: {sorted(set(st.pending_keys) - set(base_keys))}')
    for name, entry in sorted(st.pending.items()):
        until = _date(entry.get('until'))
        if until is None:
            problems.append(f'{name}: pending without a valid `until` date')
        elif st.today >= until:
            problems.append(f'{name}: pending until {until}, which has passed (today {st.today})')
        if not entry.get('reason'):
            problems.append(f'{name}: pending without a reason')
        if name not in allowed:
            ruling = entry.get('owner_ruling') or {}
            commit = rev(st.root, ruling.get('commit')) if ruling.get('commit') else None
            quote = ruling.get('quote')
            if not commit or not quote:
                problems.append(f'{name}: a new pending key (not in D62_PENDING_KEYS) without owner_ruling {{commit, quote}}')
            elif quote not in git(st.root, 'log', '-1', '--format=%B', commit):
                problems.append(f'{name}: its owner_ruling quote does not occur in the message of {commit[:12]}')
            else:
                # Coordinator's clarification (D62, before measuring): route 3's "at most 4 weeks" holds for a key admitted by
                # an owner ruling: its `until` is no later than the ruling commit's committer date plus 28 days.
                ruled = datetime.datetime.fromisoformat(git(st.root, 'log', '-1', '--format=%cI', commit).strip()).date()
                if until and until > ruled + datetime.timedelta(days=OWNER_RULING_DAYS):
                    problems.append(f'{name}: its `until` {until} is more than {OWNER_RULING_DAYS} days after its owner ruling '
                                    f'({commit[:12]}, {ruled})')
        if present and name in base_pending:
            grown = set(entry.get('missing') or ()) - set(base_pending[name].get('missing') or ())
            for f in sorted(grown):
                problems.append(f'{name}: its pending set gains {f} against the merge base {base[:12]} (it may only shrink)')
            base_until = _date(base_pending[name].get('until'))
            if until and base_until and until > base_until:
                problems.append(f'{name}: its `until` {until} is later than the merge base\'s {base_until}')
        elif present and until and until > st.today + datetime.timedelta(days=NEW_PENDING_DAYS):
            problems.append(f'{name}: a pending entry new against the merge base has `until` {until}, more than '
                            f'{NEW_PENDING_DAYS} days after today ({st.today})')
    return problems


def pending_line(st):
    files = sum(len(e.get('missing') or ()) for e in st.pending.values())
    earliest = min((e.get('until') for e in st.pending.values() if e.get('until')), default='-')
    return f'closure pending: {len(st.pending)} reports, {files} files, earliest until {earliest}'


# ---- rule 5 ----------------------------------------------------------------------------------------------------------
def ledger_problems(st=None, head='HEAD', binding=False):
    """Rule 5, per ledger entry: P is an ancestor of HEAD; every newly bound file exists at P, is touched by no commit in
    P..HEAD and has P's blob; the run-tree witness holds; the report is bound at its current digest; the entry binds exactly
    required minus the report's own maps; and its evidence holds (`content_rule`, `stated` or `rerun`). `binding` is
    `tools/bind_closure.py` checking an entry it is about to write: a rerun entry whose run no commit has introduced yet then
    needs P == HEAD, the first parent of the commit that will introduce it; an amendment of an introduced run (D62b) does not."""
    st = st or State()
    problems = []
    audited = set(st.audited())
    touched, head_blobs, blob_digests = {}, None, {}
    for name, entry in sorted(st.ledger.items()):
        tag = f'{LEDGER}: {name}'
        if name not in audited or name not in st.producers:
            problems.append(f'{tag}: an entry for a report that is not an audited bound report')
            continue
        if name in st.verified:
            problems.append(f'{tag}: the report is VERIFIED_BY_CI and needs no entry')
        if name in st.pending:
            problems.append(f'{tag}: the report is both bound here and pending')
        producer = ' '.join(st.producers[name]['entries'])
        if entry.get('producer') != producer:
            problems.append(f'{tag}: producer {entry.get("producer")!r} is not its PRODUCERS entry {producer!r}')
        artifacts = entry.get('artifacts') or {}
        blobs = entry.get('blobs_at_producing_commit') or {}
        evidence = entry.get('evidence') or {}
        p = rev(st.root, entry.get('producing_commit') or '')
        if p is None or p != entry.get('producing_commit'):
            problems.append(f'{tag}: producing_commit {entry.get("producing_commit")!r} is not a full commit id in this history')
            continue
        if not git_ok(st.root, 'merge-base', '--is-ancestor', p, head):
            problems.append(f'{tag}: P {p[:12]} is not an ancestor of HEAD (was the branch squashed or rebased?)')
            continue
        files = set(artifacts) - {name}
        if set(blobs) != files:
            problems.append(f'{tag}: blobs_at_producing_commit names {sorted(set(blobs) ^ files)} differently from artifacts')
        if p not in touched:
            touched[p] = set(git(st.root, 'log', '--name-only', '--format=', f'{p}..{head}').split())
        for f in sorted(files):
            here = blob_at(st.root, p, f)
            if here is None:
                problems.append(f'{tag}: {f} does not exist at P {p[:12]}')
            elif f in touched[p]:
                problems.append(f'{tag}: {f} is touched by a commit in P..HEAD ({p[:12]}..), so P\'s run may not have seen it')
            elif blobs.get(f) != here:
                problems.append(f'{tag}: {f}\'s recorded blob is not its blob at P {p[:12]}')
            else:
                # D62b (review finding 1): `git log` shows no diff for a merge commit, so a file changed only by a merge's own
                # resolution is not in `touched`; HEAD's blob must still be P's. And the recorded digest must be of the bytes
                # at P, so an entry cannot pair P's blob with another content's digest.
                if head_blobs is None:
                    head_blobs = tree_blobs(st.root, head)
                if head_blobs.get(f) != here:
                    problems.append(f'{tag}: {f} at HEAD is not its blob at P {p[:12]} (changed by a merge commit\'s own '
                                    'resolution?)')
                if here not in blob_digests:
                    blob_digests[here] = conventions(git_bytes(st.root, 'cat-file', 'blob', here))
                if artifacts.get(f) not in blob_digests[here]:
                    problems.append(f'{tag}: {f}\'s recorded digest is not the digest of its content at P {p[:12]}')
        if name not in artifacts:
            problems.append(f'{tag}: the report itself is not in artifacts')
        elif artifacts[name] not in conventions((st.root / name).read_bytes()):
            problems.append(f'{tag}: the report no longer matches its digest in the entry (rewritten after binding)')
        report = st.report(name) or {}
        try:
            want = st.closure(name)[0] - own_bound(report)
        except KeyError as exc:
            problems.append(f'{tag}: {exc.args[0]}')
            want = files
        for f in sorted(files - want):
            problems.append(f'{tag}: binds {f}, which is not required (outside the closure, or bound by the report itself)')
        for f in sorted(want - files):
            problems.append(f'{tag}: does not bind {f}, which is required and not bound by the report itself')
        kind, recorded = evidence.get('kind'), None
        if kind == 'content_rule':
            recorded = p
            computed = content_rule(st.root, name)
            if computed != p:
                problems.append(f'{tag}: content_rule gives P {str(computed)[:12]}, not {p[:12]}')
        elif kind == 'stated':
            commit = rev(st.root, evidence.get('commit') or '')
            quote = evidence.get('quote') or ''
            if commit is None:
                problems.append(f'{tag}: stated commit {evidence.get("commit")!r} is not in this history')
            else:
                recorded = commit
                if not quote or quote not in git(st.root, 'log', '-1', '--format=%B', commit):
                    problems.append(f'{tag}: the stated quote does not occur in the message of {commit[:12]}')
                if p[:7] not in quote:
                    problems.append(f'{tag}: the stated quote does not contain P\'s short hash {p[:7]}')
                if not git(st.root, 'diff', '--name-only', f'{commit}^', commit, '--', name).strip():
                    problems.append(f'{tag}: the stated commit {commit[:12]} does not change the report')
                then = at(st.root, commit, name)
                if then is None or strip(json.loads(then)) != strip(report):
                    problems.append(f'{tag}: the report\'s stripped content at {commit[:12]} is not today\'s')
                if first_parent(st.root, commit) != p:
                    problems.append(f'{tag}: P {p[:12]} is not the first parent of the stated commit {commit[:12]}')
        elif kind == 'rerun':
            recorded = p
            introduced = introducing_commit(st.root, name, p, entry, head)
            if introduced is None and binding:
                if rev(st.root, head) != p:
                    problems.append(f'{tag}: rerun P {p[:12]} is not HEAD: commit the rerun report first, then bind on that '
                                    'commit (P becomes the first parent of the commit that introduces the entry)')
            elif introduced is None:
                problems.append(f'{tag}: no commit in P..HEAD with first parent P {p[:12]} introduces this entry (a rerun '
                                'entry not yet committed, or P is not the first parent of the entry\'s introducing commit)')
            else:
                if git(st.root, 'diff', '--name-only', p, introduced, '--', name).strip():
                    problems.append(f'{tag}: the report at the entry\'s introducing commit {introduced[:12]} is not the report '
                                    f'at P {p[:12]} (commit the rerun report on P first)')
                if git(st.root, 'log', '--format=%H', f'{introduced}..{head}', '--', name).strip():
                    problems.append(f'{tag}: the report changed after the commit that introduced its rerun entry')
        else:
            problems.append(f'{tag}: unknown evidence {evidence!r}')
        if recorded:
            for f in witness(st.root, name, p, recorded):
                problems.append(f'{tag}: witness mismatch: {f}\'s digest in the report as recorded at {recorded[:12]} is not '
                                f'the file at P {p[:12]}')
    return problems


# ---- rules 5 and 7: CI ------------------------------------------------------------------------------------------------
def _names_producer(run, producer):
    dotted = producer[:-3].replace('/', '.') if producer.endswith('.py') else producer
    return producer in run or re.search(rf'(?<![\w.]){re.escape(dotted)}(?![\w.])', run) is not None


def _discovers(run, producer):
    """Whether a step's run text is a `unittest discover` with `-s DIR` and `-p PATTERN` whose DIR directly holds the producer
    and whose PATTERN matches its file name (fnmatch). The coordinator's amendment to rule 7 for the journey's step."""
    for line in run.splitlines():
        try:
            words = shlex.split(line)
        except ValueError:
            continue
        if 'unittest' not in words or 'discover' not in words:
            continue
        opts = {}
        for i, w in enumerate(words[:-1]):
            if w in ('-s', '--start-directory'):
                opts['s'] = words[i + 1]
            elif w in ('-p', '--pattern'):
                opts['p'] = words[i + 1]
        if 's' in opts and 'p' in opts:
            folder = str(pathlib.PurePosixPath(opts['s'].rstrip('/') or '.'))
            path = pathlib.PurePosixPath(producer)
            if str(path.parent) == folder and fnmatch.fnmatchcase(path.name, opts['p']):
                return True
    return False


def ci_problems(st=None, workflows=None, files=None):
    """The `profile` job checks out full history and runs this check after the provenance gate; the `semantic-support` job
    installs the semantic lock; each VERIFIED_BY_CI step exists with its name, and its run text names the producer (and, in
    contracts.yml, the report and `git diff --exit-code`; for a discover step, the coordinator's amendment to rule 7). `workflows`
    maps a workflow path to its text, and `files` a producer's path to its text, in place of the tree's (tests)."""
    st = st or State()
    workflows, files = workflows or {}, files or {}
    problems = []

    def steps_of(workflow, job):
        if workflow in workflows:
            jobs = (parse_workflow(workflows[workflow]) or {}).get('jobs') or {}
            return (jobs.get(job) or {}).get('steps') if job in jobs else None
        return workflow_steps(st.root, workflow, job)

    profile = steps_of(CONTRACTS, 'profile')
    if profile is None:
        problems.append(f'{CONTRACTS}: no job profile')
    else:
        checkout = next((s for s in profile if str(s.get('uses', '')).startswith('actions/checkout')), None)
        if checkout is None or str((checkout.get('with') or {}).get('fetch-depth')) != '0':
            problems.append(f'{CONTRACTS}: job profile\'s actions/checkout lacks fetch-depth: 0 (the check needs history)')
        names = [s.get('name') for s in profile]
        if CLOSURE_STEP not in names:
            problems.append(f'{CONTRACTS}: job profile has no step "{CLOSURE_STEP}"')
        else:
            step = profile[names.index(CLOSURE_STEP)]
            if THIS not in str(step.get('run', '')):
                problems.append(f'{CONTRACTS}: step "{CLOSURE_STEP}" does not run {THIS}')
            gate_at = [i for i, s in enumerate(profile) if 'tools/check_report_provenance.py' in str(s.get('run', ''))]
            if not gate_at or names.index(CLOSURE_STEP) < gate_at[0]:
                problems.append(f'{CONTRACTS}: step "{CLOSURE_STEP}" does not come after the provenance step')
    semantic = steps_of(CONTRACTS, 'semantic-support')
    if semantic is None or not any(f'pip install -r {SEMANTIC_LOCK}' in str(s.get('run', '')) for s in semantic):
        problems.append(f'{CONTRACTS}: job semantic-support does not install {SEMANTIC_LOCK}')
    for name, where in sorted(st.verified.items()):
        steps = steps_of(where['workflow'], where['job'])
        if steps is None:
            problems.append(f'{name}: VERIFIED_BY_CI names job {where["job"]} in {where["workflow"]}, which does not exist')
            continue
        step = next((s for s in steps if s.get('name') == where['step']), None)
        if step is None:
            problems.append(f'{name}: VERIFIED_BY_CI names step "{where["step"]}" in {where["workflow"]} job {where["job"]}, '
                            'which does not exist')
            continue
        run = str(step.get('run', ''))
        if 'unittest discover' in ' '.join(run.split()):
            # A discover step (the journey's): it must discover the producer by -s and -p, and the producer must itself
            # compare the whole report, checked by the report's path occurring in it (app/test_server.py's assertEqual).
            if not _discovers(run, where['producer']):
                problems.append(f'{name}: step "{where["step"]}" does not discover its producer {where["producer"]} '
                                '(unittest discover -s DIR -p PATTERN, with the producer directly in DIR and matching PATTERN)')
            producer = st.root / where['producer']
            text = files.get(where['producer'], producer.read_text() if producer.is_file() else '')
            if name not in text:
                problems.append(f'{name}: its producer {where["producer"]} does not name the report, so it does not compare it')
        elif not _names_producer(run, where['producer']):
            problems.append(f'{name}: step "{where["step"]}" does not name its producer {where["producer"]}')
        if where['workflow'] == CONTRACTS and (name not in run or 'git diff --exit-code' not in run):
            problems.append(f'{name}: step "{where["step"]}" does not compare the report with `git diff --exit-code`')
    return problems


# ---- rule 8 ----------------------------------------------------------------------------------------------------------
def changed_paths(root, base):
    lines = git(root, 'diff', '--name-only', base).splitlines() + git(root, 'ls-files', '--others', '--exclude-standard').splitlines()
    return sorted({p for p in lines if p})


def closure_union(root, base, st):
    """Every path in the union of all producers' closures at `base`, computed on the base's tree with this branch's helper and
    tables, EXEMPT applied."""
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        tree = pathlib.Path(folder) / 'base'
        git(root, 'worktree', 'add', '--detach', str(tree), base)
        try:
            repo = Repo(tree, st.exempt, st.dynamic)
            union = set()
            for entry in st.producers.values():
                union |= repo.closure(entry['entries'], entry['entries'][0].split('::')[0])[0]
        finally:
            git(root, 'worktree', 'remove', '--force', str(tree))
    return union


def scope_d62(base, st=None):
    """Rule 8: the branch changes only allowed paths (the coordinator's reruns by exact path, through their `rerun` ledger
    entries), no path in the base's closure union, nothing under patterns/, demos/, app/ or services/, and no other report;
    and, not vacuously, this check and the ledger are among the changes and the union holds series_values.py and
    trajectory/app.js. Counts go in `st.stats['scope']`."""
    st = st or State()
    changed = changed_paths(st.root, base)
    union = closure_union(st.root, base, st)
    reruns = {name for name, e in st.ledger.items() if (e.get('evidence') or {}).get('kind') == 'rerun'}
    problems = []
    for path in changed:
        if path in union:
            problems.append(f'scope: {path} is in a producer\'s closure at the merge base')
        elif path.startswith(UNTOUCHED_PREFIXES):
            problems.append(f'scope: {path} is under {path.split("/")[0]}/, which D62 does not touch')
        elif path not in ALLOWED_D62 and path not in reruns:
            problems.append(f'scope: {path} is not an allowed path')
    for need in (THIS, LEDGER):
        if need not in changed:
            problems.append(f'scope: {need} is not among the changed paths (vacuous)')
    for need in ('patterns/series_values.py', 'demos/mockups/trajectory/app.js'):
        if need not in union:
            problems.append(f'scope: the closure union lacks {need} (vacuous)')
    by_top = {}
    for path in union:
        top = path.split('/')[0] if '/' in path else path
        by_top[top] = by_top.get(top, 0) + 1
    st.stats['scope'] = {'base': base, 'changed': changed, 'union': len(union), 'union_by_top': dict(sorted(by_top.items()))}
    return problems


# ---- main ------------------------------------------------------------------------------------------------------------
def main(argv=None, root=None):
    argv = sys.argv[1:] if argv is None else argv
    root = pathlib.Path(root or ROOT).resolve()
    if git(root, 'rev-parse', '--is-shallow-repository').strip() == 'true':
        print(f'{HISTORY_REQUIRED}: this is a shallow clone, so the ledger\'s producing commits cannot be checked; fetch the '
              'full history (actions/checkout with fetch-depth: 0). No verdict.')
        return 2
    st = State(root)
    base, how = merge_base(root)
    print(f'closure base: {base} ({how})')
    problems = (producer_problems(st) + exempt_problems(st) + coverage_problems(st) + ledger_problems(st)
                + pending_problems(base, st) + ci_problems(st))
    if '--scope' in argv:
        problems += scope_d62(base, st)
        sc = st.stats['scope']
        print(f"scope: {len(sc['changed'])} changed paths; closure union at the base {sc['union']} files {sc['union_by_top']}")
    print(pending_line(st))
    s = st.stats
    print(f"report closure: {s['reports_checked']} reports checked ({s['verified_by_ci']} verified by CI), "
          f"{s['required_pairs']} required pairs, {s['bound_pairs']} bound pairs, {s['advisory_reads']} advisory reads, "
          f"{len(st.ledger)} ledger entries")
    for problem in problems:
        print(f'::error::{problem}')
    print(f'report closure: {len(problems)} problems')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
