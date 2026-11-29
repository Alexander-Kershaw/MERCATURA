# Metadata Engineering and Source Registries - Guide

## Metadata engineering fundamentals

### Metadata Definition

Metadata is structured information describing data, its meaning, structure, origin, behaviour, quality or processing requirements.

For instance, onsider an operational order:

```json
{
  "order_id": "ord_001",
  "market_code": "CN",
  "currency": "CNY",
  "order_total": "700.00",
  "order_date": "2026-05-15"
}
```

This is business data, and describes a commercial transaction.

On the other hand, metadata:

```json
{
  "dataset_name": "orders",
  "source_system": "oms",
  "grain": "One customer order",
  "primary_key": ["order_id"],
  "format": "jsonl",
  "encoding": "utf-8"
}
```

Describes the dataset rather than an individual transaction.

Metadata fundamentally enables systems to interpret and process datasets without requiring every aspect of their behaviour to be implemented as bespoke application code. This is particularly useful for automated frameworks, where metadata can be used for rapid scaling and evolution of a system without restructuring or adding to large codebases.

### Categories of metadata

| Category | Description | Examples |
|---|---|---|
| Technical | Physical and logical structure | Column types, file format, encoding |
| Structural | Organization of data | Entity grain, nesting, relationships |
| Business | Semantic interpretation | Revenue definition, customer status |
| Operational | Information about execution | Run duration, ingestion timestamp, watermark |
| Statistical | Observed data characteristics | Null rate, cardinality, quantiles |
| Quality | Expected data characteristics | Uniqueness, valid ranges, accepted values |
| Governance | Ownership and permitted use | Data classification, retention, access |
| Lineage | Origin and derivation | Upstream tables, transformations |
| Temporal | Time-related semantics | Effective dates, observation cutoffs |
| Configuration | Instructions controlling execution | Load strategy, target table, connector type |

These categories are complementary but should not automatically be stored in the same configuration document.

For example, a dataset's business grain changes relatively infrequently, whereas its ingestion watermark may change every hour.

Combining them creates unnecessary coupling between stable definitions and mutable operational state.

### Metadata as an engineering asset

Metadata is predominantly treated as an engineered asset rather than informal, or supplemental documentation on a data system.

Well engineered metadata is:

- machine readable
- versioned
- validated
- discoverable
- traceable
- sufficiently expressive / descriptive
- maintained alongside implementation

Metadata becomes particularly valuable when multiple components consume the same definition.

Commonly, a source contract might support schema generation, DQ rule generation, documentation and compatibility testing.

This reduces duplication and creates consistency across the platform.

## Metadata-driven engineering

### Imperative pipeline development

A traditional implementation typically would contain separate functions for each source data origin:

```python
ingest_orders()
ingest_customers()
ingest_products()
ingest_payments()
```

Each function may independently implement:

- source reading
- schema parsing
- logging
- validation
- loading
- exception handling

As the number of sources increases, excessively repetitive implementation patterns tend to accumulate.

This creates maintenance overhead and inconsistent behaviour.

### Metadata-driven pipeline development

A metadata-driven approach explicitly separates processing definitions from reusable execution logic.

```python
for definition in ingestion_registry:
    ingest(definition)
```

Each definition supplies the metadata required by the execution engine.

For instance, an illustrative ingestion definition in this context of this project might contain:

```yaml
source:
  system: oms
  entity: orders
  format: jsonl

target:
  catalog: mercatura_dev
  schema: bronze
  table: oms_orders

contract:
  version: 1.0.0

write_strategy: append
```

The execution engine is what interprets this definition.

Adding a similar dataset can become a configuration change rather than a new pipeline implementation, which can lead to massive implementation volumes for small additions to the system.

Although, the metadata approach does not eliminate the necessity of application code at its core. Instead, it concentrates and organises reusable programmatic behaviour within a smaller subset of thoroughly tested, and thus well trusted components.

### Metadata-driven ingestion and quality

