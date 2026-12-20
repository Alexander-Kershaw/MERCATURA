# Future Hardening - Advanced Testing, Data Integrity and Resilience

## Intentions

The initial hardening increments established a number of improvements to the testing aspects of the project including: increased coverage and coverage floors in CI gates, structured tests with Hypothesis, scoped automated discovery mutation compaigns, and a curated profiling compaign.

This improvements have increased the testing quality, but does not yet prove the correctness or operational resilience of distributed ingestion work, storage, workload exections, contract evolution or recovery. This roadmap is a decision framework for building deeper verification when the discussed capabilities are implemented.

Currently, the next engineering work is logical profiling, uncovering candidate keys and relationships, explict data contract generation, and establishing a governed landing to bronze ingestion. I will be writing focused tests for immediate new code, and the deeper hardening will be conducted later as to not further interrupt development of the core project deliverables.

## Design Principles

1. Test the risk as opposed to the the framework. Choose the simplest effective test oracle and avoid duplicating the same checks in several tools.

2. Pure computation benefits from property, differential and mutation tests. Interfaces benefit from contract and integration tests. Distributed state benefits from stateful, concurrency, recovery and real service tests.

3. Distinguish correctness from operability, data quality from software quality, and verified capability from project aspiration.

4. Make experiments deterministic where practical, bounded, repeatable, observable and safe. Run against disposable, isolated resources and synthetic or sanitized data, never production datasets or shared third party services.

5. Add CI gates only after measuring stable baselines. An unexplained test error, timeout or missing evidence is not a pass; performance and availability targets require workload-specific commitments, not arbitrary percentages.

## Future Hardening Plans

The following workstreams will ultimately be prioritised by relevance to the eventual state of the project, not every discussed route will be explored if it is deemed unnecesary.

### Stronger generative and oracle-based testing (highest priority)
Trigger: logical parsing, candidate key/relationship inference, financial transformations and ingestion validation.

Extend Hypothesis beyond the existing discovery/profile tests. Generate both valid and invalid values using realistic declared constraints: dates including leap days, timezone semantics, decimal scale, multilingual Unicode, nested data, missing and explicit null, duplicates, schema evolution and bounded numeric extremes. Build separate strategies for valid and invalid cases.

Use differential testing with independent reference models: small pure Python/Decimal/Fraction or separately written SQL for statistical and monetary results. For later transformations compare small canonical datasets across DuckDB and Spark where their semantic contracts agree. Explicitly distinguish null, NaN, JSON types, ordering, timestamp resolution and decimal overflow policies, considering that engine agreement is not proof if both share a wrong assumption.

Use metamorphic testing where exact expected outputs are expensive: changing row order must preserve unordered aggregates; partitioning followed by correctly recombined totals must conserve additive measures; replay must not duplicate a logically identical delivery; currency translation must preserve original source amounts. Do not assert invariance for intentionally order sensitive features.

Acceptance: every critical new contract has positive, negative and boundary cases; relevant generative tests exercise defined invariants with reproducible failure examples; independent references agree within declared tolerances on a deliberately constructed small corpus. Skipped cases and unsupported domains are explicit, not silently excluded.


### Coverage guided fuzzing (high priority)
Trigger: JSONL parsing, logical interpretation and external metadata ingestion have stable, well defined error contracts.

Evaluate Atheris on Linux with the locked Python version. Begin with the narrow pure Python parsing/normalization boundary rather than starting Spark or a cloud service on every invocation. Seed the corpus with synthetic schema documents, escaped JSON Pointer paths, multilingual text, truncated JSON, invalid UTF-8, mixed scalars, boundary decimals and nested records. Atheris uses execution feedback to explore new paths; Hypothesis remains the tool for semantically constrained input generation and shrinking.

Define successful acceptance, intentional validation rejection and unexpected failure separately. For accepted data require no silent truncation and relevant round-trip/partition invariants. Limit byte size, depth, runtime, memory, corpus retention and output content; do not feed arbitrary bytes to a live system. Unexpected crashes, hangs or escaping/interpretation failures require triage; minimized reproductions become ordinary regression tests. If native DuckDB or other extension fuzz instrumentation is impractical, make that limit explicit and test native integration with bounded inputs separately.

Acceptance: seed corpus passes; a deliberately introduced benign parser fault is detected in an isolated copy; time budgeted exploratory campaigns emit reproducible findings or clean completion. Keep fixed regression corpus in PR CI, longer coverage guided campaigns scheduled. Zero findings from a bounded run is not proof of safety.

### Expand mutation testing beyond discovery (high priority)
Trigger: profiling semantics expand, and Bronze/Silver transformations have stable contracts.

