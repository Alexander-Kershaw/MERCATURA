# Automated Declared Schema Discovery - Guide

## Objective

Declared schema discovery establishes the intended structure of a source dataset by inspecting its definitions at the source (producer) level (not the actual source data artifacts, but the actual source data moodel).

In Mercatura, these definitions are established with Python dataclasses. In other systems, they might be relational database schemas, OpenAPI specifications or schema registry definitions.

The objective in this increment was to automatically extract:

- Field names and logical data types
- Nullability and default value behaviour
- Controlled vocabularies
- Nested type structures
- Source model locations

This metadata will eventually support automated data contract generation, ingestion configuration and data quality rule generation.

The central principle from this part of the project, is that discovery establishes evidence about a source; but, it does not automatically establish an approved contract.

## Schema discovery approaches

Different technologies expose their schemas through different mechanisms.

| Source technology | Discovery mechanism |
|---|---|
| Python | Dataclass and type introspection |
| PostgreSQL | Information schema and system catalogues |
| REST API | OpenAPI specifications |
| JSON and CSV | Record inspection and schema inference |
| Parquet | Embedded schema metadata |
| Delta Lake | Table schema and transaction-log metadata |
| Unity Catalog | Governed catalogue metadata |
| Avro | Schema definitions and registries |

Mercatura initially combines two approaches:

- **White-box discovery:** inspecting known producer definitions.
- **Black-box discovery:** inspecting actual delivered records.

White-box discovery provides intended logical structure, whereas black-box discovery establishes observed physical structure.

Both are necessary because declared and delivered representations can differ legitimately, and for trust in automomously derived schemas and data contracts, it is important that both discoveries across the core producer data constructs (dataclasses) and the extrated source data files (the current JSONL source data artifacts) are reconcilable.

For example:

| Layer | Representation |
|---|---|
| Python declaration | `order_total: Decimal` |
| JSON delivery | `"order_total": "700.00"` |
| Logical interpretation | Monetary decimal |
| Possible Spark representation | `DecimalType(20, 2)` |

The Spark precision and scale are illustrative at this stage. They cannot be established from the Python annotation alone, but this will be encountered with downstream development.

## Python reflection and introspection

Introspection is a property that allows a program to examine its own objects, classes and types at runtime.

Reflection is a more broader concept encompassing the inspection and dynamic manipulation of programmatic structures.

Mercatura uses several standard library capabilities:

| Function | Purpose |
|---|---|
| `dataclasses.fields()` | Retrieve declared dataclass fields |
| `typing.get_type_hints()` | Resolve type annotations |
| `typing.get_origin()` | Identify the outer structure of a type |
| `typing.get_args()` | Retrieve contained types or values |
| `dataclasses.is_dataclass()` | Identify dataclass models |
| `importlib.import_module()` | Dynamically import a module |
| `ast.parse()` | Examine Python source syntax |

Consider the following simple example of a source model dataclass construction:

```python
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal


@dataclass(frozen=True)
class Transaction:
    transaction_id: str
    amount: Decimal
    currency: Literal["GBP", "EUR"]
    reference: str | None = None
```

Its schema can be inspected without creating a transaction:

```python
from dataclasses import fields
from typing import get_type_hints

hints = get_type_hints(Transaction)

for field in fields(Transaction):
    print(field.name, hints[field.name])
```

This allows a generic discovery engine to inspect many source data models without requiring specific extraction logic for differing datasets.

### Resolving postponed annotations

When a module uses:

```python
from __future__ import annotations
```

its annotations may be stored as strings rather than resolved type objects.

Consequently, inspecting `__annotations__` directly may provide:

```python
{"amount": "Decimal"}
```

rather than the actual `Decimal` class.

`get_type_hints()` resolves these annotations and their referenced aliases.

This is especially useful for controlled vocabularies:

```python
PaymentStatus = Literal[
    "DECLINED",
    "CAPTURED",
    "VOIDED",
]
```

A field annotated with `PaymentStatus` can be discovered as a finite set of permitted values.

Resolving annotations can evaluate Python expressions. This technique must therefore be restricted to trusted source code.

## Understanding the Python type system

A type annotation can describe more than a singular primitive value. It can represent a compound or nested structures with recursive type discovery.

`get_origin()` identifies the outer type, while `get_args()` identifies its components.

