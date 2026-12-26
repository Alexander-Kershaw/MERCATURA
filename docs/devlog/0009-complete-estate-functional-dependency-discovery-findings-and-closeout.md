# Complete Estate-Wide Functional Dependency Discovery Findings

**Date:** 26th December 2026
**Status:** Local quality gates passing with complete functional dependency scanning complete within the measured scope.

## Scope and Evidence

The complete functional discovery implementation has now been concluded for now. This included the establishment of functional dependency requests, use of snapshots and count contracts, exact single-request measurement, deterministic bounded discovery and batch execution, and the final estate verification.

All four discovery reports use catalogue `5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963` and simulation `sim_v1_92d882c0b48f27782fa1`. The estate has $30$ datasets, $2,967,839$ rows and $279$ supported declared string/integer field observations. Earlier key profiling identifies $90$ additional fields outside this key/dependency domain.

For context before reading the rest of these findings, see the following definition:

- A determinant $X$ functionally determines $Y$ ($X → Y$) if rows agreeing on $X$ also agree on $Y$.

Under the implemented functional dependency policy, only jointly present, non-null. correctly typed values are eligible. Furthermore, counterexamples (evidence of functional dependency violation) take precedence over incomplete coverage.

## Results and Planning

A multitude of functional dependency experiments were conducted using different key widths (1 or 1-2) and source dataset coverages (only scanning a subset of the complete estate vs scanning the entire 30 datasets)

| Metric | pilot width 1 | estate width 1 | estate widths 1–2 (plan only) | targeted widths 1–2 |
| --- | ---: | ---: | ---: | ---: |
| Datasets | 3 | 30 | 30 | 4 |
| Source rows in scope | 868,305 | 2,967,839 | 2,967,839 | 28,134 |
| Plan entries | 170 | 2,656 | 15,298 | 1,145 |
| Selected candidates | 127 | 2,021 | 8,741 | 781 |
| Pruned entries | 43 | 635 | 6,557 | 364 |
| Measured candidates | 127 | 2,021 | Not executed | 781 |
| OBSERVED_HOLDS | 13 | 327 | — | 134 |
| VIOLATED | 103 | 1,670 | — | 647 |
| INCOMPLETE | 11 | 24 | — | 0 |
| Vacuous on eligible rows | 0 | 10 | — | 0 |
| Total elapsed (s) | 116.700 | 1,051.733 | 0.420 | 16.619 |

Vacuity is an overlapping property, not a separate status to add to the status totals. All 327 complete holding dependencies are non-vacuous, and the ten vacuous observations belong to incomplete CRM customer dependencies. No empty or no-eligible outcome was discovered. Every selected candidate was measured in each completed run; all reported exclusions are `UNIQUE_DETERMINANT_SUBSET`.

The full estate width-one run pruned 23.9% of planned requests. Widths one and two would prune 42.9%; the 8,741 selected candidates comprise 2,021 singleton and 6,720 additional composite requests. 

In the targeted run, all four plans match their estate-wide width-two planning summaries. The 781 exact measurements comprise 222 singleton and 559 composite requests. The four baseline singleton result lists contain 27 complete, non-vacuous holds and 195 violations. All 27 informative singleton signatures and repeated-group counts are identical in the targeted run. The 134 complete holds therefore include 107 composite holds (96 with a directly applicable observed singleton subset holding for the same dependent; 11 without such a singleton in the reported baseline). The remaining 452 composite requests are consistent with violations on subtraction of the baseline status totals, but the summary alone cannot prove per-request status equality for every singleton violation.

The three pilot datasets also reproduce plan counts, pruning reasons, measurement counts, outcome distributions, vacuity counts and every listed complete non-vacuous dependency with its repeated-group count in the estate singleton run.

## Observations

- oms.order_items: product_id → sku and sku → product_id each hold in 406,468 eligible rows with 500 repeated determinant groups. Order_id → product_id is violated in 114,895 groups, affecting 300,363 rows; this is consistent with multi-line orders. The composite (line_number, order_id) → product_id is vacuous because the determinant is observed unique.

- oms.orders: order_id → customer_id is vacuous; store_id → store_code has no counterexample on 112,260 eligible rows, but 108,740 null-containing rows make the full observation `INCOMPLETE`.

