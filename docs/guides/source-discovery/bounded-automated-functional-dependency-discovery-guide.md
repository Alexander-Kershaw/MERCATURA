# Bounded Automated Functional Dependency Discovery Guide

## Motivations

The previous increment included running the functional dependency as an experiment on a subset of the datasets avaliable in the complete source estate. This experiment exposed 8 explicit measurements which demonstrated exact functional dependency evidence on the source estate. Some observations are as follows:

- Both product_id → sku and sku → product_id hold with 500 repeated determinant groups across 406,468 order-item rows. 

- The order_id → product_id hypothesis is contradicted by 114,895 determinant groups and 300,363 affected rows, consistent with multi-line orders. 

- The composite (line_number, order_id) → product_id observation is vacuous because its determinant is unique.

- The order_id → currency dependency holds across 240,837 payment attempts, including 17,540 repeated order groups.

- order_id → attempt_number is contradicted by all 17,540 repeated groups. 

- For orders, store_id → store_code has 112,260 jointly eligible rows and zero contradictions, but excludes 108,740 null-containing rows. It is correctly INCOMPLETE rather than a complete-population assertion

These were all very encouraging findings that motivate automated discovery involving: the investigation of a systematic candidate functional dependency space, avoiding scanning dependencies that cannot supply appropriate evidence supported by repeated determinants.

## Bounded Directional Search

Functional dependencies are inherently directional in nature, a bounded directional search for functional dependencies was considered.

Consider the following, for $n$ supported declared fields and determinant with width $w$, there are: 

$$C(n, w) × (n − w)$$

nontrivial directional requests with on dependent. For example, with ten supported declared fields, a search with determinant width of 1, includes 90 requests ($C(10,1) × (10-1) = 10 × 9 = 90$), and width 2 increases this figure to 360 directional requests.

The functional dependency planner implementation enumerates sorted determinant combinations, the each distinct dependent in sorted order, excluding trivial dependencies, undeclared fields, and unsupported physical types from the candidate functional dependency set. Skipped fields are explicitly being retained in the current scope.

The default determinant width is one, with explicit width up to 3 being supported. The plan entry is capped at 4,096 by default, which guards the entire manifests, and the candidate cap (256 by default) guards the physically selected requests for each dataset. Exceeding these caps raises a resource limit error.

The scope retains the catalogue bound source snapshot, expected kinds and exact eligible marginal populations from observed type counts. Optionally, a completed `KeySearchProfile` can alos be used to supply prior key discovery evidence, which can avoid having to execute the key profiling logic excessively given that previous key search profiles have been persisted in memory. Snapshot identity, supported and skipped fields, singleton eligibility, and presence counts are reconciled against the catalogue to ensure consistency and trust via reconciliation. Width-one key evidence still justifies pruning known singleton keys from the wider functional dependency search.

## Sound Static Exclusion

Each considered request gets exactly one explicit decision, with canonical key witnesses when appropriate:

| Reason | Justification |
| --- | --- |
| EMPTY_POPULATION | No rows exist in the catalogue snapshot. |
| NO_ELIGIBLE_COMPONENT | At least one requested component has zero correctly typed non-null present values. The joint eligible population must be empty. |
| UNIQUE_DETERMINANT_SUBSET | A fully observed unique key is a subset of the determinant, making every jointly eligible determinant group a singleton. |
| CANDIDATE | Exact measurement is necessary under the stated scope. |

The ordering obove is prededence. A key witness may equal the determinant or be a proper subset. 

The proof for uniqueness is rather trivial: if two rows shared the wider determinant, then they would also have to share the observed unique key subset, contradicting uniqueness.

These rules do not produce exact FD measurements for excluded requests. A nullable dependent might leave a unique determinant's FD incomplete or even without eligible rows. We exclude it because it cannot furnish nonvacuous repeated-determinant support, not because we know every count or have approved a constraint.

Nonzero component marginals can have an empty intersection. Such a candidate is still measured exactly. Incomplete determinants and partial FDs are not pruned merely because nulls exist. We also do not automatically infer transitive dependencies or declare the discovered FDs minimal: distinct complete-case populations make unrestricted FD inference unsafe. Additional implication-based pruning would need a separately verified contract.

The plan model reconstructs the entire manifest from its evidence and policy, rejecting missing, reordered or modified decisions. Execution rebuilds it against the current catalogue before scanning. The completed result binds each measurement to its selected request, snapshot and kinds. Joint eligible counts must lie within the intersection bounds implied by the per-column marginals: for $k$ components, at least $max(0, sum(marginals) − (k−1)N)$ and at most the smallest marginal.

## Verification

Fifteen new tests passed including:

- complete directional and composite enumeration;
- exact reference checks of every statically excluded request in a synthetic width-three scope;
- snapshot/key-scope/eligibility discrimination and altered manifest rejection;
- exact equivalence between every measured candidate in a width-two plan and the explicit reference engine;
- preservation of evidence under one-request batches and forced budget-driven splitting;
- resource limits, source tampering, invalid records and invalid scope/result construction;
- joint-population bounds, absent components, empty scopes and nonempty marginals with empty joint eligibility.