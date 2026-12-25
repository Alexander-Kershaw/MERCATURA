# Automated Relationship Candidate Discovery Guide

## Building On Explicit Relationship Experiment

The previous increment included an experiment, running six exact relationships assessments. The experiment results showed that every eligible source row have a matched target tuple. See the below results summary table:

| Source → target | Eligible source rows | Distinct source tuples | Unreferenced target tuples | Target key status |
| --- | ---: | ---: | ---: | --- |
| order_items.order_id → orders.order_id | 406,468 | 221,000 | 0 | OBSERVED_UNIQUE |
| payment_attempts.order_id → orders.order_id | 240,837 | 221,000 | 0 | OBSERVED_UNIQUE |
| orders.customer_id → customers.customer_id | 221,000 | 41,784 | 8,316 | OBSERVED_UNIQUE |
| orders.store_id → stores.store_id | 112,260 | 66 | 0 | OBSERVED_UNIQUE |
| order_items.product_id → products.product_id | 406,468 | 500 | 0 | OBSERVED_UNIQUE |
| orders.order_id → order_items.order_id | 221,000 | 221,000 | 0 | DUPLICATE |

The first 5 rows of this summary table are demonstratably strong relationship candidates, although they still require proper semantic meaning reviewing and nullability rules before being interpreted into data contracts. In particular, $108,740/221,000$ orders ($49.2$%) have null `store_id`, all eligible store references resolve, and no missing or physically mismatched store references were recorded. The customer relationship references $83.4$% of customer identifiers; $8,316$ have no order in this snapshot. That is not necessarily inactivity, an orphan, or a fault.

A negative control was used, where the reverse direction was also tested, testing the bidirectionality of relationships. Therefore, the source to target relationships were flipped to target to source relationships. This was valuable as both populations had exactly the same set of order IDs, but the order-item target contained $114,895$ duplicate groups. Joining $221,000$ unique orders to order items on `order_id` would return $406,468$ rows in this complete snapshot. That direction is not a many-to-one foreign key association even though every source value matches. Consequently, direction, target uniqueness, and source participation must be distinct evidence.

## Candidate Selection Separation From Measurements

The actual candidate key selection was kept seperate from the relation measurements. To illustrate why, consider a data estate containing $n$ source datasets, constituting hundreds of data fields. This tends to represent a very substantial amount of data, long and wide tables that are quite resource intensive to scan completely. Testing every ordered cross-dataset field pair, and every permutation of composite key columns would be very costly, and would produce many incidental overlaps. Therefore, a bounded candidate selection planner derives a reproducible set of hypotheses rather than treating every possible source and target match instance as a business relationship.

The implementation consumes the discovery catalogue, an explicitly selected source dataset scope, and previously measured `KeySearchProfile` results for an explicitly chosen target dataset scope. No inference of target uniqueness derived from a schema, field names, or approximate cardinality is done. Only the minimal observed unique sets from the supplied profiles are considered, and since the profiles contain key width limits, this implicitly means that the candidate selection logic also has an appropriately limited key witdh search element which significantly decreases search overhead and unecessary candidate key lengths.

The version 1 heuristic is relatively conservative and enforces that: for every target key, an identical declared column name and matching string/integer domains on a different source dataset is required. Therefore, for valid relationship candidate shares column name and matches type between distinct tables.

## Scope and Selection

For each source dataset and each observed minimal key in each supplied target profile, the planner records exactly one decision. The order is source qualitifed name, followed by target qualified name, and then target key width, then column names. The classification of decisions are deterministic and are of the following:

| Reason | Meaning |
| --- | --- |
| SAME_DATASET | An exact-name mapping to the same dataset would be trivial identity inclusion. |
| SOURCE_COLUMN_NOT_DECLARED | At least one target key name is not declared by the source. |
| SOURCE_DOMAIN_UNSUPPORTED | All names are declared, but at least one is outside the key engine's supported string/integer domains. |
| COMPONENT_DOMAIN_MISMATCH | All names and supported domains exist, but one or more source/target domains differ. |
| CANDIDATE | All policy criteria are met; perform exact relationship measurement. |