- payments.payment_attempts: order_id → currency holds for 240,837 rows including 17,540 repeated groups. Order_id → attempt_number is contradicted by 17,540 groups affecting 37,377 rows. Multiple attempts are legitimate, not a data quality failure.

### Singleton Examples Spanning Complete Estate

| Dataset | Observed dependency | Repeated determinant groups | Interpretation to review |
| --- | --- | ---: | --- |
| pim.products | subcategory_code → category_code | 33 | Product hierarchy |
| pim.products | department_code → department_name | 9 | Reference attributes |
| oms.order_items | product_id → sku | 500 | Identifier mapping |
| payments.payment_attempts | order_id → currency | 17,540 | Within-order consistency |
| fulfilment.fulfilment_allocations | order_item_id → fulfilment_request_id | 6 | Limited repeated-group support; lifecycle assertion requires review |
| procurement.sourcing_agreements | supplier_id → supplier_code | 71 | Supplier identity |
| wms.inventory_movements | movement_group_id → source_reference_id | 271,273 | Event grouping and provenance hypothesis |

### Targeted Composite Results

| Dataset | Measurements | Complete holds | Violated | Composite holds | Elapsed (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| availability.availability_snapshots | 189 | 15 | 174 | 13 | 2.558 |
| pricing.prices | 106 | 30 | 76 | 23 | 2.567 |
| procurement.sourcing_agreements | 353 | 61 | 292 | 52 | 8.569 |
| wms.warehouse_assortments | 133 | 28 | 105 | 19 | 2.921 |

The following 11 composite holds do not simply extend a directly observed complete non-vacuous singleton dependency to the same dependent.

| Dataset | Determinant | Dependent | Repeated groups |
| --- | --- | --- | ---: |
| availability.availability_snapshots | (available_to_promise, sellable_on_hand) | reserved_quantity | 935 |
| availability.availability_snapshots | (product_id, sellable_on_hand) | available_to_promise | 16 |
| availability.availability_snapshots | (product_id, sellable_on_hand) | reserved_quantity | 16 |
| availability.availability_snapshots | (sellable_on_hand, sku) | available_to_promise | 16 |
| availability.availability_snapshots | (sellable_on_hand, sku) | reserved_quantity | 16 |
| pricing.prices | (market_code, product_id) | assortment_id | 3,151 |
| pricing.prices | (market_code, sku) | assortment_id | 3,151 |
| procurement.sourcing_agreements | (market_code, product_id) | assortment_id | 2,463 |
| procurement.sourcing_agreements | (market_code, sku) | assortment_id | 2,463 |
| wms.warehouse_assortments | (market_code, product_id) | assortment_id | 2,360 |
| wms.warehouse_assortments | (market_code, sku) | assortment_id | 2,360 |

The repeated `(market_code, product_id)` → `assortment_id` and equivalent SKU-based observations suggest a market-specific product assortment concept. These observations complement the D.5 minimal key evidence in assortment.assortments. In the three targeted downstream datasets, repeated determinants are expected because prices, sourcing agreements and warehouse assortment records have different grains. Review the source model and relationship mappings before declaring shared identity.

The `available_to_promise` and `sellable_on_hand` dependency suggests investigating a quantitative reconciliation rule with reserved_quantity.

The other four availability dependencies have only 16 repeated groups per hypothesis; they may reflect sparse samples or the simulation mechanism. They are much weaker as business assertions. No formal minimal cover, transitive reduction or approximate functional dependency claim has been established. The simple singleton-subset comparison only applies to reported complete holds and does not exclude additional logical implications.

## Performance and Future Steps

The full singleton execution took 17 min 31.733 s. Inventory movements accounted for 464.301 s (44.1% of overall elapsed time). Its row count (823,107) and 144 selected dependencies make it an obvious future performance case.

A full composite execution would be much more expensive: extrapolating each dataset's singleton execution time in proportion to its planned candidate count yields about 5,383 s (approximately 90 minutes).

## Next Step

The next increment involces structural interpretation of the source estate which involes the assembly of traceable evidence for grain hypotheses, using observed keys and their minimality, logical type and presence profiles, referential coverage, and functional dependencies (with their eligibility and repeated-group support). Keep observed measurements distinct from declared metadata and reviewed business semantics. A candidate key is not necessarily the business grain. A valid functional dependency is not necessarily an approved contract. A violated candidate is generally a rejected hypothesis, not a defect.

This distinction will carry into automated data contract candidate generation, the ontology and metadata-driven ingestion. Contracts should be reviewed, versioned and evidence-bound before they become enforceable constraints.

## Appendix - Full Estate Reconciliation

| Dataset | Rows | Width 1 planned | Width 1 measured | Holds | Violated | Incomplete | Elapsed (s) | Widths 1–2 selected |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| assortment.assortments | 4,404 | 12 | 9 | 2 | 7 | 0 | 0.105 | 11 |
| availability.availability_snapshots | 4,404 | 72 | 56 | 2 | 54 | 0 | 0.640 | 189 |
| crm.customers | 50,100 | 110 | 90 | 7 | 71 | 12 | 13.387 | 414 |
| fulfilment.fulfilment_allocations | 191,850 | 156 | 144 | 28 | 116 | 0 | 106.228 | 771 |
| fulfilment.fulfilment_requests | 193,218 | 156 | 132 | 11 | 121 | 0 | 71.697 | 649 |
| fulfilment.inventory_reservations | 191,850 | 156 | 132 | 28 | 104 | 0 | 102.770 | 660 |
| fulfilment.outbound_shipments | 191,850 | 182 | 143 | 28 | 115 | 0 | 106.996 | 719 |
| loyalty.loyalty_memberships | 20,936 | 12 | 3 | 0 | 3 | 0 | 0.169 | 3 |
| oms.order_items | 406,468 | 56 | 49 | 7 | 42 | 0 | 54.531 | 145 |
| oms.orders | 221,000 | 42 | 30 | 3 | 21 | 6 | 17.114 | 80 |
| payments.payment_attempts | 240,837 | 72 | 48 | 3 | 40 | 5 | 46.666 | 146 |
| payments.refunds | 15,293 | 90 | 54 | 13 | 41 | 0 | 2.500 | 174 |
| pim.products | 500 | 210 | 154 | 22 | 131 | 1 | 0.239 | 856 |
| pricing.prices | 8,635 | 42 | 36 | 7 | 29 | 0 | 0.811 | 106 |
| procurement.goods_receipts | 65,805 | 56 | 35 | 3 | 32 | 0 | 6.317 | 89 |
| procurement.purchase_order_line_fulfilments | 62,154 | 6 | 2 | 0 | 2 | 0 | 0.445 | 2 |
| procurement.purchase_order_lines | 62,154 | 72 | 64 | 10 | 54 | 0 | 9.638 | 225 |
| procurement.purchase_orders | 39,072 | 30 | 20 | 3 | 17 | 0 | 1.599 | 44 |
| procurement.sourcing_agreements | 7,535 | 90 | 81 | 9 | 72 | 0 | 1.621 | 353 |
| procurement.supplier_shipments | 65,805 | 90 | 72 | 13 | 59 | 0 | 13.569 | 288 |
| returns.customer_returns | 15,293 | 210 | 126 | 16 | 110 | 0 | 5.944 | 542 |
| returns.return_dispositions | 15,293 | 156 | 108 | 16 | 92 | 0 | 4.790 | 460 |
| store.stores | 66 | 90 | 45 | 7 | 38 | 0 | 0.022 | 125 |
| supplier.supplier_capabilities | 238 | 20 | 16 | 4 | 12 | 0 | 0.015 | 22 |
| supplier.suppliers | 72 | 56 | 35 | 6 | 29 | 0 | 0.018 | 95 |
| wms.inbound_receipt_routes | 62,154 | 132 | 110 | 30 | 80 | 0 | 18.523 | 520 |
| wms.inventory_locations | 155 | 12 | 6 | 2 | 4 | 0 | 0.008 | 8 |
| wms.inventory_movements | 823,107 | 156 | 144 | 31 | 113 | 0 | 464.301 | 848 |
| wms.warehouse_assortments | 7,560 | 56 | 49 | 9 | 40 | 0 | 0.970 | 133 |
| wms.warehouses | 31 | 56 | 28 | 7 | 21 | 0 | 0.013 | 64 |

