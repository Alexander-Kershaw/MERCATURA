# Complete Source Estate Key and Relationship Discovery Findings

**Date:** 25th December 2026
**Status:** Completed full estate key and relationship verification with key widths of 1 and 2 within configured search scope.

## Purpose

This phase implemented a strict and catalogue-driven key evidence, exact singelton, and bounded composite key discovery, explicit relationship coverage, and metadata-driven relationship candidate planning. These implemented features capabilities were exercised together across the same persisted simulated source data estate as in all previous experiments and closeouts.

The two runs used catalogue `5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963` and simulation `sim_v1_92d882c0b48f27782fa1`: $30$ datasets, $2,967,839$ rows and $1,613,364,187$ source bytes. Only declared string and integer key domains were supported by this key policy. The relationship planner used exact same name columns and compatible declared key domains. Note that this is not an extensively exhaustive discovery over arbitrary aliases, transformations, wider key sets or temporal predicates.

## Key Search Evidence

| Metric | Width one | Width two |
| --- | ---: | ---: |
| Completed datasets | 30 | 30 |
| Supported field observations | 279 | 279 |
| Skipped field observations | 90 | 90 |
| Search sets | 279 | 1,607 |
| Exactly measured sets | 279 | 677 |
| Pruned sets | 0 | 930 |
| Minimal singleton keys | 71 | 71 |
| Minimal composite keys | 0 | 77 |
| Key profiling seconds | 78.840 | 666.687 |

All width-one minimal singleton lists agree with the singleton portion of the corresponding width-two dataset reports. The width-two run reports 148 observed unique measured sets, 528 duplicate and one incomplete. Twenty datasets have at least one observed minimal two-column key.

The width-two search considers 1,328 pairs. It measures 398 and eliminates 930 (70.03% of pairs). Reasons: unique proper subset (539), cardinality upper bound (319), incomplete singleton (72).

The pruning conditions are specific to the strict eligibility and minimality policy. A unique complete proper subset makes its superset nonminimal, a product of distinct component cardinalities below the number of rows bounds the possible number of distinct tuples; and an incomplete component cannot form a complete key under the policy.

Examples of observed minimal composite keys:

| Dataset | Selected examples |
| --- | --- |
| oms.order_items | (line_number, order_id), (order_id, product_id), (order_id, sku) |
| payments.payment_attempts | (attempt_number, order_id) |
| pricing.prices | (assortment_id, version) |
| procurement.goods_receipts | (purchase_order_line_id, receipt_sequence) |
| wms.inventory_movements | (movement_group_id, movement_sequence), (movement_sequence, source_reference_id) |
| assortment.assortments | (market_code, product_id), (market_code, sku) |

Observed minimality does not establish a business key. For example, `(order_id, product_id)` may be unique in today's simulated orders without being invariant under a future order model that permits repeated product lines. Likewise, a sequence-based key should be checked against the intended sequence scope.

## Relationship Discovery Evidence

| Metric | Width one | Width two | Added by composite search |
| --- | ---: | ---: | ---: |
| Plan entries | 2,130 | 4,440 | 2,310 |
| Selected and measured mappings | 226 | 480 | 254 |
| Full eligible source coverage | 179 | 393 | 214 |
| Partial coverage (some, not all, eligible rows matched) | 35 | 75 | 40 |
| Disjoint (positive eligible population, zero matched rows) | 12 | 12 | 0 |
| Observed unique target | 226 | 480 | 254 |
| Unmeasured selected mappings | 0 | 0 | 0 |

Width-two decision reasons: 148 `SAME_DATASET`; 480 `CANDIDATE`; 3,812 `SOURCE_COLUMN_NOT_DECLARED`. Forty composite mappings have unmatched eligible source values; all have partial rather than zero coverage. The reported target status is `OBSERVED_UNIQUE` for every selected mapping.

Independent checks on the compact observation files:

- Mapping identity is (source dataset, target dataset, ordered source-target column pairs). All 480 signatures are distinct. The original 226 signatures are present and all corresponding compact observations are exactly equal.
- Both source-row and eligible-row partitions reconcile for all mappings.
- Reported row, distinct and target coverage ratios agree with their count-derived values (floating-point comparison).
- Aggregate row observations agree with the summary: 68,867,188 source-row observations, including 68,649,708 eligible and 217,480 null. Of the eligible observations, 53,603,353 matched and 15,046,355 did not match. No missing or physical mismatch observations.
- The aggregates count repeated rows across different mappings, not distinct source records.
- All datasets completed key profiling; no source batch was incomplete and no dataset was omitted from the target scope due to resource limits.

### Interpretation (No Automatic Schema Inference Yet)

- Fulfilment requests to OMS order items through (line_number, order_id): 193,218 eligible and matched rows, with 213,250 unreferenced target tuples. This supports the hypothesis that requested fulfilment relates to a subset of order lines.
- Order items to customer returns through (order_id, product_id): 15,293 of 406,468 eligible rows match. This is consistent with returns being a subset; it is not by itself a data-quality defect.
- Allocations to inventory reservations through (fulfilment_request_id, warehouse_id) and several alternate tuples: 191,850 eligible rows, all matched; there were no unreferenced targets for the cited mapping. Equal finite populations and complete coverage suggest strong relationships but do not establish lifecycle semantics or authoritative direction.
- Twelve singleton disjoint mappings all involve shipment identifiers crossing operational domains. Same field names do not guarantee shared identity.
- The two nullable OMS-to-store singleton mappings each exclude 108,740 null rows. Full eligible coverage is not full-population coverage.

The ontology should later model the distinction between observed candidate keys, declared business keys, identifying attributes, entity grain, authoritative systems, optionality, temporal constraints and relationship direction.


## Performance and Limitations

| Stage | Width one (s) | Width two (s) |
| --- | ---: | ---: |
| Key profiling | 78.840 | 666.687 |
| Relationship planning | 0.089 | 0.134 |
| Relationship execution | 466.110 | 1,234.192 |
| Total elapsed | 545.150 | 1,901.199 |


The width-two run took approximately 3.49 times as long overall. Composite key profiling took approximately 8.46 times as long; relationship execution took approximately 2.65 times as long and still accounted for 64.9% of runtime. 

The slowest width-two key dataset was `wms.inventory_movements` (231.515 s). The slowest relationship source batches were outbound shipments (223.216 s), inventory reservations (210.750 s) and fulfilment allocations (194.123 s). Planning was negligible. Future optimisation should measure source reads, parsing overhead, memory and exact index construction separately before adopting shared scans, bounded cached projections/indexes, or alternative execution backends. Any backend must preserve strict type eligibility, exact tuple identity, resource limits, and output agreement. The completed experiment does not prove production-scale performance, source integrity beyond the harness's validations, or universal semantic correctness.

Both runs retain the 256 measured-set limit per dataset, the two-million-distinct-value limit and 128 MiB charged key-object budget. Width two used a 10,000 plan-entry and 1,024 candidate budget. No budget exhaustion was encountered.

## Next Steps

The complete estate verification provides sufficient evidence that this phase is now sufficiently finished to continue further, all tests pass supporting this movement. 

The next subject will be exact functional-dependency evidence. For example, test whether `product_id` determines sku within a dataset, with explicit completeness and domain policy and correctly counted violating determinant groups. Distinguish empirical dependencies from declared invariants, support counterexamples without exposing raw identifiers, and use this to inform grain assessment and ontology construction.