| Annotation | Origin | Arguments |
|---|---|---|
| `str` | None | Empty |
| `Decimal` | None | Empty |
| `str \| None` | `UnionType` | `str`, `NoneType` |
| `list[int]` | `list` | `int` |
| `tuple[str, ...]` | `tuple` | `str`, `Ellipsis` |
| `dict[str, Decimal]` | `dict` | `str`, `Decimal` |
| `Literal["A", "B"]` | `Literal` | `"A"`, `"B"` |
| `Annotated[str, ...]` | `Annotated` | Underlying type and metadata |

These mechanisms allow the discovery engine to decompose complex annotations into simpler components and effectively construct abstract syntax trees describing the type decomposition of the dataclass.

### Recursive type structures

Below is a more complex compound / nested type declaration:

```python
list[dict[str, Decimal | None]]
```

Its structure can be represented as a tree:

```mermaid
%%{init: {'flowchart': {'curve': 'basis'}}}%%
graph TD
    A("list") --> B("dictionary")
    B --> C("string")
    B --> D("union")
    D --> E("decimal")
    D --> F("null")

    classDef container fill:#1e1e2e,stroke:#89b4fa,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef unionNode fill:#1e1e2e,stroke:#cba6f7,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef primitive fill:#181825,stroke:#a6e3a1,stroke-width:1.5px,color:#a6e3a1;
    classDef nullNode fill:#181825,stroke:#f38ba8,stroke-width:1.5px,stroke-dasharray: 3 3,color:#f38ba8;

    class A,B container;
    class D unionNode;
    class C,E primitive;
    class F nullNode;

    linkStyle default stroke:#585b70,stroke-width:2px;
```


A recursive algorithm is appropriate because a type can contain other nested types, which may themselves contain further types.

The recursive type tree decomposition representation was accomplished using a recursive Pydantic model:

```python
class TypeDescriptor(BaseModel):
    kind: TypeKind
    arguments: tuple[TypeDescriptor, ...] = ()
    literal_values: tuple[LiteralValue, ...] = ()
    variadic: bool = False
```

For example, `Decimal | None` becomes:

```json
{
  "kind": "union",
  "arguments": [
    {"kind": "decimal"},
    {"kind": "null"}
  ]
}
```

Default value properties have been omitted from this particular illustrative representation.

A structured descriptor is preferable to storing `"Decimal | None"` as an opaque string because downstream components can interpret it without parsing Python specific syntax.

This provides a reasonable foundation for translating discovered types into Spark, Arrow, JSON Schema and data contract representations.

### Type interoperability

| Python type | Logical type | Mercatura JSON representation | Candidate Spark type |
|---|---|---|---|
| `str` | String | String | StringType |
| `int` | Integer | Number | IntegerType or LongType |
| `float` | Floating point | Number | DoubleType |
| `bool` | Boolean | Boolean | BooleanType |
| `Decimal` | Decimal | String | DecimalType |
| `date` | Calendar date | String | DateType |
| `datetime` | Timestamp | String | TIMESTAMP or TIMESTAMP_NTZ |
| `list[T]` | Array | Array | ArrayType |
| `tuple[T, ...]` | Homogeneous sequence | Array | ArrayType |
| `dict[str, T]` | Map | Object | MapType |
| `Literal[...]` | Controlled domain | Underlying scalar | Scalar type with quality constraint |

These mappings are candidates rather than universal conversions as of this time in development. Integer ranges, decimal precision, timestamp semantics and heterogeneous structures require additional evidence.

Spark does not provide a conventional general purpose union data type equivalent to Python unions. Such structures may require explicit modelling decisions rather than direct conversion.

## Nullability, defaults and field presence

These three concepts are being kept separate.

```python
@dataclass
class Example:
    a: str
    b: str | None
    c: str = "unknown"
    d: str | None = None
```

| Field | Nullable | Constructor argument required | Default exists |
|---|---|---|---|
| `a` | No | Yes | No |
| `b` | Yes | Yes | No |
| `c` | No | No | Yes |
| `d` | Yes | No | Yes |

A nullable annotation does not necessarily make a constructor argument optional. A default value does not necessarily make a field nullable.

Neither establishes whether a serialized field may be omitted.

For example:

```json
{"email": null}
```

and:

```json
{}
```

represent different conditions: an explicitly null attribute and an absent attribute.

A data contract must distinguish these conditions.

### Nested nullability

Comparing:

```python
list[str | None]
```

with:

```python
list[str] | None
```

The first describes a non-nullable list containing potentially nullable elements.

The second describes a nullable list containing non-nullable elements.

This distinction is important when constructing nested analytical schemas. Spark, for example, distinguishes field nullability from array element nullability.

### Default discovery

Dataclasses expose the `MISSING` sentinel to distinguish the absence of a default from an explicitly supplied default value.

```python
if source_field.default_factory is not MISSING:
    default_kind = "factory"
elif source_field.default is not MISSING:
    default_kind = "value"
else:
    default_kind = "none"
```

The inspector identifies default factories without executing them.

Schema discovery describes source models without generating business records or invoking unnecessary application behaviour.

## Abstract syntax trees and model resolution

The source registry currently identifies models by class name:

```json
{
  "dataset_name": "orders",
  "model_name": "Order"
}
```

The discovery engine establishes where `Order` is defined.

Rather than importing every source module or manually maintaining another mapping, Mercatura uses abstract syntax trees (ASTs).

An AST represents source code as a hierarchical syntactic structure.

For example:

```python
class Order:
    order_id: str
```

has a simplified AST structure:

```mermaid
%%{init: {'flowchart': {'curve': 'basis'}}}%%
graph TD
    A("Module") --> B("ClassDef: Order")
    B --> C("AnnAssign")
    C --> D("Name: order_id")
    C --> E("Name: str")

    classDef container fill:#1e1e2e,stroke:#89b4fa,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef stmtNode fill:#1e1e2e,stroke:#cba6f7,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef targetNode fill:#181825,stroke:#a6e3a1,stroke-width:1.5px,color:#a6e3a1;
    classDef typeNode fill:#181825,stroke:#f9e2af,stroke-width:1.5px,color:#f9e2af;

    class A,B container;
    class C stmtNode;
    class D targetNode;
    class E typeNode;

    linkStyle default stroke:#585b70,stroke-width:2px;
```

Python has an `ast` module that can inspect this structure without executing the code.

```python
tree = ast.parse(source_code)

for node in tree.body:
    if isinstance(node, ast.ClassDef):
        print(node.name)
```

Mercatura scans the trusted source package for registered top-level class declarations and derives their module names from their file paths.

```text
systems/oms/model.py
        ↓
mercatura.source.systems.oms.model
        ↓
Order
```

Once the declaration has been located unambiguously, the corresponding module is imported and the class inspected.

### Static analysis versus runtime inspection

| Static analysis | Runtime inspection |
|---|---|
| Examines source structure | Examines actual Python objects |
| Does not execute inspected source | Importing modules executes their top-level code |
| Locates class declarations | Resolves actual classes and type hints |
| Cannot always establish runtime behaviour | Can inspect resolved type objects |

Mercatura combines both techniques, using static analysis locates the intended class, and runtime inspection extracts its logical schema.

### Ambiguity and security

If two modules define a class named `Customer` (for example), the registry's unqualified class name is insufficient to determine which model is correct.

The resolver therefore rejects ambiguous declarations.

The implementation also verifies that resolved modules originate from the expected source directory. This is a consistency check, since the module has already been imported by the time this check occurs.

Dynamic imports and annotation evaluation remain restricted to trusted Mercatura code.

A future heterogeneous discovery framework will use explicit qualified model references or published schema definitions rather than importing arbitrary producer code.

## Implementation architecture

The declared discovery package separates three responsibilities.

| Module | Responsibility |
|---|---|
| `schema.py` | Defines structured schema metadata |
| `resolver.py` | Locates and resolves source model classes |
| `declared.py` | Interprets annotations and generates schemas |

The execution flow is:

```mermaid
flowchart TD
    A[Validated source registry] --> B[AST model discovery]
    B --> C[Trusted module resolution]
    C --> D[Dataclass field inspection]
    D --> E[Resolve type hints]
    E --> F[Recursive type interpretation]
    F --> G[Declared schema metadata]
    G --> H[Future contract generation]
```

Only operational datasets are processed. Internal simulator datasets such as the demand profile, remain excluded.

### Recursive interpretation