| Capability | Responsibility |
|---|---|
| MDDI | Metadata-driven data ingestion |
| MDDQ | Metadata-driven data quality |
| Metadata registry | Stores or exposes recognized definitions |
| Contract registry | Manages dataset guarantees |
| Execution engine | Interprets approved configurations |
| Runtime state | Tracks processing progress |
| Observability | Records execution evidence |

MDDI and MDDQ are definitionally intertwined and should communicate without becoming indistinguishable components.

An ingestion definition may reference a contract and DQ set, but it does not need to reproduce their complete contents.

### Control plane and execution plane

The control plane describes and governs processing.

The execution plane performs processing.

```mermaid
flowchart TD
    A[Source registry] --> E[Metadata control plane]
    B[Data contracts] --> E
    C[Ingestion definitions] --> E
    D[Quality policies] --> E
    E --> F[Validate and resolve configuration]
    F --> G[Execution plane]
    G --> H[Read source]
    G --> I[Validate data]
    G --> J[Write target]
    H --> K[Operational evidence]
    I --> K
    J --> K
```

In this project, the execution plane will eventually include Spark, Databricks Lakeflow, Delta Lake and related execution components that may be added when functional requirements warrant tooling expansion.

The source registry introduced in the initial increment of the metadata engineering phase of this project is just the initial part of the metadata foundation. It is not yet a complete control plane.

### Advantages and Disadvantages

| Benefit | Associated challenge |
|---|---|
| Reduced repeated code | Greater complexity in the shared engine |
| Consistent execution | Framework defects can affect many pipelines |
| Faster source onboarding | Metadata design must accommodate genuine variation |
| Centralized validation | Invalid configuration can prevent processing |
| Improved governance | Definitions must remain current |
| Easier automation | Semantic correctness still requires review |

Metadata-driven architecture is not inherently absolute in its superiority for every imaginable data engineering workload.

For instance small number of highly specialized pipelines may be easier to maintain directly, since the specializations and specific pipeline details may be difficult to generalize and fit together in a unified metadata driven engine.

A reusable framework predominantly becomes attractive when the platform repeatedly encounters similar processing patterns. Hence its inclusion in this project.


## Metadata authority

### Declared metadata

Declared metadata describes what a producer says its data represents.

Examples include:

- Python type annotations
- relational database schemas
- OpenAPI specifications
- Avro schemas
- producer documentation

Mercatura's operational source systen dataclasses are the source of declared metadata in my case.

For example:

```python
order_total: Decimal
```

This establishes the intended logical type.

However, this logical type instance does not independently concretely prove that every delivered record satisfies that specific type declaration.

### Observed metadata

Observed metadata describes what the data consumer receives.

For example:

```json
{
  "order_total": "700.00"
}
```

A JSON parser identifies the value as a string.

This is expected because the Mercatura source operational data exporter serializes Python Decimal values as strings.

| Layer | Representation |
|---|---|
| Python source model | Decimal |
| JSON physical representation | String |
| Intended logical representation | Monetary decimal |
| Possible analytical representation | Spark DecimalType |

An observed physical representation must not automatically replace the declared logical type.

### Approved metadata

Approved metadata represents reviewed guarantees and processing requirements.

A future source contract might specify:

- logical type: decimal
- physical representation: JSON string
- field presence: required
- nullability: false
- decimal precision: defined by contract
- associated currency field: `currency`

Approved metadata is more than inferred information.

It represents a reviewed interface on which consumers can rely on.

### Authority hierarchy

```mermaid
flowchart LR
    A[Declared metadata] --> C[Reconciliation and review]
    B[Observed metadata] --> C
    C --> D[Candidate contract]
    D --> E[Approved contract]
    E --> F[Validation and ingestion]
```

Neither declared nor observed metadata are automatically treated as an approved contract.

Observed uniqueness, for example, does not prove that a field is a permanent business key.

