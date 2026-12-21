# Complete Source Estate Logical Profiling Verification

## Verification Experiment

At this point, the integration of the existing physical presence profiling with the logical interpretation scan has been accomplished. As part of the verification, I conducted an experiment that operated across the entire source data estate. This involved loading a persisted discovery catalogue and called the logical profiling implementation for every dataset registered in that catalogue, thus accumulating evidence by logical domain. I also measured the elapsed time for the complete operation.

The experiment used the original source data files emmitted by the source estate simulator, no modification to this source data was done. The experiment involved checking that each successful profile referred to the expected dataset, row counts, catalogue identifier and source fingerprint. Every profile also survived a JSON serialisation and deserialisation round trip, and the aggregated row count and dataset count reconciled with what was described in the source catalogue. The existing source discovery engine independently reconciles the consumed bytes, field presence, null counts, and the logical outcome populations.

Here are the identities associated with this particular verification experiment:

- Simulation ID: `sim_v1_92d882c0b48f27782fa1`
- Discovery catalogue: `5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963`

The experiment produced a summary (`summary.json`) just put in a temporary folder which contained aggregate measurements and dataset timings, and `profiles.json` which contained the complete logical profiles for each of the datasets registered in the discovery catalogue. 

### Raw Experiment Outputs:

#### Summary