The order above determines the reason when several exclusions apply. Presence, nullability, and source uniqueness are not the selection requirements, as a malformed or incomplete records is still worth investigating. The engine records its actual eligible population and orphans.

For a target key with components (code, tenant), source components must occur under those exact names and matching domains. A source field named customer_code cannot automatically match a target named code. Such aliases are outside the policy, not measured negatives.

The total number of manifest entries is the number of source datasets multiplied by the total measured minimal keys across supplied targets.

A supplied target profile with no minimal keys remains explicitly in target scope but contributes zero key combinations. A source or target not supplied remains unassessed. A target key wider than its key search policy is outside scope. The planner is complete only for this declared Cartesian candidate universe, not for all possible inclusion dependencies.

## Evidence Contracts and Execution

`RelationshipDiscoveryPolicy` records the versioned selection rule and limits. The default maximum is $4,096$ plan decisions and $128$ selected mappings. Both are explicitly bounded; no arbitrary truncation occurs. A budget failure raises `KeyScanResourceLimitError`.

`RelationshipSourceScope` records the source snapshot, declared names, and supported typed columns. `RelationshipTargetScope` records the target snapshot, searched maximum key width, and measured minimal key evidence. The planner reconciles supplied target profile catalogue identity, simulation, source fingerprint, row count, field scope and presence evidence against the catalogue.

`RelationshipCandidatePlan` records both scopes and every deterministic decision. Its validator reconstructs the decision manifest from scope metadata, preventing missing, reordered or forged selection reasons from silently producing a valid result. This does not independently authenticate declarations or raw evidence: the public planner derives metadata from the catalogue and the measurement engine checks the bytes.

The plan is reviewable before executing any relationship scans:

```python
plan = plan_relationship_candidates(
    catalogue,
    source_datasets=source_names,
    target_profiles=key_profiles,
)

result = execute_relationship_plan(
    catalogue,
    estate_directory=estate,
    plan=plan,
)
```

xecution verifies the catalogue and estate identity, rederives source metadata and validates target identity/domains, and recomputes the decision manifest. `RelationshipDiscoveryResult` validates that one result exists for every candidate in manifest order, the mapping and the source/target snapshots agree, and target kinds and counts agree with the measured target key. Even a partial or zero-coverage measurement is a valid completed assessment, because lack of inclusion is substantive evidence. A failed scan, changed snapshot, or exhausted resource budget aborts execution without a successful result. A plan with zero selected candidates can yield an empty result; it does not claim that the estate has no relationships.

## Trade-offs amd Future Development

Exact name matching substantially limits the combinatorial search and creates a transparent, reproducible baseline. It will miss renamed fields, aliases, compound keys needing transformed naming, and self-references. It may also select semantically unrelated fields that happen to share generic names and compatible types. Exact overlap may then reject them, or an accidental match may remain; neither case warrants automatic semantic approval.

The implementation never labels a candidate as a foreign-key constraint. Coverage status, missingness, physical mismatches, target key evidence and business grain are all retained. Reviewed relationship semantics can later form ontology edges with source snapshot provenance.

The planner itself does not read source bytes. Each selected relationship still uses two bounded file scans, revalidating both populations. No raw value cache or external grouping backend is introduced here. The cost is repeated reads for many candidates sharing the same target.

## Verification

The implemented tests exercise deterministic scope and mapping order, same-name/domain decisions, two-component mappings, missing and unsupported fields, stale key evidence, no-key target scope, partial and full inclusion, decision manifest verification, result identity and target-count reconciliation, resource exhaustion and mutation of source bytes.

All 15 of the focused tests passed with real synthetic JSONL catalogue snapshots, plus exhaustive comparison of all 64 combinations of absent/unsupported/string/integer declarations across three key-relevant fields against an independent selection oracle.