Likewise, a Python non-nullable annotation does not prove that a serialized source delivery contains no nulls.

## Source inventories, registries and contracts

These concepts are related at their core, but distinct responsibilities.

| Artefact | Primary responsibility |
|---|---|
| Source inventory | Identify available sources and discovered assets |
| Source registry | Declare recognized sources and datasets |
| Data dictionary | Explain individual attributes |
| Data profile | Record measured dataset characteristics |
| Data catalogue | Enable discovery and governance of data assets |
| Data contract | Establish producer-consumer guarantees |
| Ingestion configuration | Define execution behaviour |
| Runtime state | Track completed and pending processing |

### Example within Mercatura

| Component | Example |
|---|---|
| Registry | `oms.orders` is a recognized source dataset |
| Inventory | An `orders.jsonl` artefact exists |
| Profile | The dataset contains 221,000 rows |
| Contract | `order_id` is required and unique within its declared scope |
| Ingestion definition | Load into `mercatura_dev.bronze.oms_orders` |
| Runtime state | Extract `ext_001` has been successfully processed |

These definitions will eventually be connected through stable dataset identities.

### Why a curated registry is necessary

Automated discovery can identify files and field names.

However, it cannot necessarily determine:

- business ownership
- semantic grain
- whether an entity is operationally visible
- whether a field is authoritative
- whether a source should be ingested

For example, `DemandProfile` is an internal simulator entity used to coordinate demand across Mercatura's operational systems and it is not an observable operational source.

Automatically ingesting every discovered dataset in the case of the simulated operational data estate could expose internal synthetic information that would not be available in an equivalent real enterprise.

A curated registry establishes the recognized scope of discovery and allows the ommision of data where necessary.

## Declarative configuration

### Declarative versus imperative design

Imperative code specifies how an operation is performed, while declarative configuration specifies what is required.

For example, this is an imperative instruction:

```python
load_orders_from_json()
```

A declarative dataset definition is:

```json
{
  "dataset_name": "orders",
  "source_system": "oms",
  "model_name": "Order",
  "grain": "One customer order",
  "visibility": "source"
}
```

A generic loader can validate and interpret this definition.

The precise execution strategy is intentionally absent from the source registry because execution concerns belong to later ingestion configuration.

### Registry metadata

The initial Mercatura registry currently contains:

| Field | Meaning |
|---|---|
| `dataset_name` | Stable dataset identifier |
| `source_system` | Owning operational domain |
| `model_name` | Corresponding Python class |
| `grain` | Meaning of one record |
| `visibility` | Operational or simulator internal |

The registry document contains:

| Field | Meaning |
|---|---|
| `schema_version` | Version of the registry's configuration structure |
| `datasets` | Collection of dataset definitions |

The schema version is not the same as the source data- ontract version.

The former describes the structure of the registry document. The latter will describe the guarantees of an individual dataset.

### Configuration formats

| Format | Advantages | Limitations |
|---|---|---|
| JSON | Predictable, widely supported, standard Python parsing | Verbose, no standard comments |
| YAML | Human readable, convenient for nested configuration | Additional parsing complexity |
| TOML | Clear configuration syntax, strong support in Python tooling | Less suitable for some deeply nested structures |
| Database tables | Queryable, centrally accessible, operationally manageable | Require persistence infrastructure and access management |
| Python objects | Directly executable and statically inspectable | Coupled to a programming language |

JSON was selected for the initial source registry because it is sufficient for a simple structured document.

YAML will likely become more appropriate for complex contracts and pipeline definitions.

Database backed metadata may be introduced when central operational management becomes necessary.

## Typed metadata with Pydantic

### Python type annotations

Python annotations describe expected types.

```python
dataset_name: str
```

They are useful for:

- developer communication
- IDE support
- static type checking
- documentation
- runtime introspection

However, Python does not generally enforce these annotations automatically.

A standard dataclass can be constructed with a value that violates its annotated type if no additional runtime validation is implemented.

### Static checking versus runtime validation

