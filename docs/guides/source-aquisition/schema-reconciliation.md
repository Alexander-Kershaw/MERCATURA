# Schema Reconciliation - Guide

## Objective

The schema reconciliation segment of the source discovery system compares producer declared logical schemas against the physical structure of delivered source data. The comparison is being used to identify structural discrepancies, establish representational compatibility and distinguish actual potential DQ violations from insufficient observational evidence.

This source discovery capability is allowing Mercatura to reason about its data sources, and provides an important foundation for automated data contracts, metadata driven ingestion and data quality rule generation.

## Type compatibility and serialization

Logical and physical types do not necessarily need to be identical.

For example, Mercatura serializes Python Decimal values as JSON strings.

```python
amount: Decimal
```

```json
{"amount": "19.99"}
```

A simple equality comparison between the declared and observed types would, in this case incorrectly classify this representation as incompatible, when in actuality, they represent the same logical type, the physical type is different due to JSON type limitations (not explicit Decimal type in JSON).

Instead, reconciliation applies an core explicit serialization policy.

| Logical type | Permitted JSON representation |
|---|---|
| String | String |
| Integer | Integer-form number |
| Float | Fractional or exponent-form number |
| Boolean | Boolean |
| Decimal | String |
| Date | String |
| Datetime | String |
| Null | Null |
| List or tuple | Array |
| Dictionary | Object |
| Literal | Physical types of its permitted values |
| Union | Combined representations of its member types |

These mappings describe the current JSONL exporter. Other sources and formats may require different compatibility policies which will be addressed if additional sources are intended to be onboarded.

### Recursive compatibility

Compound types are evaluated recursively.

For instance:

```python
Decimal | int | None
```

Is compounded of Decimal, integer, and null types.

produces the permitted physical representations:

```python
("integer", "null", "string")
```

Different logical types may map to the same physical representation in some cases. A union of Decimal, date and string therefore produces only one permitted physical category, which in this case is a string.

Physical compatibility, therefore cannot independently resolve the intended logical interpretation.

## Threefold levels of validation

Schema reconciliation forms one part of a broader validation architecture that is being implemented.

| Level | Responsibility | Example |
|---|---|---|
| Structural compatibility | Verify field presence, nullability and physical representations | Amount is a JSON string |
| Logical value validity | Verify that values conform to their intended logical types | Amount can be parsed as Decimal |
| Business integrity | Verify domain-specific requirements | Captured amount equals order total |

The current comparator logic implements structural compatibility only. So the comparison is limited to verifications of the presence of data fields, their nullability, and reconciliation of their physical representations between declared and observed source discovery.

A value such as `"not-a-decimal"` can satisfy structural comparison while failing logical validation.

Similarly, an unsupported payment-status string can satisfy physical compatibility while violating its declared controlled vocabulary.

These are intentional component boundaries rather than endorsements of invalid data.

## Comparison outcomes and findings

The comparator produces three possible outcomes.

| Outcome | Interpretation |
|---|---|
| COMPATIBLE | No structural discrepancies detected and sufficient evidence under the comparison policy |
| INCOMPATIBLE | At least one structural discrepancy detected |
| INCONCLUSIVE | No structural contradiction established, but observational evidence is insufficient |

The comparator outcome flow is as follows:


```mermaid
flowchart TD
    A[Comparison findings] --> B{Any errors?}

    B -->|Yes| C[INCOMPATIBLE]
    B -->|No| D{Insufficient evidence?}

    D -->|Yes| E[INCONCLUSIVE]
    D -->|No| F[COMPATIBLE]

    classDef incompatible fill:#fee2e2,stroke:#dc2626,color:#991b1b
    classDef inconclusive fill:#fef3c7,stroke:#d97706,color:#92400e
    classDef compatible fill:#dcfce7,stroke:#16a34a,color:#166534

    class C incompatible
    class E inconclusive
    class F compatible
  ```

Errors take precedence over informational findings.

| Finding | Meaning |
|---|---|
| MISSING_DECLARED_FIELD | A declared field is absent from every record in a non-empty dataset |
| PARTIALLY_MISSING_FIELD | A declared field is absent from some records |
| UNDECLARED_FIELD | An observed field has no corresponding declaration |
| UNEXPECTED_NULL | Null is observed in a non-nullable field |
| INCOMPATIBLE_PHYSICAL_TYPE | An observed representation is not permitted |
| NO_NON_NULL_EVIDENCE | A nullable field has no observed non-null values |
| EMPTY_DATASET | No records are available for comparison |

Findings retain dataset context, field identity, affected row counts and expected and observed physical types.

Note that the sum of affected row counts does not necessarily represent the number of distinct invalid records. A single record may violate several rules simltaneously.

## Implementation and engineering reasoning

The implementation separates metadata representation from comparison logic.

| Module | Responsibility |
|---|---|
| `comparison_schema.py` | Defines structured findings and comparison results |
| `comparison.py` | Implements compatibility mappings and reconciliation |

The comparison engine consumes previously discovered metadata rather than reading business records directly.

