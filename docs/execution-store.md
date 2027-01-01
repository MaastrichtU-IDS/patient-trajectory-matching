# Execution store, stages 1 and 2

**Profile:** `execution-store-3.1` (ingest `execution-store-ingest-2.0`) · **Code:** [`patterns/execution_store.py`](../patterns/execution_store.py), reference [`patterns/execution_store_reference.py`](../patterns/execution_store_reference.py), synthetic converter [`patterns/synthetic_ingest.py`](../patterns/synthetic_ingest.py) · **Rises and falls (D36):** [`patterns/store_conditions_relative.py`](../patterns/store_conditions_relative.py) · **Manifest schema:** [`schemas/execution-store-manifest.schema.json`](../schemas/execution-store-manifest.schema.json) · **MIMIC converter:** [`patterns/mimic_store_ingest.py`](../patterns/mimic_store_ingest.py), demo verifier [`patterns/verify_mimic_store_ingest.py`](../patterns/verify_mimic_store_ingest.py) · **Chartevents (D27):** [`patterns/mimic_chartevents.py`](../patterns/mimic_chartevents.py), checks [`patterns/mimic_chartevents_check.py`](../patterns/mimic_chartevents_check.py) and [`patterns/mimic_chartevents_raw_check.py`](../patterns/mimic_chartevents_raw_check.py), values [`patterns/series_values.py`](../patterns/series_values.py) · **Tests:** `python -m unittest patterns.test_execution_store patterns.test_value_conditions patterns.test_mimic_store_ingest patterns.test_mimic_chartevents patterns.test_prepared_reference` · **Lock:** [`patterns/requirements-store.lock.txt`](../patterns/requirements-store.lock.txt)

