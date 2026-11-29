# Observed Schema Discovery - Guide

## Objective

Observed schema discovery intends to establish the physical structure of delivered source data independently of producer declarations.

Mercatura combines native JSONL inspection with DuckDB analytical inference. These approaches serve to provide complementary schema derivation evidence rather than interchangeable schemas.

## Physical, logical and inferred schemas

A single attribute can have several legitimate representations.

| Layer | Example |
|---|---|
| Declared logical type | Python `Decimal` |
| Observed physical type | JSON string `"19.99"` |
| Inferred analytical type | DuckDB VARCHAR |
| Approved target type | A contract-defined decimal type |

JSON has no native date, timestamp or fixed precision monetary type. These values require explicit interpretation.

Analytical inference with DuckDB is used to recognize additional structure, such as timestamp formatted strings, but it cannot independently establish the complete business semantics of a field.

Consequently, schema inference must not automatically become an approved data contract. Ultimately, more evidence and inspection is required before making core data contract decisions.

## Source structural discovery and Faithfulness

The native source system data scanner records the frequency of each observed physical type.

Its supported categories are:

| Category | Example |
|---|---|
| String | `"東京"` |
| Integer-form number | `42` |
| Fractional or exponent-form number | `19.99`, `1e3` |
| Boolean | `true` |
| Null | `null` |
| Array | `[1, 2]` |
| Object | `{"market":"GB"}` |

The distinction between integer and number is a discovery convention; JSON itself defines a common number category.

Python booleans must be classified before integers because `bool` is a subclass of `int` in Python.

### Missing versus null

Take three records:

```json
{"id":1,"reference":null}
{"id":2}
{"id":3,"reference":"ABC"}
```

The reference field has:

| Measurement | Count |
|---|---:|
| Total records | 3 |
| Present | 2 |
| Missing | 1 |
| Explicit null | 1 |
| Non-null | 1 |

The core source data accounting relationships are:

```text
missing = total_rows - present

non_null = present - null

present = sum(type_counts)
```

## Streaming inspection and computational efficiency

Loading an entire source dataset into Python memory is unnecessary for structural discovery, especially if the volume of source data is significant.

JSONL supports sequential record-by-record processing:

```python
with path.open("rb") as source_file:
    for line in source_file:
        record = parse_record(line)
        inspect_record(record)
```

Accumulated counters are retained for tallying the presence of types in the source data rather than retaining complete business records as part of said counting process.

```python
field_counts[name][kind] += 1
```

Missing field counts are calculated after scanning instead of updating every known field for every record to avoid the excessive sequential recalculation of missing field counts. 

This also handles fields that appear late in a delivery.

For a file containing B bytes, M field occurrences and F distinct fields:

- Parsing and counting require approximately O(B + M) processing
- Deterministic field ordering requires O(F log F)
- Accumulator memory depends on the number of fields and supported type categories, plus the current record

This is local streaming iteration, not distributed stream processing since the current source data estate is not large enough in volume to warrant big data processing framework usage, and can be done conventionally as of this increment.

### Full scanning versus sampling

Sampling reduces computational cost of a source data discovery and profiling scan, but may overlook rare structural anomalies existing outside of the sampling subset.

For n independent observations and anomaly prevalence p:

$$P(\text{detection}) = 1 - (1 - p)^n$$


Mercatura performs full structural scans because the existing estate is sufficiently small for local processing, so the risk of overlooking anomalies is currently zero.

Sampling and approximate statistical measurements remain useful for larger sources, but their limitations are potentially significant, and with the potential of expanding the source data file volume, distributed processing for source profiling and discovery may be a valid refactor consideration.

## Parser reliability

The native scanner adopts explicit parsing policies:

| Condition | Treatment |
|---|---|
| Invalid UTF-8 | Reject |
| Malformed JSON | Reject |
| Blank record | Reject |
| Duplicate object key | Reject |
| NaN or Infinity | Reject |
| Root-level non-object | Reject |
| Missing property | Record evidence |
| Explicit null | Record evidence |
| Mixed physical types | Record evidence |
| Empty file | Return zero-row observation |

Python's default JSON parser accepts some representations that Mercatura deliberately rejects.

Duplicate object keys, for example, can cause silent overwriting of values. The scanner uses `object_pairs_hook` to detect them before constructing a dictionary.

Fractional numeric tokens are parsed with:

```python
json.loads(
    text,
    parse_float=Decimal,
    parse_constant=_reject_constant,
    object_pairs_hook=_unique_object,
)
```