```mermaid
%%{init: {'flowchart': {'curve': 'basis', 'nodeSpacing': 30, 'rankSpacing': 50}}}%%
graph LR
    A("Declared schema") --> C("Schema comparison")
    B("Observed schema") --> C
    C --> D("Structured findings")

    classDef inputNode fill:#1e1e2e,stroke:#89b4fa,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef processNode fill:#1e1e2e,stroke:#cba6f7,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef outputNode fill:#181825,stroke:#a6e3a1,stroke-width:1.5px,color:#a6e3a1,font-weight:600;

    class A,B inputNode;
    class C processNode;
    class D outputNode;

    linkStyle default stroke:#585b70,stroke-width:2px;
```


A more globel view of the overall source discovery to ingestion and quality policy generation is as follows:

```mermaid
%%{init: {'flowchart': {'curve': 'basis', 'nodeSpacing': 30, 'rankSpacing': 50}}}%%
graph TD
    A("Declared logical schema") --> C("Schema comparison")
    B("Observed physical schema") --> C
    C --> D("Structured findings")

    D --> G("Candidate data contract")
    E("Analytical inference") --> G
    F("Business semantics") --> G

    G --> H("Approved ingestion and quality policies")

    classDef inputNode fill:#1e1e2e,stroke:#89b4fa,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef processNode fill:#1e1e2e,stroke:#f9e2af,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef artifactNode fill:#1e1e2e,stroke:#cba6f7,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef outputNode fill:#181825,stroke:#a6e3a1,stroke-width:1.5px,color:#a6e3a1,font-weight:600;

    class A,B,E,F inputNode;
    class C processNode;
    class D,G artifactNode;
    class H outputNode;

    linkStyle default stroke:#585b70,stroke-width:2px;
```


### Set-based field reconciliation

Let D represent declared field names and O represent observed field names.

```text
D − O : Missing declared fields

O − D : Undeclared observed fields

D ∩ O : Fields requiring compatibility checks
```

The intersection of declared and observed fields, may look as follows:

```mermaid
venn-beta
    title Declared vs Observed Schema

    set D["Declared fields"]
        text D1["order_id"]
        text D2["Missing field"]

    set O["Observed fields"]
        text O1["new_field"]
        text O2["Undeclared field"]

    union D,O["Common fields"]
        text C1["amount"]
        text C2["currency"]
        text C3["status"]
        text C4["Compatibility checks"]

    style D fill:#6486bc,fill-opacity:0.15
    style O fill:#39876b,fill-opacity:0.15
```

| Set operation | Interpretation |
|---|---|
| $D \setminus O$ | Missing declared fields |
| $O \setminus D$ | Undeclared observed fields |
| $D \cap O$ | Common fields requiring compatibility checks |

Matching field counts in isolation do not effectively establish schema equality. Reconciliation therefore evaluates the identities and compatibility of the individual fields instead of trusting basic comparative arithmatic.

Moreover, equal field counts do not establish schema equality. A missing field and an unexpected replacement field may produce identical counts.

The comparator therefore uses field identities rather than counts alone to avoid this issue.

### Identity-based dataset matching

Datasets are matched using qualified identities such as `oms.orders`.

```python
declared_by_name = {schema.qualified_name: schema for schema in declared_schemas}
```

This is effectively analogous to a keyed join in relational processing. Note that the positional matching with a conventional `zip()` approach would be unsafe because the two schema collections may have different ordering causing missalighment of field names between schemas.

Duplicate identities must also be rejected because dictionary construction would otherwise silently overwrite them.

### Validating discovery evidence

Metadata itself is intended to satisfy integrity requirements.

Before comparison, the engine checks that:

- Present and missing counts reconcile to dataset row counts
- Type frequencies reconcile to field occurrence counts
- Explicit null counts agree with observed null-type frequencies
- Observed field names and type categories are unique

Contradictory metadata raises an execution error, because conclusions derived from unreliable evidence cannot be inherently trusted.

This is different from the source discrepancy, which is returned as a structured finding.

## Verification results

The complete canonical Mercatura source data estate was successfully reconciled.

| Measurement | Result |
|---|---:|
| Declared datasets | 30 |
| Observed datasets | 30 |
| Compared datasets | 30 |
| Records inspected | 2,967,839 |
| Declared dataset-field definitions | 369 |
| Observed dataset-field definitions | 369 |
| Compatible datasets | 27 |
| Incompatible datasets | 0 |
| Inconclusive datasets | 3 |
| Structural error findings | 0 |
| Informational findings | 3 |

The actual complete estate reconciliation is as follows:


```bash
MERCATURA SOURCE SCHEMA RECONCILIATION
====================================================================================================
Declared datasets: 30
Observed datasets: 30
Compared datasets: 30
Records inspected: 2,967,839
Declared fields: 369
Observed fields: 369

COMPARISON STATUS
----------------------------------------
COMPATIBLE                     27
INCOMPATIBLE                    0
INCONCLUSIVE                    3

EXECUTION TIME
----------------------------------------
Declared discovery: 0.1725s
Observed discovery: 41.1576s
Schema comparison:  0.0028s

DATASET                                      DECLARED  OBSERVED  ERRORS    INFO  STATUS
---------------------------------------------------------------------------------------------------------
assortment.assortments                              6         6       0       0  COMPATIBLE
availability.availability_snapshots                13        13       0       0  COMPATIBLE
crm.customers                                      13        13       0       0  COMPATIBLE
fulfilment.fulfilment_allocations                  14        14       0       0  COMPATIBLE
fulfilment.fulfilment_requests                     15        15       0       0  COMPATIBLE
fulfilment.inventory_reservations                  17        17       0       1  INCONCLUSIVE
fulfilment.outbound_shipments                      17        17       0       0  COMPATIBLE
loyalty.loyalty_memberships                         7         7       0       0  COMPATIBLE
oms.order_items                                    10        10       0       0  COMPATIBLE
oms.orders                                         12        12       0       0  COMPATIBLE
payments.payment_attempts                          27        27       0       0  COMPATIBLE
payments.refunds                                   14        14       0       0  COMPATIBLE
pim.products                                       17        17       0       0  COMPATIBLE
pricing.prices                                     10        10       0       0  COMPATIBLE
procurement.goods_receipts                          9         9       0       0  COMPATIBLE
procurement.purchase_order_line_fulfilments         4         4       0       0  COMPATIBLE
procurement.purchase_order_lines                   11        11       0       0  COMPATIBLE
procurement.purchase_orders                         7         7       0       0  COMPATIBLE
procurement.sourcing_agreements                    14        14       0       0  COMPATIBLE
procurement.supplier_shipments                     13        13       0       0  COMPATIBLE
returns.customer_returns                           18        18       0       0  COMPATIBLE
returns.return_dispositions                        15        15       0       0  COMPATIBLE
store.stores                                       12        12       0       1  INCONCLUSIVE
supplier.supplier_capabilities                      5         5       0       0  COMPATIBLE
supplier.suppliers                                 10        10       0       0  COMPATIBLE
wms.inbound_receipt_routes                         12        12       0       0  COMPATIBLE
wms.inventory_locations                             8         8       0       0  COMPATIBLE
wms.inventory_movements                            16        16       0       0  COMPATIBLE
wms.warehouse_assortments                          10        10       0       0  COMPATIBLE
wms.warehouses                                     13        13       0       1  INCONCLUSIVE

FINDING SUMMARY
------------------------------------------------------------
NO_NON_NULL_EVIDENCE                                3

FINDING DETAILS
----------------------------------------------------------------------------------------------------
fulfilment.inventory_reservations: released_date | INFO | NO_NON_NULL_EVIDENCE
  Affected rows: 191,850
  Expected: ('null', 'string')
  Observed: ('null',)
store.stores: closed_at | INFO | NO_NON_NULL_EVIDENCE
  Affected rows: 66
  Expected: ('null', 'string')
  Observed: ('null',)
wms.warehouses: closed_at | INFO | NO_NON_NULL_EVIDENCE
  Affected rows: 31
  Expected: ('null', 'string')
  Observed: ('null',)

```

All registered operational datasets have matching declared and observed field coverage. Furthermore, no field resence, nullability or physical type violations were identified.

### Inconclusive lifecycle attributes

| Dataset | Field | Null count |
|---|---|---:|
| `fulfilment.inventory_reservations` | `released_date` | 191,850 |
| `store.stores` | `closed_at` | 66 |
| `wms.warehouses` | `closed_at` | 31 |

Every occurrence of these attributes is null.

Their declared types permit null and therefore no structural violation exists. However, the actual non-null representation cannot be verified from this delivery.

These findings demonstrate why declared discovery is necessary alongside observed schema inference. Since an entirely null field provides insufficient evidence to infer its intended logical type reliably.


## Schema drift and contract evolution

The current comparator evaluates discrepancies against producer declarations.

Historical schema drift detection would require comparison between successive observations or contract versions. The following types of drift would be considered:

| Drift category | Example |
|---|---|
| Additive | New attribute introduced |
| Subtractive | Required attribute removed |
| Type | Integer replaced with string |
| Nullability | Non-nullable attribute begins containing nulls |
| Representation | Quoted Decimal replaced with JSON number |
| Semantic | Business meaning or grain changes |

Sometimes, semantic changes may occur without any detectable physical schema change. Consequently, structural reconciliation must is intended to be supplemented by versioned contracts, business semantics, profiling and reconciliation rules as a collective to ensure schema evolution and drifting effects are reliably observable and accounted for.

The current policy treats undeclared attributes as errors. A future contract evolution policy may permit compatible additive changes after appropriate validation.

## Relationship to MDDI and MDDQ

Reconciled metadata provides key evidence for future automated contract generation.

For example:

```yaml
field: amount
logical_type: decimal
physical_type: string
required: true
nullable: false
```
Provides core information regarding a field.

The discovered information can support:

- Ingestion schema and parsing configuration
- Field-presence and nullability checks
- Candidate physical-type validation rules
- Contract generation and compatibility assessment
- Automated technical documentation

Precision, scale, business keys, value constraints and relationships still require further evidence.

---