```json
====================================================================================================
ESTATE LOGICAL PROFILING SUMMARY
====================================================================================================
{
  "catalogue_id": "5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963",
  "simulation_id": "sim_v1_92d882c0b48f27782fa1",
  "datasets": 30,
  "total_rows": 2967839,
  "source_bytes": 1613364187,
  "elapsed_seconds": 73.5836,
  "rows_per_second": 40332.88,
  "measured_fields": {
    "date": 39,
    "literal": 31,
    "decimal": 10,
    "datetime": 5
  },
  "skipped_fields": {
    "NOT_APPLICABLE": 284
  },
  "logical_outcomes": {
    "date": {
      "non_null_count": 2663774,
      "valid_count": 2663774,
      "physical_mismatch_count": 0,
      "invalid_syntax_count": 0,
      "invalid_value_count": 0,
      "unsupported_precision_count": 0
    },
    "literal": {
      "non_null_count": 4668695,
      "valid_count": 4668695,
      "physical_mismatch_count": 0,
      "invalid_syntax_count": 0,
      "invalid_value_count": 0,
      "unsupported_precision_count": 0
    },
    "decimal": {
      "non_null_count": 1376647,
      "valid_count": 1376647,
      "physical_mismatch_count": 0,
      "invalid_syntax_count": 0,
      "invalid_value_count": 0,
      "unsupported_precision_count": 0
    },
    "datetime": {
      "non_null_count": 702674,
      "valid_count": 702674,
      "physical_mismatch_count": 0,
      "invalid_syntax_count": 0,
      "invalid_value_count": 0,
      "unsupported_precision_count": 0
    }
  },
  "dataset_measurements": [
    {
      "dataset": "assortment.assortments",
      "rows": 4404,
      "source_bytes": 845572,
      "measured_fields": 2,
      "skipped_fields": 4,
      "rejected_values": 0,
      "elapsed_seconds": 0.3156
    },
    {
      "dataset": "availability.availability_snapshots",
      "rows": 4404,
      "source_bytes": 1782110,
      "measured_fields": 4,
      "skipped_fields": 9,
      "rejected_values": 0,
      "elapsed_seconds": 0.1512
    },
    {
      "dataset": "crm.customers",
      "rows": 50100,
      "source_bytes": 16880187,
      "measured_fields": 2,
      "skipped_fields": 11,
      "rejected_values": 0,
      "elapsed_seconds": 1.0387
    },
    {
      "dataset": "fulfilment.fulfilment_allocations",
      "rows": 191850,
      "source_bytes": 114150750,
      "measured_fields": 1,
      "skipped_fields": 13,
      "rejected_values": 0,
      "elapsed_seconds": 4.018
    },
    {
      "dataset": "fulfilment.fulfilment_requests",
      "rows": 193218,
      "source_bytes": 99340515,
      "measured_fields": 2,
      "skipped_fields": 13,
      "rejected_values": 0,
      "elapsed_seconds": 4.0596
    },
    {
      "dataset": "fulfilment.inventory_reservations",
      "rows": 191850,
      "source_bytes": 133143900,
      "measured_fields": 4,
      "skipped_fields": 13,
      "rejected_values": 0,
      "elapsed_seconds": 5.1032
    },
    {
      "dataset": "fulfilment.outbound_shipments",
      "rows": 191850,
      "source_bytes": 136597200,
      "measured_fields": 3,
      "skipped_fields": 14,
      "rejected_values": 0,
      "elapsed_seconds": 5.1833
    },
    {
      "dataset": "loyalty.loyalty_memberships",
      "rows": 20936,
      "source_bytes": 4683256,
      "measured_fields": 3,
      "skipped_fields": 4,
      "rejected_values": 0,
      "elapsed_seconds": 0.2717
    },
    {
      "dataset": "oms.order_items",
      "rows": 406468,
      "source_bytes": 144265495,
      "measured_fields": 2,
      "skipped_fields": 8,
      "rejected_values": 0,
      "elapsed_seconds": 6.7788
    },
    {
      "dataset": "oms.orders",
      "rows": 221000,
      "source_bytes": 75234308,
      "measured_fields": 5,
      "skipped_fields": 7,
      "rejected_values": 0,
      "elapsed_seconds": 4.26
    },
    {
      "dataset": "payments.payment_attempts",
      "rows": 240837,
      "source_bytes": 203833367,
      "measured_fields": 18,
      "skipped_fields": 9,
      "rejected_values": 0,
      "elapsed_seconds": 14.9841
    },
    {
      "dataset": "payments.refunds",
      "rows": 15293,
      "source_bytes": 7519250,
      "measured_fields": 4,
      "skipped_fields": 10,
      "rejected_values": 0,
      "elapsed_seconds": 0.449
    },
    {
      "dataset": "pim.products",
      "rows": 500,
      "source_bytes": 266947,
      "measured_fields": 2,
      "skipped_fields": 15,
      "rejected_values": 0,
      "elapsed_seconds": 0.0451
    },
    {
      "dataset": "pricing.prices",
      "rows": 8635,
      "source_bytes": 2607809,
      "measured_fields": 3,
      "skipped_fields": 7,
      "rejected_values": 0,
      "elapsed_seconds": 0.1885
    },
    {
      "dataset": "procurement.goods_receipts",
      "rows": 65805,
      "source_bytes": 24971743,
      "measured_fields": 1,
      "skipped_fields": 8,
      "rejected_values": 0,
      "elapsed_seconds": 0.9195
    },
    {
      "dataset": "procurement.purchase_order_line_fulfilments",
      "rows": 62154,
      "source_bytes": 13324264,
      "measured_fields": 1,
      "skipped_fields": 3,
      "rejected_values": 0,
      "elapsed_seconds": 0.5167
    },
    {
      "dataset": "procurement.purchase_order_lines",
      "rows": 62154,
      "source_bytes": 25903480,
      "measured_fields": 2,
      "skipped_fields": 9,
      "rejected_values": 0,
      "elapsed_seconds": 1.1311
    },
    {
      "dataset": "procurement.purchase_orders",
      "rows": 39072,
      "source_bytes": 9885216,
      "measured_fields": 1,
      "skipped_fields": 6,
      "rejected_values": 0,
      "elapsed_seconds": 0.4757
    },
    {
      "dataset": "procurement.sourcing_agreements",
      "rows": 7535,
      "source_bytes": 3363069,
      "measured_fields": 4,
      "skipped_fields": 10,
      "rejected_values": 0,
      "elapsed_seconds": 0.2438
    },
    {
      "dataset": "procurement.supplier_shipments",
      "rows": 65805,
      "source_bytes": 34402160,
      "measured_fields": 3,
      "skipped_fields": 10,
      "rejected_values": 0,
      "elapsed_seconds": 1.3766
    },
    {
      "dataset": "returns.customer_returns",
      "rows": 15293,
      "source_bytes": 11414352,
      "measured_fields": 3,
      "skipped_fields": 15,
      "rejected_values": 0,
      "elapsed_seconds": 0.628
    },
    {
      "dataset": "returns.return_dispositions",
      "rows": 15293,
      "source_bytes": 9327989,
      "measured_fields": 2,
      "skipped_fields": 13,
      "rejected_values": 0,
      "elapsed_seconds": 0.4641
    },
    {
      "dataset": "store.stores",
      "rows": 66,
      "source_bytes": 20965,
      "measured_fields": 2,
      "skipped_fields": 10,
      "rejected_values": 0,
      "elapsed_seconds": 0.0217
    },
    {
      "dataset": "supplier.supplier_capabilities",
      "rows": 238,
      "source_bytes": 45896,
      "measured_fields": 0,
      "skipped_fields": 5,
      "rejected_values": 0,
      "elapsed_seconds": 0.0205
    },
    {
      "dataset": "supplier.suppliers",
      "rows": 72,
      "source_bytes": 19699,
      "measured_fields": 2,
      "skipped_fields": 8,
      "rejected_values": 0,
      "elapsed_seconds": 0.0203
    },
    {
      "dataset": "wms.inbound_receipt_routes",
      "rows": 62154,
      "source_bytes": 34868394,
      "measured_fields": 0,
      "skipped_fields": 12,
      "rejected_values": 0,
      "elapsed_seconds": 1.0551
    },
    {
      "dataset": "wms.inventory_locations",
      "rows": 155,
      "source_bytes": 42718,
      "measured_fields": 1,
      "skipped_fields": 7,
      "rejected_values": 0,
      "elapsed_seconds": 0.0236
    },
    {
      "dataset": "wms.inventory_movements",
      "rows": 823107,
      "source_bytes": 501867128,
      "measured_fields": 3,
      "skipped_fields": 13,
      "rejected_values": 0,
      "elapsed_seconds": 19.6488
    },
    {
      "dataset": "wms.warehouse_assortments",
      "rows": 7560,
      "source_bytes": 2744504,
      "measured_fields": 2,
      "skipped_fields": 8,
      "rejected_values": 0,
      "elapsed_seconds": 0.16
    },
    {
      "dataset": "wms.warehouses",
      "rows": 31,
      "source_bytes": 11944,
      "measured_fields": 3,
      "skipped_fields": 10,
      "rejected_values": 0,
      "elapsed_seconds": 0.0222
    }
  ]
}
```