The `describe_type()` function determines how each annotation should be represented.

Its principal decision branches are:

1. Unwrap supported annotation metadata
2. Recognize primitive and scalar types
3. Interpret unions and nullability
4. Extract Literal values
5. Recursively interpret collection types
6. Reject unsupported types

This is a form of recursive traversal over a type tree.

For an annotation containing `n` type components, traversal is approximately O(n), excluding annotation resolution and validation overhead.

The recursive structure keeps the implementation extensible without requiring separate handlers for every possible combination of nested types.

### Explicit unsupported-type handling

The inspector raises an exception when it encounters an unsupported type.

```python
raise TypeError(f"unsupported source annotation: {annotation!r}")
```

Silently converting unknown types into strings would make the discovery result misleading.

For example, an unsupported UUID type should not lose its identity semantics because it can be serialized as text.

## Verification and practical experiments

Verification covers individual type interpretation, model resolution and integration with the actual source estate.

| Test | Purpose |
|---|---|
| Primitive type discovery | Verify logical scalar mappings |
| Nullable unions | Verify correct nullability interpretation |
| Nested collections | Verify recursive type handling |
| Literal discovery | Verify controlled vocabulary extraction |
| Default discovery | Distinguish absent, explicit and factory defaults |
| Missing model | Reject unresolved registry definitions |
| Ambiguous model | Prevent arbitrary model selection |
| AST non-execution | Confirm static discovery does not execute source files |
| Serialization round-trip | Verify schema metadata preservation |
| Canonical discovery | Verify coverage of all operational models |


## Applications to contract-driven engineering

Declared discovery can generate candidate schemas and quality constraints automatically.

| Discovered annotation | Candidate downstream metadata |
|---|---|
| `order_id: str` | String type and non-nullability |
| `order_total: Decimal` | Decimal logical type |
| `order_date: date` | Calendar-date semantics |
| `email: str \| None` | Nullable string |
| `Literal["GBP", "EUR"]` | Accepted-value constraint |
| `list[int]` | Integer array |

However, important business guarantees cannot be inferred from these annotations alone.

For example:

- A field named `order_id` is not automatically proven unique
- A Decimal annotation does not establish precision or scale
- A non-nullable annotation does not prove delivered records contain no nulls
- A string annotation does not establish whether its contents contain personal information
- A date annotation does not establish whether the date is an event date, effective date or extraction date

Discovery output will therefore be combined with observed data, semantic metadata and review.

The eventual desired workflow is:

```mermaid
%%{init: {'flowchart': {'curve': 'basis'}}}%%
graph TD
    A("Source declarations") --> D("Candidate data contract")
    B("Observed source data") --> D
    C("Business semantics") --> D
    D --> E("Validation and approval")
    E --> F("MDDI and MDDQ execution")

    classDef inputNode fill:#1e1e2e,stroke:#89b4fa,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef artifactNode fill:#1e1e2e,stroke:#cba6f7,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef gateNode fill:#181825,stroke:#f9e2af,stroke-width:1.5px,color:#f9e2af,font-weight:600;
    classDef execNode fill:#181825,stroke:#a6e3a1,stroke-width:1.5px,color:#a6e3a1,font-weight:600;

    class A,B,C inputNode;
    class D artifactNode;
    class E gateNode;
    class F execNode;

    linkStyle default stroke:#585b70,stroke-width:2px;
```


This architecture also intends support for AI-assisted source onboarding. Deterministically discovered metadata serves to provide reliable evidence to an AI system, which may then propose interpretations and configurations subject to validation.

## Engineering trade-offs and limitations

| Decision | Benefit | Limitation |
|---|---|---|
| AST-based model resolution | Avoids manually maintaining module mappings | Class names must currently be unambiguous |
| Runtime type inspection | Resolves real Python types and aliases | Requires trusted code execution |
| Recursive type descriptors | Preserves nested structure | Requires more complex schema translation |
| Explicit unsupported-type rejection | Prevents silent semantic loss | New types require deliberate implementation |
| Separate declared and observed discovery | Preserves different forms of evidence | Requires a later reconciliation stage |

The implementation intentionally does not yet support arbitrary custom types, complete extraction of `Annotated` constraints, primary key inference, decimal precision discovery or approved contract generation.

These capabilities will be introduced when required by actual sources.

---