Using Decimal avoids initial binary floating point conversion. Quoted decimal values remain strings.

Malformed records currently terminate discovery rather than producing a partial successful report. Quarantine and configurable failure policies belong to later ingestion implementation.

## DuckDB and analytical inference

DuckDB is an embedded analytical database that can query JSONL, CSV and Parquet directly.

Below is an example of a source profiling SQL query that DuckDB can be used to execute:

```sql
SELECT
    payment_status,
    COUNT(*) AS attempt_count
FROM read_ndjson_auto('payment_attempts.jsonl')
GROUP BY payment_status;
```

Its native, vectorized analytical execution makes it suitable for statistical profiling, aggregation and local reconciliation.

However, analytical representations may discard source distinctions.

| Field | Native observation | DuckDB inference |
|---|---|---|
| amount | String | VARCHAR |
| attempt_number | Integer | BIGINT |
| initiated_at | String | TIMESTAMP WITH TIME ZONE |
| captured_at | Null, string | TIMESTAMP WITH TIME ZONE |

The native scanner establishes physical evidence, whereas DuckDB establishes a convenient analytical representation.

Ultimately the reconciliation between the physical and analytical profiling representations is used to derive a final coherent and evidence-supported source data contract.


## Mercatura discovery results

The complete canonical estate was successfully scanned.

| Measurement | Result |
|---|---:|
| Operational datasets | 30 |
| Records inspected | 2,967,839 |
| Observed dataset-field definitions | 369 |
| Heterogeneous fields | 0 |
| Observed fields with missing properties | 0 |
| Execution time | 43.49 seconds |
| Approximate throughput | 68,242 records/second |

```bash
MERCATURA OBSERVED SCHEMA DISCOVERY
====================================================================================================
Datasets: 30
Total rows: 2,967,839
Total observed fields: 369
Heterogeneous fields: 0
Fields with missing values: 0
Elapsed seconds: 43.49

DATASET                                            ROWS    FIELDS     MIXED   MISSING
-------------------------------------------------------------------------------------
store.stores                                         66        12         0         0
pim.products                                        500        17         0         0
assortment.assortments                            4,404         6         0         0
pricing.prices                                    8,635        10         0         0
supplier.suppliers                                   72        10         0         0
supplier.supplier_capabilities                      238         5         0         0
procurement.sourcing_agreements                   7,535        14         0         0
procurement.purchase_orders                      39,072         7         0         0
procurement.purchase_order_lines                 62,154        11         0         0
procurement.purchase_order_line_fulfilments      62,154         4         0         0
procurement.supplier_shipments                   65,805        13         0         0
procurement.goods_receipts                       65,805         9         0         0
wms.warehouses                                       31        13         0         0
wms.inventory_locations                             155         8         0         0
wms.warehouse_assortments                         7,560        10         0         0
wms.inbound_receipt_routes                       62,154        12         0         0
wms.inventory_movements                         823,107        16         0         0
crm.customers                                    50,100        13         0         0
loyalty.loyalty_memberships                      20,936         7         0         0
oms.orders                                      221,000        12         0         0
oms.order_items                                 406,468        10         0         0
payments.payment_attempts                       240,837        27         0         0
fulfilment.fulfilment_requests                  193,218        15         0         0
fulfilment.fulfilment_allocations               191,850        14         0         0
fulfilment.inventory_reservations               191,850        17         0         0
fulfilment.outbound_shipments                   191,850        17         0         0
returns.customer_returns                         15,293        18         0         0
returns.return_dispositions                      15,293        15         0         0
payments.refunds                                 15,293        14         0         0
availability.availability_snapshots               4,404        13         0         0
```

The dataset and field counts independently reconcile to the reported totals.

These results establish consistent observed field structure and successful parsing under the implemented policies.

However, this does not independently establish logical schema compatibility, business correctness or complete declared field coverage.

### Payment-attempt observations