##### Profiles

```json
availability.availability_snapshots.average_daily_units
{
  "kind": "decimal",
  "counts": {
    "non_null_count": 4404,
    "valid_count": 4404,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "shape": {
    "max_integer_digits": 1,
    "max_scale": 2
  }
}

availability.availability_snapshots.days_of_cover
{
  "kind": "decimal",
  "counts": {
    "non_null_count": 3853,
    "valid_count": 3853,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "shape": {
    "max_integer_digits": 5,
    "max_scale": 2
  }
}

oms.order_items.line_total
{
  "kind": "decimal",
  "counts": {
    "non_null_count": 406468,
    "valid_count": 406468,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "shape": {
    "max_integer_digits": 7,
    "max_scale": 2
  }
}

oms.order_items.unit_price
{
  "kind": "decimal",
  "counts": {
    "non_null_count": 406468,
    "valid_count": 406468,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "shape": {
    "max_integer_digits": 6,
    "max_scale": 2
  }
}

oms.orders.order_total
{
  "kind": "decimal",
  "counts": {
    "non_null_count": 221000,
    "valid_count": 221000,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "shape": {
    "max_integer_digits": 7,
    "max_scale": 2
  }
}

payments.payment_attempts.amount
{
  "kind": "decimal",
  "counts": {
    "non_null_count": 240837,
    "valid_count": 240837,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "shape": {
    "max_integer_digits": 7,
    "max_scale": 2
  }
}

payments.payment_attempts.authorized_at
{
  "kind": "datetime",
  "counts": {
    "non_null_count": 221000,
    "valid_count": 221000,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "offset_aware_count": 221000,
  "naive_count": 0,
  "max_fractional_digits": 0
}

payments.payment_attempts.captured_at
{
  "kind": "datetime",
  "counts": {
    "non_null_count": 213244,
    "valid_count": 213244,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "offset_aware_count": 213244,
  "naive_count": 0,
  "max_fractional_digits": 0
}

payments.payment_attempts.declined_at
{
  "kind": "datetime",
  "counts": {
    "non_null_count": 19837,
    "valid_count": 19837,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "offset_aware_count": 19837,
  "naive_count": 0,
  "max_fractional_digits": 0
}

payments.payment_attempts.initiated_at
{
  "kind": "datetime",
  "counts": {
    "non_null_count": 240837,
    "valid_count": 240837,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "offset_aware_count": 240837,
  "naive_count": 0,
  "max_fractional_digits": 0
}

payments.payment_attempts.voided_at
{
  "kind": "datetime",
  "counts": {
    "non_null_count": 7756,
    "valid_count": 7756,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "offset_aware_count": 7756,
  "naive_count": 0,
  "max_fractional_digits": 0
}

payments.refunds.refund_amount
{
  "kind": "decimal",
  "counts": {
    "non_null_count": 15293,
    "valid_count": 15293,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "shape": {
    "max_integer_digits": 7,
    "max_scale": 2
  }
}

pricing.prices.list_price
{
  "kind": "decimal",
  "counts": {
    "non_null_count": 8635,
    "valid_count": 8635,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "shape": {
    "max_integer_digits": 6,
    "max_scale": 2
  }
}

procurement.purchase_order_lines.unit_cost
{
  "kind": "decimal",
  "counts": {
    "non_null_count": 62154,
    "valid_count": 62154,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "shape": {
    "max_integer_digits": 6,
    "max_scale": 2
  }
}

procurement.sourcing_agreements.unit_cost
{
  "kind": "decimal",
  "counts": {
    "non_null_count": 7535,
    "valid_count": 7535,
    "physical_mismatch_count": 0,
    "invalid_syntax_count": 0,
    "invalid_value_count": 0,
    "unsupported_precision_count": 0
  },
  "shape": {
    "max_integer_digits": 6,
    "max_scale": 2
  }
}
```