Preserve the existing discovery campaign (95% raw floor) and 18 curated profiling sentinel defects. Expand the scoped automated mutation campaigns to logical evidence validators, key/relationship inference, contract enforcement and ingestion metadata; measure each new scope independently before selecting floors. Use AST/SQL-aware or curated semantic mutations for critical Spark/DuckDB transformations where generic Python operators do not express the business change. Avoid testing irrelevant formatting trivia. Apply deliberate defects only in temporary or disposable copies with passing baselines and source integrity checks.

Track raw killed/total, survived, no-test and anomaly counts separately by module and campaign. Classify each high risk survivor as real missing contract, assessed equivalent or diagnostic/out-of-contract; keep raw evidence and rationale. The existing 95% discovery floor is not automatically appropriate for every new campaign. New floors should be ratcheted from independent observed evidence.

Acceptance: all curated critical sentinels killed; genuinely behavioural survivors investigated and remediated or documented as residual risk; no incomplete/anomalous campaign accepted. Campaign scope, denominator and tool versions recorded. Compare trend only for equivalent scope.

### Data mutation and runtime data quality (highest priority once ingestion lands)
Trigger: an explicit data contract, quarantine/rejection behaviour and an auditable target table exist.

Introduce a deterministic synthetic defect corpus separate from the canonical estate. Create one named corruption at a time with an expected outcome, then useful combinations where contracts interact.

| Defect family | Example | Expected outcome under an explicit contract |
| --- | --- | --- |
| Structural drift | Remove/rename field; incompatible type | Detect version mismatch; reject or route under compatibility policy |
| Population | Duplicate or missing record; explicit null vs absent value | Correct quality finding, deduplicate only under declared rules or quarantine |
| Relational | Orphan order item; duplicate business key | Identify violation, preserve raw record and provenance |
| Financial | Payment amount mismatch, incorrect currency scale | Fail reconciliation or quarantine according to policy; no silent coercion |
| Temporal | Late/duplicate event, inverted interval, ambiguous timezone | Apply documented event-order/conflict policy, retain source and reason |
| Manifest/integrity | Changed content at same path, count or digest mismatch | Detect delivery mismatch; prevent publication as verified |
| Volume/shape | Oversized record or extreme skew | Bounded failure or supported processing; no silent loss |

Select quality technology to match the runtime: GX Core for reusable expectation suites, validation and evidence when it integrates cleanly; Databricks native pipeline expectations if Lakeflow declarative pipelines are adopted; SQL reconciliations for cross dataset and domain rules that need explicit queries. Avoid duplicating each rule in GX, SQL and platform expectations merely for breadth. Review Open Data Contract Standard (ODCS) when specifying contract metadata, not as a replacement for validation execution.

Measure defect detection recall = detected labelled defects / injected labelled defects, and false positives on clean fixtures; report severity and per-rule counts. Measure handling correctness separately: a detection is insufficient if the wrong rows are discarded or source data is altered. For selected critical sentinels require detection and expected disposition, with clean fixture accepted. Retain evidence of each injected row identifier, rule, expected/actual disposition and relevant reconciliation.

Acceptance: all critical labelled defects detected and routed as specified, clean reference corpus accepted, no silent loss/duplication, audited input = accepted + rejected/quarantined under explicitly defined counting semantics. Baseline broader detection/false-positive rates before setting targets. Raw landing data remains immutable.

### Stateful, concurrency and transaction testing (highest priority once ingestion is stateful)
Trigger: ingestion journal/checkpoints, Delta transaction writes, deduplication or change application exists.

Use Hypothesis `RuleBasedStateMachine` with a deliberately simpler in-memory reference. Generate sequences such as deliver, ingest, retry, fail, restart, re-deliver, correct, late-arrive, merge and reconcile. Hypothesis can reduce a failing sequence to a reproducible smaller one. For inventory/payment lifecycle code, generate valid and invalid transitions rather than arbitrarily treating any order of states as valid.

Verify invariants after each transition: unique logical delivery keys; replay idempotency under the published identity definition; exactly once effect where claimed, not an unsupported claim about delivery guarantees; monotonic progress only after durable success; no half published result; raw provenance retained; deterministic results under allowed ordering. For streaming, include bounded out-of-order event time, checkpoint recovery, duplicates and watermark behavior under the actual contract.

Add controlled concurrent scenarios with barriers, deterministic event traces and repeated schedules: two workers claiming the same delivery; conflicting updates; stale readers; retry after commit before acknowledgement. Test actual Delta behavior for conflicts and transaction atomicity, not just application mocks. Use PySpark native assertions on tiny tables and inspect transaction versions/log and final data using supported APIs. No unsupported claims about cross table transactions.

Acceptance: selected failure/concurrency schedules and generated operation sequences reconcile to the model; documented retry/conflict outcomes; no data loss, duplicate logical effects or unacknowledged partial publication in tested scenarios. Record failing seed and action trace.