```bash
Dataset: payments.payment_attempts
Rows: 240,837
Fields: 27
Heterogeneous fields: 0

FIELD                              PRESENT     MISSING        NULL  TYPES
----------------------------------------------------------------------------------------------------
amount                             240,837           0           0  string
attempt_number                     240,837           0           0  integer
authentication_result              240,837           0           0  string
authorized_at                      240,837           0      19,837  null, string
bank_payment_rail                  240,837           0     225,649  null, string
captured_at                        240,837           0      27,593  null, string
card_funding_type                  240,837           0     100,146  null, string
card_last_four                     240,837           0     100,146  null, string
card_network                       240,837           0     100,146  null, string
card_presence                      240,837           0     100,146  null, string
currency                           240,837           0           0  string
decline_reason                     240,837           0     221,000  null, string
decline_type                       240,837           0     221,000  null, string
declined_at                        240,837           0     221,000  null, string
entry_mode                         240,837           0           0  string
initiated_at                       240,837           0           0  string
market_code                        240,837           0           0  string
order_id                           240,837           0           0  string
payment_id                         240,837           0           0  string
payment_method                     240,837           0           0  string
payment_reference                  240,837           0           0  string
payment_status                     240,837           0           0  string
payment_token                      240,837           0      15,188  null, string
processor                          240,837           0           0  string
processor_reference                240,837           0           0  string
voided_at                          240,837           0     233,081  null, string
wallet_provider                    240,837           0     155,879  null, string

MONETARY REPRESENTATION
{
  "name": "amount",
  "present_count": 240837,
  "missing_count": 0,
  "null_count": 0,
  "type_counts": [
    {
      "kind": "string",
      "count": 240837
    }
  ]
}

```

```bash
DUCKDB INFERRED SCHEMA
=================================================================
amount                        VARCHAR
attempt_number                BIGINT
authentication_result         VARCHAR
authorized_at                 TIMESTAMP WITH TIME ZONE
bank_payment_rail             VARCHAR
captured_at                   TIMESTAMP WITH TIME ZONE
card_funding_type             VARCHAR
card_last_four                VARCHAR
card_network                  VARCHAR
card_presence                 VARCHAR
currency                      VARCHAR
decline_reason                VARCHAR
decline_type                  VARCHAR
declined_at                   TIMESTAMP WITH TIME ZONE
entry_mode                    VARCHAR
initiated_at                  TIMESTAMP WITH TIME ZONE
market_code                   VARCHAR
order_id                      VARCHAR
payment_id                    VARCHAR
payment_method                VARCHAR
payment_reference             VARCHAR
payment_status                VARCHAR
payment_token                 VARCHAR
processor                     VARCHAR
processor_reference           VARCHAR
voided_at                     TIMESTAMP WITH TIME ZONE
wallet_provider               VARCHAR
```

The payment dataset contains 240,837 records and 27 fields.

All payment amounts were physically represented as strings, consistent with the intended Decimal serialization policy.

Many payment-specific attributes contained legitimate null values. For example, bank payment attributes are irrelevant to card transactions and therefore are null.

This illustrates conditional completeness: a field may be mandatory under one business condition but legitimately null under another.

Automated profiling intends identify such patterns without automatically treating high null rates as quality failures.

## Relationship to MDDI and MDDQ

Observed schema discovery provides significant evidence for future automated source onboarding.

```mermaid
%%{init: {'flowchart': {'curve': 'basis', 'nodeSpacing': 30, 'rankSpacing': 50}}}%%
graph TD
    A("Declared logical schema") --> E("Candidate data contract")
    B("Observed physical schema") --> E
    C("Analytical inference") --> E
    D("Business semantics") --> E
    E --> F("Approved ingestion and quality policies")

    classDef inputNode fill:#1e1e2e,stroke:#89b4fa,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef artifactNode fill:#1e1e2e,stroke:#cba6f7,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef outputNode fill:#181825,stroke:#a6e3a1,stroke-width:1.5px,color:#a6e3a1,font-weight:600;

    class A,B,C,D inputNode;
    class E artifactNode;
    class F outputNode;

    linkStyle default stroke:#585b70,stroke-width:2px;
```

The discovery engine establishes field presence, physical types and structural consistency across declared and observed schemas, analytical inference, in conjunction with known business semantics.

Later contract and quality components will determine whether these observations are acceptable.

For example, a string observed in a declared Decimal field may be an entirely valid serialization. The remaining requirement is to verify whether its contents can be parsed according to the approved monetary policy.

## Limitations and engineering decisions

| Decision | Rationale |
|---|---|
| Native JSON inspection | Preserve physical structural evidence |
| Full scanning | Detect rare structural variations |
| Streaming iteration | Avoid retaining the complete estate in memory |
| Strict parser policies | Prevent ambiguous or malformed inputs from silently passing |
| DuckDB as a complementary tool | Delegate analytical inference and aggregation |
| Top-level discovery | Avoid premature recursive profiling complexity |

The current scanner cannot discover a field absent from every record, validate the contents of monetary strings, establish primary key uniqueness or verify nested element types.

These limitations motivate subsequent schema reconciliation and profiling capabilities.

---