| Aspect | Static type checking | Runtime validation |
|---|---|---|
| Example technology | Pyright | Pydantic |
| Time of evaluation | Before execution | During execution |
| Primary purpose | Detect inconsistent code and types | Validate actual input values |
| Requires real input data | No | Yes |
| Validates external JSON automatically | No | With a suitable model |

Both are necessary for their different functions.

A static type checker can establish that a function expects a string but it cannot establish that an arbitrary JSON document supplied at runtime actually contains a valid string.

### Pydantic v2

Pydantic provides typed models with runtime parsing, validation and serialization.

```python
from pydantic import BaseModel


class Dataset(BaseModel):
    dataset_name: str
```

A valid payload:

```python
Dataset.model_validate(
    {"dataset_name": "orders"}
)
```

An invalid payload:

```python
Dataset.model_validate(
    {"dataset_name": 123}
)
```

The second example fails under Pydantic string validation behaviour.

### Dataclasses versus Pydantic models

| Capability | Dataclass | Pydantic BaseModel |
|---|---|---|
| Typed attributes | Yes | Yes |
| Runtime type validation | Not automatic | Built in |
| External input parsing | Requires implementation | Built in |
| Nested validation | Requires implementation | Built in |
| JSON serialization | Requires suitable conversion | Built in |
| JSON Schema generation | Requires additional tooling | Built in |
| Custom validation | Possible | Dedicated validators |
| Immutable configuration | Frozen dataclass | Frozen model |

Dataclasses remain appropriate for Mercatura's operational models. But, pydantic is introduced at the metadata boundary because configuration originates from external serialized documents.

I am not replacing all business records with Pydantic models.

When larger scale record validation comes into play, it will generally use analytical and distributed processing primitives rather than constructing millions of individual metadata validation objects.

### Trust boundaries

A trust boundary is defined as a point at which information passes from one level of assurance to another.

For example:

```mermaid
flowchart LR
    A[External JSON] --> B[Parse]
    B --> C[Validate structure]
    C --> D[Validate semantic constraints]
    D --> E[Trusted typed metadata]
```

The JSON document is not being treated as valid execution configuration until it passes validation.

This becomes especially important for:

- engineer authored YAML
- externally supplied source contracts
- API-based configuration
- AI-generated pipeline definitions

Pydantic validates against configured constraints but does not establish that every claim in a valid configuration is factually correct.

## Advanced Python typing concepts

### Annotated types

`Annotated` associates additional metadata with a Python type.

```python
from typing import Annotated
from pydantic import StringConstraints

RegistryIdentifier = Annotated[
    str,
    StringConstraints(
        pattern=r"^[a-z][a-z0-9_]*$",
    ),
]
```

The underlying Python type is still `str` and pydantic interprets the additional string constraints during validation.

This allows type information and runtime validation requirements to remain closely associated with eachother.

### Regular expressions

The identifier expression used in source module discovery is:

```text
^[a-z][a-z0-9_]*$
```

| Component | Meaning |
|---|---|
| `^` | Start of string |
| `[a-z]` | First character is lowercase ASCII |
| `[a-z0-9_]` | Permitted subsequent characters |
| `*` | Zero or more repetitions |
| `$` | End of string |

Examples:

| Identifier | Valid |
|---|---|
| `orders` | Yes |
| `order_items` | Yes |
| `customer360` | Yes |
| `Orders` | No |
| `order-items` | No |
| `2026_orders` | No |
| `customer names` | No |

### 8.3 Literal types

`Literal` restricts a value to a finite explicit set of permitted alternatives.

```python
from typing import Literal

DatasetVisibility = Literal[
    "source",
    "internal",
]
```

Pydantic interprets this annotation as a controlled vocabulary, so an unsupported value such as `"public"` is rejected.

They are particularly useful when configuration controls execution behaviour.

However, a large or frequently changing business vocabulary may be better maintained through governed reference data rather than a hard-coded Literal definition.