*Stage 1 is implemented on the synthetic paediatric cohort. Stage 2 loads the MIMIC-IV demo through the SULO adapter ([Stage 2](#stage-2-the-mimic-iv-demo-through-the-sulo-adapter)).* The store is the first piece of the server-side design in [engine design](engine-design.md) §4: patient events, concept postings, a terminology closure and coverage, written as immutable Parquet snapshots on embedded DuckDB. A candidate filter that stays sound under relaxation sits in front of the [trajectory-graph matcher](trajectory-graph-profile.md). The decisions are D4 to D7 and D10 in the engine-increment decision log, plus D14 and D15 for stage 2, and D19, D20 and D23 for scaling: 2.0 builds by streaming one patient at a time, derives one part of a bucket at a time and digests every table without holding it in Python, and builds 1,000,000 patients under a 4 GB limit ([Streaming build](#streaming-build), [Verification](#verification), [Scaling](#scaling)). 2.1 (D24) holds shared time variables and strict intervals: each event keeps the variables it names and whether it is `proper`, and the engine receives them. Since D25 `match` prunes candidates on the posting summaries before loading their events ([Time pruning](#time-pruning-d25-d26)), with no result changed, and the ingest normalises fields that only restate the engine's defaults. 3.0 (D26) keeps an event's record fields (status, selection state, recorded and available times, claim, source table, record and file digests) as typed columns and its free-form evidence in its own table, which matching never reads; the postings keep each concept's latest end, so that a `during` relation's grace prunes too; and the builder stages rows as typed Parquet files. 3.1 (D27) adds a `series` table of measurement values (exact decimal text, a micro-unit integer, the literal unit) for point events, which the MIMIC demo's chartevents fill ([Chartevents](#chartevents-d27)). Since D28 a match request may carry value conditions on those values, compiled into per-query tag concepts, with the engine and the store format unchanged ([Value conditions](#value-conditions-d28)).

DuckDB is imported lazily inside `execution_store.py` and is pinned in its own lock file, so the rest of the engine never needs it.

## Ingest contract

A store is built from one ingest document, whatever its source:

```json
{"profile": "execution-store-ingest-2.0", "dataset_id": "…",
 "provenance": {"selection": {"mode": "retrospective", "version": "latest", "available_at": "not_applied"}, "…": "free-form"},
 "closure": {"version": "…", "ancestors": {"dravet": ["dee", "epilepsy", "generalized_epilepsy"], "…": []},
             "bases": {"dravet": "…", "…": "…"}},
 "patients": [{"patient_id": "C001", "clock_id": "patient_C001", "box_representable": true,
               "events": [{"event_id": "ehr/C001-R0001", "kind": "condition", "source": "ehr",
                           "concepts": ["febrile_seizure"], "start": [lo, hi], "end": [lo, hi | null],
                           "start_var": "optional", "end_var": "optional", "proper": false,
                           "status": "optional", "recorded_at": 0, "claim_sha256": "optional, …",
                           "evidence": {"…": "free-form provenance"}}],
               "coverage": [{"source": "ehr", "lo": 0, "hi": 0, "basis": "record_span"}],
               "excluded": [{"source": "ehr", "concept": "…", "start": [lo, hi], "reason": "…"}]}]}
```

- **Times** are integer microseconds from the fixed origin 0001-01-01T00:00 on the patient-local calendar, as in `indexed_source_windows`. A time never depends on the request that produced it. Each patient has one clock, and coverage is on it.
- **Events.** `concepts` lists the event's direct concepts, never their ancestors. `end` is absent for a point event; `[lo, null]` means the event is still ongoing. Every event also names its `source`, which ties it to coverage.
- **Time variables and strict intervals (2.1, D24).** An event may name its start's and end's time variables (`start_var`, `end_var`, as the [engine profile](trajectory-graph-profile.md) names them; a point has no end variable) and be `proper`, ending strictly after it starts (a point cannot be). Events naming one variable share one time: one time recorded twice, or an event that starts when another ends. The fields are optional, so a document without them is read, and digested, exactly as before, and the ingest profile is unchanged. A patient whose shared variables no time can satisfy is refused with the engine's code (`EMPTY_SHARED_VARIABLE`), so is a proper event that cannot end after it starts (`EMPTY_PROPER_EVENT`, D25), and so is a patient whose linked variables exceed the engine's limit (`SHARED_VARIABLE_COMPONENT_LIMIT`), so that `match` never meets any of them.
- **Record fields (3.0, D26).** An event may carry the D5 record fields: `status`, `selection_state`, `claim_id` and `source_table` (non-empty strings), `claim_sha256`, `record_sha256` and `file_sha256` (sha256 in lowercase hex), and `recorded_at` and `available_at` (times on the patient's clock, as above). Each is optional and, when present, must hold a value of its kind (`INVALID_RECORD_FIELD`, `INVALID_TIME`, `TIME_OUT_OF_RANGE`); an unknown value is left out, never null. They become typed event columns. `evidence`, still required, holds the rest of the record's provenance, free-form. A document without record fields is read and digested as before, so the ingest identifier is unchanged, as in D25; code from before D26 refuses a document using them by name (`INVALID_EVENT`).
- **Normal form (D25).** A field that only restates the engine's default is dropped at ingest: `proper: false`, a `start_var` equal to `<event_id>.s` and an `end_var` equal to `<event_id>.f`. The engine decides an event with them and without them alike, so the two forms have one input digest, one set of rows and one snapshot. A name the engine would not have given the event itself stays, even when it is another event's default (`b.s` on event `a` shares `b`'s start) or the event's own default for its other end. Documents that use none of these fields, the synthetic cohort among them, and the MIMIC conversion, whose events name source variables and are all proper, are unchanged by it, and so are their input digests.
- **Bounds and shared variables only.** The store keeps each time as bounds, with the variables events share and each proper event's start before end. Other source constraints between events, which those cannot express, are not stored: a patient that has any must be declared `box_representable: false` and is refused (`INGEST_PATIENT_NOT_BOX_REPRESENTABLE`). Shared variables do not make a patient non-box. The field is optional and defaults to true.
- **Selection.** `provenance.selection`, when given, says how the source chose which records to include (mode, version, availability rule). It is checked for shape and copied into the manifest.
- **Labels.** `provenance.labels`, when given, is a flat map of strings and booleans saying what the snapshot's concepts and coverage are, such as `clinical_mapping_verified: false` and `concept_basis: source_item_class`. It is copied into the manifest as `labels`; anything else is refused with `INVALID_LABELS`.
- **Closure.** The closure is a map from each concept to all of its strict ancestors. It must be closed (every ancestor is itself a key) and transitive, and must not contain cycles. `closure.bases`, when given, names what kind of concept each one is, for every concept (for example `source_item_class`); otherwise each is `declared` (`INVALID_CONCEPT_BASES`).
- **Excluded records.** `excluded`, optional, lists records the source held that the ingest left out, such as rows an admission step did not keep: a concept from the closure, a start range and a reason. They never become events. They only stop `match` from reporting a `none` they could have changed (see [Comparability](#comparability)).

- **Patient identifiers** may not contain a tab, newline or carriage return, which delimit the input digest's lines (`INVALID_PATIENT_ID`).

`validate_ingest` refuses anything else with a named `IngestError` code. Examples are `DUPLICATE_EVENT_ID`, `DUPLICATE_PATIENT_ID`, `INVERTED_BOUNDS` (any lo > hi), `END_BEFORE_START`, `INVALID_EVENT_VARIABLE`, `INVALID_EVENT_PROPER`, `INVALID_RECORD_FIELD`, `EMPTY_SHARED_VARIABLE`, `EMPTY_PROPER_EVENT`, `UNKNOWN_CONCEPT` (an event concept that is not in the closure), `CLOSURE_UNKNOWN_ANCESTOR`, `CLOSURE_NOT_TRANSITIVE`, `CLOSURE_CYCLE`, `INVALID_TIME`, `TIME_OUT_OF_RANGE`, `DUPLICATE_COVERAGE`, `INVALID_SELECTION` and `INGEST_PATIENT_NOT_BOX_REPRESENTABLE`. The streaming builder applies the same checks one patient at a time and finds duplicate patient identifiers in DuckDB at `finish()`. Nothing is written when an ingest is refused.

### Synthetic converter

`synthetic_ingest(cohort)` converts `demos/mockups/synthetic/generate.py` output. It uses the records, never the generator's `truth`, `quality` or `truth_event_id`.

| Cohort data | Ingest |
|---|---|
| Coded record | One event. Its concept is the cohort concept carrying that (system, code). The 32 deliberately local codes no concept carries are skipped and counted |
| Record whose status does not assert performance | Skipped and counted. These are the 39 `test_order` records and one procedure with status `ordered`: an ordered EEG must not match a step asking for an EEG |
| Superseded record | Dropped: the one superseded genetic result (`C001-R0077`) gives way to its amendment (`C001-R0078`) |
| Letter mention (clinic, referral, discharge) | One point event per mention asserted `present` of the `patient`. A letter says the finding happened at or before it, not when, so the mention's start ranges from the patient's birth (or an earlier record, if there is one) to the letter's latest time (D30). Before D30 a mention was timed by its letter, which missed the true time of 2,443 of the 2,444 mentions; `mention_time='letter'` keeps that timing, only to reproduce digests recorded before then. Negated, hypothetical, possible and family mentions are skipped and counted |
| Medication order | An exposure starting at the order. A later `stopped` order for the same medication closes the latest open order before it (12 exposures); an order never closed is ongoing (84). One stop has no order to close and is skipped |
| Dispensing, measurement, diary summary, … | Point events |
| Uncoded diary entries and screening results | Skipped and counted |
| Times | The record's `occurred` earliest and latest, as written |
| Record fields (D26) | `recorded_at` and `available_at` in microseconds on the same clock, and `status` where the record has one. The event's `evidence` holds the rest of the record's provenance; a stop's evidence, inside its exposure's, keeps its own fields as written |
| Event identifier | `source/record_id`, with `#m<i>` for the i-th mention in a letter. An earlier generator reused `C029-R0271` for two records; the generator now keeps record identifiers unique, and the source stays in the key as a safeguard. The store's duplicate check still refuses any repeat |
| Coverage | For each source, the patient's record span: earliest to latest `occurred` over every record that source holds, converted or not, with basis `record_span`. This coverage is inferred, and gaps inside the span are not represented |
| Ancestors | Transitive closure of each concept's `parents` and `classes`. The version is the dataset identifier plus a digest of the hierarchy |

**Selection mode.** Selection is retrospective and takes the latest version. `available_at` is kept as each event's typed `available_at` but is not applied. This matters: 5,612 of the 7,093 records become available after they occur, so a source-as-known-at-the-index selection would differ. The mode and that count are recorded in `provenance.selection` and in the manifest.

The skip counts are recorded in `provenance.skipped`, and the converter's own sha256 in `provenance.converter_sha256`. On the committed seed there are 48 patients and 8,365 events.

**Option: letter mentions timed from their letter's text (E0b, `normalised_v1`; off by default).** `patterns/synthetic_mentions.py` wraps the converter, as `store_conditions_gene` does (D38), so `synthetic_ingest.py` and the generator are unchanged. With `mention_time='normalised_v1'` it narrows each mention's start to the day range `patterns/mention_time.py` reads from the mention's clause in the letter: an explicit date, a time relative to the letter ("about 3 weeks ago"), an age ("at around 8 months"; "at N years" is the whole year of age), or a "since the last review" cue ("was started", "This confirms"), each widened to the writer's rounding. The range is clamped to D30's, and a mention with no range keeps D30's; so no mention is timed wider than under D30 or after its letter. The normaliser reads the letter's text and dates, the birth date and the same source's previous letter, never the generator's truth or its time-expression annotations. The provenance names the rule (`mention_time`) and records both modules' digests and the counts by rule and fallback reason (`mention_normaliser`), so the snapshot's identity moves with the option. With any other timing the wrapper returns the converter's output unchanged, so default builds are byte-identical. No build, benchmark or page loads the wrapper; a build that did would record both modules in its runtime record (D34). E0 did not ship (its scorer read the truth by a reused id). E0b shipped the option (decision log, E0b): on 101 fresh cohorts, 0 of 84,781 narrowed ranges miss the true day, with a median of 33 days against D30's 1,172. On the page's templates under stated findings it moves 171 results toward decided and none away, Blank's `exact` from 1 to 168 of 1,102. It is soundness on the generator's wording only, so it is not the page's default; a held-out wording test is required before any default.

**Option: a mention layer (E1a; off by default, no build takes one).** `patterns/mention_layer.py` wraps `synthetic_mentions`. Given a layer (`schemas/mention-layer-1.0.schema.json`: one entry per note with the mentions found in its text, bound to the cohort by the digest of its notes) it refuses a layer that does not fit the cohort by name (`MENTION_LAYER_TEXT_MISMATCH`, `_INCOMPLETE`, `_EXTRA_NOTE`, `_COHORT_MISMATCH`, `_DIGEST`, `_SPAN_MISMATCH`, `_UNKNOWN_CONCEPT`, `_BAD_FIELD`) and substitutes the layer's mentions for the notes' own. The layer carries no time range the store trusts: under `normalised_v1` the timing is recomputed from the text and the span. With a layer the ingest provenance gains `mention_source` (kind, layer digest, notes digest, extractor header, module digest), so the snapshot moves if and only if the layer does; with none the output is the wrapper's below it, byte for byte. `tools/e1_gold_layer.py export` writes a cohort's own annotations as a layer, and `identity` shows that it reproduces arms G and GT. Decision log, E1a.

Record span was chosen over follow-up for coverage. It applies to every source in the same way, including the diary, registry and pharmacy, which follow-up says nothing about. It is also derived only from recorded data. The cost is that the one documented follow-up gap is not carved out of the hospital's span.

## Streaming build

```python
with StoreBuilder(root, {'profile': ..., 'dataset_id': ..., 'closure': ...}, threads=1, memory_limit='4GB') as builder:
    for patient in patients:          # any iterable; one patient in memory at a time
        builder.add(patient)
    snapshot_dir = builder.finish(provenance)
```

- **`add(patient)`** validates one patient against the closure, puts it in canonical order (events by id, each event's concepts, coverage and excluded records sorted), stages its rows, and appends `(patient_id, sha256 of its canonical JSON)` to a staged patient list. The rows go to the staging files of the patient's current *part*: a run of whole patients of one bucket (the bucket is a function of the identifier alone), closed once it holds `part_rows` staged rows (default 2,000,000 events, event concepts, coverage periods and excluded records; D23). A part always ends between patients. Python holds one patient: over 2,016 streamed synthetic patients the tracemalloc peak inside `add()` is 0.66 MiB, against a largest patient of 0.25 MiB of JSON and a 170 MiB stream, and nothing accumulates between calls (a test asserts both), beyond the staging buffers below.
- **Typed staging (D26).** Each staged table (events, evidence, event concepts, coverage, excluded records, the patient list and the closure) is staged as typed Parquet files: its rows are buffered as typed columns, `stage_rows` (10,000) at a time per table and open part, and each batch is written by a small in-memory DuckDB connection (`COPY (SELECT unnest(?), …) TO … (FORMAT parquet)`). The buffers hold at most 33 MiB over the 2,016-patient stream (eight open parts). `staging='ndjson'` writes one JSON line per row instead, the earlier path. Both give the same tables and digests, for any `stage_rows` (the tests compare them, and the 3.0 digests recorded with ndjson staging at a81ef03 are reproduced with Parquet staging).
- **`finish(provenance)`** opens a file-backed DuckDB database in the build directory with `memory_limit`, a `temp_directory` for spilling and `preserve_insertion_order=false` (order comes only from `ORDER BY`). It loads the staged patients, refuses a duplicate patient identifier anywhere in the stream (`GROUP BY patient_id HAVING count(*) > 1`, `DUPLICATE_PATIENT_ID`), computes the input digest, derives the tables from the staging files one part at a time, bucket by bucket (below), digests every table bucket by bucket, writes the Parquet files and hashes each, then verifies the written files by content before renaming the snapshot into place.
- **Per-part derive (D23).** The patient index (dense, by sorted identifier, with each patient's bucket), `patients` and `concept_closure` are derived once. Then, for each bucket in turn and each of its parts, the part's events and event concepts are loaded into temporary tables, joined to the patient index; the part's postings and its distinct (source, concept) pairs are computed from those two tables; and the part's rows are appended to `events`, `event_concepts`, `coverage`, `excluded_records` and `concept_postings`. `source_concepts` is the distinct union of the parts' pairs. Each statement sees one part, so the derive's working set is set by `part_rows`, not by the cohort. Rows are appended bucket by bucket, so each bucket's rows sit together and `WHERE bucket = k` skips the others. Partitioned tables are written one bucket at a time, in the layout `PARTITION_BY (bucket)` gives (`bucket=k/data_0.parquet`).
- **Identity.** The per-part derive gives the same tables as one statement over all the staging, so the same content digests and input digest, for any part size: every row of the patient-keyed tables and of the postings depends on one patient's staged rows (plus the closure and the patient index), every patient is in exactly one part, and a distinct union of distinct sets is the distinct set. Parts never change the bucket a row is in either: the bucket comes from the patient index, not from the part. The bucket count stays 8. `PerBucketDeriveTests` require the digests recorded at main fdd6e97 (`patterns/fixtures/execution_store_content_digests.json`) and compare with main's single-statement derive, kept frozen in the test (D23).
- **Instrumentation.** `on_stage(name, info)` reports `derived:whole`, then `derived:bucket=0` to `derived:bucket=7` with the bucket's part count, each statement kind's seconds, the largest DuckDB-accounted memory and temporary storage after any statement (`duckdb_memory()`) and the process's peak resident memory, then `derived:source_concepts` and `derived`. The scaling benchmark adds resident memory after each.
- **Refusals.** Any refusal in `add()` or `finish()`, or leaving the `with` block unfinished, discards the build: staging, database and unpublished snapshot, and the root directory if the builder created it. A refused builder takes nothing more (`BUILDER_CLOSED`).
- **`build(ingest, root, threads=1, memory_limit='4GB')`** is a wrapper that streams `ingest['patients']` through the builder, so callers holding a whole document keep working. `synthetic_ingest.iter_patients(cohort, skipped)` streams the synthetic converter, with `synthetic_header` and `synthetic_provenance` around it; the MIMIC converter still hands over a document.
- **`memory_limit`** is DuckDB's (default `4GB`). It is recorded in the manifest as `builder.memory_limit`, outside the identity: 256 MB and 4 GB give the same snapshot.
- **`work_dir`**, optional, holds the staging files, the build database and DuckDB's spill files, for example on another disk (the Parquet staging is about 76 bytes per event, 13.1 GB for 1,000,000 synthetic patients, against 0.69 KB and 120 GB as ndjson before D26; the build database is 26.6 GB). The snapshot itself is always written under the root, so publishing it is one rename.
- **Leftovers.** Each build works in `.building-*` directories under the root (and `work_dir`), removed when the build ends, however it ends. A killed process cannot remove them; `sweep_stale_builds(directory, older_than_seconds=86400)` removes those older than the threshold and returns their paths. Choose a threshold longer than any build, since a live build that stalls past it would be swept too.

## Tables

`finish()` writes the tables to `root/<snapshot_id>/`:

| Table | Columns | File |
|---|---|---|
| `patients` | patient_idx (dense, by sorted patient_id), patient_id, bucket, shared_variables (two of its events name one time variable, default names included) | `patients.parquet` |
| `events` | patient_idx, event_id, kind, source, clock_id, start_lo, start_hi, end_lo, end_hi, ongoing, start_var, end_var (null where the ingest names none), proper, status, selection_state, recorded_at, available_at, claim_id, claim_sha256, source_table, record_sha256, file_sha256 (the record fields, null where the ingest gives none) | `events/bucket=k/` |
| `event_evidence` | patient_idx, event_id, evidence (canonical JSON); one row per event | `event_evidence/bucket=k/` |
| `event_concepts` | patient_idx, event_id, concept, basis (`direct`) | `event_concepts/bucket=k/` |
| `concept_closure` | concept, ancestor, basis (`self` or `declared`), version, concept_basis, ancestor_basis (from `closure.bases`); reflexive | `concept_closure.parquet` |
| `concept_postings` | concept, patient_idx, n, min_start_lo, max_start_hi, max_end_hi (null when an event of the concept is ongoing), over closure-expanded concepts | `concept_postings.parquet` |
| `coverage` | patient_idx, source, clock_id, lo, hi, basis | `coverage/bucket=k/` |
| `source_concepts` | source, concept, basis (`inferred_from_records`), over closure-expanded concepts | `source_concepts.parquet` |
| `excluded_records` | patient_idx, source, concept, start_lo, start_hi, reason, n (identical records counted once) | `excluded_records/bucket=k/` |
| `series` (3.1, D27) | patient_idx, event_id, item_class (the source item class, one of the event's direct concepts), start_lo, start_hi (the event's), value_lexical, value_decimal, value_micro (null unless exact and within BIGINT), unit; one row per measured point event | `series/bucket=k/` |

- **Points and exposures.** A point event has a null `end_lo` and `end_hi`. An ongoing exposure has `end_lo` set and a null `end_hi`.
- **Variables (2.1).** `start_var` and `end_var` are the names the ingest gave, null otherwise (the engine's default, `<event_id>.s` or `.f`, which is also what a name equal to that default becomes, D25); `proper` is false unless the ingest set it true. The staging leaves the three out of a line that has none, so they cost a synthetic build nothing.
- **Record fields and evidence (3.0, D26).** The record fields are typed columns of `events`, as the ingest gave them. The free-form evidence, which nothing in matching reads, is its own table, keyed like `events` and partitioned the same way, so `events` holds only what matching and audit filters read; `Store.evidence(patient_id)` returns a patient's evidence objects as the ingest gave them.
- **Series (3.1, D27).** An ingest patient may carry `series`: `{event_id, item_class, value_lexical, value_decimal, value_micro, unit}` per point event, at most one per event. The ingest refuses, by name, a row for an unknown event (`SERIES_UNKNOWN_EVENT`), a non-point (`SERIES_EVENT_NOT_POINT`), a second row (`DUPLICATE_SERIES_EVENT`), an item class that is not a direct concept of the event (`SERIES_ITEM_CLASS_MISMATCH`), a spelling outside the measurement decimal rule, a `value_decimal` other than `format(Decimal, 'f')` or a `value_micro` other than `series_values.micro_value` (`INVALID_SERIES_VALUE`), and a unit that is empty or padded (`INVALID_SERIES_UNIT`). `value_micro` is the value times 10⁶ computed by integer arithmetic on the decimal's digits and exponent, never through a decimal context, and null when it is not an exact integer or falls outside BIGINT; `value_decimal` is exact and keeps the spelling's scale, so it is not a value key ('1.5' and '1.50' differ), and equality or order use `value_micro`, or exact decimal arithmetic where it is null. The time is copied from the event at `add()`, so a series scan needs no join, and the derive refuses a row that is not of a point event of its part at that time with that direct concept (`SERIES_ROWS_NOT_OF_THEIR_EVENTS`); that check guards the event link only, and a value or unit corrupted between ingest and table is caught by the reference equality in the tests and by the demo's comparison of graph rows with the built store. The table is keyed (patient_idx, item_class, start_lo, start_hi, event_id), so a patient's series for one item is ordered by time. Matching reads it only for a request with value conditions (D28, [Value conditions](#value-conditions-d28)); `Store.series(patient_id, event_ids=None)` returns rows for display and audit. A document without series gives the same rows in every other table.
- **Postings.** A posting row is one (concept, patient) pair. Its `n` counts distinct events carrying the concept directly or through an ancestor, so an event coded both `dee` and `dravet` counts once for `epilepsy`. It also keeps the earliest and latest start and the latest end (D26): a point ends when it starts, and an exposure still ongoing has no latest end, so the summary is null.
- **Concept bases.** Every closure row carries the kind of its concept and of its ancestor, so a row read alone says whether it relates source item classes, dictionary groupings, ontology classes or declared concepts.
- **Source concepts.** One row for each (source, concept) pair where the source holds some event carrying the concept, directly or through an ancestor. The table is fixed at build time and is part of the snapshot's identity, so a comparability answer never depends on which patients a query happens to scan.
- **Buckets** are the first 32 bits of sha256(patient_id) modulo 8. A patient never moves bucket when other patients are added.
- **Partitions.** Patient-keyed tables are hive-partitioned by bucket, with the bucket also written in the file. Postings, the closure and the source concepts are keyed by concept, so each is one file: splitting a concept's list by bucket would buy nothing at this scale.

## Verification

`open_store(path, verify='files')` validates the manifest (its schema, each table's bucket digests against its table digest, and the identifier against its own digest), exposes each table as a DuckDB view over its files (the trajectory page's served store then copies those views into memory, D61c: [Partial matches](#partial-matches-d61)), and verifies at one of two levels:

| Level | Checks | Cost | Used |
|---|---|---|---|
| `'files'` (default on open) | The Parquet files are exactly those the manifest lists, each with its recorded sha256, hashed as a stream before DuckDB reads any of them (`SNAPSHOT_FILE_MISMATCH`) | Reading the bytes once; memory bounded | Every open unless told otherwise |
| `'content'` | Every table's per-bucket content digests, re-derived from the files and streamed (`SNAPSHOT_CONTENT_MISMATCH`, naming table and bucket) | Ordered queries per table and bucket, each over at most `DIGEST_SPAN` patient indices, fetched in batches; memory bounded independently of the cohort (D24) | Always by `finish()` before publishing, and when reusing an existing snapshot; in the tests and CI |
| `False` | Nothing beyond the manifest | | Explicitly |

File digests are integrity, not identity: Parquet bytes vary with the writer, its version and its threads, so they are recorded beside the content digests and are not part of the snapshot identifier. So the `files` tier catches corruption, partial copies and edited files, but not a coordinated edit of a Parquet file and its manifest `files` entry. Three checks cover that: content verification; `open_store(path, expected_snapshot_id=...)`, which refuses any other identifier (`SNAPSHOT_ID_NOT_EXPECTED`); and the directory name, which, when it is a 64-hex identifier, must be the manifest's (`SNAPSHOT_DIRECTORY_MISMATCH`). The match context also records `files_digest`, the sha256 of the manifest's `files` map, so a result names the exact files it read. A file rewritten with other valid content and a matching byte digest passes `'files'` and fails `'content'`, and the identifier its content would give (`Store.derived_snapshot_id()`) differs from the manifest's; rows reordered within a file still pass `'content'`. `match` reports the level used as `verified` (`'files'`, `'content'` or `false`), in its output and in its `context`.

**Verification memory (D24).** Content verification runs under a memory limit, never DuckDB's default of most of the machine: the one the store was opened with, or else the build's (`builder.memory_limit` in the manifest), set for the verification and reset after it. `finish()` and the scaling benchmark already passed the build's limit. The resident memory that still grew with the cohort under that limit (2.37 GiB at 100,000 patients, 7.85 GiB at 1,000,000 before D24) came from each bucket's single ordered query: the sort of a whole bucket of `events` (21.6 million rows at 1,000,000 patients), which DuckDB holds or spills under the limit while the allocator keeps about twice the limit resident. A partitioned table's key begins with `patient_idx`, so each bucket is now read as consecutive `patient_idx` ranges of `DIGEST_SPAN` (100,000) indices, the first open below and the last open above, then the rows whose index is null. Each ordered query sorts one range, about 12,500 patients of the bucket, and the ranges concatenated are the bucket in canonical order: the same digests for any span, and every row the files could hold is covered, whatever their content. A bucket whose largest index is below the span is one query, as before. The build's own content digests use the same function.

The default on open is `'files'` because a content check streams every row: 8.3 s at 10,000 patients, 82 s at 100,000, 247 s at 300,000 and 843 s (14 minutes) at 1,000,000, against 1.2 s for the file check at 1,000,000 (see [Scaling](#scaling)). Content always runs at build time and in CI.

## Snapshot identity

`manifest.json` is validated against the schema and records:
- the profile;
- the dataset;
- the input digest;
- the closure version;
- the time basis;
- the bucket count;
- the canonical form;
- the selection mode;
- the labels, if the ingest gave any;
- the builder: the sha256 of `patterns/execution_store.py` and of the manifest schema, the DuckDB version and the memory limit;
- for each table, its columns, path, partitioning, row count, content digest and per-bucket row counts and digests;
- `files`: the sha256 of every Parquet file, by relative path.

**Canonical content** (`canonical_form`). Each table is digested bucket by bucket: buckets `0` to `7` for a partitioned table, empty ones included, and the one bucket `all` for the others. A bucket digest is the sha256 of its rows in key order, each row a compact UTF-8 JSON array of its values in column order followed by a newline. The table digest is the sha256 of `<bucket>\t<bucket digest>\n` over its buckets in order. DuckDB orders each bucket with `ORDER BY` the table key and then every column as a tie-break, nulls last; Python fetches 10,000 rows at a time (any batch size gives the same digest) and hashes them as they arrive, so no table is ever held in Python. A large partitioned bucket is ordered one `patient_idx` range at a time and the ranges are hashed in order, which is the same row sequence ([Verification memory](#verification)). The keys are total:

| Table | Key |
|---|---|
| `patients` | patient_idx |
| `events` | patient_idx, event_id |
| `event_evidence` | patient_idx, event_id |
| `event_concepts` | patient_idx, event_id, concept |
| `concept_closure` | concept, ancestor |
| `concept_postings` | concept, patient_idx |
| `coverage` | patient_idx, source, lo, hi, basis |
| `source_concepts` | source, concept |
| `excluded_records` | patient_idx, source, concept, start_lo, start_hi, reason |

- **Types.** Table columns may only be `BIGINT`, `INTEGER`, `BOOLEAN` or `VARCHAR` (and null). Floats and decimals, whose text forms are not canonical, are refused by the manifest schema and by a check on the derived tables (`TABLE_TYPES_NOT_ALLOWED`). Evidence stays a sorted-key canonical JSON string, in `event_evidence`.
- **Collation.** String order is binary, that is code point order, which is also UTF-8 byte order and Python's. The builder and the reader refuse a DuckDB connection whose `default_collation` is set (`DUCKDB_COLLATION_NOT_BINARY`).
- **Declined:** `string_agg` (it materialises the table), DuckDB's `hash()` (not stable across versions), XOR or sums of row hashes (weak against repeated or cancelling rows), and building the lines in SQL with `to_json` (its text form is DuckDB's, not the specification's).

The digests the manifest records come from the derived tables in the build database. The written files are then verified by content against them before publishing, so the Parquet round trip is checked too.

**Input digest** (`input_form`). The sha256 of: the canonical JSON of `{profile, dataset_id, closure, provenance}` (sorted keys, each ancestor list sorted), a newline, then `<patient_id>\t<patient digest>\n` for every patient in code-point order of `patient_id`, where a patient digest is the sha256 of the patient's canonical JSON, in the normal form above (D25). DuckDB sorts the staged patient list and Python streams it. The same content in any order, patients or events, has the same digest. It covers the provenance, including the selection mode.

**`snapshot_id`.** This is the sha256 of the canonical JSON of the profile, input digest, closure version, builder artifact digests and each table's row count and content digest. The DuckDB version is recorded but is not part of the identity. If a different writer produced different rows, the table digests and therefore the identifier would change. If it produced the same rows, the snapshot is the same.

**Immutability.** Snapshots are written to a temporary directory and renamed into place. Building again into a root that already holds the identifier verifies the existing snapshot by content. If its files still hold the identifier's content, the directory is left untouched and reused; if not, the build is refused.

## Candidate filter and soundness

`candidates(store, query)` takes a `trajectory-graph-1.0` query:
1. For each step, it takes the union of postings over the step's concept and every `widen_concept` concept for that step that appears in some relaxation set the engine would try. These sets come from `trajectory_graph.relaxation_sets`, so they respect the budget and the one-relaxation-per-step limit.
2. It intersects the steps' patient sets, smallest first.
3. It refuses an unknown query or relaxation concept (`UNKNOWN_QUERY_CONCEPT`) rather than matching it as nothing.

The filter is by concept only. Time is used after it, by `match` ([Time pruning](#time-pruning-d25-d26)).

**Why no matching patient is dropped.** Each status the engine can return requires every step to have at least one candidate event:
- **Exact, possible.** Every step has a candidate event under its own concept.
- **Relaxed.** Some tried relaxation set R admits a binding, so every step has an event listing concept_R(step). That is the step's own concept or the concept of R's single widening on that step.
- **Unresolved.** The unrelaxed search can only stop inside bounded backtracking. That runs only after every step's domain is non-empty under its own concept. An unresolved result from the order rule (D30, an uncertain `first` or `last` target) needs a binding found, or a binding in the repeated search over the step's possible targets, which are events of the step's own concept; either way every step has a candidate under its own concept.

`occurrence: first` or `last` only narrows a non-empty list. An engine event lists a concept exactly when the concept, or one of its descendants, is among the event's direct concepts. That is exactly when the patient has a posting for that concept, because postings are built over the reflexive closure. So the patient lies in every step's union, and therefore in their intersection, whatever the order. `extend_max` and `extend_grace` change no concepts.

A patient outside the candidate set is therefore `none` under exhaustive matching. `excluded` is decided from the window before the filter is consulted.

**Why survivors get the same result.** `match` loads each candidate's events that carry any step's concept or widening through the closure, listing only those concepts, with their variables and `proper`. The engine only tests whether a concept is in an event's list, and it orders candidates by time and identifier. So for every relaxation set each step sees the same candidate list, including the same first and last event. An event that names no variable another names links only its own two variables, so leaving it out changes no other event's times. The result is identical to running on the patient's full history.
- **Patients whose events share variables** (`patients.shared_variables`) are different. An event no step can bind may still link two that can (an exposure whose start is one step's event and whose end is another's), so each such candidate's events are loaded whole, those carrying no step concept with an empty concept list (D24). The serial and parallel paths both do this; the tests show that a loader filtering such a patient by concept, as 2.0 did, turns a `none` into `possible`.

**Tests.** The differential test runs 300 seeded random queries of 2 to 4 steps (chains, trees, cycles, `during`, anchors, all scopes and occurrences, `widen_concept` and `extend_max`, budgets 0 to 1, search budgets 1 to 300) over all 48 patients with random windows.
- Each query is shaped around one anchor patient's events, so that matches occur.
- Results are paired by patient identifier, which is asserted.
- The store path must give every patient the same status as `trajectory_graph.match` run over every patient's converted, closure-expanded ingest, and the same full result for every patient it did not filter.
- No patient outside the candidate set may be exact, possible, relaxed or unresolved.

On the committed seed the 14,400 patient results are:

| Status | Results |
|---|---|
| `exact` | 385 (511 before D30) |
| `possible` | 166 (78) |
| `relaxed` | 127 (139) |
| `unresolved` | 160 (8) |
| `none` | 10,784 (10,884) |
| `not_comparable` | 2,105 (2,107) |
| `excluded` | 673 (673) |

The filter keeps 4,173 of the 14,400 patient results for the matcher. Two results moved from possible to exact when the engine began sharing an event's time variables between steps (decision D13). D30 moved the rest of the mix: letter mentions now range from birth to their letter, so bindings that used a mention's letter date as its time are possible rather than exact, and `first` and `last` targets that the wider ranges leave uncertain are unresolved where the envelope is not exact (decision log, D30).

**Planted defects** show that the tests can fail. Each is monkeypatched in:
- **Dropped closure row.** Removing `carbamazepine → sodium_channel_blocker` makes `concept_closure` and `concept_postings` differ from the reference.
- **Filter ignores widenings.** The filter drops relaxed patients, which the differential test reports.
- **Loader loads only each step's own concept.** Survivors lose the events their widenings would bind. The differential reports wrong results for patients the filter kept.
- **Loader loses each candidate's earliest event.** This changes which event is first, and the differential reports it the same way.

## Time pruning (D25, D26)

After the candidate filter, `match` drops each candidate that the posting summaries prove the engine would answer `none`, before loading its events. Loading a candidate's events had become the larger part of its cost (D21, D23), and a pruned candidate costs a few microseconds instead.

**The test.** For the unrelaxed query and each relaxation set the engine would try (`trajectory_graph.relaxation_sets`, the same sets the filter uses), a set is impossible for a patient when any of these holds:
- some step's concept under that set has no posting for the patient;
- a step's unary constraints (the scope, and `after` relations to `START` or `END`, with that set's `extend_max`) need a start the posting cannot reach: the latest start `max_start_hi` is below a lower bound, or the earliest start `min_start_lo` is above an upper bound, with the patient's window as the anchors;
- an `after` relation between two steps, or the start-to-start half of a `during` (the "from" step's start at or before the "to" step's), needs a gap the two postings cannot reach: `max_start_hi(to) − min_start_lo(from) < min`, or `min_start_lo(to) − max_start_hi(from) > max`;
- (D26) the grace half of a `during`, the "to" step's start at most `grace` after the "from" step's end, cannot be met: `min_start_lo(to) − max_end_hi(from) > grace`, with that set's `extend_grace`. A null `max_end_hi` (an ongoing exposure) is never tested.

A candidate is pruned when every set is impossible. Its result is the engine's own `none`, `{"patient_id": …, "status": "none", "complete": true}`, key for key, and everything after the engine (comparability, excluded records, counts, the listing at each detail level) treats it as the engine's result, because it is.

**Why the engine's answer is exactly that.** A posting row covers exactly the events the engine lists under the concept (an event carries a concept when one of its direct concepts has it in its closure), so every candidate event of the step, including the one `first` or `last` picks, has `start_lo ≥ min_start_lo` and `start_hi ≤ max_start_hi`. The engine decides each start over `Times.dom`, the tightest range the patient's own facts leave it, which is inside the recorded bounds: shared variables and `proper` only narrow it. Unary constraints are on starts, and `plausible`, which `certain` implies, passes an event only if its start range reaches each bound. Between two steps `plausible` needs the difference of the two times to reach the relation's interval within the patient's distances, which never exceed the difference of the bounds (zero for one variable). For the grace half of `during` that is end(from) − start(to) reaching −grace: the engine's latest end of a "from" event, its `Times.dom` upper end, is at most its recorded `end_hi` (its `start_hi` for a point, whose end is its start; unbounded for an ongoing exposure), so at most `max_end_hi`, and its "to" event's earliest start at least `min_start_lo`. So in an impossible set some step's candidate domain, or some arc, empties under both tests: exact and possible are not found, by arc consistency, complete, before any search. With every set impossible no search ran, so no search stopped, and the engine returns `none` with `complete: true` and no note. The order rule (D30) does not change this. A safe uncertain `first` or `last` step is decided on its envelope, which lies inside the posting's start summaries. An unsafe one is searched again over its possible targets, all of them events of the concept, so the summaries cover them: both searches empty the same way, and no set is left undecided.

**What it leaves alone.**
- *Step kinds.* The query language (`trajectory-graph-1.0`) has positive concept steps only, with `occurrence` any, first or last; there are no negated or absence steps. Absence enters only after the engine, through comparability and excluded records, which run on a pruned candidate's `none` exactly as on the engine's.
- *Ends (D26).* The grace half of `during` is the only constraint on an end in `trajectory-graph-1.0`, and `plausible` needs only its "from" event's latest end and its "to" event's earliest start, both summarised; the earliest end, which no constraint needs, is not stored. In general a test that would need a summary not stored is left out, which only weakens the test.
- *Ongoing events* have an open end, recorded as a null `max_end_hi`, which no test reads; their starts are bounded.
- *Detail levels.* `full` lists every patient and `decided` lists every candidate with a window; both list a pruned candidate with the engine's `none`. `counts`, `plan` and `candidates` are computed as before (pruning comes after the filter), so no field of any output changes.
- *Workers.* The parent prunes before cutting units, so workers receive only the candidates left; results merge by patient index as before.

**Exactness evidence** (`TimePruningTests`). Pruning on against off (`execution_store._PRUNE`), byte for byte (`json.dumps` without sorting keys): the 300 differential queries on the synthetic cohort (one in three also at `detail='decided'`, one in six at 2 workers with chunks of 3, both details); 150 queries on each of two shared-variable fuzz cohorts (the synthetic cohort with proper exposures and one to six shared variables added in about 60% of patients, after a D24 reviewer's script), with the same sampling, plus a 60-query exhaustive differential on each; and 201 queries on the fixture with the shared-variable patients. The 300 recorded match digests, the exhaustive differential, the worker tests and the MIMIC fixture's differential all run with pruning on. A further test computes the engine's result on each pruned candidate's loaded events and finds the same dict. On the synthetic cohort it prunes 1,629 of the 3,974 candidates with a window over the 300 queries (1,579 before D30), none of them by the end summaries alone (2 before; 73 of the queries have a `during`), and on the fuzz cohorts 1,715 of 4,048 (1,731), 891 of them patients that share variables (903) and none by the end summaries alone (10). The constructed end-summary cases below are the evidence for the end summaries since then. Two planted defects fail: pruning on the unrelaxed query alone, and a bound off by one, which a constructed case with a start exactly on the window's bound catches for each scope.

*End summaries (D26).* `compare` also checks that the start summaries alone prune a subset of what pruning with the end summaries prunes. A constructed case puts a diary entry 20 days after an exposure's latest end: with a grace of 20 days the engine says `possible` and nothing is pruned, with 19 it says `none` and the end summaries prune it (the start summaries alone cannot); an ongoing exposure is never pruned on its end. Three planted defects fail: the grace's bound off by one, an exposure's start read as its end, and an ongoing exposure's end read as its start (summaries ignoring the null). The D25 reviewer's fuzz, adapted to the end summaries (summaries computed again from the ingest, small time horizons so bounds coincide, `during` in 30% of relations with `extend_grace`), found no difference: 102,831 engine cases, 77,947 of them pruned and each the engine's own `none` (319 only by the end summaries), and 4,800 store queries at 1 and 2 workers, pruning on against off byte for byte. The three end defects and D25's three each produce wrong results there.

## Comparability

When a patient's result is `none`, whether the engine returned it or the filter did, `match` checks every step against coverage under rule `window_overlap_source_concepts_v1`. A step is covered when some source that records any of the step's concepts has a coverage period meeting the patient's window (lo ≤ window end and hi ≥ window start).
- **Step concepts.** They include the step's widenings.
- **Recording sources.** They come from `source_concepts`.

If some step is not covered, the result is `{"status": "not_comparable", "reason": "NO_SOURCE_COVERAGE", "uncovered_steps": […]}`: these records could not have answered the question. If some step's concepts are recorded by no source at all, the reason is `NO_SOURCE_RECORDS_CONCEPT` instead, with `unrecorded_steps` listing those steps.

**Excluded records** (rule `excluded_records_scope_v2` since D44b; v1 before). Records the ingest left out can change any decision the engine made over the records it kept, so every engine result, and every `none` that survives the coverage check, is checked against `excluded_records`. A step *reaches* an excluded record when the record's concept is one of the step's concepts or widenings, or a descendant of one, and the query's scope admits its start:
- `within`: the start range meets the window;
- `from_start`: it can be at or after the window's start;
- `after`: it can be at or after the window's end;
- `any`: always, since such a step may bind an event anywhere.

The scope is the only constraint every step carries, so reaching over-approximates: it may flag a result the excluded records could not in fact have changed, but never the reverse. The displacement test for `first` and `last` steps is the exception: it uses every excluded record of the step's concepts, without the scope filter. Otherwise, if no step reaches an excluded record, the result stands. The cases apply in this order:

| Case | Result | Why |
|---|---|---|
| A `first` or `last` step has an excluded record of its concepts, admitted by the scope or not, that could displace its bound event: `start_lo` at or before the bound event's `start_hi` for `first`, `start_hi` at or after its `start_lo` for `last` (on any status with a binding, or the binding of an `unresolved` result's relaxed match) | `not_comparable` | The step's target may be the excluded record, so the binding found may not be a binding of the query at all. The engine chooses the first or last event among all events carrying the concept and only then applies the scope, so a record outside the scope can still displace the target and move the answer out of the window. Carrying the binding beside an `unresolved` status would present as a match something that may not be one |
| `none` | `not_comparable` | The excluded records may hold a binding. A search that could not see every record the source held is not a non-match (engine design §4.3) |
| `relaxed` | `unresolved`, with the relaxed match beside it as `relaxed_match` and `complete: false` | `relaxed` asserts that no unrelaxed binding exists, and an excluded record may supply one. This is the engine's own convention when the unrelaxed search is undecided |
| `possible` | `possible`, with `complete: false` and note `EXCLUDED_RECORDS_MAY_MAKE_EXACT` | `possible` asserts that no binding is exact, and an excluded record may make one exact |
| `unresolved` with a match beside it (`relaxed_match`, or `unverified_match`) whose certainty is `possible`, including the `unresolved` the `relaxed` case gives (D44, shipped in D44b) | `unresolved` as it was; the match gains note `EXCLUDED_RECORDS_MAY_MAKE_EXACT` (appended once to any note it has), and the result lists `excluded_steps` if it did not | The match asserts, as a `possible` result does, that no binding of its relaxation set is exact, and an excluded record may make one exact. Until D44b the match kept the engine's certainty over the kept records unmarked (D18's gap: D32's, D36's and D42's follow-ups) |

Each changed result has reason `ADMISSION_EXCLUDED_RECORDS` (as a note, for `possible`; on the match, for a match beside `unresolved`, whose reason stays the engine's) and lists `excluded_steps`. An `exact` or `possible` binding whose steps all have occurrence `any` stands, since adding records only adds bindings, and so does a match beside `unresolved` whose certainty is `exact`. An `unresolved` result without a match beside it is already undecided and is left alone. A match is marked exactly where a `possible` result would be made incomplete: some step reaches an excluded record. Undetermined gene classifications are the gene step's excluded records (D38), so they mark it too. The mark means that the records *may* make the match exact, not that they would: reach over-approximates, so it can over-state the uncertainty, never give a wrong `exact` or `none`. The displacement test reads the binding of the result, of its relaxed match, or of the match an order-uncertain `unresolved` reports beside it (`unverified_match`, D30). Coverage reasons take precedence.

**Structural concepts.** An excluded record carries a source concept and that concept's closure, never the structural classes its event would have had (labels `structural_concept_basis`, such as an event kind's ontology classes). On a snapshot holding excluded records, a query or widening naming a structural concept is therefore refused (`STRUCTURAL_CONCEPT_EXCLUSION_UNKNOWN`), not answered as if those records were not there.

Coverage never changes an exact, possible, relaxed or unresolved result. A filtered `none` keeps `"reason": "FILTERED"`.

Limits in stage 1:
- **Inferred recorders.** Which sources record a concept is inferred from the snapshot's records, not declared by the source owner (D-HISTORY).
- **Overlap only.** Coverage that only partly meets the window still counts. The §4.3 cases where a source starts after the exposure, or where a relaxation needs a window wider than coverage (`unresolved`), are not yet distinguished.

`exhaustive_match` in the reference applies both rules, written independently from the ingest.

## Value conditions (D28)

A match request may carry conditions on measured values: `match(store, query, windows, conditions=...)` and `candidates(store, query, conditions=...)`. This is chartevents stage 2. The engine and its query language (`trajectory-graph-1.0`) are unchanged: the store compiles each condition into a per-query *tag* concept, and the engine sees the tag as the step's concept. A request without `conditions` is answered exactly as before, key for key.

```json
{"profile": "execution-store-conditions-1.0",
 "steps": {"S1": {"unit": "mmHg", "lt": "65"},
           "S2": {"unit": "bpm", "ge": "100", "lt": "150"}},
 "relaxations": [{"id": "v1", "kind": "widen_value", "step": "S1", "cost": "0.5",
                  "condition": {"unit": "mmHg", "lt": "70"}}]}
```

- **A condition** names a literal unit and either `eq`, or at most one lower bound (`gt`, `ge`) and at most one upper bound (`lt`, `le`), at least one in all. Values are exact decimal strings under the measurement decimal rule (`series_values.decimal_of`), never floats. Malformed or empty conditions are refused by name: `INVALID_CONDITIONS`, `UNKNOWN_CONDITION_STEP`, `INVALID_CONDITION`, `INVALID_CONDITION_VALUE`, `EMPTY_CONDITION`.
- **What a tag holds.** An event carries the tag of (concept C, condition K) when it has a `series` row such that:
  - C covers the row's item class, reflexively, through the closure;
  - the row's unit equals K's unit letter for letter;
  - the row's value satisfies K, compared exactly.

  A series row's item class is one of its event's direct concepts, so every event carrying the tag also carries C.
- **Units are literal (no conversion until stage 3).** A row in another unit does not satisfy the condition, even one meaning the same quantity (`beats/min` against `bpm`). A tag is *recorded* by the sources that hold, anywhere in the snapshot, a series row of C in K's unit, whatever its value. A step whose tag no source records is not comparable (`NO_SOURCE_RECORDS_CONCEPT`), never `none`. In the MIMIC demo every admitted item has exactly one unit.
- **Groupings.** A condition on a grouping (a d_items category in MIMIC) reads every item class the grouping covers, in K's unit. An event of the grouping without a series row never carries the tag: an inputevents exposure under 'Medications', for example.
- **Events without a value.** The store does not know which events "should" have a value. A source that admits a measurement but drops its value must record it as an excluded record, not as a value-less event. The MIMIC route does this: a chart row without a numeric value, or without a unit, is an excluded record.
- **Null `value_micro`.** A null `value_micro` (a value finer than 10⁻⁶, or beyond BIGINT) is never treated as unknown, and never read as matching or as not matching. The exact value is stored as `value_decimal`, so such a row is compared exactly on it, with Decimal arithmetic, which does not round. Rows with an exact `value_micro` are compared in SQL against integer bounds derived exactly from K:
  - m ≥ ⌈t·10⁶⌉ for `ge t`;
  - m ≥ ⌊t·10⁶⌋ + 1 for `gt t`;
  - m ≤ ⌊t·10⁶⌋ for `le t`;
  - m ≤ ⌈t·10⁶⌉ − 1 for `lt t`.

  These are computed with exact rational arithmetic, so a threshold finer than a micro-unit is still exact.
- **`first` and `last`** choose among the events that carry the tag: "the first mean arterial pressure below 65", not "the first mean arterial pressure, if below 65".
- **Value relaxations.** A `widen_value` relaxation replaces a conditioned step's condition with a wider one in the same unit. It is refused unless every value the old condition admits, the new one admits too (`VALUE_RELAXATION_MUST_WIDEN`; exact, so `lt 65` widens to `le 65` but not to `le 64.9999999`). The store hands it to the engine as a `widen_concept` to the wider tag, whose events contain the stricter tag's events. A `widen_concept` on a conditioned step keeps the step's condition on the wider concept. Both are `widen_concept` to the engine, so on one step they are alternatives, never combined (one relaxation per step). Value relaxations follow the query's relaxations, in their order, with their own identifiers and costs, which results name.
- **Candidates.** A tag has no posting. Its patients are those holding an event that carries it, read from `series` exactly (`_tag_patients`). The rest of the filter is as before: union over the step's concepts and widenings, intersected across steps.
- **Time pruning.** A tag's summaries are computed from the series rows carrying it (`_tag_summaries`): earliest start, latest start, and latest end, which equals the latest start since every series row is of a point. They cover exactly the events the engine lists under the tag, so the D25 and D26 argument holds unchanged. Pruning on against off is byte-identical on the value differential.
- **Loading.** The events are loaded as for the plain concepts and the tags' concepts. Each event then lists the plain concepts it carries and its tags. An event left with neither is dropped, unless its patient shares variables, in which case every event is kept, as before.
- **Excluded records and coverage (D18).** Excluded records carry an item class and no value or unit, so a step reaches them through the concepts its tags stand for, whatever its condition. An excluded row of the item might have satisfied the condition, and D18's rule treats it as if it could have:
  - `none` becomes not comparable;
  - `relaxed` becomes unresolved;
  - `possible` becomes incomplete;
  - a `first` or `last` target that an earlier or later excluded record could displace becomes not comparable;
  - an `exact` or `possible` match whose steps are all `any` stands.

  Coverage reads the tag's recorders, which are never more than its concept's. So each rule fires at least as often as for the concept alone.
- **Identity and output.** Tags live in no table, so they are outside the snapshot identity. A tag's name is a digest of its concept and the condition in an exact normal form (trailing zeros stripped from the digits, never rounded): equal conditions, as sets of values, share one tag, and unequal ones never do. A round-trip property test over values of up to 64 characters checks this, and so do the review's case of two conditions that differ beyond the 28th digit, which an earlier normal form rounded into one tag, and two steps on one concept. The output adds `value_conditions`, holding the rule `series_unit_exact_value_v1` and each tag's concept and condition. The context adds `conditions_digest` and `value_rule`.

**Exactness evidence.**
- *The reference.* `execution_store_reference.ValueQuery` reads conditions independently of the store: Decimal on each row's spelling (`value_lexical`, not the stored decimal or integer), the unit letter for letter, its own tag names, and its own recorders. `exhaustive_match` and `PreparedReference.match` take the request.
- *Synthetic differential* (`patterns/test_value_conditions.py`). Three seeded cohorts of 48 patients have measured points: values on, one micro-unit beside, and finer than every threshold; spellings of one value; values beyond BIGINT; about 40% null `value_micro`; one or two units per item; value-less events; interval events under a measured grouping; excluded records; partial coverage; and shared variables in two of them. 560 seeded value requests (26,880 patient results) carry conditions, ranges and value relaxations. The store equals the prepared reference on every result, and `exhaustive_match` on every fourth query, as `json.dumps` writes them. This also holds at 2 workers and at `detail='decided'`, and with pruning off. All 349 value relaxations drawn widen to tags that contain the stricter tag's events, in the store and in the reference.
- *Planted defects* fail on 160 queries: a threshold off by one micro-unit (`ge` read as `gt`), 20 wrong results in 9 queries; the unit ignored, 1,409 in 75; a null `value_micro` read as matching, 199 in 39; or as not matching, 95 in 30.
- *Constructed cases* cover each decision above.
- *The MIMIC demo* (`value_differential` in `verification/execution-store-mimic-demo-report.json`). There are 200 seeded value queries over all 100 patients, with conditions drawn around recorded chart values:
  - 480 conditions: 439 with a bound on a recorded value, 186 on a grouping, and 36 in a unit the concept is never recorded in;
  - 176 value relaxations.

  The store equals the prepared reference on all 20,000 results and `exhaustive_match` on the first 20 queries, with 0 mismatches. The status mix is exact 516, relaxed 8, unresolved 173, none 2,955, not comparable 15,364 and excluded 984: excluded chart rows dominate, as D18 predicts. Ten of the 173 `unresolved` are `SEARCH_BUDGET_EXHAUSTED` from one query (seed 100060) whose drawn search budget is 1: a stress of stopped searches, not something a real request meets (D40, D41; the MIMIC differentials keep the drawn budgets as path coverage). Every value relaxation widens to a containing tag. On the first 40 queries, the off-by-one threshold gives 130 wrong results and the ignored unit 174. The demo holds no null `value_micro`, so the two null defects cannot fail there (0 each); the synthetic fixtures are their evidence. The adapter rows carry no values, so value queries have no third path. The run takes 196 s.

## Derived steps: Nth occurrence and counts (D32)

Profile `execution-store-conditions-1.1` extends the D28 request. A 1.0 request is answered as before, key for key. Per step, beside or without a value condition, a 1.1 request may give:
- an Nth or Nth-from-last occurrence: `"occurrence": {"nth": N}` or `{"nth_last": N}`, N ≥ 1;
- a count: `"count": {"at_least": N, "within": {"span": micros} | "window"}`, "at least N times within a span" or "within the index period".

It may also give the relaxation `widen_count` (`{id, kind, step, cost, at_least: N′}`, with 1 ≤ N′ < N), optionally naming a wider `concept` (the page's "parent concept and one fewer" as one relaxation, since the engine allows one relaxation per step).

```json
{"profile": "execution-store-conditions-1.1",
 "steps": {"A": {"count": {"at_least": 3, "within": {"span": 15811200000000}}},
           "B": {"occurrence": {"nth": 2}},
           "C": {"unit": "mmHg", "lt": "65", "count": {"at_least": 3, "within": "window"}}},
 "relaxations": [{"id": "cA", "kind": "widen_count", "step": "A", "cost": "0.5", "at_least": 2}]}
```

**Coded records only, counted as records.** Counts and Nth occurrences read only events whose kind is not `mention`. A letter mention ranges from birth to its letter (D30), which would leave almost every count and rank uncertain. Duplicates count separately: the store counts *recorded events*, never happenings. A happening recorded by the EHR and the registry counts twice, and the page must label the store's answers as counts of recorded events. On the committed synthetic cohort, "at least 3 seizures within 183 days" is reached possibly for 39 patients over every record (certainly for 15, since a letter mention ranges from birth), possibly for 15 over coded records only (certainly for 13), and for 11 over true happenings. The first four figures are the store's own sweep; the 11 comes from the generator's truth, an analysis no store code reads.

**Nth occurrence.**
- *The step's time* is the time of the Nth occurrence of its concept K among the patient's coded events carrying K (a value tag's events, for a value-conditioned step). It binds no record.
- *The store's model.* Per patient, one derived point event carries the step's derived tag. Its id is `derived-step:<step>/<own or relaxation id>`, and it has its own variable. Its start ranges from the Nth-smallest lower bound to the Nth-smallest upper bound of those events' starts, over `Times.dom`, the patient's tightened ranges (Nth from last: the Nth largest). Every true Nth time lies in that range (order statistics are monotone). When the events share no variable, every time in it is attained.
- *Soundness.* `exact` and `none` are sound, since every true choice of times maps into the model with the point at the true Nth time.
- *Coupling.* `possible` is exact unless the step is coupled: K's coded events share a variable, or another step can bind one of them (an `any`, `first` or `last` step whose concept one carries, or a derived step whose counted events meet them). A coupled set whose result would be `possible` is undecided. It is `unresolved` (`OCCURRENCE_TIME_COUPLED`) with the binding beside it, or, for a relaxation set, passed over with note `RELAXATION_OCCURRENCE_COUPLED` (`CHEAPER_…`).
- *Refusals.* A `during` from an Nth step is refused (`NTH_STEP_HAS_NO_END`). So are Nth with an engine `first` or `last` on the same step (`OCCURRENCE_CONFLICT`) and Nth with a count (`OCCURRENCE_ON_DERIVED_STEP`).
- *The page.* Its "Nth, N = 1" is translated to the engine's `first`.

**Counts.**
- *What the step binds.* A coded event e carrying K at which the count is reached: in a choice of times t, at least N − 1 *other* coded events of K start in [t(e) − span, t(e)]. For the index period the interval is [window start, t(e)], with t(e) in the window. Simultaneous events count.
- *Certain and possible.* The derived tag marks e as *certain* (reached in every choice of times) or only *possible* (in some).
  - With no shared variable among the counted events, a sweep over e's range is exact (`count_sweep_v1`). It counts the events forced into the interval (b_x ≤ τ ≤ a_x + span) and those allowed in it (a_x ≤ τ ≤ b_x + span), and takes the least and the greatest over τ.
  - A period count is certain only if e's whole range lies inside the window.
  - With shared variables, a pairwise test on the patient's distances gives a sound under-approximation of certain and over-approximation of possible (`count_pairwise_linked_v1`). A claim that no binding is exact then rests on nothing, so such a patient's `possible` results become `unresolved` (`STEP_CONDITION_UNCERTAIN`).
- *The two-pass rule.* Pass 1 runs the engine with the tag on certain events. Pass 2 runs it on certain and possible events, and only when pass 1 is neither `exact`, `possible` nor `unresolved` and some tag that a tried relaxation set uses has a possible-only event. The results combine as follows:
  - pass 1 relaxed and pass 2 relaxed by the same set: `relaxed`;
  - pass 1 relaxed and anything else from pass 2: `unresolved` (`STEP_CONDITION_UNCERTAIN`), with pass 1's match beside it;
  - pass 1 none and pass 2 none: `none`;
  - pass 1 none and anything else from pass 2: `unresolved` (`STEP_CONDITION_UNCERTAIN`).

  `complete` is false if either pass was, and notes from both are kept. A first, last or Nth on a count step is refused (`OCCURRENCE_ON_DERIVED_STEP`), since it would pick different records in the two passes. D43 built and checked a sound refinement that decides most `STEP_CONDITION_UNCERTAIN` results (`count_narrowed_v1`: a narrowed pass over the times at which a possibly reached record can reach its count). It did not ship: its latency rule missed as written. D43b retried it with the post-pass in the store's worker pool and a latency rule that times count requests through the dispatcher; it was again sound and useful, and again not shipped: two Event frequency count requests cost 3.4 and 14 times main's time at 300,000 patients, against a bar of 2, because a few patients' witness searches dominated. D43c, the second retry, pruned the witness search to the candidates a feasible choice can hold, with byte-identical answers, and shipped (decision log, D43c). Through the dispatcher (`store_conditions.match`), a result `unresolved` with STEP_CONDITION_UNCERTAIN is now decided wherever `count_narrowed_v1` can decide it (`patterns/store_conditions_counts.py`). The post-pass runs in the store's worker pool, and its rule and tally are named in `derived_steps.count_refinement` and bound in the context. At 300,000 patients, count requests take 1.15 to 1.74 times what they took without it. Callers that skip the dispatcher (`execution_store.match` and the condition modules' own `match`) keep the two-pass answer, which the refined one never contradicts.
- *Relaxation containment.* `widen_count` is a widening to the tag of the smaller N. Certain at N implies certain at N′, and possible implies possible.

**Candidates, pruning, loading.**
- *Candidates.* A derived tag's candidates are the patients with at least N events of its concept: posting `n` for a concept, or series rows for a value tag. Over coded records only, this is a sound superset, since a posting counts mentions too. The step's filter is the union over its tags, so a `widen_count` brings in its smaller N′ and a patient matching only after the relaxation is never filtered out.
- *Pruning* uses the concept's (or value tag's) summaries, with the latest start as an Nth point's latest end. Every derived event lies inside them, so D25's argument holds.
- *Loading.* Events are loaded by the concepts and value tags the derived tags count, and their kinds tell mentions apart.

**Excluded records (D18).**
- An Nth step is displaced like `first`, on its envelope: an excluded record of its concepts with `start_lo` at or before the envelope's latest start makes any result with a binding not comparable, whatever the scope. Nth from last is displaced like `last`.
- For `none`, an Nth step reaches every excluded record of its concepts, whatever the scope. An excluded record before the window can shift an in-window event into rank N.
- A span count reaches every record, since a witness need not satisfy the scope. A period count reaches the records overlapping the window.
- Counts are monotone, so the rest is D18's rule.
- *A convention kept, and its limit.* D18's rule leaves an `unresolved` result, and any relaxed match reported beside it, as it is. An `unresolved` (`STEP_CONDITION_UNCERTAIN`) result whose pass 1 found a `possible` relaxed match keeps that match when excluded records reach the steps. An excluded record could be an extra count witness, so such a match may in fact be exact in that set. The D32 review's fuzz found 11 such results in 30,000. This is D18's convention for matches beside `unresolved`, not changed here; it is listed as a follow-up.

**Coverage.** A derived step is recorded by the sources of what it counts.

**Output.**
- `derived_steps`: the rules (`DERIVED_RULES`), each derived step's kind and each derived tag's spec;
- `value_conditions`, only when the request has value conditions;
- in the context, `derived_rules`.

**A snapshot without series** refuses a 1.1 value condition by name (`NO_SERIES_IN_SNAPSHOT`). A 1.0 request keeps its D28 answer.

**Verification** (decision log, D32, with the figures):
- the worlds checker (`trajectory_graph_worlds.check_derived`) reads derived steps as what they mean, never as their compiled events;
- `derived_cases.py` generates small multi-concept and coupled cases;
- the reference (`execution_store_reference.DerivedQuery`, `derived_result`) is written again: sorted order statistics, count strengths evaluated at every change point, each relaxation set decided by the engine alone;
- the snapshot differentials, planted defects and containment checks are in `patterns/test_derived_steps.py`;
- the MIMIC demo's `derived_differential`.

In short:
- 120,000 small cases (20,000 per feature and generator): 0 violations, and the reference agrees on every one.
- 14 planted defects, each caught.
- 1,260 synthetic store requests (53,280 results): 0 mismatches against the reference, and the same at 2 workers, at `decided` and with pruning off.
- *The MIMIC demo* (150 queries, 50 per feature, 15,600 comparisons, with `exhaustive_match` on the first 6): 0 mismatches, pruning on and off identical, 34 count relaxations each containing the stricter tag. Every demo time is exact, so no count is only possible and no envelope is wider than a point.
  - Excluded chart rows reach Nth and span-count steps whatever the scope, so most results are not comparable (about 82% of all results with a window).
  - The unresolved share is 0.2% (Nth: the 8 `SEARCH_BUDGET_EXHAUSTED` results of one query, seed 200006, whose drawn search budget is 1, a stress test as D41 labels it), 1.3% (span) and 3.8% (period; both excluded records).
  - The run takes 342 s.
- *The unresolved share elsewhere:*
  - synthetic snapshots (ad hoc): 4.1% Nth, 9.3% span, 6.5% period;
  - small cases: 12 to 19%, mostly coupling (Nth) or a count reached only possibly (counts).

## Relative conditions: rises and falls (D33, D36)

**Status.** Shipped in D36. It was built in D33 (bccee57) and restored in D36 in a module of its own, [`patterns/store_conditions_relative.py`](../patterns/store_conditions_relative.py). The trajectory page's translator writes rises and falls by default; a caller can still ask for the named refusal (`RELATIVE_CONDITION_UNSUPPORTED`). Since D37 the trajectory page matches in a store of the synthetic cohort by default (D29 stage 2; `demos/mockups/store_trajectory.py`).

**Where it lives, and why.** The scaling report's builds are reused when only matching changed (D34): their runtime record hashes every repository module a build loads, among them `patterns/execution_store.py` and the converter. Rises are matching only, so they are in a module no build loads. `store_conditions_relative.match` and `candidates` answer a 1.2 request and hand every other request to `execution_store.match` and `candidates` unchanged; `execution_store` alone refuses profile 1.2 (`INVALID_CONDITIONS`). With workers, a 1.2 request runs in the store's own pools. The context of a 1.2 result binds the module's digest beside the engine's artifacts.

**The request** (profile `execution-store-conditions-1.2`; a 1.0 or 1.1 request is answered as before, key for key). Per step:

```json
{"profile": "execution-store-conditions-1.2",
 "steps": {"C": {"relative": {"kind": "rise", "factor": "2", "unit": "/month", "floor": "1",
                              "baseline": {"previous": 2, "within": 6480000000000}}}},
 "relaxations": [{"id": "node:C", "kind": "widen_factor", "step": "C", "cost": "0.5", "factor": "1.5"}]}
```

- `kind` is `rise` or `fall`; `factor` a decimal string greater than 1; `unit` a literal unit; `floor` a decimal string greater than 0; `previous` (k) an integer from 1 to 3; `within` (W) a positive number of microseconds.
- "Rises to at least ×f" means value ≥ f × max(floor, baseline); "falls to at most ÷f" means value ≤ max(floor, baseline) / f, in exact rationals over the series rows' decimal values.
- `widen_factor` names a smaller factor, still greater than 1. With a positive floor the wider condition holds wherever the stricter does, so its tag holds every event of the stricter tag at both strengths.
- Refusals by name: `INVALID_RELATIVE`, `INVALID_FACTOR`, `RELATIVE_WITH_ABSOLUTE` (with a value condition on the step), `OCCURRENCE_ON_DERIVED_STEP` (with `first`, `last`, an Nth or a count), `INVALID_FACTOR_RELAXATION`, `FACTOR_RELAXATION_STEP_NOT_RELATIVE`, `FACTOR_RELAXATION_MUST_WIDEN`, D32's `DERIVED_TAG_NAME_COLLISION`, and `NO_SERIES_IN_SNAPSHOT` on a snapshot built without series.

**What the tag means** (`relative_previous_k_v1`, the module's `RELATIVE_RULES`). A reading is a series row of an item class the step's concept covers. The step's events are the readings in the condition's unit; each carries the step's relative tag when, in a choice of the patient's times, its baseline is determined and satisfies the comparison.
- *Readings of an item class:* its series rows in any unit, and its excluded records (no value).
- *Their times.* A reading whose event kind the snapshot's label `period_reading_kinds` lists is a period summary, timed exactly at its period's start (its recorded start's lower bound). Any other series reading is timed by its start over `Times.dom`. An excluded record is timed by its recorded start range.
- *A reading no step loaded* is timed by its recorded start range. That equals its `Times.dom` range only because a series event must be a point (`SERIES_EVENT_NOT_POINT` at ingest) and a patient with shared variables has every event loaded; the per-patient function, called directly on a non-point reading, could claim a wrong `possible` (D36 review).
- *The label is the source's declaration.* The synthetic source labels the diary's monthly counts (`store_conditions_relative.synthetic_provenance`, over the converter's own provenance, when series are on). It is part of the snapshot's identity. A snapshot without it has no period readings.
- *Baseline.* With the reading at τ: the k most recent other readings of its item class with τ − W ≤ t ≤ τ − 1, by time, at equal times excluded records first and then event ids ascending. None: no baseline, so the condition is false. An excluded record or a reading in another unit among them leaves the baseline undetermined. Otherwise it is their mean.
- *Strength.* *Certain* when the condition holds in every choice of times; *possible* when it holds, or the baseline is undetermined, in some. It is decided exactly by enumerating the realizable baselines at every τ where one can change, while no two point readings of the item class have linked start variables and at most 6 readings of uncertain time could precede the reading within W. Otherwise it is sound (certain under, possible over) and marked inexact, and D32's rule withholds every claim that no binding is exact.

**Matching.** D32's two-pass rule, unchanged: pass 1 over certain tags, pass 2 over certain and possible ones when a tried tag has a possible-only event. A relative step is listed in `uncertain_steps` with reason `STEP_CONDITION_UNCERTAIN`.

**Candidates, pruning, coverage, D18.** A relative step's events are among those with a series row of its concept in the condition's unit, which the value tag of that unit alone holds exactly. The step loads, filters candidates (at least one such row), prunes (that tag's summaries) and judges coverage (the sources holding such a row) by it. For D18, a relative step's reach is its scope: the bound reading meets the scope, and an excluded record the scope admits might have been the rise. Excluded records that might lie in a baseline are read inside the tag.

**Output.** `derived_steps` lists the relative tags (`{kind: "relative", concept: the unit tag, relative: the condition}`) and adds `relative_rules`; the unit tag appears under `value_conditions`; the context adds `derived_rules`, `relative_rules` and the module's digest.

**Verification** (decision log, D33 and D36): the worlds checker reads a relative step as its meaning (`trajectory_graph_worlds`, with an excluded record a variable of its own and an unknown outcome read as either); three small-case generators (`derived_cases.relative_case`: multi, coupled, period); the reference written again (`execution_store_reference._relative_tags`: every choice of each reading's candidate times, a product, not the store's test of realizability); `patterns/test_relative_conditions.py`; the parity templates; the usefulness test over many cohorts (`demos/mockups/rise_usefulness.cjs`); and the MIMIC demo's `relative_differential`.

**In short** (decision log, D36):
- 60,000 small cases: 0 violations, and the reference agrees on every one. The seven planted defects are each caught.
- 500 synthetic store requests (21,200 results): 0 mismatches against the reference, and the same at 2 workers, at `decided` and with pruning off.
- *The MIMIC demo* (62 queries, among them a heart-rate rise and a mean-arterial-pressure fall; 6,800 comparisons): 0 mismatches, pruning on and off identical, 11 factor relaxations contained. Unresolved: 1.2% of the seeded results with a window (excluded records and `STEP_CONDITION_UNCERTAIN`).
- *Usefulness* (`verification/d36-rise-usefulness-report.json`, 30 redrawn synthetic cohorts): 0 `unresolved` among 189, 189 and 142 candidates of the three rise templates. All three rest on D35's target split; with it off, the graph template has 67 of 142. The cohorts are redraws of one 48-child plan (7 plan slots behind the graph template's candidates).
- *Latency* (`verification/d36-paired-verdict.json`, frozen as historical in D41): requests without a relative condition take the store's own path; 14-worker paired p95 ratios at most 1.010, p95 8.64 s, measured with the benchmark's old drawn search budgets. At the engine's default budget (D41) the current figure is 9.30 s (Matching cost).

**History.** D33 built this and did not ship it: its usefulness bar (at most 30% `unresolved` among the patients with a candidate, in each of the page's three rise templates) was missed on the graph template, 3 of its 4 candidates, by D30's order rule on the template's `first` blocker whose end the rise's `during` reads. D35's target split decides that shape. D36 restored the code in its own module, retried the bar on 30 cohorts and shipped it.

## Gene steps (D38)

**Status.** Shipped in D38. The trajectory page's translator writes gene steps by default (`STORE_GENES`; a caller can ask for the named refusal, `GENE_CLASSIFICATION_UNSUPPORTED`), and refuses them under "coded records only" (`GENE_WITH_CODED_ONLY_UNSUPPORTED`) unless the joint profile is asked for (D42, below). In a module of its own, [`patterns/store_conditions_gene.py`](../patterns/store_conditions_gene.py), which no build loads; callers reach it through the one entry point [`patterns/store_conditions.py`](../patterns/store_conditions.py), which routes a request by its conditions' profile (gene steps here, everything else to `store_conditions_relative`, which hands all but 1.2 to `execution_store`).

**The data: a converter wrapper.** The synthetic converter keeps a genetic result's coding but not its classification, and keeps only a record's latest version, so a negative result looked like a pathogenic one and a reclassified variant's first report was gone. The wrapper in the module (`iter_patients`, `synthetic_provenance`, used by `demos/mockups/store_parity.py`) calls the converter's own `convert_patient` unchanged and adds `gene_reports` to each genetic result's evidence: the reports of its record and of every record it supersedes, oldest first (`record_id`, `recorded_at` on the patient clock, `classification`, `status`). It adds the label `gene_report_kinds: genetic_result` and the rule's text to the provenance. Nothing else changes; both are snapshot content, inside its identity. The scaling report's builds, which do not use the wrapper, are unchanged and reusable. The proper fix, the converter keeping them as an option, waits for the next change to `synthetic_ingest.py`. A snapshot without the label refuses a gene step by name (`GENE_REPORTS_NOT_DECLARED`).

**The request** (profile `execution-store-conditions-gene-1.0`: the 1.2 language plus gene steps):

```json
{"profile": "execution-store-conditions-gene-1.0",
 "steps": {"B": {"gene": {"report": "first_not_negative", "timed_by": "recorded_at"}}}}
```

A gene step has occurrence `any`, carries no other condition and no relaxation names it. Refusals by name: `INVALID_GENE`, `GENE_WITH_OTHER_CONDITION`, `OCCURRENCE_ON_GENE_STEP`, `GENE_STEP_RELAXATION_UNSUPPORTED`, `RELAXATION_STEP_NOT_CONDITIONED`, D32's `DERIVED_TAG_NAME_COLLISION`.

**What it means** (the module's `GENE_RULES`).
- *What binds:* coded events of the kinds the label lists, of the step's gene through the closure; never a letter mention.
- *The finding:* the reports in order of `recorded_at` (then supersession order); `no relevant variant`, `benign` and `likely benign` are passed over; the first `pathogenic`, `likely pathogenic`, `uncertain significance` or `homozygous deletion` is the finding. VUS then pathogenic binds at the VUS report; negative then pathogenic at the amendment; pathogenic then downgraded at the first report.
- *Time:* a point at that report's `recorded_at`, exactly, with its own variable (`derived-step:<step>/own@<event id>`); the sample's time is not read.
- *Undetermined:* a missing or unknown classification before any finding. For gene steps such a record is an excluded record (D18), its start from the earliest to the latest report, reached by the scope, applied at match time.
- *Coverage:* a gene step is recorded only by the sources holding its gene's reports, never by letters alone; for the synthetic source their coverage spans sample times, which is stricter than the report times and gives some extra `not_comparable`.
- *Evidence read at match time:* gene steps read `event_evidence` for those events only, a stated departure from D26 ("matching never reads evidence"). The findings are read once per match.

**Differences from the trajectory page, declared.** The page binds every report but `no relevant variant`, so off the cohort it would bind `benign`, `likely benign`, a missing or an unknown classification; the generator writes none of those. The page matches a gene by identity, the store through the closure; the generator's genes have no parents. Both sides time a report to the minute, which rests on the generator's timestamps (minutes, no offset).

**Verification** (decision log, D38): an independent reference (`patterns/gene_reference.py`, over the ingest document and `execution_store_reference`); three small-case generators (`patterns/gene_cases.py`: plain, derived, relative) checked by enumerating every choice of times and every reading of an unknown classification; `patterns/test_gene_steps.py`; the parity test's tree and graph templates; the usefulness test (`demos/mockups/gene_usefulness.cjs`); the no-change differential against main's builds (`demos/mockups/gene_no_change.py`).

**In short** (decision log, D38):
- 60,000 small cases: 0 violations, the reference agrees on every one; six planted defects caught (a negative counted, reclassification ignored, the sample's time, a VUS read as negative, a mention bound, an undetermined record ignored).
- 400 snapshot requests (17,200 results): 0 mismatches against the reference, the same at 2 workers, at `decided` and with pruning off.
- *Usefulness* (`verification/d38-gene-usefulness-report.json`, seeds 1001 to 1030): Tree and Graph with their gene step, 0 of 7 child types and 0 of 122 candidates `unresolved` each.
- *No change without gene steps*: 594 requests against main's builds, equal but for identifiers; the scaling builds are reusable.
- *Latency* (`verification/d38-paired-verdict.json`): requests without a gene step take main's path; 14-worker paired p95 ratios 0.83 to 1.02, p95 9.38 s. Gene requests at scale are not timed.

## Coded records only, by request (D39)

**Status.** Built and sound on every check. Not made the page's default: the usefulness bar was missed on the Event frequency template, under the strict reading by distinct child types (decision log, D39). D43c fixed that miss. D45 measured the flip and found it **ready**: every rule met, for this profile and for the joint profile with it (below and decision log, D45). The default stays off until the owner decides. The translator writes it only when asked (`codedOnly: 'store'`); by default it still refuses "coded records only" where letter mentions would be read (`FREE_TEXT_CODED_ONLY_UNSUPPORTED`). The code is in [`patterns/store_conditions_coded.py`](../patterns/store_conditions_coded.py), which no build loads. Callers reach it through [`patterns/store_conditions.py`](../patterns/store_conditions.py), which routes profile 1.3 there and hands everything else on unchanged.

**The request** (profile `execution-store-conditions-1.3`: the 1.2 language plus `exclude_kinds`, which it requires):

```json
{"profile": "execution-store-conditions-1.3", "exclude_kinds": ["mention"],
 "steps": {"A": {"count": {"at_least": 3, "within": {"span": 15811200000000}}}}}
```

`steps` may be empty. Only `"mention"` is accepted.

Refusals by name:
- `INVALID_EXCLUDE_KINDS`: not a non-empty list of distinct strings;
- `EXCLUDE_KIND_UNSUPPORTED`: any kind other than `"mention"`;
- `INVALID_CONDITIONS`: relaxations without a conditioned step;
- every refusal of 1.2.

`execution_store` and `store_conditions_relative` refuse 1.3 (`INVALID_CONDITIONS`), as before.

**What it means** (`EXCLUDE_RULE`, `exclude_kinds_v1`). A 1.3 request is answered as the same request as profile 1.2 would be on the snapshot with every letter mention removed. The mention's concepts, evidence, series rows and time variables go with it. The patients, coverage periods, excluded records, closure and labels are unchanged.
- *Every step kind* binds, ranks, counts and reads kept events only. This covers `any`, first and last (with D30's order rule and D35's split), Nth and counts (already coded only since D32), value tags and rises (a left-out event's series row is neither the reading nor in a baseline).
- *Shared variables*: a mention's variables leave with it. A coded event whose time a mention narrowed keeps its own recorded range.
- *Coverage*: a step is recorded by the sources holding a kept event of its concepts. For a value tag, that means a series row of a kept event in its unit. The synthetic letter sources hold only mentions, so they never cover a coded-only step.
- *D18*: a mention left out by request is not an excluded record. It never makes a result not comparable, unresolved or incomplete. Excluded records act as before; they carry no kind, so they are kept under any `exclude_kinds` (sound, conservative).
- *Candidates*: the filter's survivors are refined to patients with kept events for every step (N′ for derived steps), so `candidates` and `FILTERED` are those of the snapshot without mentions. The output's `plan` still counts postings over every record.
- *Pruning*: the posting summaries include mentions, so they bound the kept events. The argument of `_impossible` holds unchanged; pruning is only weaker, never different.
- *Output*: `excluded_kinds: {kinds, rule}`. The context binds the module's and the relative module's digests and the rule's digest.

**Verification** (decision log, D39):
- the independent reference (`patterns/coded_only_cases.py`): the existing reference on the ingest with mentions removed;
- two small-snapshot generators checked against every choice of the kept events' times, and five planted defects;
- the snapshot differential, and the store against itself on the snapshot built without mentions;
- `patterns/test_coded_only.py`;
- parity trajectories under "coded only";
- the usefulness test (`demos/mockups/coded_usefulness.cjs`).

The latency of 1.3 requests at scale is not measured: the paired benchmark carries none.

**In short** (decision log, D39):
- 40,000 small cases (two generators): 0 violations and 0 reference mismatches; five planted defects caught.
- 420 snapshot requests (18,000 results): 0 mismatches, the same at 2 workers, at `decided` and with pruning off; the store equals itself on the snapshot without mentions.
- *Usefulness* (`verification/d39-coded-usefulness-report.json`, seeds 1001 to 1030): Sequence, Tree and Graph without their gene step, and Blank, 0 unresolved. Event frequency 23 of 278 candidates unresolved, in 11 of 16 child types, all from D32's count: the bar (30% of types) is missed.
- *Latency* (`verification/d39-paired-verdict.json`, frozen as historical in D41): requests without 1.3 take main's path; 14-worker paired p95 ratios 1.016, 0.999, 1.012, 1.051 (one pair over 1.05, with identical code on both sides), p95 9.20 s, measured with the benchmark's old drawn search budgets. At the engine's default budget (D41) the current figure is 9.30 s (Matching cost).

## Gene steps under coded only: the joint profile (D42)

**Status.** Built, sound on every check, and every rule met (decision log, D42). D42 left `STORE_GENE_CODED_ONLY` and `STORE_CODED_ONLY` false (the coordinator's instruction). D45 found both ready to turn on together, and since D49 both are on (the owner's decision), so the page writes the joint profile for a gene step under "Coded records only" by default. No build loads the modules involved.

**The request.** Profile `execution-store-conditions-gene-coded-1.0`: the gene profile (D38) plus a required `exclude_kinds` (only `"mention"`), with at least one gene step (`GENE_STEP_REQUIRED`; a coded-only request without one is 1.3). A snapshot whose `gene_report_kinds` lists a kind the request leaves out is refused (`GENE_REPORT_KIND_EXCLUDED`).

**The semantics** (`gene_exclude_kinds_v1`). The request is answered as the gene-1.0 request would be on the snapshot without the left-out events. Gene steps read only the label's kinds, which may not be left out, so they are D38's unchanged; every other step is D39's (kept events only; recorded only by sources holding a kept event). Undetermined classifications stay excluded records of the gene step (D18); a left-out mention is not an excluded record. The output adds `excluded_kinds`; the context binds the coded module and the joint rule.

**How.** [`patterns/store_conditions_gene.py`](../patterns/store_conditions_gene.py) answers it with its own `match`, which calls D39's hooks in [`patterns/store_conditions_coded.py`](../patterns/store_conditions_coded.py) with `request.exclude` (empty for gene-1.0): `derived_inputs` (a derived chunk's loads), `refined` (the candidate refinement; `_refine` knows gene tags) and `_comparability` (one copy for 1.3, gene-1.0 and the joint profile; with no kinds, the store's own tables; with `recorders`, a gene tag's sources). The gene module's own copy of `_comparability` is gone. Existing profiles answer byte for byte as before, except the context's digests of the two edited modules (a gene-1.0 context also binds the coded module now) and so the `context_id`.

**In short** (decision log, D42):
- 40,000 small cases (two generators through the dispatcher): 0 worlds violations, with one disclosed carve-out (the match beside an `unresolved` result of a patient with an undetermined gene record, D36's follow-up on the excluded-records rule; it dropped one report in 40,000), 0 reference mismatches, and the store equals itself on the snapshot without mentions; four planted defects caught. D44, shipped in D44b, marks that match and removed the carve-out.
- 400 snapshot requests (17,200 results): 0 reference mismatches, the same at 2 workers, at `decided` and with pruning off; the store equals itself without mentions.
- *No change:* 337 parity and sweep requests and 660 usefulness requests (D36, D38, D39; seeds 1001 to 1030) answer through this tree's dispatcher as through main's (f99e4f9), 0 differences.
- *Usefulness* (`verification/d42-gene-coded-usefulness-report.json`): Tree and Graph under coded only 0 of 7 child types unresolved (0 of 122 candidates).
- *Latency* (`verification/d42-paired-verdict.json`, D41's budget policy): 14-worker paired p95 ratios 1.005, 0.997, 1.004, 1.018, p95 9.49 s; requests that are not joint only.


## Coded only by default: the readiness verdict (D45)

**Status.** Measured; ready (decision log, D45). Both constants were turned on in D49, the owner's decision on this verdict: "Coded records only" is now the trajectory page's store request (profile 1.3, or the joint profile with a gene step), and its evidence options are renamed (decision log, D49).

- *Soundness through the page's path* (`tools/d45_measure.py`): D39's and D42's small-case generators through `store_conditions.match` with the count post-pass on. 80,000 cases: 0 worlds violations, 0 reference mismatches; the post-pass moves only STEP_CONDITION_UNCERTAIN results; pruning and the snapshot without mentions agree. A planted wrong post-pass is caught.
- *Usefulness* (`verification/d45-coded-default-usefulness-report.json`, seeds 4501 to 4530): every template under "coded only" has 0 unresolved child types and 0 unresolved candidates.
- *The page* (`verification/d45-coded-default-page-report.json`): the flip changes only "coded only", into the requests the parity test pins. The option sweep answers 442 (coded) or 449 (joint) of 561 definitions, every other one refused by name.
- *Latency* (`verification/d45-coded-default-latency-verdict.json`, `tools/benchmark_coded_default.py`). Arms of requests in one tree: each coded-only request against the same request without `exclude_kinds`, control-normalised. The store's cost of leaving mentions out is 1.10 to 1.85 times at 300,000 (p95 at most 7.47 s, peak memory 7.18 GB against 3.98 GB at 14 workers) and 1.14 to 1.52 times at the page's size (p95 at most 79 ms). Most of the added time is the per-chunk query of left-out events.
- *Recommendation:* flip both constants together. Flipping `STORE_CODED_ONLY` alone needs a page message for `GENE_WITH_CODED_ONLY_UNSUPPORTED` first. *Done in D49:* both flipped together, and the message added.

## Coded only is the trajectory page's default (D49)

**Status.** Shipped (decision log, D49; the owner's decision on D45's verdict). `STORE_CODED_ONLY` and `STORE_GENE_CODED_ONLY` are `true`. Under "Coded records only" the trajectory page sends profile 1.3, or the joint profile with a gene step; the evidence options read "Coded records only", "Coded records + findings stated in clinical notes" and "Coded records + uncertain findings in clinical notes (e.g. 'possible', 'suspected')".
- *Only coded only moves* (`verification/d49-flip-census-report.json`): of 568 definitions × 3 settings, the 1,136 outside "Coded records only" are byte-identical, and the 568 under it equal the requests D45 measured. All five templates and 449 of 561 sweep definitions are answered (293 before).
- *Answers:* no store or engine file changed. The 161 requests that moved from D32's reading to 1.3 change in 75 patient results on the page's cohort, every one `none` now carrying `FILTERED` (no coded record for some step), and every coded-only request equals its request without the exclusion on a snapshot without letter mentions (294 requests, 0 of 13,440 results differ).
- *Usefulness* (`verification/d49-flip-usefulness-report.json`, seeds 4911 to 4940): 0 unresolved child types on all five templates.
- *Latency:* D45's verdict (`verification/d45-coded-default-latency-verdict.json`, re-measured under D48b) covers the requests the page now sends.

## Index periods are exact; the event that places them may not be (D46)

**A known limitation.** `match(store, query, windows)` takes each patient's window as two exact times. Every claim the store makes is sound *for the window it is given*: in the worlds checker a window is the same in every world. A caller that places a window from an event (the trajectory page's "from the first seizure, for 24 months") places it at one time, though the records may know that event only within a range: a day, a registry month, a letter's "about 3 weeks ago". The store's `exact`, `possible` and `none` are then claims about the period that starts at that time, not about every period the records allow. Nothing in the store marks the difference.
- **The trajectory page.** Since D46 the page places event bounds without the generator's truth: over its index view, records grouped by the stated rule `reconcile` (`demos/mockups/shared/core.js`: `reconcile_v1` from D46, `reconcile_v2` since D60, which pairs each stop with an order as the store does), which since D47 is the page's whole view. It sends each at the earliest time of the anchor event's most precise record.
- **The rule's medication edge cases.** A course of an order without dispensings stays open with no bound on its reach, and a stop closes the open course whatever its time. Both suit the generator's records; real data would need a bound and a stop no earlier than its course's start.
- **Measured, not removed.** The uncertainty census (D46 rule 8, `verification/d46-window-census-report.json`) re-runs every event-anchored case of the page's cohort with each anchor at the latest time its most precise record allows, and counts the answers that change: 397 of 13,824 (429 with main's truth grouping). Most go from exact to possible (107) or from possible to none (77). So about 3% of the page's event-anchored answers depend on where in its anchor's recorded range the period starts.
- **The fix for the trajectory page** (decision log, D52, D52b and D52c, not shipped, and D52d; D46's option (c)): the anchor becomes a hidden step of the query, with the period's scope written as relations from it. The next section describes it. The limitation still holds for any caller that sends exact windows, and for the page's own search (its fallback), which places the period at one time.

## The index anchor as a hidden step of the query (D52, retried as D52b, D52c and D52d)

The trajectory page no longer sends an event-placed index period as exact times. Its translator (`demos/mockups/trajectory/store_request.js`, rule `index_anchor_v1`) writes each event bound as a hidden step, `@index_start` (and `@index_end` for an end placed by another event), whose occurrence is the bound's: `first` and `last` natively, an Nth or Nth-from-last with N > 1 as D32's derived occurrence. Everything that read the window then reads that step:
- *the scope*: the query's scope becomes `any` (a query's scope binds every step, the hidden ones too), and each user step gets relations: from `START` (minimum 0: the clamp at birth, or the constant start) and from the period's start step; for `within`, to the period's end; for `after`, from the period's end;
- *eligibility*: the page's checks become relations: the period ends by the last contact (hidden step → `END`, with `END` the last contact), not before birth, and after it starts;
- *relations from `START` or `END`* read from the hidden step, their bounds and their relaxations' maxima shifted by the offset. A relation from the period's start is measured from the event plus its offset, not clamped at birth (D52, Q2); steps still fall no earlier than birth.

Each patient gets a constant base window: birth (or the constant start) to the last contact (or the constant end). The engine's worlds then place the period per world, at the time the store's own records allow for the event there, so `exact` holds for every period the records allow, and `possible` for some.

*The server's narrowing* (`demos/mockups/index_hull.py`, rule `index_hull_v1`). Before matching, the server narrows each base window to the hull of the periods the records allow: from each hidden step's candidates (kinds the request leaves out excluded), the anchor's possible range is an order statistic of the recorded start bounds (for `first`, D30's envelope), and the window becomes [max(base start, earliest + start offset), min(base end, latest + end offset)]. The decision log shows that this cannot change what a request matches (D52, design §2). Only coverage (`window_overlap_source_concepts_v1`, now judged over the hull: a source counts when it meets some possible period), D44's admission scope and pruning read the narrower window. A patient is excluded (no index period) only when no hidden step has a candidate (`INDEX_ANCHOR_NOT_RECORDED`) or no possible period ends by the last contact, after birth and after its start (`INDEX_NO_POSSIBLE_PERIOD`); the answer carries the narrowed windows and these reasons (`index`).

*Shapes the rewrite cannot write* keep D49's point window, marked `index_anchor: {mode: 'point', reason}`, and the page says that the anchor's uncertainty is not accounted for there (the store's answer holds for the window sent; D52 review, S2): "any diagnosis" or "any genetic result" as the event (`INDEX_ANCHOR_ANY_UNSUPPORTED`), a gene as the event (`INDEX_ANCHOR_GENE_UNSUPPORTED`), an Nth event over stated findings (`FREE_TEXT_COUNT_UNSUPPORTED`), a count "in the index period" (`INDEX_PERIOD_COUNT_UNSUPPORTED`), a date start (or an age below 0) with an event end (`INDEX_DATE_START_WITH_EVENT_END_UNSUPPORTED`), and "coded only" refused on request with a hidden step that would read letter mentions (`FREE_TEXT_CODED_ONLY_UNSUPPORTED`). D52 refuses nothing.

*An Nth event* ranks coded records only (D32's derived occurrence), with or without "coded only": the narrowing leaves letter mentions out of its candidates too. *A medicine's last or Nth start* is its last or Nth record (an order or a dispensing, often a refill), not a course's start, as for a step.

*The server's simplification* (D52c; `demos/mockups/index_simplify.py`, rule `index_simplify_v1`). After the narrowing, three rewrites, each giving a query with the same truth value in every world (decision log, D52c, with the arguments), make the hidden step cheaper to match:
- *c1, implied order*: a relation from a `first` hidden step to a user step that can bind only events of the hidden step's concept, with a minimum of at most 0 and no maximum, is dropped (the first such event starts no later than any);
- *c2, merge*: a user step with the hidden step's concept and occurrence (`first` or `last`), with no condition and no relaxation, stands for the hidden step, and every relation is read from it;
- *c3, existential anchor*: with one hidden step, `first`, not merged, bounded only from above (every relation on it from it to a user step or `END` with no maximum, or from `START` or `END` with a minimum that every record of its concept, the store's excluded records of it included, meets for every windowed patient), the step becomes an `any` step of its concept. Its binding and witness are dropped from the answer (it binds some record of the concept, not the first), and the page shows the hull of the periods. A `possible` claim that no binding is exact is withdrawn (note `ANCHOR_ORDER_MAY_MAKE_EXACT`) for a patient whose records could make the first event exact through different records in different worlds (shared time variables, an event with two concepts, or a step bounding the anchor whose concepts meet its family).

*Excluded records and the narrowing* (D52c review, M2): a patient the kept records alone would exclude, but who holds excluded records of a hidden step's concept, keeps its base window and is matched, so the store's own rules answer `not_comparable` (D18's excluded-records rule, or the coverage rule where no source records the concept), never `excluded`.

The answer is mapped back (`index.simplify` says what was done). The server also computes the narrowing's ranges, and the simplification's facts, for the page's template anchors when its store opens (`index_hull.PREFILL`; `prefill_s` in the status), so it reports ready only after them and no request pays them; a hosted worker does the same when it is built. A failed pre-fill is named in the status (`prefill_error`) and takes nothing down.

No store or engine file changes, and no file a build loads: the kept builds stay reusable (D34).

*History:* D52 measured this design and did not ship (decision log, D52): the rewrite was sound and explained every changed result, but missed its latency rule at 300,000 (Event frequency's p95 10.22 s against 10 s; the narrowing 8 to 13% of the median against 10%). D52b retried it with the narrowing's ranges cached per snapshot and hidden-step key (`index_hull.py`: a bounded LRU of validated keys; malformed or unknown hidden steps refused by name) and did not ship either: the cost was in matching the hidden step (Event frequency's and Blank's p95 10.83 s and 10.35 s at 300,000). A design study traced about 90% of it to the engine's envelope search on the uncertain first event and to a cycle through the hidden step; D52c retried with the simplification above and the cache filled at the server's start: rule 6 held with margin (at 300,000 Event frequency's p95 7.27 s and Blank's 8.39 s), but one ruled identity check missed as written (20 answers the merge alone made more decided, outside the class text), so it landed as a record. D52d retried it with that class text corrected, on fresh seeds, and every rule held: **shipped** (at 300,000 Event frequency's p95 7.82 s and Blank's 8.46 s). Measurement: decision log, D52d.

## Partial matches (D61)

*A request's answer can say how much of the pattern a patient matches.* A match request carries an optional `partial: true` (a boolean, else `400 PARTIAL_MUST_BE_BOOLEAN`). With it, the served answer (`demos/mockups/store_trajectory.py`, logic in `patterns/store_partial.py`, rule `induced_subpattern_v1`) adds a `partial` block to every **examined** patient: a `none` or `not_comparable` result with an index window, in a request with at least two counted steps. Nothing else changes: the results, counts, `context_id` and `index` block are byte-equal with and without the flag (rule 1 of D61), and `elapsed_ms` is the main match only (`partial_ms` is the partial alone).

- *The partial is an induced sub-pattern.* The counted steps are the user's steps minus the anchor-identical ones (a user step equal to a hidden step: the same concept and `first` or `last`, no condition, no relaxation naming it); the fixed steps are the hidden steps and the anchor-identical ones. For a set of counted steps the store is asked a sub-request: those steps plus the fixed ones, every relation whose two ends are among them or `START` or `END`, each step's conditions whole, no relaxation, budget 0, the request's search budget. The largest set found, `k` of `n`, is the patient's part. `part` is the class iff k is at least 1; `nothing` when every single step is absent; `nothing (not comparable)` when a coverage or admission rule makes a single `not_comparable`; `undecided` otherwise.
- *The lattice runs level by level.* Level 1 asks each counted step alone; a set is asked only when every subset below it is found or undecided (undecided is carried, so a found-only lattice would skip sets the engine could decide). `complete` is true when every set of size k + 1 has an absent subset (the empty set too, when the period itself is absent) and the lattice did not stop. The set of all counted steps is never asked: the main answer answers it, and a main `none` rules it out, complete or not (decision log, D61, choice 1).
- *Per patient:* `k`, `n`, `complete`, `class`, `anchor`, `steps` (each `found`, `absent`, `undecided`, `not_comparable` or `not_asked`), `not_comparable` (the reasons and step lists), `largest` (its steps, certainty, binding, witness), `relations` (`holds` for a relation inside the largest set, `unrelated` for a pair without one) and `period` (`found`, `absent`, `not_comparable` or `undecided`: the fixed steps alone).
- *Per request:* `partial_counts` (part, nothing, nothing_not_comparable, undecided, stopped), `partial_steps`, `partial_requests`, `partial_ms`, and the per-step counts: `step_counts` (patients in the period with that step alone, its own conditions: the full match's found patients plus the level-1 found ones), `step_counts_undecided`, `step_counts_complete`, and `anchor_counts` for the anchor-identical steps.
- *Time.* The deadline is counted from the start of the served call (`DEADLINE_S` 1.5 s since D61b, 1.2 s before; `MAX_REQUESTS` 31): a sub-request starts only when the clock plus the longest so far is under it. That guard is not a bound: a sub-request can be several times the longest before it, and the first has no estimate, so the hosted worker's kill (`HOSTED_MATCH_TIME_LIMIT`, 2.0 s, its clock running from the request line written to the worker to the first byte of the answer) must leave a reserve of `PARTIAL_RESERVE_S` (0.5 s) beyond the deadline; a test holds it. 1.5 s is the ceiling for a 2.0 s kill. Since D61c each sub-request is cheaper, not the deadline larger: on the development Mac, Graph's `partial_ms` at the hosted search budget went from 209-212 ms to 92-102 ms (ratio 0.46; its main match from 65-66 to 32-36 ms, Sequence's and Tree's partials 0.47 and 0.46 of before), and a replay of Graph's measured sub-requests through the guard, scaled to the cluster (about 6 to 7 times the Mac, from the stops ids3 showed at 1.5 s: after 5-8 of its 10 sub-requests), completes all 10 with about 1.15 to 1.5 times margin. The ruled measurement is `d61_measure speed_c` (decision log, D61c). A `PTM_MATCH_TIME_LIMIT` under 2.0 (anywhere in (0, 30] is accepted) makes a hosted partial killable (`503 MATCH_TIME_LIMIT`, the main answer lost with it), since the deadline does not follow the limit. Deriving it from the limit was a recorded follow-up (D61b); it was not done, because it changes served code for a configuration no deployment uses. Instead a test (`test_server_access.DeadlineReserveTests.test_every_deployed_match_time_limit_leaves_the_reserve`) parses every `PTM_MATCH_TIME_LIMIT` in the repository's deployment configmaps with the server's own parser and fails unless it leaves `PARTIAL_RESERVE_S` beyond `DEADLINE_S`, so a lowered limit is caught before it reaches a cluster. A stopped partial is marked (`partial_stopped`, `partial_stopped_level`, the patients `stopped`), is never `complete`, and leaves steps `not_asked`; the stop is sticky. A sub-request the store refuses fails the whole partial request with a `PARTIAL_`-prefixed code (the plain request was answered, so the page keeps its main answer).
- *Measured:* decision log, D61. The evaluator (`tools/d61_measure.py`) asks every sub-request itself and never reads `store_partial`.
- *The served store holds its snapshot in memory (D61c).* The served store (`demos/mockups/store_trajectory.py`, `STORE_MEMORY`) copies each of its snapshot's ten views over the Parquet files into an in-memory table of the same name, once at the start: after the snapshot's checks (the rule labels, the dataset id, the patients) and before the description of the events and the pre-fill, so every statement after them reads the copy and none rescans the files (each of Graph's sub-requests made about 26 statements, each a fixed cost over the Parquet files). A snapshot of more than `MEMORY_MAX_ROWS` (120,000) rows in total is not copied and is served from its views (`status.memory_skipped`: `STORE_TOO_LARGE`; the page cohort holds 29,685 rows), which keeps a larger cohort within a hosted worker's address-space limit. `status.memory_tables` is the number of tables copied (10, or 0 when the copy is off or skipped) and `memory_s` the copy's time. Each hosted worker makes its own copy in its own start (about 8 MiB of DuckDB memory on the page cohort); the MIMIC store never goes through this start. The answers do not depend on the copy's row order: a test answers the page's nine templates with `partial: true` from the views, from the copy and from a copy made in shuffled order, identically (`result_sha256` and `partial_digest`), and a copy that loses one row of `events` answers otherwise. A copy that fails closes the store's connection and fails the start (`STORE_BUILD_FAILED`).
- *A removed snapshot still fails closed (D61c).* Before D61c every statement read the snapshot's files, so a hosted worker whose snapshot was removed under it could not answer: it answers `internal`, is killed, and no new worker starts (`STORE_CLOSED`, D50c). A copied store would keep answering from memory, so each match first reads the snapshot's `manifest.json` (a `stat`, inside the store's lock, before the first statement). A removed snapshot raises an uncoded `FileNotFoundError` there, in process as in a worker, and D50c's behaviour holds unchanged (`test_server_access.WorkerOpensTheServersSnapshotTests.test_a_removed_snapshot_fails_closed`). *Correction:* `demos/mockups/match_worker.py`'s docstring (lines 28-33) still says that the store "reads the snapshot through views over its Parquet files". Since D61c it reads the in-memory copy, and the fail-closed behaviour that docstring describes comes from the `stat` guard. The docstring is left as it is, since editing the file would stale 25 bound reports.

## Step alternatives (W4, Option W)

*A step's concept may be a list of 2 to 64 alternatives* (API 1.1.0; `docs/trajectory-graph-profile.md` for the engine):
an event carrying any of them, through the closure, is a candidate for the step, and `first` and `last` are taken over the
union. The store never sends the engine a list. It tags at load time:

- *Compiled in every request.* Each `Request` constructor (`execution_store`, `store_conditions_relative`, the coded
  module's branch without conditioned steps and the gene module's gene-only branch) copies the query through
  `compiled_copy`, which replaces each list by one synthetic name (`trajectory_graph.alternatives_name`, `any-of:` and a
  digest of the sorted list) and sets `request.alternatives` ({name: sorted alternatives}, empty without lists). A request
  without conditions builds no `Request`: `engine_query` compiles it in place. `_step_concepts` reads a name as its
  alternatives, so `load`, `base`, the candidate filter, coverage and the excluded-records rule take the union unchanged.
- *Loaded with the name.* `_load_events` loads the alternatives and, at the end of both its branches (after the value
  tags' filter), adds the name to every event that carries one. Every derived pass (Nth, counts, rises, gene steps, the
  coupling checks and the counts post-pass) reads the loaded events' concept lists, so each sees the name.
- *Pruned by the union.* A name has no posting. Both `_prune`s (the store's and the gene module's) give it, per patient,
  the least earliest start, the greatest latest start and the greatest latest end of its alternatives' summaries (none
  when any is unbounded), which bounds every event carrying the name (`union_summaries`).
- *Refused by name.* `ALTERNATIVES_WITH_CONDITION`: the step has a condition entry (a value, an Nth occurrence, a count, a
  rise or fall, or a gene), or an alternative is a gene concept. `RESERVED_CONCEPT_PREFIX`: in a request with a list, a
  concept beginning `any-of:`, checked by `store_conditions.match` on the request as sent, before routing, so every route
  refuses it. The served path adds `INDEX_ALTERNATIVES_UNSUPPORTED` for a hidden step (`index_hull.hidden_steps`) and,
  hosted, `TOO_MANY_ALTERNATIVES` (8 per step, 16 per request).
- *Unchanged without lists.* Every branch is gated on the request having a list: `compiled_copy` is then exactly the deep
  copy it replaced, the map is empty and the loader and both prunes return what they did. The names are in no table, so a
  snapshot's identity does not depend on them. `context_id` digests the request as sent, so the order of a list changes
  `context_id` and nothing else.
- *Tested:* `patterns/test_store_alternatives.py`, on the cohort built by the gene wrapper: an AST scan pins every load,
  prune and concept-listing call and checks each passes the map; every route's `Request`; no prepared query holds a list;
  1 and 2 workers, and pruning on and off, answer alike on every route; a list of a concept and one below it answers as
  the concept alone; order changes no result; the refusals.

## Absences (W6)

*A relation of kind `absent` says that no record of its concept X lies inside the open period between its two ends* (API
1.3.0; `docs/trajectory-graph-profile.md`, "Absences (W6)", for the meaning and the engine). The store answers it over the
records it holds, so it speaks of what was recorded, never of what happened. Every branch below is gated on the request
reading an absence (`trajectory_graph.absences(query)` non-empty, the one gate predicate): a request without one takes
none of it, and its answer is byte-identical to before W6.

- *Loaded beside the steps.* `load_concepts(query, per_step, alternatives)` gives each loader a map with the absences'
  concepts under one extra key (`ABSENT_LOAD`): `_load_events` (and the value request's `_load_tagged`) loads every event
  carrying one through the closure, with its own times and end, not filtered by the window (a course from before the
  window can overlap a period that starts at `START`). The records of X never enter `per_step`, so the candidate filter,
  time pruning and coverage are unchanged: an absence only removes bindings. A list compiles to its `any-of:` name
  (`compile_alternatives`) and is tagged at load like a step's; no `with-end:` name is made for X. Under coded only a
  letter mention is left out with every other left-out event, so it is not a record of X.
- *Refused by name.* `ABSENCE_ON_CONDITIONED_STEP` (`refuse_absences`, beside `refuse_end_points` in every `Request`): an
  absence's endpoint step carries a condition entry. Other steps may carry any (Option F). `RESERVED_CONCEPT_PREFIX`
  reaches an absence's concept as a step's. The served path adds `INDEX_WINDOW_ABSENCE_UNSUPPORTED` (`check_request`, `by:
  server`; `index_simplify.simplify` refuses it too for a caller that bypasses the server): under an index block an absence
  cannot start or end at `START` or `END`. Hosted, `TOO_MANY_ABSENCES` above 2 (the engine's own cap is 8), and an
  absence's list counts toward `TOO_MANY_ALTERNATIVES`.
- *Index blocks.* An absence may name a hidden step. Before the rewrites, the absences an `after` of the request forces
  empty are dropped (an identity, the engine's own drop), so c1's removal of that `after` cannot hide it; c1 drops only
  `after` relations, c2 merges nothing an absence would join to itself, and c3 does not fire when an absence touches the
  hidden step.
- *The excluded-records rule for absences* (`apply_absence_rules`, after `apply_exclusions`; `exclusion_rule`
  `excluded_records_scope_v3` for a request with an absence, `excluded_records_scope_v2` without). For each result with a
  binding, or a match beside an `unresolved` status, and each absence the engine keeps after its compile-time drops, the
  period hull is [lo(f), hi(t)]: an anchor's value is the window's, a step's start or end its bound event's bounds (an
  ongoing end has no upper bound). An excluded record in X's closure breaks the absence, possibly, when the hull is not
  empty and
  - its own concept can be a course (`course_capable`: some event of a medicine kind, `medication_exposure` or
    `dispensing`, or some event with an end, carries the concept through the closure, or no event carries it at all, so
    its kind is unknown and read as open-ended): its least start is before hi(t), since its end is unknown;
  - otherwise: its start range meets the open hull (start_lo < hi(t) and start_hi > lo(f)).

  | Result before the rule | After, when some absence is broken |
  |---|---|
  | `exact` or `possible` | `unresolved`, reason `ABSENCE_EXCLUDED_RECORDS`, `excluded_absences`, and `absence_match`: `{certainty, binding, witness?, method, note, excluded_steps?}` |
  | `relaxed` | `unresolved`, reason `ABSENCE_EXCLUDED_RECORDS`, `excluded_absences`, and `relaxed_match` |
  | `unresolved` (any reason) | its reason kept; `excluded_absences` added; its match beside gains the note |
  | `none`, `not_comparable`, `excluded` | unchanged |

  The match's note gains `EXCLUDED_RECORDS_MAY_BREAK_ABSENCE`, after any it had; a step rule's
  `EXCLUDED_RECORDS_MAY_MAKE_EXACT` and `excluded_steps` travel onto the match.
- *The flag* (the owner's ruling). An absence whose non-empty hull no coverage period of a source recording X meets (`lo <=
  hi(t)` and `hi >= lo(f)`, the coverage rule's test) is listed in the result's `absence_unobserved`: "no source recording
  X observed this period". The status is unchanged. The recording sources are the route's own: `source_concepts`, or under
  coded only the sources of kept events (`store_conditions_coded._sources`).
- *Derived steps* (Option F). A request with an Nth or count step on a step no absence names loads the records of X on
  every derived route as on the plain one: `_derived_chunk` (the store's, the relative module's) and the coded module's
  `derived_inputs` (both branches; the gene module shares it) read `load_concepts(request.query, request.load, ...)`.
  `_coupled_match`, which bypasses `match_prepared` for a coupled Nth step (D32), takes the engine's per-patient drop of
  absences whose X has no record (`trajectory_graph.live_prepared`) as `match_prepared` does. The count post-pass
  (`store_conditions_counts`) compares an answer with its two-pass result without the absence marks (`unmarked` takes
  off `excluded_absences`, `absence_unobserved` and the note) and re-applies the rule and the flag to the refined results
  after D18, with the route's recording sources.
  *Coupling* (w6-tool's S4, case w6-dev-S4a). An Nth step whose counted events include a record of an absence's X is
  coupled (`_coupled_steps`), and so is a count step with copies whose counted records include one (`_coupled_counts`):
  the step's envelope point, or a copy, stands for one of those records, but the engine's model holds it apart from the
  records the absence reads, so its `possible` may hold in no world (the point inside the period, the record it stands
  for placed outside). Such a `possible` is undecided as for any coupled step; `exact` and `none` stay sound (D32's
  argument: every world maps into the model with the point at the true time, and the absence reads the same records).
  A request without an absence couples nothing new. Switch `_ABSENT_COUPLES_DERIVED`; the plant
  `derived_absence_uncoupled` (in `execution_store.DEFECTS`) leaves such a step uncoupled. It is a unit-test plant,
  caught by the crafted cases in `test_store_absences.py` (S4's draws seldom reach the shape).
- *Not on these routes:* the store reference (`execution_store_reference`, `prepared_reference`) and the SULO route refuse
  a request with an absence (`ABSENCE_UNSUPPORTED`): each hands the query to the engine, so its answer would not be
  independent. W6's references are `trajectory_graph_reference` and `trajectory_graph_worlds`.
- *Tested:* `patterns/test_store_absences.py`, on a crafted store: the store's answer equals the engine's on every record,
  stated and coded; each shape of the rule, the open-ended course, the flag, the header, the refusals, the index rules and
  the hosted caps; the derived routes, the coupled match's drop, the derived steps' coupling and the count post-pass's
  marks; a request without an absence takes none of the W6 paths; each planted defect moves an answer.

## Documented absences (W17)

*A step with `polarity: "absent"` binds only negative records: statements, written at a known time, that its concept was
absent* (API 1.4.0; `docs/trajectory-graph-profile.md`, "Documented absences (W17)", for the meaning and the engine). The
store holds no negative record, and this section changes nothing in it: `execution_store.py`, the converter, the build,
the snapshot's files and identity, and every answer to a request without a negative step are byte for byte as before
W17. Every branch below is gated on the request holding a negative step (`trajectory_graph.negative_steps(query)`
non-empty, the one gate predicate).

- *The sidecar* (`patterns/store_negatives.py`). A sibling directory of the snapshot, `<snapshot>.negatives/`, never inside
  it, so `file_digests` and the snapshot id never see it. It holds `negatives.parquet` (patient_idx, negative_id, source,
  kind, concept, start_lo, start_hi, evidence) and `manifest.json` (the rule `documented_v1`, the snapshot id, the
  cohort's sha256, the module's sha256, the Parquet file's sha256, the patient set's sha256, the row count); its identity,
  `negatives_id`, is the manifest's sha256. Rows:
  - (L) a letter's mention with assertion `absent` and experiencer `patient`, of a concept that is not a gene, in a note
    that is performed and not superseded (the converter's two tests, written again), a point within the note's own
    `occurred` range; read from the cohort file;
  - (G) for each coded genetic result, each report classified no relevant variant, benign or likely benign
    (`store_conditions_gene.NEGATIVE`, imported) before the record's first finding or unclassified report, a point at the
    report's `recorded_at`; read from the snapshot's `gene_reports`.
- *Built or opened* (`store_trajectory._build`). The process that built the snapshot (its path under its own scratch)
  builds the sidecar after it; any other process, a `match_worker` child included, only opens it, and never builds. On
  open the manifest's snapshot id and the Parquet digest must be the snapshot's (`NEGATIVES_SNAPSHOT_MISMATCH`), the
  sidecar must exist (`NEGATIVES_NOT_BUILT`), and the cohort's sha256 and patient set must be the served cohort's
  (`NEGATIVES_SNAPSHOT_MISMATCH`, `NEGATIVES_NOT_THE_SERVED_COHORT`). `/api/store/status` reports `negatives_id`. The rows
  are read once per snapshot into a dict keyed by patient and concept.
- *Routing.* The dispatcher (`store_conditions.match`, `candidates`, `match_context`) sends a request with a negative step to
  `store_negatives`, for the plain profile and profile 1.3 (coded only) without step entries. A condition entry on the
  negative step is `NEGATIVE_STEP_CONDITIONED`; any other step condition entry, or another profile,
  `NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED`. A direct `execution_store.match`, the store reference, the prepared
  reference and the SULO route refuse a negative step (`NEGATIVE_STEP_UNSUPPORTED`): the engine accepts one only inside
  `trajectory_graph.negatives_loaded()`, which only `store_negatives` and `api.match_events` enter. The served path adds
  `INDEX_WINDOW_NEGATIVE_UNSUPPORTED` (`check_request`, before `index_hull.narrow`, `by: server`; `index_simplify.simplify`
  refuses it too): the index rewrites read only the main postings.
- *Candidates and loading.* A positive step's patients come from the postings (`es._candidates`, unedited), a negative
  step's from the sidecar through the downward closure (a step on C binds rows of C or of an ancestor of C), intersected.
  No time pruning: the posting summaries hold no negative record. The store's loader loads the positive steps' events;
  each candidate's negative rows of the requested concepts are added as point events listing the `documented-absent:`
  names of the negative steps they can bind. Under coded only, rows of a left-out kind (letter negatives under
  `["mention"]`) are left out; gene negatives stay. Matching runs in this process (a `workers` argument is ignored).
- *Coverage* (the rule `window_overlap_source_concepts_v1`, its text unchanged). A negative step's recording sources are
  the sources holding a negative row that can bind it, after left-out kinds: a `none` stands only where such a source's
  coverage meets the window; otherwise `not_comparable`, `NO_SOURCE_COVERAGE`, or `NO_SOURCE_RECORDS_CONCEPT` when no
  source documents absences of the concept. Positive steps keep the store's rule.
- *Excluded records.* The store's rule (`excluded_records_scope_v2`) for positive steps. It is never applied to a negative
  step, except that an undetermined genetic record of the step's gene is an excluded record of a negative gene step, as of
  a positive one (D38), with the whole rule.
- *Binding description.* `store_trajectory._binding` describes a negative id from the sidecar (`polarity: "absent"`, kind,
  concept, the letter span or the report, its time).
- *Context.* The store's, plus `negatives_id`, `negatives_rule` and the module's artifact digest, on this path only.
- *Limits.* The sidecar is verified on its first open in a process and cached; a later change on disk is not seen (the
  served image is read-only). A genetic result coded at a group concept would, through the downward closure, document
  absent every member gene below it; no current data codes a gene at a group concept.
- *Tested:* `patterns/test_trajectory_graph.py` (`DocumentedAbsenceTests`, the engine, the reference and the worlds
  checker); `demos/mockups/test_negatives_store.py` (the sidecar beside the snapshot, a child that opens and never builds,
  the routing, the refusals, coverage, gene negatives, the letter filter against the converter); a request without a
  negative step takes none of these paths.

## Match output

`match(store, query, windows)` returns, beside the per-patient results, the counts and the filter plan:
- `verified`: the verification level the store was opened with: `'files'`, `'content'` or `false`.
- `coverage_rule`: `window_overlap_source_concepts_v1`, and `exclusion_rule`: `excluded_records_scope_v2` (v1 before D44b;
  `excluded_records_scope_v3` for a request with an absence, W6).
- `labels`: the manifest's labels, so a result read alone says what its concepts are.
- `context`, with:
  - the `snapshot_id`;
  - the sha256 of the canonical query and of the windows;
  - the sha256 of the engine artifacts `patterns/execution_store.py`, `patterns/trajectory_graph.py` and `patterns/temporal_stn.py`;
  - the coverage and exclusion rules;
  - the verification level;
  - `files_digest`, the sha256 of the manifest's `files` map;
  - the labels.
- `context_id`: the sha256 of that context. It is the key under which a result can be cached or audited, as engine design §4.5 asks.

`match(store, query, windows, detail='full', chunk=2000)`:
- `detail='full'` (the default) lists every patient in `results`, in patient order, exactly as before the chunked matcher (D21).
- `detail='decided'` lists only the patients the engine ran on (every candidate that has a window) and those whose status comparability or exclusion changed from `none`, in patient order. It adds `detail: 'decided'` and `implicit: {FILTERED: n, NO_INDEX_WINDOW: m}`, the numbers of patients left out, by the result `full` would show for them (`none` with reason `FILTERED`; `excluded`). `counts` and every other field equal the `full` output's, and each listed result equals its `full` counterpart. Use it when the caller needs the decided patients and the counts, not 300,000 identical `FILTERED` dicts.
- `chunk` is the number of candidates loaded and matched at a time; it changes no result.

## Determinism

- Building with one thread and with four threads gives the same `snapshot_id` and table digests.
- Rebuilding from a shuffled ingest (patients and the events within them) gives the same identifier and leaves the existing directory untouched.
- Streaming the converter's iterator gives the same identifier as building its whole document.
- Fetch batch sizes of 1, 7 and 10,000 rows, and DuckDB memory limits of 256 MB and 4 GB, give the same identifier.
- Parquet and ndjson staging, and 1, 7 or 10,000 rows per Parquet staging file, give the same identifier (D26).
- Non-ASCII identifiers and concepts (precomposed and combining accents, an astral character, capitals), nulls in evidence and an ongoing end, built with four threads and batches of 3 rows, give the reference's input digest and every table digest.
- The patient index comes from sorted identifiers, and buckets come from a hash.

The reference rebuilds every table in pure Python from the ingest, with no code shared with the store, and computes the input digest and every table and bucket digest again from the specification, the record columns, `event_evidence` and the postings' latest end included (D26). It must equal the store row for row, table digest by table digest and bucket digest by bucket digest, and on the input digest, on the synthetic cohort, on a hand-built fixture and on the MIMIC fixture. The fixture has:
- a diamond in the closure;
- an event with two direct concepts;
- a closed and an ongoing exposure;
- a patient with no events;
- partial and missing coverage;
- a concept no source records;
- non-ASCII evidence;
- an empty partitioned table.

## Timings

These are on one laptop core, CPython 3.12 and DuckDB 2.0.0:

| Step | Time |
|---|---|
| Generating and converting the cohort | 0.3 s |
| Building the snapshot (48 patients, 8,365 events), content check included | 0.4 s |
| Differential test (300 queries, store path and exhaustive path) | about 19 s |
| Whole suite (35 tests) | about 85 s |

## Scaling

`tools/benchmark_execution_store.py` measures how the store and matching scale with cohort size. The report is `verification/execution-store-scaling-report.json`. It binds by digest the benchmark, `execution_store.py`, `execution_store_reference.py`, `synthetic_ingest.py`, `trajectory_graph.py`, `temporal_stn.py`, the manifest schema, `generate.py` and `test_execution_store.py` (the source of the query set). It is evidence for D19, D20 and D23 and for the deferred decision on a Rust engine (D7), from one machine and synthetic data. The 1.0 figures below come from the 1.0 report as regenerated with the fixed generator (#128), on the same machine and cohorts; the "before D23" figures come from the report as committed at main fdd6e97.

```sh
python tools/benchmark_execution_store.py --sizes 1000,10000,100000,300000,1000000 \
    --memory-limit 4GB --budget-seconds 14400 --keep --work-dir /tmp/store-1m-scaling
```

The report covers 1,000 to 1,000,000 patients, all built with the per-bucket derive (D23), the 2.1 schema and ranged content digests (D24) and the fixed generator, in one run of 9,212 s (2 h 34 min; `--work-dir /tmp/store-sv-scaling`). `--keep` kept the snapshots for the matcher comparison. "Before D24" figures are the report as committed at main 0a18b9a.

**Regenerated for D25** (`--work-dir /tmp/store-d25-scaling`, 9,047 s). The build path is unchanged except for the ingest's normal form, which leaves these cohorts as they are: every size's Parquet files have the same sha256 as the D24 run's, and so do the content digests and the input digests; only the snapshot identifiers changed, through the builder's digest. Build, verification and open figures reproduced the D24 run's within about 1% (build 1,493 s against 1,482 s at 300,000 and 4,958 against 4,968 s at 1,000,000; build peaks 8.08 and 8.14 GiB; content verification 251 and 818 s at 2.60 and 2.51 GiB), so the build rows below are left as the D24 run's. The query rows are the D25 run's: time pruning (D25) in `match()`, with the same status mix and candidate counts at every size and 5,000 results equal to exhaustive matching at 1,000.

**Regenerated for D26** (store 3.0 with typed staging; `--work-dir /tmp/store-d26-scaling`, 10,580 s). The cohorts are the same, but the snapshots are a different format: `events` holds the record fields instead of the evidence, `event_evidence` holds the evidence, the postings hold `max_end_hi`, and the staging is Parquet. Query results are unchanged: the status mix and every query's candidate count equal the D25 run's at every size, and 5,000 results equal exhaustive matching at 1,000. The build, verification and snapshot figures changed, as below; the larger table under Results is the D24 and D25 runs' (store 2.1, ndjson staging), kept for the history it records.

**Regenerated for D27** (store 3.1; `--work-dir /tmp/store-d27-scaling`, 10,627 s). The synthetic cohorts carry no series, so 3.1 adds an empty `series` table and otherwise builds the same snapshots:
- *Unchanged.* At every size, every table's row count, the snapshot's bytes to within 0.03%, every query's candidate count, the status mix and the content rows verified (538,208,758 at 1,000,000) equal the D26 run's. 5,000 results equal exhaustive matching at 1,000.
- *Within run-to-run spread.* Build time is 5,898 against 5,854 s at 1,000,000 (+0.75%) and 1,758 against 1,746 s at 300,000. The build peak is 8.27 against 8.24 GiB at 1,000,000 and 8.01 GiB at 300,000. Staged bytes are 13.09 GB at 1,000,000. Content verification takes 1,013 s at 1,000,000 with a 1.72 GiB peak, and the warm file check 1.85 s. Single-process `match()` has p50 7.61 s and maximum 244.8 s at 1,000,000 (D26: 7.56 s, 244.1 s).
- *Not changed by the character cap.* The evidence stage's new character cap does not bind on these cohorts: their evidence is a few hundred characters an event.

**Regenerated for D30** (`--work-dir /tmp/store-d30/scaling`; 9,291 s, and again after the review, 9,216 s). D30 changed the synthetic converter's letter mentions (from birth to the letter) and the engine's `first` and `last` (decision log, D30). Every table's row count and every query's candidate count equal D28's at every size; `events` and `concept_postings` change in content (mention starts). Builds take the same time (5,182 s at 1,000,000, peak 8.23 GiB). The status mixes changed, partly because the seeded queries are shaped around event times and so changed too: at 1,000,000, exact 4,600 → 3,900, possible 68,700 → 147,100, relaxed 342,300 → 3,400, none 7,756,900 → 7,996,100, not comparable 1,323,400 → 1,345,400. Single-process `match()` at 1,000,000 has p50 11.72 s (D28: 7.72 s). Each size now also records its incomplete `none` results by note (`incomplete_none_by_note`); at 1,000,000, 310,600 carry `RELAXATION_ORDER_UNCERTAIN`, a relaxed search the order rule left undecided, and they account for most of the drop in `relaxed`. The run after the review of D30 (9,216 s) has the same tables, counts and status mixes.

**Regenerated for D31, second attempt** (`--work-dir /tmp/d31b/scaling2`; 9,131 s). The first run of this regeneration (9,203 s) had a 1,000,000-patient build peak of 8.61 GiB, at the Parquet write, above the D23 bound as it then stood (5% over the 300,000 peak of 8.02 GiB), with the builder unchanged since D30 (8.23 GiB there); it was run again once, and the committed run's peak is 8.28 GiB, with the same snapshots and status mixes. Run-to-run spread of that peak is therefore at least 4%, so the owner widened the bound to **10%** (the 1,000,000 build peak at most 1.10 × the 300,000 one, `tools/test_benchmark_execution_store.py`): it still catches memory that grows with patient count, which is what it is for. Both runs are within it. The engine's one envelope search for coupled `first` and `last` steps (decision log, D31) and the store's D18 fix. Snapshot identifiers changed with the builder's digest; every table's row count and every query's candidate count equal D30's. Status mixes change only at 1,000 and 10,000: `unresolved` 398 → 38 and 4,222 → 375, mostly to `none`. At 100,000 and above the statuses are unchanged, and the incomplete `none` results fall from 31,060, 93,180 and 310,600 (`RELAXATION_ORDER_UNCERTAIN`) to 6,060, 18,180 and 60,600 (`RELAXATION_SEARCH_STOPPED`). Single-process `match()` at 1,000,000 has p50 11.76 s (D30: 11.72 s).

**Build provenance and reuse (D34).** The report binds its build phase by a *runtime record* of what the builds loaded and read, apart from its query phase:
- *The build runs in its own process.* `tools/scaling_build_worker.py` holds the build phase: cohort construction, the build worker, and the code that runs and measures a build (`run_phase`, `current_rss`, `limit_bytes`, `build_size`). The benchmark starts it for each size in a fixed way (`build_command`):
  - Python's isolated mode without `site` (`-I -S`): no environment variables, user site, script directory, `.pth` file or `sitecustomize`; the libraries' directories are passed explicitly;
  - bytecode compiled afresh into an empty cache outside the repository (`-X pycache_prefix`), so no stale or unchecked `.pyc` in the repository's `__pycache__` runs in place of its source;
  - a fixed minimal environment: `PATH`, `TZ=UTC`, the C locale, one thread for libraries that read a thread count, and `TMPDIR` and `HOME` in a fresh directory.

  The build process refuses to run if it was not started so.
- *It loads no matching code.* The engine is split (D34): validation, `patient_times`, `Times` and the network it solves live in `patterns/trajectory_times.py`, which `trajectory_graph` imports back (the same objects, the same results). The store reaches matching code through a proxy that imports `trajectory_graph` on first use and then becomes the module. So a build loads only the store, the converter, the decimal rule, `trajectory_times`, the resource locator, the recorder and the build script. The record refuses a build that loads matching code.
- *The record* (`patterns/build_record.py`, rule `runtime_record_v1`), taken at the end of each build:
  - every module loaded from the repository, with every `__init__.py` on its path, by the whole-file sha256 of its source. *The repository* is the checkout less the Python installation's own directories (its prefixes, `site-packages` and `sysconfig` paths), so a `.venv` kept in the checkout is not repository code;
  - the pinned data files (`BUILD_FILES`: the synthetic generator, loaded from its file, and the manifest schema), by whole-file sha256, digested when the build starts and again at its end;
  - the versions of Python, DuckDB, pyarrow and jsonschema, and whether the repository is a checkout or installed;
  - the settings the build process itself saw: staging, threads, memory limit, cohort construction, its process flags and environment.

  An audit hook sees every file Python opens. A repository file read that is neither a recorded module's source nor pinned stops the build, bytecode in the repository's `__pycache__` included. So does a recorded file that changed while the build ran, or a repository module the record cannot describe. DuckDB reads natively, outside the audit hook, so the builder's DuckDB connections may touch only the build's own directories (`allowed_directories`, external access disabled).
- *Every size records the same,* and the report keeps the record as `build_provenance`. Its `modules` and `files` are artifact maps, so `tools/check_report_provenance.py` recomputes the digest of every file the record lists and fails on any change or missing file; the record's rule and keys are checked as well. The gate cannot see a module the record does not list (a new shadow); only a reuse's probe build can.
- *The parent checks the child.* After each build, the benchmark compares the digest of the `scaling_build_worker.py` bytes it executed (`run_phase` and `build_size` started and measured the build) with the file the build recorded.
- *The query phase* stays bound by whole-file digests (`artifacts`).
- `--reuse-builds REPORT --work-dir DIR` runs only the query phase, on the snapshots an earlier run kept there (`--keep`).
  - It first runs a small build of this tree (one cohort) and requires its record, settings included, to equal the earlier report's exactly. So it compares the settings the build processes saw, not the parent's account of them.
  - The profile, generator seed, build parameters (threads, memory limit, staging, cohort sizes, `budget_seconds_per_size`, `rss_limit_bytes`) and environment (platform, CPU, memory, Python, DuckDB) must be equal too.
  - Each kept snapshot must open with its identifier and file digests.
  - `reuse_plan` refuses by name otherwise: `NO_BUILD_PROVENANCE`, `BUILD_RECORD_CHANGED`, `BUILD_PARAMETERS_CHANGED`, `ENVIRONMENT_CHANGED`, `SIZE_NOT_IN_REPORT`, `SNAPSHOT_MISSING`, `SNAPSHOT_IDENTITY_CHANGED`, `PROBE_BUILD_FAILED`.
  - A reused size keeps the earlier run's build figures and snapshot identifier and says so (`build_reused`). `build_size` returns the build fields, and the benchmark fails if any changes before the size's entry is written.
  - Every report records `generated_at` and `commit`, read when the run starts: the head, and whether tracked files were modified or untracked files lie under `patterns/` or `tools/`.
  - `build_origin` names the report that first built the snapshots: its path, sha256, git blob id (with its commit, how a committed report is retrieved), commit, time, environment, and the digest of the benchmark that wrote its figures. It names the report reused directly the same way; the first passes unchanged through a chain of reuses.
  - The results page marks reused build figures and names their origin.
- *What reuse covers, and what it does not* (`build_covers` in the report). Covered: repository files the build processes loaded or read through Python, the pinned data files, the recorded versions, the settings, the environment and the limits. Not covered:
  - the operating system, CPU microcode, and library internals beyond their versions;
  - the benchmark that ran the builds and wrote their figures, which only the report that first built them binds;
  - the snapshot's own manifest, which still names the builder and converter file digests of the tree that built it (`builder_artifacts`, `converter_sha256`); its identifier is that tree's.
- *Why not a static analysis.* D33 first built a fingerprint over the definitions a build reaches, found by reading the code. Two independent reviews found bypasses that a static reading of Python cannot rule out: import-time side effects, unreached modules that still run, two-step lookups. A record of what actually ran avoids them by construction. A third review's findings were fixed in place:
  - bytecode in place of source;
  - a `.venv` inside the checkout;
  - the parent's settings and code unrecorded;
  - DuckDB's native reads;
  - the pinned files' timing;
  - the process environment.
- So a change to matching alone can regenerate this report in the time of its query phase and profiles plus one small build (1,717 of 9,137 s in the D32 run were the query phase and profiles, about half an hour), instead of about 2.5 hours. The first run with the record is D34's, which built afresh.

**Regenerated for D48b: the last stopped search decided** (`--reuse-builds` on the kept D44 builds; 1,814 s). D48b's engine checks, once a joint search has spent 1,000 steps, whether its steps' hulls admit any choice of times, and ends the search complete where they do not (decision log, D48 and D48b); every search that decided within its budget is unchanged.
- *Moved:* exactly one result, at 10,000: seed 44's patient, `unresolved` (`SEARCH_BUDGET_EXHAUSTED`) to a complete `none`, the answer a budget of 1,000,000 gives. At the engine's default budget the large-store `unresolved` count is now **0 at every size**. Seed 44 at 10,000 takes 1.77 s single-process (was 4.85 s).
- *Unchanged:* the reuse probe accepted at every size; every other query's candidates and counts at every size; the stress stratum of drawn budgets (whose budgets of at most 300 never reach the check).
- *What is left undecided at scale:* only the order-uncertain incomplete `none` results, which no budget changes.

**Regenerated for D41: realistic search budgets** (`--reuse-builds` on the kept D34 builds; 1,922 s). Until D41 every benchmark query carried the search budget the store differential's generator draws, 1, 40 or 300; a budget of 1 stops any search of two or more steps at its second step, and every "unresolved at scale" figure quoted since D35 came from such queries (D40). From D41 every query runs at the engine's default, 40,000, which is what the pages send (`budget_policy`); nothing else of a query changes, since the budget is the generator's last draw. The old budgets are kept as a labelled stress test at 1,000 and 10,000 (`stress_drawn_budgets`, one repeat).
- *Unchanged:* the reuse probe accepted at every size; snapshot identifiers, table rows and every query's candidate count equal D36's; the stress stratum reproduces D36's status mixes exactly (38 and 363 `unresolved`).
- *Moved, every result from undecided to decided* (decision log, D41): at 1,000 the 38 `unresolved` (`SEARCH_BUDGET_EXHAUSTED`) became 18 `possible` and 20 `none`, and the 79 `none` results left incomplete by a stopped relaxation search became complete (69 `none`, 10 `relaxed`); at 10,000, 362 of the 363 became 174 `possible` and 188 `none`, the 706 incomplete `none` became 606 `none` and 100 `relaxed`, and one `relaxed` result became complete. From 100,000 up the status mixes are unchanged and the 6,060, 18,180 and 60,600 incomplete `none` results (seed 7's, the 10,000 figure replicated) are complete.
- *What is left undecided at scale:* at 10,000, one `unresolved` result (seed 44, one patient, four steps), whose search still stops at 40,000; and the order-uncertain incomplete `none` results (22 and 288), which no budget changes.
- *Latency:* single-process `match()` rose where searches that used to stop at once now run: seed 7, the slowest query from 100,000 up, by 10 to 13% (23.8 to 26.2 s at 100,000, 79.1 to 89.1 s at 300,000, 318.5 to 357.9 s at 1,000,000); seed 44 at 10,000 from 1.71 to 5.02 s, now that size's maximum; seed 19 by about 45% at 1,000 and 10,000. The median per-query ratio over all queries, moved or not, is 1.01 to 1.11 (the unmoved queries are the drift control).

**Regenerated for D34** (`--work-dir /tmp/d34/scaling`, `--keep`; 9,197 s). D34 splits the engine so that a build loads no matching code, moves the build phase into `tools/scaling_build_worker.py`, and records what each build loaded and read (`build_provenance`, above). Every build was fresh: no committed report had a record yet.
- *Equal to D32's at every size, 1,000 to 1,000,000:* every table's row count, every query's candidate count, the status mixes and the incomplete `none` counts; 5,000 results equal exhaustive matching at 1,000.
- *Within run-to-run spread:* builds 1,541 s at 300,000 and 5,177 s at 1,000,000 (D32: 1,532 and 5,138); build peaks 8.03 and 8.25 GiB, 1.03× (the D23 bound is 1.10×); single-process `match()` p50 11.61 s and maximum 315.3 s at 1,000,000 (D32: 11.66 and 314.8 s).
- *The record:* every size recorded the same eight repository files (the build script, the store, the converter, the decimal rule, `trajectory_times`, the resource locator, the recorder and `patterns/__init__.py`), the generator and the manifest schema, Python 3.12.15, DuckDB 2.0.0 and jsonschema 4.25.1, in a checkout. `commit.dirty` is true because an edit to the decision log was uncommitted when the run started; no code file was.
- *Snapshot identifiers* changed with the builder's digest. The snapshots are kept, so that the next change to matching alone can reuse them.

**Regenerated for D36, a second reuse** (1,740 s). D36 adds rises and falls in a module no build loads; the report binds the reference, which D36 extends. The probe accepted, every size reused D34's builds, and every snapshot identifier, table row count, query candidate count and status mix equals D35's.

**Regenerated for D35, the first reuse** (`--reuse-builds` on D34's kept snapshots, moved to a directory outside `/tmp`; 1,740 s against D34's fresh 9,197 s). D35 changes matching only (the engine's target split). The reuse probe's build recorded exactly what D34's builds recorded, so every size reused its build: each says `build_reused`, keeps D34's build figures and snapshot identifier, and `build_origin` names D34's report. Query phase and profiles by size, against D34's whole size: 24 / 39 s at 1,000, 134 / 225 s at 10,000, 109 / 666 s at 100,000, 326 / 1,913 s at 300,000 and 1,137 / 6,354 s at 1,000,000.
- *Equal to D34's:* every table's row count and every query's candidate count at every size, and the status mixes at 100,000 and above.
- *Moved, only from undecided results* (decision log, D35): at 1,000, 13 incomplete `none` results became `relaxed`; at 10,000, the 12 order-uncertain `unresolved` became `none`, 144 incomplete `none` became `relaxed` (one of them still incomplete, and one shown as `not_comparable` before, by the coverage rule) and 13 incomplete `relaxed` became complete, so incomplete `none` with `RELAXATION_ORDER_UNCERTAIN` fell from 35 to 22 and from 431 to 288.

**Regenerated for D32** (`--work-dir /tmp/d32/scaling`; 9,138 s, the run after the review's fix). D32 adds Nth occurrences and counts to the match request and a `series` option to the synthetic converter, which is off here. The benchmark's queries use neither.
- *Changed.* Snapshot identifiers, with the builder's digest. The 300,000 snapshot, `64244627…`, is the one D32's paired verdict ran on.
- *Equal to D31's at every size:* every table's row count, every query's candidate count, the status mixes and the incomplete `none` counts.
- *Within run-to-run spread:*
  - builds 1,532 s at 300,000 and 5,138 s at 1,000,000 (D31: 1,542 and 5,123);
  - build peaks 8.02 and 8.24 GiB, 1.03× (the D23 bound is 1.10×);
  - single-process `match()` p50 11.66 s and maximum 314.8 s at 1,000,000 (D31: 11.76 and 316.2 s).

**Regenerated for D28** (column-wise canonical lines in `content_digests`; regenerated twice, the second time after a review fix that does not touch the build: `--work-dir /tmp/store-d28b-scaling`, 9,076 s; figures from the second run). The lines a digest hashes are now built a column at a time with `json.dumps`'s own escaper. The bytes are the same, so no content digest moves, and only the identifiers change, through the builder's digest. At every size, every table's row count, every query's candidate count, the status mix and the content rows verified equal the D27 run's. Digesting is faster, both in the build, which digests twice (the derived tables and then the written files), and in a separate content verification:

| D28 against D27 | 100,000 | 300,000 | 1,000,000 |
|---|---|---|---|
| Build, add to publish | 513 s (590 s) | 1,535 s (1,758 s) | 5,191 s (5,898 s), −12.0% |
| Peak memory, build process | 4.53 GiB (4.52) | 7.99 GiB (8.01) | 8.24 GiB (8.27), −0.4% |
| `content` verification of the files, separate process | 64.5 s (102.4 s) | 191.7 s (302.6 s) | 625.8 s (1,013.1 s), −38% |
| Content verification, rows a second | 835,000 (526,000) | 844,000 (534,000) | 856,000 (531,000) |

Single-process `match()` is unchanged: p50 7.72 s and maximum 246.1 s at 1,000,000 (D27: 7.61 s, 244.8 s). The format's own cost has not shrunk: the digest code got faster for every table, so the 3.0 build is still 13 to 15% dearer than 2.1's at the same digest code (D26's pilot).

| D26 against D25 | 100,000 | 300,000 | 1,000,000 |
|---|---|---|---|
| Build, add to publish | 598 s (500 s) | 1,746 s (1,493 s) | 5,854 s (4,958 s), +18% |
| of which `add()` | 278 s (235 s) | 828 s (707 s) | 2,760 s (2,336 s) |
| of which the derive | 41 s (42 s) | 109 s (117 s) | 384 s (411 s) |
| Peak memory, build process | 4.60 GiB (5.13) | 8.01 GiB (8.08) | 8.24 GiB (8.14), +1.2% |
| Staged bytes (Parquet; ndjson before) | 1.31 GB (11.97 GB) | 3.93 GB (36.0 GB) | 13.09 GB (120.1 GB), −89% |
| Build database | 2.66 GB (2.38) | 7.96 GB (7.16) | 26.6 GB (24.0) |
| Snapshot on disk | 1.25 GB (1.34) | 3.58 GB (3.86) | 5.49 GB (3.51), +56% |
| Rows content verification reads | 53.8 M (36.5 M) | 161.5 M (109.5 M) | 538.2 M (365.1 M) |
| Content verification, separate process: time, peak | 102 s, 1.73 GiB (84 s, 2.40) | 305 s, 1.76 GiB (251 s, 2.43) | 1,013 s, 1.72 GiB (818 s, 2.34) |
| Open with the `files` check, warm | 0.44 s (0.46) | 1.20 s (1.30) | 1.85 s (1.18) |
| `match()` p50 / max, one process | 1.02 / 18.6 s (1.03 / 18.6) | 2.46 / 59.2 s (2.47 / 59.9) | 7.56 / 244 s (7.52 / 245) |
| Query process peak | 1.19 GiB (1.19) | 2.36 GiB (2.33) | 6.99 GiB (6.86) |

- **The build is 16 to 20% slower** (17 to 20% from 100,000 up), and that is mostly the format, not the staging. A same-tree pilot (ndjson against Parquet staging, build only, store 3.0) gave 567 against 583 s at 100,000 and 1,710 against 1,737 s at 300,000: Parquet staging costs 1.6 to 3% (its `add()` is 6 to 8% slower, converting each batch of Python lists to typed columns; its derive 10 to 16% faster, reading typed files instead of parsing JSON), while 3.0 with ndjson staging was already 13 to 15% slower than 2.1. The new `event_evidence` table adds a derive statement per part (155 s at 1,000,000), a table to digest, write and verify (as many rows as `events`), and the record fields make every event row wider.
- **Staging is 89% smaller** (13.1 against 120.1 GB at 1,000,000; about 76 bytes per event against 694), in 5,287 files at 100,000 and about 15,800 at 300,000.
- **Memory** is unchanged in shape: the build peak is set by writing and verifying the Parquet files, about 2.2 times the 4 GB limit (8.24 GiB at 1,000,000, against 8.14 before). Content verification in its own process fell to 1.7 GiB (from 2.3 to 2.4), each table's sort being narrower, but takes 21 to 24% longer, reading 47% more rows (the evidence table repeats each event's key) at 530,000 rows a second (440,000 before).
- **The snapshot** is 7% smaller at 100,000 and 300,000 and 56% larger at 1,000,000. The synthetic converter now stores each event's `recorded_at` and `available_at` as typed microseconds: 2.03 GB of the 4.11 GB `events` table at 1,000,000 (318 and 288 MB at 300,000), shifted with every copy so that they never repeat. Before, they were ISO strings inside the evidence, and replication (copies of a patient sort together) let Parquet's dictionary encoding take whole evidence strings; `events` without the record times is 2.08 GB, against 3.10 GB for 2.1's `events` with its evidence. `event_evidence` is 0.90 GB at 1,000,000 and 2.00 GB at 300,000. The 1,000,000 figure is thus an artefact of replication more than of the format; with distinct patients the snapshot would grow linearly from 300,000 (about 12 GB).
- **Opening** with the `files` check took 1.85 s warm at 1,000,000 (1.18 s before), reading 56% more bytes.

### Method

- **Machine.** Apple M4 Pro, 14 logical CPUs, 64 GB, macOS, CPython 3.12.15, DuckDB 2.0.0. DuckDB had one thread and a 4 GB memory limit for build and open (DuckDB reads `4GB` as 4 × 10⁹ bytes, 3.73 GiB). Matching is single-threaded Python.
- **Processes.** Each size runs in fresh subprocesses. One generates, converts and builds; another opens and queries; a third profiles both verification levels; and, up to 10,000 patients, a fourth runs cProfile on one `match()`. Peak memory is the maximum resident set size of each. The parent kills a size that passes the wall-time budget (4 h) or 40 GB resident, and records why.
- **Streaming.** The build process writes the distinct pool to an ndjson file one generator seed at a time. It then reads the file back a line at a time, replicating as it reads, into `StoreBuilder.add`, so no process holds the cohort. The builder's stage callback records time and resident memory after each stage of `finish()`, including each bucket of the derive, and resident memory is sampled every 1,000 patients while adding.
- **Cohorts.** The distinct pool is the generator with one seed per 48 patients (seed 20261103 + i), relabelled per cohort, up to 10,000 patients. Beyond that the pool is replicated: copy k of a patient takes the id `<id>~r<k>` and a whole-day shift that depends only on k. Replication adds no variety. Patients have a mean of 173 events (p95 384, max 519). Since the generator fix (#128) no seed fails; the benchmark still skips and records a failing seed as a safeguard.
- **Queries.** Seeded queries from `random_query`, anchored on the first cohort and identical for every size, with index windows from `random_windows` per pool patient, following the copy. Up to 10,000 patients the benchmark runs 50 queries with 3 repeats and takes the median per query. Above that it runs 10 queries once, because a wide `match()` takes minutes there, so the percentiles from 100,000 up rest on ten samples. At 1,000,000 the same ten queries ran in full (no reduced set was needed). `match()` is timed end to end, includes `candidates()` and runs single-process (`workers=1`).
- **Correctness.** At 1,000 patients, 5 queries were compared with exhaustive matching: 5,000 patient results, 0 mismatches. Every build verified its own files by content before publishing. The verify profile then re-derived every digest from the files at every size, 1,000,000 included, and agreed each time.

### Results

| | 1,000 | 10,000 | 100,000 | 300,000 | 1,000,000 |
|---|---|---|---|---|---|
| Events | 172,754 | 1,731,493 | 17,314,930 | 51,944,790 | 173,149,300 |
| Build (`StoreBuilder`, add to publish) | 5.8 s | 50.1 s | 495 s | 1,482 s | 4,968 s (83 min) |
| of which `add()` | 2.3 s | 23 s | 231 s | 694 s | 2,331 s |
| of which the derive | 0.9 s | 4.5 s | 42 s | 119 s | 414 s |
| Peak memory, build process | 0.45 GiB | 1.10 GiB | 5.14 GiB | 8.08 GiB | 8.14 GiB |
| Before D24: build / peak | 5.5 s / 0.42 GiB | 47.7 s / 0.98 GiB | 485 s / 5.11 GiB | 1,463 s / 8.09 GiB | 4,901 s / 8.12 GiB |
| Before D23: build / peak | 5.2 s / 0.66 GiB | 48.4 s / 2.50 GiB | 503 s / 8.48 GiB | 1,597 s / 8.78 GiB | refused in the derive (pre-fix generator run, 11.6 GiB) |
| 1.0: build / peak | 4.3 s / 1.2 GB | 38.8 s / 11.8 GB | killed at 40.5 GiB after 327 s | not attempted | not attempted |
| Derive parts | 8 | 8 | 24 | 56 | 176 |
| Staged ndjson (deleted once derived) | 0.12 GB | 1.19 GB | 12.0 GB | 36.0 GB | 120.1 GB |
| Build database | 0.04 GB | 0.27 GB | 2.38 GB | 7.15 GB | 24.0 GB |
| Snapshot on disk | 14.4 MB | 142.9 MB | 1.34 GB | 3.86 GB | 3.51 GB (see below) |
| Open with the `files` check, cold / warm | 0.16 / 0.03 s | 0.10 / 0.06 s | 0.81 / 0.47 s | 1.82 / 1.30 s | 1.73 / 1.18 s |
| 1.0: open with full content verification | 0.89 s | 8.1 s | | | |
| `content` verification of the files | 1.0 s | 8.6 s | 85 s | 252 s | 819 s |
| Peak memory, content verification (separate process; D24: one `patient_idx` range per sort) | 0.20 GiB | 0.59 GiB | 2.40 GiB | 2.42 GiB | 2.33 GiB |
| Before D24: content verification time / peak | 0.9 s / 0.19 GiB | 8.3 s / 0.47 GiB | 82 s / 2.37 GiB | 247 s / 5.53 GiB | 843 s / 7.85 GiB |
| 1.0: peak memory, verification | 0.38 GiB | 2.95 GiB | about 30 GiB (extrapolated) | | |
| Peak memory, query process (D25: time pruning, one process; D24 run: 0.60, 1.09, 1.17, 2.32, 6.99 GiB; before D24: 0.57, 0.99, 1.12, 2.30, 6.79 GiB; 2.0 as first measured: 0.59, 1.56, 6.84, 21.0 GiB to 300,000) | 0.57 GiB | 1.01 GiB | 1.19 GiB | 2.33 GiB | 6.86 GiB |
| `candidates()` p50 / max | 1.2 / 1.9 ms | 3.4 / 5.4 ms | 19 / 32 ms | 55 / 98 ms | 193 / 356 ms |
| `match()` p50 / max (D25: time pruning, one process; D24 run: 0.05 / 0.28, 0.47 / 3.28, 1.7 / 18.8, 4.6 / 59.9, 17.3 / 245 s; before D24: 0.05 / 0.27, 0.45 / 3.16, 1.6 / 18.9, 4.5 / 60.3, 16.6 / 246 s; chunked matcher before it: 0.08 / 0.92, 0.79 / 9.56, 1.9 / 23.7, 5.4 / 72.3 s; 2.0 as first measured: 0.10 / 1.00, 1.20 / 10.6, 3.5 / 29.6, 10.0 / 95.0 s) | 0.04 / 0.24 s | 0.35 / 2.86 s | 1.0 / 18.6 s | 2.5 / 59.9 s | 7.5 / 245 s |

- **1,000,000 patients build and verify** under the 4 GB limit: 83 minutes from the first `add()` to publication, peak 8.14 GiB, and a separate content verification of the files in 14 minutes that agreed with the manifest.
- **Content verification's memory no longer grows with the cohort (D24):** 2.40, 2.42 and 2.33 GiB at 100,000, 300,000 and 1,000,000 patients, against 2.37, 5.53 and 7.85 GiB before, at the same speed (433,000 to 445,000 rows a second). At 100,000 every bucket's largest index is below the span, so it is one query per bucket, as before. The verifying process had the 4 GB limit before too: the growth was the whole-bucket sort, not a missing limit.
- **The derive's memory does not grow with the cohort either (D23).** In the build, the content digests now stay near the derive's level (5.85 GiB at 1,000,000, against 8.08 before D24). The build peak is therefore set by writing the Parquet files, each bucket sorted for reads (`SORT`): 7.91 GiB at 1,000,000. The in-process content verification then holds that level (8.08 GiB at 300,000, 8.14 at 1,000,000), about 2.2 times the limit (3.73 GiB). At 100,000 the D23 build fell from 8.48 to 5.11 GiB.
- **2.1 costs the build almost nothing.** The staging is byte for byte the same size (the three event fields are left out of lines without them), and builds took 0.7 to 2% longer, within run-to-run spread. Matching on these cohorts is unchanged in result, and in cost per candidate in the matcher comparison (below). The single-query `match()` times here moved by +3.5 to +5% at p50, within this benchmark's run-to-run spread for single measurements.
- **The snapshot at 1,000,000 is smaller than at 300,000.** This is an artefact of replication: copies of a patient sort next to each other (`<id>`, `<id>~r1`, ...), so at 1,000,000 a bucket's events table holds runs of about 12 identical evidence strings and Parquet's dictionary encoding takes them, where at 300,000 the runs are about 4. Events are 3.10 GB of the 3.51 GB. Linear growth from 300,000 would give about 13 GB.
- **Time pruning (D25) cuts the median single-process `match()`** by 40% at 100,000 and about half at 300,000 and 1,000,000 (1.7 to 1.0 s, 4.6 to 2.5 s, 17.3 to 7.5 s) and leaves the maximum where it was, since the slowest query (seed 7, scope `any`, open relations) has nothing the summaries can prune. Query-process memory is unchanged (6.86 against 6.99 GiB at 1,000,000). A first version pruned before cutting chunks, so its chunks of survivors were sparse and one load of 200 survivors spread over the whole cohort held 1.5 GiB; it raised this peak to 7.99 and then 8.28 GiB in two discarded runs, and chunks are now cut before pruning.
- **Matching at 1,000,000** (single process, ten queries): `match()` p50 7.5 s and max 245 s, query process 6.86 GiB, which holds a result for every patient (D24: 17.3 s, 245 s, 6.99 GiB). The partition-parallel matcher (D21, arm C) was not run at this size; it is the lever.

### Where memory and time go in the build

Resident memory after each stage of `finish()`, in GiB, with the peak so far in brackets where it differs, and each stage's seconds:

| Stage | 100,000 | 300,000 | 1,000,000 |
|---|---|---|---|
| All patients added (Python holds one patient at a time) | 0.08 (0.21), 266 s | 0.08 (0.21), 802 s | 0.08 (0.21), 2,665 s |
| Staged patients loaded, duplicates checked, input digest | 0.16, 0.2 s | 0.21, 0.3 s | 0.34, 0.9 s |
| DuckDB derive, one part at a time | 4.00, 40 s | 5.19, 116 s | 5.49, 401 s |
| Content digests from the derived tables (D24: one `patient_idx` range per sort) | 4.42 (4.60), 84 s | 5.47 (5.66), 253 s | 5.64 (5.85), 844 s |
| Parquet written bucket by bucket, each file hashed | 4.81 (4.94), 15 s | 7.80 (7.85), 51 s | 7.90 (7.91), 166 s |
| Content verification of the written files | 4.81 (5.14), 85 s | 7.77 (8.08), 249 s | 7.94 (8.14), 817 s |

The derive rows above are from this run: 4.13 GiB, 42 s at 100,000; 5.18 GiB, 119 s at 300,000; 5.52 GiB, 414 s at 1,000,000. Before D24 the content digests took the process to 7.74 (7.93) GiB at 300,000 and 7.87 (8.08) at 1,000,000. Before D23 the derive took the process to 8.46 GiB at 100,000 (43 s) and to 8.17 GiB, peak 8.59, at 300,000 (189 s); the content digests, Parquet and verification then ran at that level.

- **The derive is bounded by the part, not the cohort.** A part holds about 2,000,000 staged rows, a million events. At 1,000,000 patients each of the 176 parts runs ten statements; DuckDB's accounted memory after any statement was at most 3.71 GB, it spilled nothing (`temporary_storage_bytes` 0 throughout), and each bucket took 49 to 51 s. Resident memory rose while DuckDB's buffer pool filled with table pages and then held: after each bucket at 1,000,000, 4.80, 5.24, 5.32, 5.35, 5.40, 5.42, 5.44 and 5.49 GiB; at 300,000 it levelled at 5.04 to 5.19 GiB from the fourth bucket on. Main's derive at 300,000 used up to 13.2 GB of temporary storage in its events load and 5.6 GB in its postings statement.
- **The derive is faster too**: 116 s against 189 s at 300,000, because nothing spills. Loading the events is 70% of it (279 of 401 s at 1,000,000), then event concepts (59 s), postings (34 s) and source concepts (17 s).
- **The peak is now in writing the Parquet files.** Before D24 each bucket's events were sorted whole by the canonical key (21.6 million rows per bucket at 1,000,000) for the content digests, which took the process to 7.92 GiB at 300,000 and 8.05 GiB at 1,000,000. The digests now sort one `patient_idx` range at a time and stay near 5.6 GiB. Writing each bucket sorted for reads (`COPY ... ORDER BY`) still sorts a whole bucket, and takes the process to 7.9 GiB; ranging that sort too is possible, since files may hold several row groups, but it is not done.
- **Resident memory against `memory_limit`.** DuckDB keeps to its own accounting (at most 3.71 GB against the 4 GB limit). The process holds about 1.5 times the limit through the derive and about 2.2 times at the peak, at 300,000 and 1,000,000 alike; under a 1.2 GB limit at 300,000 (a pilot run of this code) the build peaked at 2.84 GiB, 2.5 times, and its derive at 2.45 GiB with DuckDB at 0.82 GiB. The limit is a lever on resident memory, and now also a cap independent of the cohort, but the factor between them (allocation outside the buffer manager, or freed memory the macOS allocator keeps) is not resolved.
- **Time is linear**: 4.85 to 4.90 s per 1,000 patients at 100,000, 300,000 and 1,000,000. `add()` is 47% of it (validation, canonical form, staging and the patient digest, all in Python); the content digests 17%, content verification 17%, the derive 8% and writing 3%.
- **Disk.** Staging was about 0.69 KB per event as ndjson (120 GB at 1,000,000), deleted once derived; the build database is 24 GB at 1,000,000. Both live in `work_dir`. Since D26 the staging is Parquet, about 76 bytes per event (13.1 GB), and the build database 26.6 GB.
- **Content verification runs at about 424,000 to 445,000 rows a second** from 10,000 patients up; at 1,000,000 its 365 million rows took 819 s. Its process peaked at 2.33 GiB (7.85 GiB before D24). Time, not memory, is why the default check on open is `files`, which takes 1.2 s at 1,000,000.

### 1,000,000 patients: before and after D23

*Before (from a run with the pre-fix generator, not in the report):* the build streamed all 1,000,000 patients in 45 minutes (173 million events, 120 GB of staging), with Python at 0.18 GiB. Then DuckDB refused inside the derive: `Out of Memory Error: failed to pin block of size 256.0 KiB (3.7 GiB/3.7 GiB used)`. The process peak was 11.6 GiB. Nothing was written under the store root.

*Diagnosis (D23).* Main's derive, run statement by statement on the staged 300,000-patient cohort, fails in the postings statement under a 1.2 GB limit (4 GB × 0.3, the same limit per patient as 4 GB at 1,000,000), with the same error. Its two halves run as separate statements succeed. The statement plans four hash aggregates and a hash join, all sized by the events (pre-aggregated events by patient and event, 52 million groups at 300,000; the closure-expanded `DISTINCT`, 83 million rows), live at once. It needs about 0.6 to 0.67 GB per 100,000 patients, so about 6 to 6.7 GB at 1,000,000; 4 GB held to about 600,000 to 650,000 patients. D23 has the figures.

*After:* the cohort of the regenerated report (fixed generator, 173,149,300 events) builds in 83 minutes with a peak of 8.14 GiB, verifies, opens in 1.2 s and answers the ten queries.

### What grows how

- **Build time and rows are linear**: about 3.3 times for 3.3 times the patients. The snapshot is linear up to 300,000; beyond, replication makes it compress better (above).
- **Build memory is DuckDB's buffer pool plus what DuckDB does not return, and is now flat**: 0.45, 1.10, 5.14, 8.08 and 8.14 GiB from 1,000 to 1,000,000. Content verification in its own process is flat at about 2.4 GiB from 100,000 up (D24). It grows until the buffer pool fills, about 300,000 patients here, and then stays at about 2.2 times the limit. Before D23 it was 8.5 to 8.8 GiB already at 100,000 to 300,000 and failed at 1,000,000.
- **Opening is fast at every size.** The `files` check reads the Parquet bytes once: 1.2 s warm at 1,000,000, against 8.1 s for the 1.0 content check at 10,000.
- **Matching is the wall.** (As first measured, before D21: the query process peaked at 21.0 GiB at 300,000 and a wide `match()` took 95 s; the single-process matcher now holds 2.3 GiB and takes 60 s there, and 7.0 GiB and 245 s at 1,000,000.) Single-process `match()` still builds a result for every patient and loads every candidate's events into Python; partition-parallel matching (D21) is the lever above 300,000.

### Matching cost (D21)

`tools/benchmark_matcher.py` and `verification/matcher-comparison-report.json` compare three arms on the same snapshots and the same seeded queries: the matcher before D21 (arm A), the single-process matcher of this tree (arm B), and partition-parallel matching (arm C). Up to 10,000 patients the benchmark runs 50 queries with 3 repeats; above that, 10 queries once. Each arm, size and worker count runs in its own process. The report binds the benchmark, `execution_store.py`, `trajectory_graph.py`, `temporal_stn.py`, the scaling benchmark and the byte-identity fixture. Arm B now has two changes behind it, the cheap wins and the engine kernel, described below.

**What changed first (cheap wins).** Results are byte-identical to arm A's. The report compares a digest of every patient's result, query by query (50 of 50 at 1,000 and 10,000 patients, 10 of 10 at 100,000 and 300,000), and the test suite compares 300 seeded queries against a committed fixture made from the old matcher.
- Candidates are loaded and matched 2,000 at a time (`chunk`): the chunk goes into a temporary table, the events are joined to it (and to the index range it spans) instead of an `IN` list of up to 106,000 parameters, and only each compact result is kept.
- `trajectory_graph.PreparedQuery` validates the query once and caches the applied concepts, compiled constraints, constraint split, step graph and relaxation sets per query and per relaxation set; the store calls `match_prepared(pq, patient, trusted=True)`, which skips the per-event checks the store made at ingest (`Times` still runs).
- Windows are checked as plain integers with the same refusal codes, no result dict is built for filtered patients until the output asks for it, and `detail='decided'` lists only decided patients.
- Comparability runs in SQL: the windows go into a temporary table and the coverage-overlap test is a join. The excluded-record read is streamed.

**The engine kernel (D21's next step).** The profile put the pairwise arc-consistency kernel (`certain`, `plausible` and `gap`) at about 60% of a wide match: one Python call per constraint, per pair of candidate events, each building a binding dict and calling `Times.gap` twice. Every result is unchanged. The change, all in `trajectory_graph.py`:
- **Closed-form pair tests.** When two events' variables are not linked by the patient's own facts, `Times.gap(x, y)` is just `dom[y].hi - dom[x].lo`. So each constraint between steps a and b becomes a bound on one end of b's event's range, set by a's event: `certain` gives a lower bound on a lower end and an upper bound on an upper end, and `plausible` the reverse. Times and bounds are integers, and only upper ends and bounds can be infinite, so moving a term across a comparison is exact. The derivation is in the comment above `_arc_spec`. Each query plan compiles these bounds once per step pair, direction and test (`_Arc`); a revision then scans plain tuples.
- **Linked pairs keep the original test.** A pair whose variables may be linked is decided by `certain` or `plausible` as before: one event bound to both steps, or two events with variables in one component of the patient's network. An event's record carries its components only when another event shares one, so this check costs nothing for unshared events.
- **Unary tests** (a step against `START` or `END`) use the same closed form with the anchor's value; an anchor is never linked.
- **Order and choices are unchanged.** AC-3 keeps its queue order, a revision filters a domain without reordering it, and the tree assignment takes the same first supporting event. Candidate order is the same, (s, f, id) with stable sorts, from one sort per patient (`Times.candidate_records`) instead of one per step and relaxation set.
- **Per-patient set-up.** Building `Event`s skips the frozen dataclass's per-field `object.__setattr__`; the result is the same class with the same attribute dictionary, so equality, hashing and repr are unchanged. `Times` skips union-find and the component limit when no variable is named by two events, since every component is then one event's. Both changes give the same `dom`, `component` and `distance`.

*Evidence that nothing changed.*
- `KernelIdentityTests` runs the engine at main 12b3440 against the current one. The old engine is kept byte for byte as `patterns/fixtures/trajectory_graph_before_kernel.py`, pinned by digest and not packaged. A frozen copy, rather than recorded outputs, lets the test compare any number of new cases and compare `decide`'s intermediate results (method, search steps, binding, witness) as well as `match`.
- Each comparison checks `match`, `match_prepared` with `trusted`, and `decide` for every relaxation set. There are 11,750 of them:
  - the differential's 1,500 cases, each with moved, reversed and windowless relatives (6,000);
  - 2,400 new cases of six shapes, each also widened with more events, negative times, search budgets down to 1, anchors on `END` and `after` scope (4,800);
  - 400 cases with more shared variables, plain and widened (800);
  - 150 widened cases with the closed form switched off.
- Mutating the kernel (an off-by-one bound, linked pairs decided by the closed form, a changed candidate order, shared events without keys, a wrong range end) fails these tests.
- The existing differential, the store's digest fixture and the benchmark's per-query digests all still match: arm B equals arm A at every size, and arm C equals B at every worker count.

*Kernel speed-up.* Engine-only, over the 142,657 candidate patients of the 50 queries at 10,000 patients (inputs captured from the store, the same calls replayed):

| | Main (12b3440) | This change |
|---|---|---|
| Engine time | 42.5 s (298 µs per candidate) | 13.1 s (92 µs), 3.2× faster |
| Kernel under cProfile (`_arc_consistency` and unary filtering) | 55.5 s, 55% of the engine | 6.5 s, 29%, 8.5× faster |
| Calls to `Times.gap` | 72.5 million | 96,000 |
| Calls to `certain` and `plausible` | 41.4 million | 41,000 |

The digest of every result is equal. What remains in the engine is mostly per-event set-up: building `Event`s and `Times`, about half of it.

**Arms A, B and C.** Each cell is the wall time of `match()` over the queries, detail `full`. Per-candidate cost is total seconds over total candidates. Peaks are the query process's own resident set and, for C, the largest worker's; the two overlap in shared pages, so they are not summed. All rows come from one run. C with 1 worker is the unchanged single-process path, a control. The "before the kernel" column is the previous report: same machine, snapshots built from the same cohorts, candidate counts equal query by query. The 30-query "before" rows come from an uncommitted same-day run of main 12b3440, so they are not bound evidence.

| Patients | Arm | p50 / p95 / max (s) | µs per candidate, end to end (engine) | before the kernel: p50 / p95 / max (s), µs | Query-process peak | Largest worker peak |
|---|---|---|---|---|---|---|
| 1,000 | A | 0.10 / 0.44 / 0.99 | 579 (378) | | 0.29 GiB | |
| | B | 0.04 / 0.21 / 0.26 | 248 (95) | 0.07 / 0.34 / 0.86, 430 | 0.27 GiB | |
| | C, 1 worker (control) | 0.04 / 0.20 / 0.26 | 247 | | 0.27 GiB | |
| | C, 14 workers | 0.05 / 0.21 / 0.26 | 251 | 0.08 / 0.34 / 0.86, 438 | 0.14 GiB | 0.21 GiB |
| 10,000 | A | 0.99 / 4.50 / 9.82 | 585 (371) | | 1.46 GiB | |
| | B | 0.39 / 2.22 / 2.89 | 257 (91) | 0.72 / 3.84 / 9.11, 451 | 0.88 GiB | |
| | C, 1 worker (control) | 0.40 / 2.24 / 2.90 | 258 | | 0.87 GiB | |
| | C, 2 workers | 0.39 / 1.27 / 1.82 | 172 | 0.66 / 2.28 / 5.79, 301 | 0.28 GiB | 0.69 GiB |
| | C, 4 workers | 0.35 / 1.20 / 1.26 | 147 | 0.49 / 2.21 / 3.09, 250 | 0.28 GiB | 0.64 GiB |
| | C, 8 workers | 0.29 / 1.21 / 1.40 | 143 | 0.42 / 2.24 / 3.07, 241 | 0.28 GiB | 0.63 GiB |
| | C, 14 workers | 0.29 / 1.26 / 1.34 | 145 | 0.43 / 2.29 / 3.10, 244 | 0.28 GiB | 0.67 GiB |
| 100,000 | A | 3.40 / 28.94 / 28.94 | 741 (391) | | 7.65 GiB | |
| | B | 1.50 / 18.04 / 18.04 | 344 (106) | 1.83 / 23.65 / 23.65, 539 | 0.74 GiB | |
| | C, 1 worker (control) | 1.50 / 18.04 / 18.04 | 343 | | 0.76 GiB | |
| | C, 2 workers | 0.95 / 9.22 / 9.22 | 187 | 1.11 / 12.01 / 12.01, 288 | 0.31 GiB | 0.61 GiB |
| | C, 4 workers | 0.69 / 5.48 / 5.48 | 121 | 0.78 / 6.72 / 6.72, 175 | 0.31 GiB | 0.59 GiB |
| | C, 8 workers | 0.68 / 3.44 / 3.44 | 92 | 0.78 / 4.39 / 4.39, 129 | 0.31 GiB | 0.56 GiB |
| | C, 14 workers | 0.68 / 2.97 / 2.97 | 83 | 0.77 / 3.67 / 3.67, 114 | 0.31 GiB | 0.55 GiB |
| 300,000 | A | 10.28 / 94.51 / 94.51 | 764 (389) | | 19.97 GiB | |
| | B | 4.08 / 56.15 / 56.15 | 346 (106) | 5.01 / 71.76 / 71.76, 538 | 0.93 GiB | |
| | C, 1 worker (control) | 4.06 / 55.97 / 55.97 | 345 | | 0.93 GiB | |
| | C, 2 workers | 2.50 / 26.87 / 26.87 | 180 | 3.00 / 35.30 / 35.30, 278 | 0.59 GiB | 0.62 GiB |
| | C, 4 workers | 1.75 / 14.86 / 14.86 | 111 | 1.98 / 18.59 / 18.59, 160 | 0.60 GiB | 0.61 GiB |
| | C, 8 workers | 1.41 / 9.02 / 9.02 | 77 | 1.55 / 12.01 / 12.01, 109 | 0.64 GiB | 0.55 GiB |
| | C, 14 workers | 1.30 / 7.25 / 7.25 | 66 | 1.42 / 9.70 / 9.70, 91 | 0.64 GiB | 0.59 GiB |

At 1,000 patients, C at 2, 4 and 8 workers equals C at 14 to within 0.01 s and 3 µs, so those rows are left out; the report has every row. At 100,000 and 300,000 the p95 is the maximum, since there are ten queries. `detail='decided'` costs the same as `full` to within noise (arm B_decided in the report); it shrinks the output, not the time.

- **Memory** is the clear win of the cheap wins: 20.0 GiB to 0.93 GiB at 300,000, flat in the number of patients. With workers the query process is smaller still (0.6 GiB at 300,000), since the candidates' events never reach it; each worker stays near 0.6 GiB. The kernel changed no memory figure.
- **Time (B).** Per candidate at 300,000, arm A costs 764 µs, the cheap wins 538 µs and the kernel 346 µs (engine 389, 296 and 106 µs). Event loading in the store, 208 µs, is now the larger part. Per-candidate cost no longer grows with the cohort beyond 100,000.
- **Parallel (C)** at 14 workers speeds the widest of the first ten queries up 7.7 times over B (56.2 s to 7.25 s at 300,000); the kernel cut the same query at 14 workers from 9.70 s to 7.25 s. Scaling is close to linear to 4 workers, and 14 workers (the 4 efficiency cores included) gain a little over 8. What does not parallelise is the query process's own work: candidates(), the windows dictionary, comparability, exclusions, merging and the context digests. Small queries do not gain: a query with fewer than 2,000 candidates is one unit (1,000 patients: no change at any count).
- **Start-up** of the pool (spawn, import, open the snapshot in each worker) is 0.20 s at 2 workers and 0.25 s at 14, paid once per pool (cold figure, page cache warm); the timings above are of a warm pool.
- **Byte identity.** Every arm C result equals arm B's, and every arm B result equals arm A's: the per-query digest of every patient's result matches for 50 of 50 queries at 1,000 and 10,000 patients and 10 of 10 at 100,000 and 300,000, at each of 1, 2, 4, 8 and 14 workers. The tests compare workers 1, 2 and 4 byte for byte over 25 seeded queries (with relaxations, exclusions and not-comparable results), against the committed digest fixture of the matcher before D21, and run a MIMIC stage-2 query with 2 workers.

**How it works (`match(..., workers=N)`).**
- **Units.** The query process runs `candidates()` and checks the windows. The engine's work, loading each unit's events and matching its patients, is cut into units of `chunk` (2,000) candidate patients.
- **Pool.** Units go to a persistent pool of `spawn`ed worker processes (`get_pool`, `MatchPool`, `close_pools()`), one pool per snapshot path and worker count.
- **Workers.** Each worker opens the snapshot once with `verify=False`, checks that it is the same snapshot id and file list the parent opened, and keeps its own connection; no store or connection is shared. A unit carries its patients' indices, ids and windows and the query, and returns each patient's result.
- **Merge.** The parent merges results by patient index, then runs comparability and exclusions as before. The result's `verified` is the level the parent opened at.
- **Memory.** Each worker's DuckDB memory limit is the store's (the default 4 GB if none) divided by the worker count, at least 256 MB, and it removes its spill directory when the pool closes. The limit is a property of the pool (`MatchPool.memory_limit`), not of the result, whose bytes do not depend on the worker count.
- **Lifetime.** Pools outlive the `Store` they were made from and are shared per (snapshot path, worker count), so a caller that is done should call `close_pools()` (it also runs at interpreter exit).
- **Failure.** A worker that raises or dies fails the whole call with `MatchWorkerError` (code `MATCH_WORKER_FAILED`), and the pool is discarded if a process died; no partial result is returned.
- **What stays in the parent.** Comparability and exclusions were under 2% of the time in the profile at 10,000 patients (above); their share at 300,000 was not profiled separately.

**Confirmation at 300,000 patients (30 queries, 3 repeats).** Seeds 0 to 29 (the first ten are the queries above), three repeats each at 8 and 14 workers, 90 measurements per arm; arm B runs the 30 queries once. The same runs were made with the code before the kernel (main 12b3440's benchmark and matcher) on the same snapshots, the same day, so the two halves of the table compare directly. That run's report was a scratch copy and is not committed; the committed report holds this change's confirmation. Every one of the 30 results is byte-identical to B's at both worker counts, in both halves. The table pools every (query, repeat) measurement:

| Arm | Code | p50 | p95 (range over the 3 repeats) | max (range) | µs per candidate | Query-process peak |
|---|---|---|---|---|---|---|
| B (1 repeat) | before the kernel | 22.7 s | 116.8 s | 139.7 s | 418 (engine 242) | 1.49 GiB |
| B (1 repeat) | this change | 11.9 s | 56.5 s | 81.8 s | 258 (engine 82) | 1.49 GiB |
| C, 8 workers | before the kernel | 4.6 s | 19.6 s (19.6 to 19.8) | 21.8 s (21.4 to 21.8) | 75 | 0.80 GiB |
| C, 8 workers | this change | 3.1 s | 9.3 s (9.0 to 9.4) | 12.5 s (11.9 to 12.5) | 49 | 0.82 GiB |
| C, 14 workers | before the kernel | 3.8 s | 17.1 s (15.7 to 17.4) | 19.8 s (17.7 to 19.8) | 66 | 0.82 GiB |
| C, 14 workers | this change | 2.5 s | 7.9 s (7.4 to 8.4) | 11.8 s (10.0 to 11.8) | 42 | 0.82 GiB |

The largest worker's peak was 1.06 GiB at 8 workers and 0.96 GiB at 14. Per-query medians at 14 workers: the slowest query, seed 19 (195,270 candidates), takes 10.3 s, against 19.4 s before the kernel. Queries whose time was mostly the engine gained most: seed 23 fell from 17.1 s to 4.6 s at 14 workers, and from 116.8 s to 32.2 s in arm B. Queries whose patients have many events are bounded by event loading in the store and gained least: seed 7 fell from 69.5 s to 56.5 s in arm B, and from 9.9 s to 7.6 s at 14 workers. The previous report's confirmation, on an earlier build of the same snapshots, gave p95 15.3 s (15.1 to 18.7 over its repeats) and max 20.7 s at 14 workers. Its range overlaps the "before" row here.

**Target (D21)** is a 300,000-patient full-detail `match()` with p95 at most 10 s, maximum at most 30 s and query-process memory under 4 GB. Arm B alone meets the memory target and misses latency (p95 = max = 56.2 s over ten queries; p95 56.5 s and max 81.8 s over thirty). B+C at 14 workers **meets the target at 30 queries × 3 repeats: p95 7.9 s (7.4 to 8.4 over the repeats), max 11.8 s, query process 0.82 GiB**. At 8 workers it is met narrowly: p95 9.3 s (9.0 to 9.4), max 12.5 s. Before the kernel the same runs gave p95 17.1 s at 14 workers and 19.6 s at 8.

**Decision.** Target met; stay in Python. By D21's rule the Rust prototype (arms D and D′) is not built, and no toolchain is installed. The recommended worker count on this machine stays 14; the library default stays `workers=1`. The p95 margin at 14 workers is 21% pooled (7.9 s against 10 s) and 16% in the slowest repeat (8.4 s). The levers left if more is needed are event loading in the store (now the larger part of a candidate's cost) and time pruning of step domains on posting summaries.

**Regenerated for D23.** The report was regenerated on the snapshots of the D23 scaling run (same cohorts and contents, new identifiers, since `execution_store.py` changed). Every per-query result digest equals the previous report's, for every arm and size and in the confirmation, and arm C equals B and B equals A as before. The tables above are from the previous run. In this one the confirmation at 14 workers gave p95 9.1 s (8.6 to 9.4 over the repeats), max 12.9 s and a 0.79 GiB query process; at 8 workers p95 9.4 s (9.3 to 9.7) and max 13.4 s. The target is still met, but the p95 margin at 14 workers is 9% here against 21% before. Single-process event loading and engine cost per candidate are unchanged at 300,000 (arm B: loading 160.34 → 160.26 µs, engine 82.48 → 82.22 µs), and so is C at 8 workers (48.95 → 49.55 µs), so the store change did not slow matching. Only C at 14 workers moved, 41.59 → 47.32 µs per candidate (p95 7.9 → 9.1 s), by 14% between two runs on identical results; the cause is not established (likely machine state at full core count), and two runs cannot show it is within normal variation. The margin in this run is 9%.

**Regenerated for D25 (time pruning).** The report was regenerated on the snapshots of the D25 scaling run (the same Parquet files as D24's, new identifiers), with a new arm `B_unpruned`: this tree with pruning turned off, a same-run baseline. Every per-query digest of arm B equals arm A's (the matcher before D21, through the 2.0 view, which reports 0 patients sharing variables and 0 events proper or naming a variable), arm `B_unpruned`'s and every C arm's, at every size (50, 50, 10, 10) and in the confirmation (30 of 30 at each worker count, and B against `B_unpruned`); candidate counts equal the D24 report's query by query.

| 300,000 patients | D24 report | D25: `B_unpruned` (same run) | D25: B, pruning |
|---|---|---|---|
| B, ten queries: µs per candidate end to end (engine, loading) | 342.7 (106.9, 204.0) | 343.9 (108.3, 203.7) | 279.6 (83.9, 162.5), −18.4% |
| B, ten queries: p50 / p95 = max | 4.14 / 54.9 s | 4.11 / 55.1 s | 2.34 / 55.3 s |
| B, thirty queries (confirmation): µs per candidate; p50 / p95 / max | 258.4; 12.1 / 55.9 / 82.0 s | 257.8; 11.9 / 55.1 / 82.3 s | 189.9; 9.3 / 50.0 / 56.3 s |
| C, 8 workers, confirmation: p95 (range over repeats) / max | 10.56 s (9.94 to 11.65) / 15.1 s | | 8.41 s (8.41 to 8.45) / 10.3 s |
| C, 14 workers, confirmation: p95 (range) / max | 9.35 s (9.06 to 9.89) / 13.4 s | | 7.81 s (7.01 to 8.41) / 9.2 s |
| Query process (confirmation, B / C at 14) | 1.64 / 0.79 GiB | 1.64 GiB | 1.15 / 0.83 GiB |

At 300,000 the summaries prove `none` for 36% of the candidates with a window over the thirty queries (912,210 of 2,526,690), from none (scope `any` with open relations: seeds 2, 7, 12, 24) to 99.6% (seed 0), at 1.2 to 3.7 µs each in the query process. These pruned counts and costs are from ad hoc instrumented runs on the same snapshots, not in the matcher report, which records candidates per query but not pruned counts. Per candidate, arm B costs 18% less over ten queries and 26% less over thirty; engine and loading time both fall, since pruned candidates take neither. The maximum of the ten-query run does not move (seed 7 prunes nothing), and the confirmation's maximum falls from 82 to 56 s because seed 19, the slowest of the thirty, loses 60% of its candidates. In the confirmation every C arm's p95 and maximum fall too; **the D21 target is met again at 8 workers** (p95 8.41 s, every repeat under 8.5 s; max 10.3 s) and with a wider margin at 14 (p95 7.81 s, max 9.2 s). C at 1 to 14 workers, ten queries at 300,000: 280.1, 152.4, 95.8, 70.4 and 61.5 µs per candidate against 342.0, 181.7, 111.1, 79.3 and 68.3 in D24.

**Regenerated for D26 (store 3.0).** The report was regenerated on the snapshots of the D26 scaling run (store 3.0, Parquet staging; same cohorts). Arm A, the matcher at 7dc3364, reads store 2.0, and 3.0 moved `evidence` out of `events`, so no relabelled view of the same files can serve it: arm A now reads its own 2.0 snapshot of each size, built by its own builder and converter from the same generator output (`benchmark_matcher.py --build-arm-a`, `--arm-a-snapshots`; `readable_snapshot` and its guard are gone with the view). The report checks that both snapshots hold the same rows in every column arm A's matcher reads, table by table (`arm_a_snapshot.same_rows`): equal at every size (1, 12, 116 and 344 s to check). Every per-query digest of arm B equals arm A's, `B_unpruned`'s and every C arm's at every size (50, 50, 10, 10), and candidate counts and listed results equal the D25 report's query by query. The report now also records, per query, the candidates time pruning proved `none`, the time it took, and how many the start summaries alone prove (`pruning` in each arm entry).

**Regenerated for D27 (store 3.1).** The report was regenerated on the snapshots of the D27 scaling run, with arm A on its own 2.0 snapshots (`same_rows` true at every size):
- *Results.* Every per-query digest of every arm, at every size and in the confirmation, equals the D26 report's.
- *Cost.* Arm B costs 279.1 µs per candidate at 300,000 (D26: 280.3), and 188.4 µs in the confirmation (188.3).
- *Confirmation.* C at 8 workers has p95 8.41 s (8.33 to 8.59 over the repeats) and max 10.3 s; at 14 workers p95 7.05 s (7.01 to 7.90) and max 8.1 s; the query process holds 0.86 GiB. The D21 target holds at both counts.

**Regenerated for D30.** The report was regenerated on the snapshots of the D30 scaling run, with arm A on its own 2.0 snapshots, rebuilt (D27's identifiers).
- *Results.* B, `B_unpruned` and every C arm are byte-identical at every size and in the confirmation. B differs from arm A on 24, 30, 5 and 5 queries (of 50, 50, 10, 10). Arm A runs the code before D21 with the old `last` and letter-timed mentions, and its worker draws its queries with its own converter. `verification/d30-attribution-report.json` (`tools/d30_attribution.py`) reproduces arm A's digest on every query with this tree on letter-timed snapshots, with D30's switches off, and localizes each change to the stage of the `last` order, the order rule or the mention timing, in two orderings. Arm A's `same_rows` is false in `events` and `concept_postings` only, the mention starts.
- *The D21 target, after the review of D30.* The first D30 run missed it (p95 13.05 s at 14 workers). The review found the added time in the repeat search of unsafe `first` and `last` steps, mostly arc consistency, and three levers that change no output were built (a sweep in `_Arc.revise`, no exact phase in the repeat search, a direct certainty test). Every per-query digest of this run equals the first run's. At 14 workers the confirmation's p95 is now 9.46 s (9.44 to 9.49) and its maximum 10.2 s, with a 0.83 GiB query process: met, with a 5% margin. At 8 workers, p95 11.70 s, maximum 13.1 s: missed. Arm B costs 231.7 µs per candidate in the confirmation (engine 94.9; D28: 189.2, engine 57.7). The D32/D33 plan names the next levers.
- *Status mixes* are now in each arm's entry, with the incomplete `none` results counted apart by note (`incomplete_none_by_note`): in the confirmation, 114,270 `none` results whose relaxed search the order rule left undecided.

**Regenerated for D31, second attempt.** On the snapshots of that scaling run, with arm A on its own 2.0 snapshots, rebuilt.
- *Results.* B, `B_unpruned` and every C arm are byte-identical at every size and in the confirmation. B differs from arm A on 23, 30, 5 and 5 queries; `verification/d30-attribution-report.json` reproduces arm A's and D30's digests on every query and localizes each move, and classifies every result D31 moved by the engine's own decision: all from undecided (decision log, D31).
- *The confirmation* (`--confirm`, as before): 14 workers p95 9.89 s (9.34 to 10.17), max 13.25 s; 8 workers 9.87 s, max 13.20 s; arm B 229.7 µs per candidate (D30: 231.7).
- *The paired confirmation* (`paired_confirmation`, new): this tree against 17728fc, 30 queries, 4 repeats. At 14 workers the p95 ratio is 0.831, 0.843, 0.816 and 0.855 by pair, and this tree's p95 8.77 s (main's 9.90 s), max 12.02 s, 0.73 GiB; at 8 workers the ratios are 0.826 to 0.924 and the p95 11.56 s. The two codes agree on 27 of 30 queries (seeds 7, 26 and 29 moved). The verdict run before the regeneration, on the same snapshot, gave 0.804 to 0.875 (pooled 0.899) and 8.49 s; it is committed as `verification/d31-paired-verdict.json` (decision log, D31). Pooled over its four pairs the replication's ratio is 0.886. Both rest on the p95, the second-slowest of 30 queries.

**Regenerated for D28** (twice; figures from the second run, after the review fixes). The report was regenerated on the snapshots of the D28 scaling run, with arm A on its own 2.0 snapshots, rebuilt; they have D27's snapshot identifiers. `same_rows` is true at every size, and the new `arm_a_snapshot.columns_2_1` records 0 rows with `start_var`, `end_var`, `proper` or `shared_variables` set at every size.
- *Results.* Every arm's per-query result digests are now kept in the report. They are equal across A, B, `B_unpruned` and every C arm at every size (50, 50, 10, 10), and across B, `B_unpruned` and every C arm in the confirmation (30 of 30).
  - Arm A's code and snapshots are D27's, so B's results equal D27's at every size.
  - In the confirmation, seeds 0 to 9 equal the main run's arm A digests. Seeds 10 to 29 equal D27's by candidate counts and listed results only, since D27's report kept no digests.
- *Cost.* Arm B costs 278.6 µs per candidate at 300,000 (loading 162.8, engine 82.6; D27: 279.1), and 189.2 µs in the confirmation (188.4).
- *Confirmation.* At 8 workers, p95 is 8.39 s (8.35 to 8.72) and max 10.3 s. At 14 workers, p95 is 7.26 s (7.22 to 7.32) and max 8.8 s, at 35.2 µs per candidate, with a 0.86 GiB query process. The D21 target holds at both counts.
  - The first D28 run gave p95 8.95 s at 14 workers, slower than its own 8.51 s at 8 workers.
  - A rerun then, into a scratch copy, was not committed and does not by itself establish run-to-run spread. The cause of the difference between the two committed runs is not established.

| 300,000 patients, ten queries | D25 report | D26 |
|---|---|---|
| B: µs per candidate end to end (engine, loading) | 279.6 (83.9, 162.5) | 280.3 (83.5, 163.6) |
| `B_unpruned` | 343.9 (108.3, 203.7) | 345.5 (108.5, 205.0) |
| A, on its own 2.0 snapshot | 762.2 (388.7, 239.6) | 756.4 (385.6, 238.1) |
| C at 8 and 14 workers | 70.4, 61.5 | 70.7, 61.4 |
| B: pruned, of candidates with a window; by the start summaries alone; µs per candidate pruned | (not recorded) | 138,690 of 324,120 (42.8%); 138,360; 2.76 |

Taking `evidence` out of `events` did not make event loading cheaper: B's loading cost is 163.6 against 162.5 µs per candidate at 300,000 (+0.7%, within run-to-run spread), since the loader never selected that column and Parquet reads only the columns asked for. Over the ten queries the end summaries prune 330 more candidates (one query); per candidate, B costs 0.25% more than in D25.

*Confirmation (30 queries, 3 repeats, D26).* All 30 results byte-identical between B, `B_unpruned` and every C arm. Arm B 188.3 µs per candidate (D25: 189.9), p50 / p95 / max 9.3 / 49.9 / 55.8 s. C at 8 workers: p95 8.53 s (8.50 to 8.58 over the repeats), max 10.4 s (D25: 8.41 s, 10.3 s); at 14 workers: p95 7.71 s (7.09 to 7.94), max 9.0 s, query process 0.82 GiB (D25: 7.81 s, 9.2 s). The D21 target is met at both counts. Over the thirty queries pruning proves `none` for 915,060 of 2,526,690 candidates with a window (36.22%), 912,210 of them by the start summaries alone, the figure D25 measured ad hoc: the end summaries add 2,850.

**Regenerated for D24.** The report was regenerated on the snapshots of the D24 scaling run (execution store 2.1, same cohorts, new identifiers). Arm A's code reads store 2.0; it opens the 2.1 snapshots as the same Parquet files under a manifest relabelled 2.0 (`snapshot_view` in its arm entries, `readable_snapshot` in the benchmark; 2.1 only added columns), and its results equal arm B's byte for byte for every query and size. C equals B at every worker count and in the confirmation. Candidate counts and listed results equal the previous report's query by query. Arm B's cost per candidate at 300,000 is unchanged (342.7 against 344.5 µs; loading 204.0 against 206.7 µs). The confirmation at 14 workers gave p95 9.35 s (9.06 to 9.89 over the repeats), max 13.4 s and a 0.79 GiB query process, so the target is still met. At 8 workers p95 was 10.56 s (one repeat at 11.6 s) against 9.40 s before, on identical results and with 3.6% more cost per candidate, so **at 8 workers the target is no longer met**; the cause is not established. The recommended count stays 14.

**The paired confirmation (D31, second attempt; approved by the owner).** Between two regenerations of the confirmation, queries whose code had not changed ran 10 to 16% slower at 14 workers (D31), as much as the effects the "keep only if faster" rules judge. From D31's second attempt on, every such rule is judged by a paired, interleaved confirmation instead of a comparison with an earlier report: `tools/benchmark_matcher.py --paired-confirm --snapshots 300000=SNAPSHOT --paired-reference REF --large-queries 30` adds `paired_confirmation` (protocol `paired-interleaved-1.0`) to the report.
- *Two codes, same snapshot.* The reference is a git ref (default 17728fc, main before D31's second attempt), extracted into a scratch directory as arm A's code is; the candidate is this tree, or `--paired-candidate REF`. Both run the same seeded queries on the same snapshot, each run a fresh process with a warm pool, as arm C.
- *Interleaved.* For each repeat (`--paired-repeats`, default 4) and worker count (`--paired-workers`, default 14 then 8) the two codes run back to back, the reference first in even repeats and the candidate first in odd ones (ABBA), so drift that is slow against a pair falls on both.
- *Recorded.* Per-query paired times; each run's p95, maximum and total; per pair the ratios of p95 and of total time (candidate over reference), also split by which code ran first; the candidate's D21 target check over its own runs in the session (p95 pooled and by repeat, maximum, query-process memory) and the reference's absolute figures; the two codes' per-query digests compared, with each code's stability across its runs, and every digest of each listed where they differ (a change meant to move results).
- *What it can show:* whether one code is faster than another on this machine, measured minutes apart, and whether that holds in every pair and in both orders.
- *What it cannot show:* noise inside one run (a single slow query moves that pair's p95); drift faster than a pair; an effect of what ran just before that the two orders do not balance; another machine or day. With 30 queries the p95 is the second-slowest query, so two runs' p95s may be different queries. The absolute target is still judged on one session.

**Regenerated for D32** (decision log, D32). The report was regenerated on the D32 scaling snapshots.
- *Arm A* ran on its own 2.0 snapshots, rebuilt with D31's identifiers.
- *Committed settings:* every arm's per-query result digests equal the D31 report's at every size and in the confirmation (30 of 30, every arm).
- *Paired replication* against main (7f5930e): at 14 workers the p95 ratios are 0.943, 1.009, 0.934 and 1.047, this tree's p95 is 8.51 s, its maximum 11.40 s and its memory 0.80 GB. At 8 workers this tree's p95 is 10.05 s.
- *The verdict run* (`verification/d32-paired-verdict.json`) gave 14-worker ratios 1.010, 1.001, 1.001 and 1.001, with p95 8.10 s. D32's rule was no regression (each ratio at most 1.05), and both runs meet it. D32's new request fields are not in these queries.
- *The old sequential confirmation:* 14 workers p95 8.16 s, 8 workers 10.01 s, arm B 229.2 µs per candidate.

**Regenerated for D34** (decision log, D34), on the D34 scaling snapshots; the matching code is D32's, with the engine split so that a build loads no matching code.
- *Arm A* ran on its own 2.0 snapshots, rebuilt with the same identifiers as before.
- *Committed settings:* every one of the report's 1,170 per-query result digests equals the D32 report's, for every arm and size and in the confirmation; the confirmation's arms are byte-identical to each other (30 of 30).
- *Paired replication* against main (be8c975): at 14 workers the p95 ratios are 0.964, 1.011, 1.015 and 0.971; this tree's p95 is 8.56 s, its maximum 11.26 s, its memory 0.83 GB; the two codes give identical results on all 30 queries. At 8 workers the ratios are 0.984, 1.001, 1.001 and 1.221: in the last pair the candidate ran first and both codes were slower than in the three before (reference p95 11.06 s against about 9.8 s), so it is noise within that pair, which the protocol does not cancel (this tree's 8-worker p95 12.65 s pooled, 9.82 to 9.84 s in the other three repeats). No D34 rule judges latency.
- *The old sequential confirmation:* 14 workers p95 8.12 s, 8 workers 9.94 s.

**Regenerated for D48b** (decision log, D48b), on the kept D44 scaling snapshots, with arm A on its own 2.0 snapshots.
- *Results.* Exactly 7 of 1,170 per-query digests moved: seed 44 at 10,000 in every arm of this tree (B, `B_unpruned`, C_w1 to C_w14), its one patient decided; arm A and every confirmation digest unchanged.
- *The D21 target, by the paired protocol* (main at bcf4077 against this tree): at 14 workers p95 **9.61 s** (ratios by pair 0.999, 1.022, 0.973, 0.993), maximum 12.65 s, 0.74 GiB: met; 30 of 30 queries identical. At 8 workers p95 11.24 s: missed, as since D30. The hull check never fires on these 30 queries; its latency rule is `verification/d48b-search-latency-verdict.json` (searching queries at most 1.018 of main's time, control-normalised).

**Regenerated for D41: realistic search budgets** (decision log, D41), on the D34 scaling snapshots, with arm A on its own 2.0 snapshots, rebuilt (their identifiers equal D35's). Every arm, the confirmation and both sides of the paired run now run every query at the engine's default search budget, 40,000 (`budget_policy`), not the generator's drawn 1, 40 or 300; nothing else of a query changes.
- *Results.* Every query's candidate count equals D35's. Per-query digests moved exactly where the in-process trace found moved results, and nowhere else: arm B and every other arm of this tree on seeds 7, 19, 32, 35 and 40 at 1,000, those and seed 29 at 10,000, seed 7 at 100,000 and 300,000, and seeds 7, 19 and 29 in the confirmation. Arm A (the code before D21) moved on a subset (none at 1,000; seeds 7 and 32 at 10,000; seed 7 above), and B now equals A on seed 35, whose results B used to leave `unresolved`. B, `B_unpruned` and every C arm agree on every query at every size and in the confirmation.
- *The D21 target, by the paired protocol* (`paired_confirmation`, main at 6978f43 against this tree, both at the default budget; the engine and store code is the same on both sides): at 14 workers this tree's p95 is **9.30 s** (9.02 to 9.75 by repeat), its maximum 13.61 s and its memory 0.76 GiB: **met**, with 7% margin. At 8 workers p95 11.93 s: missed, as since D30. The two codes give identical results on all 30 queries; the 14-worker ratios are 1.011, 1.084, 1.041 and 1.038 (8 workers 1.112, 1.039, 1.014, 0.847), the spread of identical code in one session.
- *The sequential confirmation* (reported): 14 workers p95 9.44 s, max 13.50 s (D35: 10.01 s, 12.87 s); 8 workers 12.89 s (D35: 9.93 s); arm B 244.2 µs per candidate (D35: 249.3).
- *What the budgets cost* (`budget_policy_comparison`, this tree on both sides, the drawn budgets as reference, 14 workers, 4 repeats; it governs nothing): the two policies differ on exactly seeds 7, 19 and 29. The p95 ratios by pair are 0.990, 1.058, 1.020 and 0.975 (default 9.14 s, drawn 9.39 s pooled), the total-time ratios 1.00 to 1.05, and the unmoved queries' median ratio 0.993. Seed 19 costs 33 to 44% more at the default budget (6.3 to 7.1 s against 8.8 to 9.5 s), seed 7 2 to 9% more, seed 29 the same. The p95 hardly moves because, with the drawn budgets, another query was already about as slow as seed 19 is now.
- *Where the time went.* The p95 of 30 queries is the second-slowest. Seed 19 (budget 1 before, 195,270 candidates) is now that query at 14 workers: 7.27 s in D35's confirmation, 9.25 s here, as its 171 searches per 10,000 patients that used to stop at once now complete. Seed 7 stays the maximum; its searches now complete too, at about the same time with workers. The other moved seed, 29, is unchanged within noise.

### Limits of this evidence

- One machine, one DuckDB thread and one memory limit (4 GB). Thread counts and other limits were not swept at scale.
- The paired confirmation cancels slow drift between two codes, not noise within a run (above).
- Synthetic data. Beyond 10,000 patients the cohort is replicated, which multiplies candidates exactly.
- Ten queries at 100,000, 300,000 and 1,000,000 in the main runs, so their latency percentiles are coarse; the D21 target is judged on the 30-query, 3-repeat confirmation at 300,000.
- The diagnosis of the 1,000,000-patient failure (D23) comes from separate diagnostic runs of main's derive on a staged 300,000-patient cohort, under 1.2 GB as a stand-in for 1,000,000 under 4 GB, and from threshold runs on the first 100,000 to 300,000 of its patients; the earlier resident-memory diagnosis came from runs at 30,000 and 100,000 with the pre-fix generator. None of them is in the report.
- Replication flatters the snapshot size at 1,000,000 (above) and makes postings, candidates and match outcomes exact multiples; a cohort of a million distinct patients was not built.
- Resident memory is measured after each stage and as the process peak, so transient peaks inside a stage show only in the peak so far.

## Stage 2: the MIMIC-IV demo through the SULO adapter

`python -m patterns.mimic_store_ingest --input-dir DIR --dataset-id mimic-iv-demo-2.2 --workers 8` builds a snapshot from local `inputevents`, `icustays` and `d_items` files into the git-ignored `verification/execution-store-mimic-run/`. With no arguments it builds the synthetic fixture, [`examples/mimic-store-ingest/`](../examples/mimic-store-ingest/). With `--chartevents` it also reads `chartevents` by route (b) and streams the merged patients into the builder ([Chartevents](#chartevents-d27)); the synthetic combined fixture is [`examples/mimic-store-ingest-chartevents/`](../examples/mimic-store-ingest-chartevents/).

### Route

Every admitted row takes the canonical route (D8, D15):
1. `mimic_inputevents.stage` admits the rows.
2. Each admitted row becomes one pending claim, `mimic_claim_import.describe`, in a patient-local record claim store built as the importer builds one: one clock per patient, whose origin is the patient's earliest admitted start, and the importer's isolation certificate.
3. A caller-declared accept-all analysis policy (`caller_declared_accept_all`) accepts every claim. It is an analysis choice, not clinical review, and the labels say so.
4. `trajectory_graph_sulo.from_claims` selects the accepted claims through the patient-local graph route, and `ingest_rows` projects the snapshot.
5. `mimic_store_ingest.store_patients` maps the rows to this ingest contract, adds the excluded records and coverage, and `build` writes the snapshot.

A record claim store holds at most 32 claims, and a semantic policy declares at most 32 classes. So each ICU stay's claims are split, in source-record order, into stores of at most 32, and each store declares only its own items. D15 lists the other limits, and why the split changes nothing the store reads. On the fixture, a stay under the limit gives exactly the importer's store. After joining, every record id, source key and event id must be unique for its patient (`DUPLICATE_SOURCE_ROW_ACROSS_STORES`).

### Mapping the adapter's rows

| Adapter row (`trajectory-graph-sulo-ingest-1.1`) | Store ingest |
|---|---|
| `patient_id`, `clock_id`, `clock_origin` | `patient_id`, `clock_id`. One clock per patient; a patient whose rows name two clocks would be refused (`CLOCKS_NOT_REBASABLE`) |
| `start_us`, `end_us` (tightened, on the event's own clock) | `start`, `end` as `origin_us + start_us`, where `origin_us` is the clock origin's patient-local coordinate from 0001-01-01T00:00. Every MIMIC event is a closed interval |
| `start_var`, `end_var`, `proper` | `start_var`, `end_var`, `proper` (true for every row): the event's source variables, so events that share one, in one claim store or across a patient's stores, share it in the store too (D24) |
| `box_representable`, `non_box_constraints` | A patient the adapter marks not box-representable (a non-box source constraint) is left out and counted under `INGEST_PATIENT_NOT_BOX_REPRESENTABLE`, by the adapter's reason (`SOURCE_CONSTRAINTS_NOT_BOX_REPRESENTABLE`). `shared_variables` no longer refuses a patient (before D24 it did, as `SHARED_SOURCE_VARIABLE`) |
| `kind_class` and the concepts with a `semantic_fact` basis | `concepts`: the event kind's class and the source item class |
| The other concepts (`event_kind_closure`) | The closure: the kind class's ontology ancestors. The mapping checks that each event's closure reaches exactly the adapter's concepts, plus the item's grouping |
| (no adapter field) | Each item class's `d_items` category as its one ancestor (D14). `closure.bases` gives every concept's kind: `source_item_class`, `source_dictionary_grouping` or `ontology_closure` |
| `record_status`, `selection_state`, the claim support | The record fields (D26): `status`, `selection_state` (`accepted`), `claim_id` and `claim_sha256` from the claim support, whose digest must equal `describe()`'s |
| The importer's claim provenance | The record fields `recorded_at` (from `storetime`, when the row has one), `record_sha256` and `file_sha256` (the source row's and file's digests) and `source_table` (`inputevents`); no `available_at`, since the release carries no availability times |
| Evidence, claim supports, declared bounds, variables, concept bases | `evidence`, free-form, with `history_mode: retrospective`; since D26 it no longer repeats the record fields |
| `event_kind` | `kind` (`recorded_input_segment`). `source` is `inputevents:continuous_segments`, the admitted subset |
| (rows admission left out) | `excluded`: each row's item class and start, with its admission reasons |
| ICU stays | `coverage`, one period per stay; see below. Every `icustays` subject is a patient, with or without events |

### Labels (D6, D14)

The concepts are source item classes, `mimic-record-item/<itemid>`, never clinical concepts. Their ancestors are `d_items` categories, `mimic-record-item-category/<category>`, labelled `source_dictionary_grouping`; an item with no category gets none. The event kind's class and its ontology ancestors are structural.

Every `concept_closure` row carries the kind of its concept and its ancestor, and every `match` result carries the manifest's labels, so neither read alone looks like clinical concepts.

The manifest's `labels` say:
- `clinical_mapping_verified: false`;
- `concept_basis: source_item_class` and `ancestor_basis: source_dictionary_grouping`;
- `structural_concept_basis: ontology_closure`, the kind of the event kind's class and its ancestors;
- `source: inputevents:continuous_segments`, from `source_table: inputevents` under admission profile `mimic-inputevents-staging-1.0`;
- the admitted statuses (`ChangeDose/Rate|FinishedRunning|Paused|Stopped`) and order categories (`Continuous IV|Continuous Med`), and what admission leaves out;
- `coverage_basis: inferred:icustay`, and `extended_coverage_basis: inferred:icustay+records`;
- `history_mode: retrospective`, the acceptance, and where the excluded records are.

The dataset identifier is suffixed `:source_item_class`. The selection is retrospective, as released, with availability not applied.

### The admitted subset and excluded records

Admission keeps continuous IV and medication segments with four statuses. In the demo it drops 9,424 of 20,404 rows, mostly drug pushes and boluses. If the store held only the admitted rows, a query on an item that a patient's source recorded only in dropped rows would come back `none`, and that `none` would be false against the source. The demo has 257 such (patient, item) pairs, over items the store's events do carry, and 1,254 over all items.

So every dropped row is kept in `excluded_records`, as its item class, its start and its admission reasons:
- An exact duplicate of another row adds nothing.
- A row with an unreadable start covers all time.
- A row whose item the dictionary does not hold has no concept, and is only counted.
- Item classes seen only in dropped rows join the closure, so a query naming one is answered rather than refused. No source records them, so every patient's `none` on them is `not_comparable` (`NO_SOURCE_RECORDS_CONCEPT`).

`match` then qualifies every result an excluded record could have changed, with `ADMISSION_EXCLUDED_RECORDS` (rule `excluded_records_scope_v2`, under [Comparability](#comparability)). A `none` or a displaced `first` or `last` target becomes `not_comparable`; a `relaxed` becomes `unresolved` with its match beside it; a `possible` becomes incomplete; a `possible` match beside `unresolved` is marked (D44b). Structural classes, which excluded records cannot carry, are refused as query concepts.

### Coverage, patients without admitted rows, and refusals

- **Coverage** is one period per ICU stay, intime to outtime, basis `inferred:icustay`. Where a stay's own admitted records start before intime or end after outtime, the period is widened to hold them, with basis `inferred:icustay+records`. The demo has 53 such records, by up to 503 minutes (median 4), and they widen 16 of the 140 periods. The alternative, reporting them as incomparable, would call a record the source evidently made a gap in the source.
- **Patients and stays without admitted rows.** The 2 patients and 4 stays with no admitted rows are kept, with their coverage, like every other: the admitted subset covered those stays and recorded nothing in them. What the source did record there is in `excluded_records`, so a query their dropped rows could answer is `not_comparable`, not `none`. One of the two patients has dropped rows; the other has no inputevents rows at all, and stays `none`.
- **Refusals.** MIMIC claims carry no constraints between events and no shared variables, so the demo has no refusals. The fixture tests show refusal on a store with an added source constraint a box cannot hold and on a source row repeated across stores. A variable shared across two of a patient's stores is kept (D24): the store shares it, and `after` from 0 to 0 between the two events, given one uncertain start, is exact through the store as through the engine on the adapter's rows (possible without the sharing).

### The demo

[`verification/execution-store-mimic-demo-report.json`](../verification/execution-store-mimic-demo-report.json) holds aggregates only. It is regenerated from the verified demo files (D11) by `python -m patterns.verify_mimic_store_ingest --input-dir data/local-mimic/icu --workers 8 --census-workers 14`, which also checks the pinned file digests. The report binds its artifacts by digest for the provenance gate. Since D27 it also holds chartevents (`chartevents` in the report; see [Chartevents](#chartevents-d27)); `--no-chartevents` gives the inputevents-only run. The table below is the inputevents part, which D27 left unchanged figure for figure.

| inputevents | Count |
|---|---|
| Source rows, admitted | 20,404, 10,980 |
| Claims, claim stores | 10,980, 424 |
| Patients (with events) | 100 (98) |
| ICU stays (with claims), coverage periods (widened by records) | 140 (136), 140 (16) |
| Events | 10,980 |
| Excluded records (table rows, identical ones counted once), patients holding some | 9,424 (9,398), 99 |
| Item classes (only in excluded records), groupings | 159 (83), 6 |
| Refused patients | 0 |
| Table rows before D27 (inputevents alone): `event_concepts`, `event_evidence`, `concept_postings`, `concept_closure`, `source_concepts` | 21,960, 10,980, 1,412, 330, 84 |

The snapshot identifier is `54dbd42faf5c53759eee8d3fa6045ac540839452f1eb450b04b55c1dd188bf4b` (profile `execution-store-3.0`). It changes whenever the converter or the store builder changes, or the rows they produce do. Regenerated for D24, every figure of the report is unchanged; only the identifiers changed (the snapshot id, the input digest, the adapter's ingest profile and the bound artifacts' digests), since the events now carry their variables and `proper`. Regenerated for D25 (time pruning, ingest normalisation, `EMPTY_PROPER_EVENT`), every figure is unchanged again, the input digest included (`8e24100f…`: the demo's events name source variables and are all proper, so normalisation leaves them as they are); only the snapshot identifier and the bound artifacts' digests changed. The 500-query differential ran with time pruning on, with no mismatch. Regenerated for D26 (store 3.0), every figure is unchanged again; the snapshot gains the `event_evidence` table (10,980 rows, one per event), and the input digest changed (`ec0612b1…`), since each event now carries its record fields beside an evidence object that no longer repeats them. The differential ran with the end summaries on, with no mismatch. Regenerated for D27 (store 3.1, chartevents joined): the snapshot identifier is `0eb0323b…`, the input digest `7a0dd1fd…`; the inputevents figures above are unchanged, and the store's tables, the differential and the timings below now include chartevents (the D26 run's figures follow, for the record).

**Raw times.** Every one of the 10,980 events has its start, end and recorded time checked against its raw source row, to the microsecond, with no mismatch.

**Differential** (the D26 run, inputevents alone; for D27's, with chartevents, see [Chartevents](#chartevents-d27)). The verifier runs 500 seeded queries of 2 to 4 steps over source item classes and their groupings. Each query is shaped around one anchor patient's events, with gaps in minutes, first and last occurrences, widenings, `extend_max`, cycles and `during`. Every query runs over all 100 patients three ways:
- the store path;
- `exhaustive_match` over the whole ingest;
- the engine over each patient's adapter rows directly, without the store mapping or either comparability rule.

Of the 50,000 patient results, none mismatch on either comparison, and the candidate filter drops no match. Against the adapter rows, decisions are compared, not only statuses: binding, relaxations, cost and certainty, for the 1,902 results whose binding survives. Where the store's rules changed a result, it must follow from the admitted-only engine result as the table above says.

| Status | Results |
|---|---|
| `exact` | 1,288 |
| `relaxed` | 22 |
| `unresolved` (592 of them `ADMISSION_EXCLUDED_RECORDS`) | 594 |
| `none` | 10,262 |
| `not_comparable`, `ADMISSION_EXCLUDED_RECORDS` | 27,817 |
| `not_comparable`, `NO_SOURCE_COVERAGE` | 7,508 |
| `excluded` | 2,509 |

The excluded-records cases, out of the admitted-only engine's 1,644 exact, 818 relaxed and 45,027 `none` results:

| Case | Results |
|---|---|
| `none` to `not_comparable` | 27,257 |
| `first` or `last` target displaced, to `not_comparable` (356 exact, 204 relaxed) | 560 |
| `relaxed` to `unresolved` with the match beside it | 592 |
| `possible` made incomplete | 0, since every recorded MIMIC time is exact |

The 22 relaxed results that stand use 24 concept widenings; the 592 relaxed matches carried beside `unresolved` use 582 widenings and 31 extended maxima. The filter keeps 16,210 of the 50,000 patient results for the matcher.

Most `none` results become `not_comparable`, and most relaxed ones `unresolved`. That is what the subset costs: 99 of the 100 patients have dropped rows, mostly of common items, and under scope `any` a dropped record at any time could have bound a step.

**Timings**, on one laptop with CPython 3.12 and DuckDB 2.0.0:

| Step | Time |
|---|---|
| Admission and claim stores | 0.7 s |
| 424 stores through isolation, acceptance, the graph route and `ingest_rows`, 8 worker processes | 62 s (about 480 CPU-seconds) |
| Mapping, excluded records and coverage | 0.3 s |
| Building the snapshot, content check included | 2.1 s |
| Opening it with the file check | 0.02 s |
| Differential (500 queries, three paths) | 155 s (D26 run; 154 s in the D25 run, 162 s in the D24 run) |

### Chartevents (D27)

`chartevents` joins by route (b). `python -m patterns.mimic_store_ingest --input-dir DIR --dataset-id … --chartevents` streams the merged patients into `StoreBuilder`. The demo verifier runs a census on top of that.

- **Rows from claim identity.** `mimic_chartevents` reads the file in two streaming passes. The first hashes the compressed and decompressed bytes and collects item ids. The second refuses a changed file and spills rows to per-patient shards, with at most 64 files open at once. Each patient's rows are then admitted by the measurement importer's rule (`admit`) and cut, per ICU stay and in record order, into claim stores of at most 32. Each admitted row's `describe()` claim gives its store row through `claim_fields` and `store_row`:
  - a point event at the clock origin's coordinate plus the claim variable's offset;
  - D26's record fields (status `recorded`, selection state `accepted`, claim id and digest, source table `chartevents`, the source row's and file's sha256, and the recorded time where there is a storetime);
  - free-form evidence, with the clock origin, record number and keys;
  - one series row.

  The source is `chartevents:numeric_measurements`, and the concept is the item class `mimic-record-item/<itemid>` with its d_items category as its only ancestor (D14).
- **Excluded records and coverage.** A row admission leaves out is an excluded record: its item class and charttime, or all time if the charttime is unreadable, with its reasons. Exact duplicates and rows naming an unknown item are only counted. Coverage is one period per ICU stay that holds any chart row, widened to the stay's own points. A stay without a single chart row is not covered by chartevents.
- **The merge.** Each patient's inputevents and chartevents parts are joined: events (ids disjoint by prefix), coverage and excluded records per source, and series. Both sources name the clock `patient_<id>`, each with its importer's origin. Store times are coordinates on the patient's naive local calendar, not absolute instants; both importers convert with the same `patient_local.coordinate`, and MIMIC shifts all of one patient's tables by one date shift, so the two sources' coordinates lie on one calendar and nothing is rebased. Each event's origin is provenance in `event_evidence`. (`CLOCKS_NOT_REBASABLE`, inside the inputevents route, is for adapter rows of one patient on clocks the converter cannot place on one calendar, and still refuses.) A patient inputevents refuses is refused as a whole: its chartevents rows are left out and counted, never stored as a chart-only patient. With chartevents, the labels say `sources` instead of `source`, chartevents' own labels carry a `chartevents_` prefix, and the labels both sources set must agree, except the coverage bases, which differ on purpose (chartevents' are `inferred:icustay_with_chart_rows` and `…+records`).
- **Evidence staging.** Since 3.1 the builder's evidence stage also flushes at 32 Mi buffered characters per open part (`stage_evidence_chars`), so Python holds at most about 8 × 32 Mi characters of evidence (one stage per open part, at most one part per bucket), whatever an event's evidence weighs; like `stage_rows` it cuts files, never tables.
- **Checks.**
  - The **raw-row check** (`mimic_chartevents_raw_check`) recomputes every chart row from the raw CSV, independently of the converter: item class, time, recorded time, spelling, unit, micro-unit value, row digest and record number. It accounts for every row exactly once. It also recomputes chartevents' coverage from the raw rows and `icustays` and compares it with the ingest's and the built store's coverage rows; it does not check an excluded record's `reason`, which is admission's.
  - The **round trip** (validate, encode, decode, digest) runs on every claim store.
  - **Route (a)** sends every claim store through the measurement graph route, and its rows must equal the bulk rows field for field and the rows read back from the built store.

  Route (a) shares the row mapping with route (b), so its agreement says nothing about that mapping. The raw-row check is the evidence for it. For full MIMIC-IV the design is a deterministic sample of stores (`mimic_chartevents_check.Sampler`): 1% by hash, 2 per bucket, and one per stratum. The demo is a census.

**The demo** (`verification/execution-store-mimic-demo-report.json`, regenerated with `--workers 8 --census-workers 14`). All figures are aggregates.

| Chartevents | Count |
|---|---|
| Source rows (pinned file), admitted as events | 668,862, 150,051 |
| Unsupported, invalid, duplicate rows | 518,809, 2, 0 |
| Excluded records: 518,809 unsupported plus 2 invalid rows; table rows after identical records merge, inputevents' 9,398 included | 518,811; 448,419 |
| Claim stores (at most 32 claims) | 4,753 |
| Item classes (rows name), groupings | 1,318, 29 |
| Coverage periods (widened by own records), chart events outside their stay | 140 (134), 1,200 |
| Series rows (micro-unit value null) | 150,051 (0) |

| Check | Result |
|---|---|
| Raw-row check, every row | 668,862 rows: 150,051 events and 518,811 excluded records, each the raw row's own content; no field mismatch, no excluded-record difference; chartevents coverage recomputed from the raw rows and icustays: 140 periods, equal to the ingest's and the built store's |
| Round trip, every store | 4,753 of 4,753 |
| Route (a), every store | 4,753 stores, 150,051 claims; every row equal field for field; isolation verified on all 4,753 |
| Graph rows against the built store | 4,753 stores, 150,051 events, 0 mismatched |
| Differential, 500 queries × 100 patients | 50,000 results: store against reference 0 mismatches, against the route-(a) engine rows 0, dropped matches 0; 4,365 bindings compared |
| Exhaustive slice, first 50 queries | 5,000 results; `prepared_reference` equals `exhaustive_match` on all of them |

- **Store tables.** events 161,031 (10,980 inputevents, 150,051 chartevents); event_concepts 172,011; concept_postings 8,891; concept_closure 2,995; source_concepts 393; coverage 280; excluded_records 448,419; series 150,051.
- **Identity.** The snapshot identifier is `9730e87b…` (profile `execution-store-3.1`; D27: `0eb0323b…`), and the input digest is `7a0dd1fd…`. Regenerated for D28, every figure is unchanged, the input digest included; the report gains `value_differential` ([Value conditions](#value-conditions-d28)), and the whole run took 1,364 s (regenerated twice; the second run, after the review fixes, also keeps `route.source`). Regenerated for D30 (the engine's `first` and `last`, decision log), every figure is unchanged, the input digest included: every MIMIC time is exact, so `last` picks the same events and every target is certain. The snapshot identifier is `c4f41d29…` (the builder's digest changed), and the run took 1,439 s.
- **Inputevents is unchanged.** Its counts, refusals, admission summary and raw-time check equal D26's report figure for figure.
- **Why the differential's mix is not comparable with D26's.** The query generator now draws from the item classes of both sources, and coverage includes chartevents. The status mix is: exact 3,287; relaxed 44; unresolved 1,038 (1,034 of them for `ADMISSION_EXCLUDED_RECORDS`, the other 4 `SEARCH_BUDGET_EXHAUSTED` from queries whose drawn search budget is 1, seeds 11 and 264; D40, D41); none 9,891; not_comparable 33,233 (26,081 `ADMISSION_EXCLUDED_RECORDS`, 25 of them engine `none` results whose relaxation search stopped at a drawn budget of 1, D40; 7,152 `NO_SOURCE_COVERAGE`); excluded 2,507.
- **Exclusions dominate, as D18 predicts.** Excluded records of the two sources together turned 25,211 `none` results not comparable, displaced 870 first or last targets and made 1,034 relaxed results unresolved; the report does not attribute them per source.
- **Timings** (one run, M4 Pro):
  - route (b) 20.2 s;
  - census 522 s on 14 workers (the round trip and route (a) on every store; the tail is the largest patient's stores, run in one worker);
  - store build 17.8 s; graph rows against the store 8.9 s; raw-row check, coverage included, 3.0 s;
  - differential 532 s (D26: 155 s, without chart events);
  - whole run 1,166 s; 6,313 CPU-seconds of the verifier and its workers and a 2.2 GB main-process peak (the report's `resources`).

### Next

- **Store 2.x (after D20).** In order:
  - an evidence table and the D5 typed event columns: done in D26. The expected gain did not happen: event loading is unchanged (the loader never selected `evidence`, and Parquet reads only selected columns), and content verification is 24% slower at 1,000,000 because the evidence table adds rows. What 3.0 gains is typed, validated record fields for selection modes and status filtering;
  - bucket-level roots so that an append rebuilds and rehashes only the buckets it touches (the per-bucket derive of D23, which lets 1,000,000 patients build, is done: [Scaling](#1000000-patients-before-and-after-d23));
  - matching, the next wall per D19 step 3.
- **`chartevents`**: done in D27 by route (b), with a census on the demo ([Chartevents](#chartevents-d27)). Value conditions in the match request (stage 2) are done in D28 ([Value conditions](#value-conditions-d28)). Next for it: textual and unitless measurements, unit equivalence and reviewed item mappings (stage 3).
- **The mockups on the store** (D29). Stage 1 is done: a mockup page queries a locally built demo store with aggregate counts only, serving it only if it holds the open demo's own patients, and the synthetic cohort in a store is compared with the trajectory page (`demos/mockups/README.md`). Stage 2 is done (D37): the trajectory page matches in a store of the synthetic cohort by default, through its own translator; what the store cannot express (gene steps, hedged text, counts over stated text, "coded only" where letter mentions would still be read) is refused by name and matched in the browser, labelled. D39 built "coded only" for every step (profile 1.3); the translator writes it when asked, and by default still refuses it, since D39 missed its usefulness bar on the Event frequency template. D42 added gene steps under "coded only" (a joint profile, sound and useful), likewise written only when asked. D45 measured turning both on by default and found them ready; the flip is the owner's decision. Stage 3 waits for the hosting decision.
- **A Merkle input digest** (`patterns/merkle_patients.py`, built and tested, D27): wired in only when incremental appends exist; until then the flat D20 digest stays the identity.
- **Time pruning** on the posting summaries: done in D25, with a differential of pruning on against off, and on end summaries for a `during` relation's grace in D26 ([Time pruning](#time-pruning-d25-d26)).
- **Per-bucket joins.** The candidate patient and event lookups are `IN` lists over the candidate set today. At full scale they become joins against a candidate table, one bucket partition at a time.
- **Event columns and an evidence table:** done in D26 (store 3.0, [Tables](#tables)).
- **A tighter exclusion test.** The exclusion rule reads only the query's scope. Reading anchor relations too would turn fewer `none` results incomparable, but only once differential tests cover it.

## Deliberately not done

- **D7.** There are no embeddings, Postgres or Rust engine. Information content per snapshot will come from posting counts, which are stored, but stage 1 computes none. An approximate-nearest-neighbour index is added only if recall at full scale needs it. A Rust engine would be a second implementation over the same Parquet, with this Python path as its reference.
- **Not in stage 1:**
  - bitmaps;
  - anchor tables;
  - bitemporal selection (`available_at` is recorded, not applied);
  - partition-parallel workers;
  - streaming results.

```sh
python -m pip install -r patterns/requirements.lock.txt -r patterns/requirements-store.lock.txt
python demos/mockups/synthetic/generate.py --output /tmp/cohort.json
python -m patterns.execution_store synthetic /tmp/cohort.json /tmp/store   # prints the snapshot directory
python -m unittest -v patterns.test_execution_store
```
