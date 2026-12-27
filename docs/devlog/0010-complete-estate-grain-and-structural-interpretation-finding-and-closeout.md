# Complete Data-Estate Grain and Structural Interpretation Findings

**Date:** 27th December 2026
**Status:** Complete source data estate structural verification achieved 

## Evidence and Scope

Verification experiments used catalogue `5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963` and simulation `sim_v1_92d882c0b48f27782fa1`. The structural profile content identity is `770caac055b088803d41184218151141da329a9d4d7c5eb46b7ffa96bf45dbfa`.

The source population consists of 30 datasets and 2,967,839 rows. The earlier key, relationship and dependency experiments supply the typed evidence; no new raw JSONL scan is performed for the experiments in this increment as previous findings have been persisted.

The structural interpreter requires matching catalogue snapshots, complete bounded manifests, key evidence and exactly reconciled overlapping functional dependency observations before completion.

## Grain and Identity

All 30 source estate datasets possess multiple observed minimal keys. The same 148 candidate keys were recovered as into previous key discovery increments, including 77 singletons and 77 composites.

Running this increments experiment, I observed the following:

| explicit hypothesis outcome | Count |
| --- | ---: |
| OBSERVED_UNIQUE | 15 |
| DUPLICATE | 5 |
| PROVEN_NONMINIMAL_UNIQUE | 1 |
| PROVEN_INCOMPLETE | 1 |
| Total | 22 |

The order-line identity `(line_number, order_id)` and payment-attempt identity `(attempt_number, order_id)` fit their declared grains. By contrast, the observed uniqueness of `(order_id, product_id)` is not a reason to disallow repeated product lines in future. The order-plus-store tuple is proven incomplete despite the unique order identifier, and the order-plus-order-number tuple is nonminimal.

An especially instructive example is `availability.availability_snapshots`. `Assortment_id` alone is observed unique today, alongside `snapshot_id` and market/product tuples. The declared grain is one market assortment per snapshot date, so an additional date can introduce repeat assortment IDs without contradicting intended semantics. Similarly, city is a currently observed store and warehouse key but should not be assumed to identify facilities across snapshots or business expansion.

## Observed Relationship Structure

| Source coverage | Candidate mappings |
| --- | ---: |
| FULL_SOURCE_POPULATION | 391 |
| FULL_ELIGIBLE_ONLY | 2 |
| PARTIAL_ELIGIBLE_COVERAGE | 75 |
| DISJOINT_ELIGIBLE_SOURCE | 12 |
| Total | 480 |

| Matched multiplicity | Candidate mappings |
| --- | ---: |
| REPEATED_MATCHED_SOURCE | 271 |
| SINGLE_SOURCE_PER_MATCHED_TARGET | 197 |
| NO_MATCHES | 12 |

| Target participation | Candidate mappings |
| --- | ---: |
| ALL_TARGET_MATCHED | 221 |
| PARTIAL_TARGET_MATCHED | 247 |
| NO_TARGET_MATCHED | 12 |

The two full-eligible-only mappings are the optional OMS order-to-store ID and code mappings. Nulls are not matched rows. The 75 partial mappings include legitimate directional subsets and other mappings needing semantic review. The 12 disjoint mappings are evidence against those exact candidate associations, not a defect in the source estate.

Repeated matched tuples indicate that at least one observed unique target has multiple corresponding source rows. Equal matched row and distinct counts show one source row per matched target in the matched population. Neither establishes the full business cardinality for future data.

## Functional Dependency Context

| Measurement | Count |
| --- | ---: |
| Baseline singleton observations | 2,021 |
| Additional composite observations | 559 |
| Combined exact observations | 2,580 |
| Complete non-vacuous holds | 434 |
| Violated hypotheses | 2,122 |
| Incomplete observations | 24 |
| Bidirectional singleton pairs (dataset-scoped) | 48 |

The four wider results replace the corresponding singleton result only after exact overlap reconciliation. They cover availability snapshots, prices, sourcing agreements and warehouse assortments. The 222 remeasured singleton requests are not counted twice. The other 26 datasets retain width-one discovery. Width two was planned estate-wide but measured only for those four, and wider determinants or unsupported types remain outside this observation scope.

Observed bidirectional pairs across datasets include the following (the count is the number of datasets, not a number of independent business rules).

| Pair | Dataset occurrences |
| --- | ---: |
| product_id ↔ sku | 15 |
| warehouse_code ↔ warehouse_id | 9 |
| supplier_code ↔ supplier_id | 4 |
| country_code ↔ market_code | 3 |
| fulfilment_request_id ↔ order_item_id | 3 |
| department_code ↔ department_name | 2 |
| inventory_location_id ↔ location_code | 2 |
| inventory_location_id ↔ warehouse_code | 1 |
| inventory_location_id ↔ warehouse_id | 1 |
| location_code ↔ warehouse_code | 1 |
| location_code ↔ warehouse_id | 1 |
| movement_group_id ↔ source_reference_id | 1 |
| order_id ↔ order_number | 1 |
| order_id ↔ payment_id | 1 |
| order_id ↔ payment_reference | 1 |
| payment_id ↔ payment_reference | 1 |
| subcategory_code ↔ subcategory_name | 1 |