## Configuration validation patterns

### Reject unknown fields

The metadata models use:

```python
model_config = ConfigDict(
    extra="forbid",
    frozen=True,
)
```

`extra="forbid"` rejects unexpected fields.

Consider:

```json
{
  "dataset_name": "orders",
  "visiblity": "source"
}
```

The visibility attribute is misspelled.

A permissive configuration parser may ignore the unexpected field, potentially resulting in unsafe defaults or unintended behaviour.

Strict rejection exposes the mistake before execution.

### Immutability

`frozen=True` prevents ordinary reassignment of model attributes.

This helps distinguish validated configuration from mutable execution state.

For example:

```python
dataset.visibility = "internal"
```

is rejected by a frozen model.

However, freezing is not equivalent to recursively freezing every nested Python object.

A frozen model containing a mutable list may still permit mutation of that list.

Mercatura combines frozen nested models with tuples to provide stronger practical immutability for its registry structure.

### Field-level validation

Field-level validation examines individual attributes.

Examples:

- a dataset name follows the identifier convention
- a visibility value belongs to the controlled vocabulary
- a grain description is non-empty

These constraints can be evaluated independently.

### Model-level validation

Model-level validation examines relationships between attributes or records.

The source registry must not contain duplicate dataset names.

```python
@model_validator(mode="after")
def validate_unique_datasets(self) -> Self:
    counts = Counter(
        dataset.dataset_name
        for dataset in self.datasets
    )

    duplicates = sorted(
        name
        for name, count in counts.items()
        if count > 1
    )

    if duplicates:
        raise ValueError(
            "duplicate dataset_name values: "
            + ", ".join(duplicates)
        )

    return self
```

This constraint requires examining the complete dataset collection.

A single field validator cannot determine whether another registry entry uses the same name.

### Validation ordering

A model validator configured with:

```python
@model_validator(mode="after")
```

receives the model after its fields have been parsed and validated.

This permits the validator to operate on typed `DatasetDefinition` instances rather than unstructured input dictionaries.


## JSON Schema and schema-driven engineering

### JSON Schemas

JSON Schema is a machine readable vocabulary for describing and validating the structure of JSON documents.

A simple registry schema might include:

```json
{
  "type": "object",
  "additionalProperties": false,
  "properties": {
    "schema_version": {
      "type": "integer",
      "const": 1
    }
  },
  "required": ["schema_version"]
}
```

This is just an illustrative fragment rather than the complete generated schema.

### Schema generation

Pydantic generates a JSON Schema from the model:

```python
schema = SourceRegistry.model_json_schema()
```

Nested models are represented through reusable schema definitions, enabling the Python metadata model to serve as the basis for other tooling.

### Limitations

Generated JSON Schema does not automatically express every custom Python validation rule explicitly off the bat. For example, the custom model validator checking uniqueness of dataset names is not automatically translated into an equivalent property uniqueness constraint.

Therefore, importantly:

**Structural schema compliance does not guarantee semantic correctness.**

A document may satisfy the generated JSON Schema but still fail runtime model validation and this distinction will inevitably become important when adopting external data contract standards.

## Verification Outputs

### Source discovery output

The below is an output extracted by running a test schema discovery script, discovering the simulated operational data estate.