## Reconciled Outcomes

| Measure | Result |
|---|---:|
| Datasets | 30 of 30 |
| Rows | 2,967,839 |
| Source bytes | 1,613,364,187 (1.613 GB; 1.503 GiB) |
| Dataset-field combinations | 369 |
| Logically assessed fields | 85 |
| Not-applicable fields | 284 |
| Non-null values assessed | 9,411,790 |
| Rejected logical values | 0 |
| End-to-end processing time | 73.5836 s |
| Rows/second (reported) | 40,332.88 |
| Source volume/elapsed time | 21.93 MB/s |


The row counts, byte sizes, field counts all sum to the expected estate totals for each of the 30 datasets. The four logical domain counts also reconcile. The per-dataset times sum to 73.5745 seconds; the small difference from overall elapsed time is consistent with loop overhead and rounding.

| Logical domain | Fields | Non-null observations | Accepted | Rejected |
|---|---:|---:|---:|---:|
| Date | 39 | 2,663,774 | 2,663,774 | 0 |
| Literal | 31 | 4,668,695 | 4,668,695 | 0 |
| Decimal | 10 | 1,376,647 | 1,376,647 | 0 |
| Timestamp | 5 | 702,674 | 702,674 | 0 |
| **Total** | **85** | **9,411,790** | **9,411,790** | **0** |

All rejection catagories (physical mismatches, invalid syntax, invalid value, and unsupported precision) were all zero across all measured domains. All 284 unassessed fields were labled as `NOT_APPLICABLE`, so no undeclared or unsupported declaration fields appeared. Two datasets `supplier.supplier_capabilities` and `wms.inbound_receipt_routes`, had no assessed logical fields. Their physical evidence and source fingerprints were still measured and reconciled.

## Interpreting the Denominators

The experiment covered every dataset and row in the catalogue. It also assessed 23.04 percent of all the dataset-field combinations under the current logical interpretation policy. The remaining 76.96 percent are explicitly non applicable assessments, so they were appripriately NOT dropped fields or an indication of poor test coverage. String, integer, boolean, and nested domains outside of the current four implemented logical interpreters still have evidence of their physical presence. Future analysis will introduce appropriate specific domain properties.