The `product_id`/`SKU` association occurs in 15 datasets, `warehouse_code`/`warehouse_id` in nine, `supplier_code`/`supplier_id` in four. These are useful ontology and identifier reconciliation candidates, subject to shared domain, identity scope, history, and authoritative source review. The `order_id`/`payment_id`/`payment_reference` mutual dependencies in refunds do not establish one payment attempt per order in the payment-attempt dataset. Context matters.

Observed mutual determination is a bijection between distinct observed values in the given complete population, not necessarily a key or a universal equivalence assertion. The thousands of violated candidates are generally rejected hypotheses, not data quality errors.

## Appendix - Datast Structural Evidence

Outbound and inbound counts refer to measured mappings.

| Dataset | Minimal keys | Outbound | Inbound | FD width | FD measured | Holds | Violated | Incomplete | Mutual pairs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| assortment.assortments | 3 | 5 | 38 | 1 | 9 | 2 | 7 | 0 | 1 |
| availability.availability_snapshots | 4 | 5 | 38 | 2 | 189 | 15 | 174 | 0 | 1 |
| crm.customers | 2 | 4 | 2 | 1 | 90 | 7 | 71 | 12 | 1 |
| fulfilment.fulfilment_allocations | 10 | 56 | 28 | 1 | 144 | 28 | 116 | 0 | 3 |
| fulfilment.fulfilment_requests | 10 | 25 | 30 | 1 | 132 | 11 | 121 | 0 | 2 |
| fulfilment.inventory_reservations | 9 | 58 | 30 | 1 | 132 | 28 | 104 | 0 | 3 |
| fulfilment.outbound_shipments | 10 | 62 | 34 | 1 | 143 | 28 | 115 | 0 | 3 |
| loyalty.loyalty_memberships | 3 | 1 | 2 | 1 | 3 | 0 | 3 | 0 | 0 |
| oms.order_items | 6 | 20 | 26 | 1 | 49 | 7 | 42 | 0 | 1 |
| oms.orders | 2 | 4 | 10 | 1 | 30 | 3 | 21 | 6 | 0 |
| payments.payment_attempts | 4 | 1 | 2 | 1 | 48 | 3 | 40 | 5 | 0 |
| payments.refunds | 4 | 9 | 9 | 1 | 54 | 13 | 41 | 0 | 3 |
| pim.products | 5 | 0 | 30 | 1 | 154 | 22 | 131 | 1 | 2 |
| pricing.prices | 2 | 8 | 1 | 2 | 106 | 30 | 76 | 0 | 1 |
| procurement.goods_receipts | 4 | 8 | 4 | 1 | 35 | 3 | 32 | 0 | 0 |
| procurement.purchase_order_line_fulfilments | 2 | 3 | 4 | 1 | 2 | 0 | 2 | 0 | 0 |
| procurement.purchase_order_lines | 6 | 11 | 8 | 1 | 64 | 10 | 54 | 0 | 1 |
| procurement.purchase_orders | 2 | 2 | 5 | 1 | 20 | 3 | 17 | 0 | 1 |
| procurement.sourcing_agreements | 3 | 10 | 2 | 2 | 353 | 61 | 292 | 0 | 2 |
| procurement.supplier_shipments | 3 | 12 | 4 | 1 | 72 | 13 | 59 | 0 | 1 |
| returns.customer_returns | 10 | 65 | 44 | 1 | 126 | 16 | 110 | 0 | 2 |
| returns.return_dispositions | 8 | 50 | 35 | 1 | 108 | 16 | 92 | 0 | 2 |
| store.stores | 5 | 1 | 6 | 1 | 45 | 7 | 38 | 0 | 1 |
| supplier.supplier_capabilities | 5 | 2 | 0 | 1 | 16 | 4 | 12 | 0 | 2 |
| supplier.suppliers | 3 | 2 | 8 | 1 | 35 | 6 | 29 | 0 | 0 |
| wms.inbound_receipt_routes | 6 | 25 | 7 | 1 | 110 | 30 | 80 | 0 | 7 |
| wms.inventory_locations | 2 | 2 | 4 | 1 | 6 | 2 | 4 | 0 | 1 |
| wms.inventory_movements | 3 | 18 | 0 | 1 | 144 | 31 | 113 | 0 | 4 |
| wms.warehouse_assortments | 8 | 10 | 48 | 2 | 133 | 28 | 105 | 0 | 2 |
| wms.warehouses | 4 | 1 | 21 | 1 | 28 | 7 | 21 | 0 | 1 |
| **Total** | **148** | **480** | **480** | — | **2,580** | **434** | **2,122** | **24** | **48** |