```bash
MERCATURA DECLARED SCHEMA DISCOVERY
===============================================================================================
Discovered datasets: 30
Total declared fields: 369
Total nullable fields: 33

DATASET                                           FIELDS    NULLABLE
--------------------------------------------------------------------
store.stores                                          12           1
pim.products                                          17           3
assortment.assortments                                 6           1
pricing.prices                                        10           1
supplier.suppliers                                    10           1
supplier.supplier_capabilities                         5           0
procurement.sourcing_agreements                       14           1
procurement.purchase_orders                            7           0
procurement.purchase_order_lines                      11           0
procurement.purchase_order_line_fulfilments            4           0
procurement.supplier_shipments                        13           0
procurement.goods_receipts                             9           0
wms.warehouses                                        13           1
wms.inventory_locations                                8           0
wms.warehouse_assortments                             10           1
wms.inbound_receipt_routes                            12           0
wms.inventory_movements                               16           0
crm.customers                                         13           3
loyalty.loyalty_memberships                            7           1
oms.orders                                            12           3
oms.order_items                                       10           0
payments.payment_attempts                             27          13
fulfilment.fulfilment_requests                        15           0
fulfilment.fulfilment_allocations                     14           0
fulfilment.inventory_reservations                     17           2
fulfilment.outbound_shipments                         17           0
returns.customer_returns                              18           0
returns.return_dispositions                           15           0
payments.refunds                                      14           0
availability.availability_snapshots                   13           1

MODEL LOCATIONS
-----------------------------------------------------------------------------------------------
Store                           mercatura.source.systems.store.model
Product                         mercatura.source.systems.pim.model
ProductMarketAssortment         mercatura.source.systems.assortment.model
ProductPrice                    mercatura.source.systems.pricing.model
Supplier                        mercatura.source.systems.supplier.model
SupplierCapability              mercatura.source.systems.supplier.capability_model
SourcingAgreement               mercatura.source.systems.procurement.model
PurchaseOrder                   mercatura.source.systems.procurement.purchase_order_model
PurchaseOrderLine               mercatura.source.systems.procurement.purchase_order_model
PurchaseOrderLineFulfilment     mercatura.source.systems.procurement.fulfilment_model
SupplierShipment                mercatura.source.systems.procurement.fulfilment_model
GoodsReceipt                    mercatura.source.systems.procurement.fulfilment_model
Warehouse                       mercatura.source.systems.wms.model
InventoryLocation               mercatura.source.systems.wms.model
WarehouseAssortment             mercatura.source.systems.wms.assortment_model
InboundReceiptRoute             mercatura.source.systems.wms.routing_model
InventoryMovement               mercatura.source.systems.wms.inventory_model
Customer                        mercatura.source.systems.crm.model
LoyaltyMembership               mercatura.source.systems.loyalty.model
Order                           mercatura.source.systems.oms.model
OrderItem                       mercatura.source.systems.oms.model
PaymentAttempt                  mercatura.source.systems.payments.model
FulfilmentRequest               mercatura.source.systems.fulfilment.model
FulfilmentAllocation            mercatura.source.systems.fulfilment.model
InventoryReservation            mercatura.source.systems.fulfilment.reservation_model
OutboundShipment                mercatura.source.systems.fulfilment.shipment_model
CustomerReturn                  mercatura.source.systems.returns.model
ReturnDisposition               mercatura.source.systems.returns.disposition_model
Refund                          mercatura.source.systems.payments.refund_model
AvailabilitySnapshot            mercatura.source.systems.availability.model
```

The source discovery was validated on the payments source system, which extracted the model and all the data fields, detailing its data type, nullability, literal value / argument sets, and default argument values.