Zero rejected observations was a very reassuring result describing a very clean source estate as expected. It means that every assessed non-null value was accepted by the current version of the logical interpreter, however the issue of business rules being consistently held is another consideration, and a clean estate does not mean adherence to any established business rules. Valid decimal strings can still potentially violate a target precision or scale or monetary rule, accepted date/timestamp syntax does not prove correct ordering of temporal events either. Furthermore, a valid literal vocabulary membership does not directly prove correct transitions between statuses, nor does the clean run demonstrate defect detection or rule out the interpreter being potentially weak. Although, use of deliberately invalid test fixtures, exact reference checks, property testing, and mutation testing throughout these increments provide confidence in the validity of this observational evidence.

Ultimately, for future data ontology ambitions and data contracts, the distinction is clear and strict: profiling evidence serves to describe the observed population, wheras a reviewed contract defines what the actual obligations for future deliveries include. 

## Decimal and Temporal Findings

The experiment results at the data field-level reconcile to the reported domain totals: 1,376,647 valid decimals and 702,674 valid timestamps, with zero rejected values. The decimal evidence records independent maximum integer digits and maximum scale over each field. The minimum common observed precision is max(1, max_integer_digits + max_scale). This is a representational lower bound for the observed population, not an approved production schema.

| Dataset.field | Non-null values | Max integer digits | Max scale | Minimum observed type |
|---|---:|---:|---:|---|
| `availability.availability_snapshots.average_daily_units` | 4,404 | 1 | 2 | `DECIMAL(3,2)` |
| `availability.availability_snapshots.days_of_cover` | 3,853 | 5 | 2 | `DECIMAL(7,2)` |
| `oms.order_items.line_total` | 406,468 | 7 | 2 | `DECIMAL(9,2)` |
| `oms.order_items.unit_price` | 406,468 | 6 | 2 | `DECIMAL(8,2)` |
| `oms.orders.order_total` | 221,000 | 7 | 2 | `DECIMAL(9,2)` |
| `payments.payment_attempts.amount` | 240,837 | 7 | 2 | `DECIMAL(9,2)` |
| `payments.refunds.refund_amount` | 15,293 | 7 | 2 | `DECIMAL(9,2)` |
| `pricing.prices.list_price` | 8,635 | 6 | 2 | `DECIMAL(8,2)` |
| `procurement.purchase_order_lines.unit_cost` | 62,154 | 6 | 2 | `DECIMAL(8,2)` |
| `procurement.sourcing_agreements.unit_cost` | 7,535 | 6 | 2 | `DECIMAL(8,2)` |

All the decimal fields have an observed maximum scale of two, which makes sense given the source estate currency scale. However, this does not imply a common currency scale policy, or that individual observations all have exactly two fractional digits. Eventually, the contract design will consider business limits, potentiality for future growth, arithmetic operations, and clearly defined rounding policies. The availability field days_of_cover has 3,853 non-null observations out of 4,404 rows (87.49% non-null completeness); the remaining 551 are absent or null, distinguishable using its physical profile. No logical rejection was found.

| `payments.payment_attempts` field | Valid | Offset-aware | Naive | Max fractional digits |
|---|---:|---:|---:|---:|
| `initiated_at` | 240,837 | 240,837 | 0 | 0 |
| `authorized_at` | 221,000 | 221,000 | 0 | 0 |
| `captured_at` | 213,244 | 213,244 | 0 | 0 |
| `declined_at` | 19,837 | 19,837 | 0 | 0 |
| `voided_at` | 7,756 | 7,756 | 0 | 0 |
| **Total** | **702,674** | **702,674** | **0** | **0** |

All the observed non-null timestamps were UTC offset-aware with second level lexical precision. This is promising and clean, however temporal ording and correctness is still another obligation that requires consideration.

Two aggregated identifies demonstrate the payment lifecycle rules:

- 221,000 authorised + 19,837 declined = 240,837 initiated.
- 213,244 captured + 7,756 voided = 221,000 authorised.

Matching marginal counts cannot establish that these categories are disjoint and exhaustive per record, nor that events occur in the correct sequence. A record-level check against approved domain semantics is required before promoting these observations to an executable contract. This is a concrete bridge from profiling to ontology grounded business rules and eventual state machine verification.

## Acceptance and Next Increments

The full test suite has passed and the complete source estate experiment provided stronge positive evidence for the success of the catalogue driven logical profiling increment. 

Next is candidate key and relationship discovery. 