### Integration, contract and end-to-end testing (high priority)
Trigger: each actual external system or storage integration is introduced.

Retain pytest as orchestrator. Use Testcontainers for Python when real disposable PostgreSQL/Kafka or other container compatible dependencies are warranted. Use small Spark/Delta local integration workloads with the target runtime compatible versions. For external API clients, Schemathesis can generate contract driven positive/negative requests from OpenAPI, and Pact is worth considering if independently evolving producer/consumer services justify interaction contracts. Neither replaces dataset contracts or real cloud acceptance. Do not introduce an HTTP API, Kafka or multiple test frameworks solely to use a tool.

Azurite can exercise selected Azure Blob/Queue/Table behaviour locally, but Microsoft documents that it does not emulate ADLS Gen2. Keep focused real Azure/Databricks tests for ADLS Gen2, Unity Catalog grants/volume semantics, OIDC identity, storage authorization and the target job runtime. Use dedicated isolated dev/test names, scoped non-admin identity, synthetic records, TTL/cleanup and budget/time limits.

Acceptance: representative full path from source delivery to verified Bronze output succeeds; manifests, row counts, hashes and provenance reconcile; rejected input behaves per contract; representative replay succeeds; negative authorization and failure cases cannot write outside allowed boundaries. Local success alone is insufficient for a cloud claim.

### Resilience, recovery and controlled chaos (high priority after E/F)
Trigger: connector retries, orchestrated jobs and durable recovery exist.

Begin with predictable fault injection through pytest fakes, then Toxiproxy on disposable networked dependencies to introduce timeouts, latency, disconnects and interrupted transfers. Test crash-before-write, crash-after-write-before-checkpoint, duplicate delivery, temporarily unavailable source, expired credentials and corrupt manifest. Inject failures at explicit boundaries; do not tamper with actual security controls or production/cloud services.

Measure detection, retry limits/backoff, final data correctness, duplicate prevention, partial artifact cleanup, quarantine, recovery steps and observability. An eventual success does not excuse silent corruption or unbounded retries. Add operator runbooks for manual recovery, verification and safe replay. When the project genuinely needs broader chaos engineering, review platform-native fault injection in an isolated environment before adopting another service.

Acceptance: failure matrix states how each injected fault is detected, how the system responds and how final state reconciles. Tested recovery meets agreed RTO/RPO or records actual measurements and gaps; no arbitrary targets before workload/service requirements. No deliberate failures against production or unrelated infrastructure.

### Performance, scale and cost regression (high priority after representative pipelines)
Trigger: stable source volume, representative transformations and a credible baseline.

Use pytest-benchmark for bounded CPU-level operations and record repeatability; do not gate noisy shared runners with fragile single-sample timing. Measure full workloads separately: elapsed time, rows/second, input/output bytes, peak memory, spill, shuffle, skew, partition/file sizes and cloud consumption where available. Record commit, data seed/volume, engine version, configuration and execution environment. Distinguish warm/cold runs and use repeated measurements, distributions and controlled comparisons. Check results agree before comparing speed. A fast incorrect transformation is not an optimization.

Investigate slow paths using Spark plans/metrics, DuckDB profiling and appropriate query tooling; use Locust only if real service/API interfaces warrant concurrent request load tests. Distributed data throughput needs pipeline-scale experiments, not just HTTP request benchmarks. Consider scientific benchmark datasets plus selected deterministic Mercatura populations and pathological skew.

Acceptance: establish repeatable baseline and tolerance bands from observations before making performance a release gate; report median and tail variation where meaningful, throughput, resource/cost trade-offs, and correctness result. Re-run comparable workloads after material changes. Avoid uncontrolled cloud load or budgets.

## Execution Tiers and Evidence Policy

| Tier | Trigger | Selection | Policy |
| --- | --- | --- | --- |
| Required PR / build | Every relevant change | Fast examples, structured properties, independent coverage, curated semantic mutants, corpus regressions, small integration cases where stable | Block on correctness failures and incomplete required evidence; keep jobs bounded and credential-free |
| Scheduled verification | Daily/weekly as suited to cost | Expanded mutation, bounded fuzz campaigns, larger stateful exploration, standalone estate integration | Publish trends, minimized regressions and reason for any exception; alert/triage failures |
| Controlled cloud acceptance | Relevant deployment/runtime changes and milestones | Real Databricks/ADLS/Unity Catalog acceptance, transaction/recovery, isolated failure scenarios | Protected environment, least privilege, cleanup, budget limits and explicit authorization for destructive experiments |
| Performance experiment | Stable baseline and substantial change | Controlled workloads and comparative measurements | Evidence-first; ratchet only when variance and cost are understood |