```bash
Dataset: payments.payment_attempts
Model: PaymentAttempt
Fields: 27

payment_id
  Type: string
  Nullable: False
  Default: none

payment_reference
  Type: string
  Nullable: False
  Default: none

processor_reference
  Type: string
  Nullable: False
  Default: none

order_id
  Type: string
  Nullable: False
  Default: none

attempt_number
  Type: integer
  Nullable: False
  Default: none

market_code
  Type: string
  Nullable: False
  Default: none

currency
  Type: string
  Nullable: False
  Default: none

amount
  Type: decimal
  Nullable: False
  Default: none

payment_method
  Type: literal
  Nullable: False
  Default: none
  Values: ('CARD', 'DIGITAL_WALLET', 'BANK_PAYMENT')

processor
  Type: literal
  Nullable: False
  Default: none
  Values: ('NORTHSTAR_PAYMENTS', 'ATLAS_ACQUIRING', 'HORIZON_PAYMENTS')

card_network
  Type: union
  Nullable: True
  Default: none
  Arguments: ['literal', 'null']

card_funding_type
  Type: union
  Nullable: True
  Default: none
  Arguments: ['literal', 'null']

card_last_four
  Type: union
  Nullable: True
  Default: none
  Arguments: ['string', 'null']

card_presence
  Type: union
  Nullable: True
  Default: none
  Arguments: ['literal', 'null']

wallet_provider
  Type: union
  Nullable: True
  Default: none
  Arguments: ['literal', 'null']

bank_payment_rail
  Type: union
  Nullable: True
  Default: none
  Arguments: ['literal', 'null']

payment_token
  Type: union
  Nullable: True
  Default: none
  Arguments: ['string', 'null']

entry_mode
  Type: literal
  Nullable: False
  Default: none
  Values: ('CONTACTLESS', 'CHIP_PIN', 'ECOMMERCE', 'WALLET_TOKEN', 'BANK_REDIRECT')

authentication_result
  Type: literal
  Nullable: False
  Default: none
  Values: ('NOT_APPLICABLE', '3DS_FRICTIONLESS', '3DS_CHALLENGE', 'WALLET_AUTHENTICATED', 'BANK_AUTHENTICATED')

payment_status
  Type: literal
  Nullable: False
  Default: none
  Values: ('DECLINED', 'CAPTURED', 'VOIDED')

decline_reason
  Type: union
  Nullable: True
  Default: none
  Arguments: ['literal', 'null']

decline_type
  Type: union
  Nullable: True
  Default: none
  Arguments: ['literal', 'null']

initiated_at
  Type: datetime
  Nullable: False
  Default: none

authorized_at
  Type: union
  Nullable: True
  Default: none
  Arguments: ['datetime', 'null']

captured_at
  Type: union
  Nullable: True
  Default: none
  Arguments: ['datetime', 'null']

declined_at
  Type: union
  Nullable: True
  Default: none
  Arguments: ['datetime', 'null']

voided_at
  Type: union
  Nullable: True
  Default: none
  Arguments: ['datetime', 'null']
```

A JSON schema was also derived by the source discovery implementation for the payment_status field.

```json
{
  "name": "payment_status",
  "data_type": {
    "kind": "literal",
    "arguments": [],
    "literal_values": [
      "DECLINED",
      "CAPTURED",
      "VOIDED"
    ],
    "variadic": false
  },
  "nullable": false,
  "default_kind": "none"
}
```

## Connections to enterprise data engineering

### Source onboarding

When an organization acquires another business, its data platform may need to onboard many unfamiliar source systems and the source system catalogue may become increasingly fragmented and hetrogeneous.

So, a validated source registry provides a paramount starting point for recording:

- source identities
- recognized datasets
- ownership
- semantic boundaries
- discovery scope

Automated discovery implementations can then enrich those definitions with technical evidence.

### Data contracts

The registry establishes which datasets exist. Source discovery and profiling establish technical evidence. Contracts then establish approved guarantees.

The combination of these components form complementary stages of a contract driven ingestion lifecycle.

### Automated documentation

Once structured metadata exists, documentation can be generated from it, this helps prevent manually maintained field catalogues from diverging from the implementation.

### Intelligent source onboarding

An AI-assisted onboarding workflow could eventually propose:

- dataset descriptions
- semantic classifications
- candidate contracts
- quality rules
- ingestion definitions

Machine readable schemas constrain the structure of proposed output. Runtime validation then checks the applicable semantic constraints. Human or policy-based approval determines whether the resulting configuration is acceptable.

### Governance

Dataset visibility provides a simple example of metadata controlling access to processing scope.

Future governance metadata may include:

- sensitive-data classification;
- permitted processing regions;
- ownership;
- retention requirements;
- access policies.

The metadata must eventually be connected to actual enforcement mechanisms. Merely declaring a policy does not enforce it.

