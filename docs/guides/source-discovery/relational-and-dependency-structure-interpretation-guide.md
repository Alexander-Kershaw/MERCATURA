# Relational and Dependency Structural Interpretation Guide

## Motivations

The previous increment which covered grain hypothesis recovered 148 observed keys (71 singletons and 77 pairs) spanning all 30 source datasets. All of the source datasets have multiple observed minial keys. The 22 explicit hypotheses produced 15 exact observed unique outcomes, 5 duplicates, and one proven nonminimal unique set, and one proven incomplete set.
That evidence represents candidate structural facts extracted from source data scans, and is not yet a semantic model. For instance, an order is not an order item, and an assortment is not an avaliability snapshot. The simulator currently has one availability snapshot per assortment, so `assortment_id` is observed unique in `availability_snapshots`. The declared grain includes a snapshot date, meaning uniqueness of `assortment_id` alone need not survive additional snapshots.
In this increment, the objective was to reconcile key and grain evidence with the exact relationship measurements and the functional dependency measurements, brining a wealth of profiling evidence together and checking that its valid. 

## Observed Relationship Structure

A directional relationship measurement maps typed tuples from a source dataset to a target dataset. The discovery scope for doing this still uses the same-named compatible declared fields and observed minimal target keys. This means the candidate selection policy is bounded, the search considers compatible declared fields and the minimal target keys, rather than running an exhastive join discovery.
A single coverage percentage would have been insufficient. Therrefore the new `RelationshipContext` class derives three independent facts from existing exact counts extracted from previous profiling processes:

| Dimension | Interpretation |
| --- | --- |
| Source coverage | NO_ELIGIBLE_SOURCE, DISJOINT_ELIGIBLE_SOURCE, PARTIAL_ELIGIBLE_COVERAGE, FULL_ELIGIBLE_ONLY, FULL_SOURCE_POPULATION |
| Matched multiplicity | NO_MATCHES, SINGLE_SOURCE_PER_MATCHED_TARGET, REPEATED_MATCHED_SOURCE |
| Target participation | NO_TARGET_MATCHED, PARTIAL_TARGET_MATCHED, ALL_TARGET_MATCHED |

Source coverage: FULL_ELIGIBLE_ONLY means all eligible rows matched but some source rows were excluded (missing, null or physical mismatch). This does not imply all source rows match.

Matched multiplicity: target tuples are observed unique, so each matched source tuple maps to one target row. If matched source rows exceed matched distinct tuples, at least one matched target has multiple corresponding source rows. If the counts are equal, each matched target has exactly one source row in the matched population. Importantly, source duplicates might be confined to unmatched groups; using the overall source duplicate count to infer matched many-to-one cardinality would be wrong.

Target participation: matched distinct tuples equals the number of referenced target tuples because the target is observed unique. Unreferenced target tuples are independent of source coverage. Neither missing matches nor unused targets are automatically a defect.

These are finite-snapshot observations. For example, customer-to-order relationships may be semantically one-to-many while a particular small order sample shows at most one order per customer.

## Functional Dependency Context

The existing functional dependency counting logic already distinguishes between empty, not eligible, violated, incomplete, and observed populations. In this implementation, complete holds are split into `COMPLETE_VACUOUS_HOLD` and `COMPLETE_NONVACUOUS_HOLD`. An observed hold with repeated determinant groups has more informative support than one whose determinant never repeats.

A bidirectional singleton dependency $A → B$ and $B → A$ is reported only when both exact observations are complete and non-vacuous in the same dataset. This establishes a bijection between distinct observed value sets (with possible repeated rows), not a row key, global identity or a semantic synonym. Product ID and SKU are good candidates for review. Warehouse ID and warehouse code may have different lifecycle semantics even if they determine one another today.

A violated functional dependency is a rejected candidate unless there is an independently approved expectation that it should hold. An incomplete functional dependency is not upgraded to a complete assertion simply because no eligible violation was found.

## Reconciliation and Persistance

The new module `src/mercatura/profiling/structural.py` introduces:

- `RelationshipContext`: observed coverage, matched multiplicity and target participation derived from a RelationshipProfile.
- `StructuralProfile`: one GrainProfile and one completed bounded FD result per dataset, plus the complete estate RelationshipDiscoveryResult.
- `Interpretation` and validation functions, wider-run reconciliation, and bidirectional singleton dependency extraction.

The internal model requires a canonical common dataset scope. It compares catalogue, simulation, dataset, digest, file size (between relationship and functional dependency snapshots), row population, target minimal key evidence, and the functional dependency plan's original key search against the grain evidence. A relationship source count must agree with the exact measured key counts when the column set was measured. If it was pruned, the corresponding deduction must not be contradicted: complete nonminimal uniqueness, incomplete population, cardinality-bound duplication or empty population. Outside-width sets do not gain invented key-search evidence.

For complete population functional dependency measurements, the measured determinant cardinality and repeated group count must agree with exact key evidence when available. The distinct combined tuple count must likewise reconcile with an exact key measurement for that combined set. I deliberately do not equate a joint eligible subset's functional dependency determinant count with the full determinant count if the dependent excludes rows.

External `validate_structural_profile(catalogue, report)` requires full catalogue coverage, reconciles each grain profile, and rebuilds the deterministic relationship and functional dependency plans against the catalogue and the original key searches. No JSONL rows are opened. Pruned candidates, unassessed aliases, longer determinants and unsupported logical types are not interpreted as violations. A report may be complete within these bounded scopes without covering every possible relationship or functional dependency.

The report retains the original typed evidence; derived interpretations are computed properties or functions, so they cannot drift from independently saved status fields. Some evidence is repeated inside existing plan models (notably functional dependency plans embed their key search); this is a deliberate preference for validating existing complete evidence objects rather than introducing a deduplicating evidence store prematurely.

## Verification

18 new tests, 76 total across structural, grain and dependency suites in an isolated environment. Real synthetic key, relationship and FD measurements exercise the reconciliation, partial source coverage, duplicated matched versus unmatched tuples, bidirectional determination, wider search overlap, pruned set deductions, missing scope and stale/tampered evidence. All quality gates successfully passed.

Next increment: consilidate all the logical, physical, descriptive, and structural profiling evidence into a coherent profiling report.