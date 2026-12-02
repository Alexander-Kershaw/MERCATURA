# Discovery Catalogue and Metadata Persistence - Guide

## Objective

The discovery catalogue consolidates source definitions, producer manifests, declared schemas, observed schemas and reconciliation findings into a persistent metadata snapshot. This snapshot's purpose is to make discovery evidence reusable, traceable and reproducible without repeatedly processing the underlying business records whenever discovery processes are invoked, reducing the computational cost by eliminated repated scanning of entire source records for evidence that has already been previously acquired.

The catalogue serves as an evidence repository rather than an approved data contract or a replacement for Unity Catalog. Actual governance will be handled with Unity Catalogue.

## Catalogue architecture

The catalogue combines previously independent discovery capabilities into a composite collection of evidence regarding source schemas.

```mermaid
%%{init: {'flowchart': {'curve': 'basis', 'nodeSpacing': 25, 'rankSpacing': 45}}}%%
flowchart TD
    A("Source registry") --> E("Discovery catalogue builder")
    B("Producer manifest") --> E
    C("Declared schemas") --> E
    D("Observed schemas & file fingerprints") --> E

    E --> F("Manifest & schema reconciliation")
    F --> G("Validated catalogue payload")
    G --> H("Calculate content fingerprint")
    H --> I("Publish catalogue JSON")

    I --> J("Generated Markdown report")
    I --> K("Data profiling")
    I --> L("Future contract generation")
    I --> M("Future historical comparison")

    classDef inputNode fill:#1e1e2e,stroke:#89b4fa,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef processNode fill:#1e1e2e,stroke:#f9e2af,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef artifactNode fill:#1e1e2e,stroke:#cba6f7,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef outputNode fill:#181825,stroke:#a6e3a1,stroke-width:1.5px,color:#a6e3a1,font-weight:600;
    classDef futureNode fill:#181825,stroke:#6c7086,stroke-width:1.5px,stroke-dasharray: 4 4,color:#a6adc8,font-weight:500;

    class A,B,C,D inputNode;
    class E,F,H processNode;
    class G,I artifactNode;
    class J,K outputNode;
    class L,M futureNode;

    linkStyle default stroke:#585b70,stroke-width:2px;
```


A lightweight file-backed catalogue was selected because the current metadata volume and operational requirements do not justify deploying a dedicated metadata service. Although a dedicated metadata service is up for consideration at later stages given adequate justifyable data volume.

The implementation separates five responsibilities.

| Module | Responsibility |
|---|---|
| `fingerprint.py` | Deterministic serialization and SHA-256 hashing |
| `manifest.py` | Consumer-side producer-manifest projection |
| `catalogue_schema.py` | Catalogue metadata models and integrity constraints |
| `catalogue.py` | Discovery orchestration and input verification |
| `catalogue_store.py` | Persistence, loading and generated reporting |

## Provenance and content identity

A simulation identifier describes the configured operational world but does not guarantee the identity of its exported files. So, a file may change without its simulation identifier changing.

Mercatura therefore distinguishes:

| Identifier | Responsibility |
|---|---|
| Simulation ID | Identity of the simulated world |
| Schema version | Structure of the catalogue document |
| Policy version | Applicable discovery and compatibility semantics |
| Source SHA-256 | Identity of inspected file bytes |
| Catalogue ID | Identity of the consolidated metadata payload |

### Incremental hashing

Source fingerprints are calculated during observed discovery.

```python
digest = sha256()

for line in source_file:
    digest.update(line)
    record = parse_record(line)
    inspect_record(record)
```

This permits structural observations and file fingerprints to be collected during the same sequential read.

Raw bytes are hashed rather than reconstructed as JSON records, preserving differences in whitespace, line endings and serialized values.

A cryptographic digest is used to detect content changes but does not establish authenticity of said changes. Trusted publication or digital signatures would be required for stronger authenticity guarantees.

### Deterministic serialization

Structured metadata is serialized consistently before fingerprinting.

```python
json.dumps(
    model.model_dump(mode="json"),
    sort_keys=True,
    separators=(",", ":"),
    ensure_ascii=False,
    allow_nan=False,
)
```

This is the core deterministic serialization convention, as opposed to a complete implementation of an external JSON canonicalization standard. Object-key ordering and insignificant whitespace are normalized and collection ordering is controlled explicitly.

The creation timestamp is excluded from the fingerprinted payload so that equivalent metadata generated at different times retains the same content identity.

## Manifest reconciliation

The source registry describes recognized datasets, the producer manifest describes the reported delivery, and the observed discovery describes the actual inspected artefacts.

```mermaid
%%{init: {'flowchart': {'curve': 'basis', 'nodeSpacing': 30, 'rankSpacing': 45}}}%%
flowchart TD
    A("Registry: recognized datasets") --> D("Reconcile delivery")
    B("Manifest: reported datasets & counts") --> D
    C("Filesystem: actual JSONL files") --> D

    D --> E{"Coverage & counts agree?"}
    E -->|Yes| F("Construct catalogue")
    E -->|No| G("Reject inconsistent delivery")

    classDef inputNode fill:#1e1e2e,stroke:#89b4fa,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef processNode fill:#1e1e2e,stroke:#f9e2af,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef decisionNode fill:#1e1e2e,stroke:#cba6f7,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef successNode fill:#181825,stroke:#a6e3a1,stroke-width:1.5px,color:#a6e3a1,font-weight:600;
    classDef rejectNode fill:#181825,stroke:#f38ba8,stroke-width:1.5px,color:#f38ba8,font-weight:600;

    class A,B,C inputNode;
    class D processNode;
    class E decisionNode;
    class F successNode;
    class G rejectNode;

    linkStyle default stroke:#585b70,stroke-width:2px;
    linkStyle 4 stroke:#a6e3a1,stroke-width:2px;
    linkStyle 5 stroke:#f38ba8,stroke-width:2px;
```


Reconciliation checks the dataset identities, operational visibility, file coverage, expected filenames and observed row counts, in order to prevent registry-scoped discovery from inconspicuously overlooking unexpected operational JSONL files.

Unknown manifest attributes are ignored because they may represent unrelated additive producer metadata.

## Atomic publication and idempotency

Directly writing a catalogue to its final path has the potential to expose an incomplete JSON document if the writer fails during the publication process. To address this, the program instead writes a temporary file, synchronizes its contents and atomically replaces the destination.

```mermaid
%%{init: {'flowchart': {'curve': 'basis', 'nodeSpacing': 30, 'rankSpacing': 45}}}%%
flowchart TD
    A("Validated catalogue") --> B{"Content-addressed path exists?"}
    B -->|Yes| C("Load & validate existing catalogue")
    C --> D{"Payload matches?"}
    D -->|Yes| E("Reuse existing publication")
    D -->|No| F("Reject conflicting content")

    B -->|No| G("Write temporary file")
    G --> H("Flush & fsync")
    H --> I("Atomic replacement")
    I --> J("Published catalogue")

    classDef inputNode fill:#1e1e2e,stroke:#89b4fa,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef processNode fill:#1e1e2e,stroke:#f9e2af,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef decisionNode fill:#1e1e2e,stroke:#cba6f7,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef successNode fill:#181825,stroke:#a6e3a1,stroke-width:1.5px,color:#a6e3a1,font-weight:600;
    classDef rejectNode fill:#181825,stroke:#f38ba8,stroke-width:1.5px,color:#f38ba8,font-weight:600;

    class A inputNode;
    class C,G,H,I processNode;
    class B,D decisionNode;
    class E,J successNode;
    class F rejectNode;

    linkStyle default stroke:#585b70,stroke-width:2px;
    linkStyle 3 stroke:#a6e3a1,stroke-width:2px;
    linkStyle 4 stroke:#f38ba8,stroke-width:2px;
    linkStyle 8 stroke:#a6e3a1,stroke-width:2px;
```


The publication layout is:

```bash
artifacts/discovery/
└── simulation_id/
    └── catalogue_id/
        ├── catalogue.json
        └── discovery_report.md
```

Identical metadata payloads map to the same catalogue path. Also, changed payloads produce different content identities. This provides sequential publication idempotency so repeated publication of identical content has the same intended effect.

Idempotency does not imply caching in this case. The current implementation still performs discovery before determining whether an existing catalogue can be reused or not.

Atomic file replacement protects local readers from partially written catalogue documents. Howver, it does not independently provide complete crash durability, concurrent writer coordination or distributed transaction semantics.

The generated Markdown report is a derived representation of the authoritative JSON catalogue.

## Metadata integrity and reuse

The catalogue validates several levels of integrity.

| Level | Validation |
|---|---|
| Dataset | Identity, manifest count, file fingerprint and comparison consistency |
| Payload | Unique dataset identities and deterministic ordering |
| Envelope | Recalculated content fingerprint |

Schema incompatibilities can be preserved as legitimate discovery findings. Furthermore, contradictory evidence or failed delivery reconciliation prevents successful catalogue construction.

The three operations to achieve this have distinct responsibilities:

| Operation | Purpose |
|---|---|
| Build | Collect and reconcile discovery evidence |
| Load | Validate persisted metadata and its content identity |
| Verify inputs | Check whether registry, manifest and source-file bytes still match |

Loading an existing catalogue does not prove that the underlying source files are unchanged. Likewise, matching delivery fingerprints does not concretely establish that the currently installed Python source producer declarations are unchanged.

Automatic metadata reuse therefore accounts for both delivery identity and applicable discovery semantics.

## Verification results

The canonical catalogue was constructed on 1st December 2026.

**Simulation ID:** `sim_v1_92d882c0b48f27782fa1`

**Catalogue ID:**

```text
5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963
```

| Measurement | Result |
|---|---:|
| Operational datasets | 30 |
| Source records | 2,967,839 |
| Declared fields | 369 |
| Observed fields | 369 |
| Compatible datasets | 27 |
| Incompatible datasets | 0 |
| Inconclusive datasets | 3 |
| Source fingerprints | 30 |
| Total source size | 1.503 GiB |
| Catalogue size | 289.17 KiB |

All registry, manifest, delivery coverage, file size and source fingerprint verification checks passed.

Repeated construction produced an identical catalogue ID, identical source fingerprints and the same original publication timestamp.

The actual output is as follows:

```bash
MERCATURA DISCOVERY CATALOGUE
====================================================================================================
Catalogue ID: 5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963
Simulation: sim_v1_92d882c0b48f27782fa1
Created: 2026-12-01T19:56:01.923267+00:00

Catalogue path: artifacts/discovery/sim_v1_92d882c0b48f27782fa1/5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963/catalogue.json
Report path: artifacts/discovery/sim_v1_92d882c0b48f27782fa1/5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963/discovery_report.md

Datasets: 30
Rows: 2,967,839
Declared fields: 369
Observed fields: 369

Compatible: 27
Incompatible: 0
Inconclusive: 3

Build time: 42.4850s
Publication time: 0.0072s
Catalogue size: 289.17 KiB
Total source size: 1.503 GiB

SOURCE FILE FINGERPRINTS
----------------------------------------------------------------------------------------------------
assortment.assortments                      37fac7daa4dd31ce31ce6ec242253ae35783bff21f7c6c2ee7196985ec434251
availability.availability_snapshots         b432a17681440f719de3184e6de073d5ec9fc75114faf6df02b64e32df3f3a0f
crm.customers                               6d3ada2e0dbc20f6e2b6623efd7bf8bab46a8c8399dbc0485b84f7a1a6d754c0
fulfilment.fulfilment_allocations           d15c2bcf313ea60f6ba4bf6f2511638f910dcc5b57c4bedf76922af71034e4f6
fulfilment.fulfilment_requests              df9d0d5c5409406e724a6dc3cfe2e1716f2e23d9f637f2151170b46c05017ec5
fulfilment.inventory_reservations           1982a7f31f343da700f1a2c7c3ddf87669664ff19f8c7a106406cc46f88fbcc5
fulfilment.outbound_shipments               ae8c78125eb6fd4bb4bdcb104f1654f28393d91f7bd37678368be344a9321fe1
loyalty.loyalty_memberships                 13bc40fb48b01ab357bd6f54dbc8254718f83dcd5233bacd34be185755185aac
oms.order_items                             1ffd5803fac9671f08880a4dc0e711c22bd67f17f426095dff73162e688cbd12
oms.orders                                  8f3d8024e87971aa3458b2f5a126c3f84bb5fb6990dafabf0ddc40630cfc97ce
payments.payment_attempts                   0c6c20198567a6a0f48dfd45dd042d8bc3cd4e82b03ff20fc1ff9554bac3838b
payments.refunds                            66a91e6b4682a9ab8d824851f76fcff2621fd9b8092a0e9300cab189db6180f2
pim.products                                451db15760aef67ed71813386926e77265877826afa34b8bb9f0bbd93d94729b
pricing.prices                              907a2d9bdb5ddf04af85dfb9ca5857c36d051575107b3b3b6d6305cc4fa9185b
procurement.goods_receipts                  d16acf36734f6c79cdb4cb671ec3f2f26f141fb29e6502b3009024f2da5a2f33
procurement.purchase_order_line_fulfilments d183e98d28b97d74b04cf2593f218a359a67820d5c7ee09caca957f49da82b72
procurement.purchase_order_lines            51ee68ebeb1b624d8866f7591b12f05e7d2cb2c3892ede98a597d8ce61996790
procurement.purchase_orders                 7957a1a2ad6aca3ef07fe5034c48c4827201fe817156fb216174a04745a33202
procurement.sourcing_agreements             8b4f344e6b063729b5bcde370aa3c92152bec33f5b0f80b1f363ae1db1077594
procurement.supplier_shipments              8e19e00abe542463984cdec94f1a5625c783e626ebd75fe9733c92a64d61cabc
returns.customer_returns                    1b3ad0028f4104dbb6142adb9d4816097cdfbd6bcfa58c8fd5b4127cd334ed57
returns.return_dispositions                 d3f11fc330f52ee0a4d4fc428b926b06d6a5652041c4af91cade431f523d2fc4
store.stores                                55f78f1bd0417cbaa084005f211c78145887820502151e2c5ce0def75b431edf
supplier.supplier_capabilities              9b0d2f49722379874902b44cdf79ab3f37e39aca153477b47aca0d08f7bfccac
supplier.suppliers                          d1ef3c7de9fce3d625650f32a64c33cc0f96510e657d7b6f710315dede3f027b
wms.inbound_receipt_routes                  807a1793f1f0fc00709a9e4e05ec27e22d257b310d428c4eb574788c9e4e86a7
wms.inventory_locations                     1065e8f3cdedb67d179f7298763d9235133123b7809bc90c30bca37e90f4908e
wms.inventory_movements                     fb89367721d399814c956d8281fb7626f93ca687b6a71258937d366fe64ef6cf
wms.warehouse_assortments                   3659a8f6d0fb92d2dda525a1629c548a7a99dc439a5c872578bd491f149ff5be
wms.warehouses                              863f9478cd4950caf4aad3bd2c9aa1c107be953fd2d68f233675f60728db2779
```

### Performance

| Operation | Duration |
|---|---:|
| Initial catalogue construction | 42.4850 seconds |
| Repeated construction | 42.8468 seconds |
| Initial publication | 0.0072 seconds |
| Catalogue loading and validation | 0.010229 seconds |
| Source fingerprint verification | 1.3857 seconds |

Loading was approximately 4,153 times quicker than initial construction, while fingerprint verification was approximately 30.7 times quicker.

The catalogue is approximately 5,450 times smaller than the source estate. This is metadata abstraction rather than lossless compression, the original records cannot be reconstructed from the catalogue.

## Relationship to metadata-driven engineering

The catalogue establishes a persistent interface between source discovery and downstream engineering capabilities.

```mermaid
%%{init: {'flowchart': {'curve': 'basis', 'nodeSpacing': 25, 'rankSpacing': 35}}}%%
flowchart LR
    A("Source registration") --> B("Discovery")
    B --> C("Reconciliation")
    C --> D("Discovery catalogue")
    D --> E("Data profiling")
    E --> F("Candidate contracts")
    F --> G("Contract approval")
    G --> H("MDDI & MDDQ")

    classDef intakeNode fill:#1e1e2e,stroke:#89b4fa,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef discoveryNode fill:#1e1e2e,stroke:#f9e2af,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef contractNode fill:#1e1e2e,stroke:#cba6f7,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef executionNode fill:#181825,stroke:#a6e3a1,stroke-width:1.5px,color:#a6e3a1,font-weight:600;

    class A,B intakeNode;
    class C,D,E discoveryNode;
    class F,G contractNode;
    class H executionNode;

    linkStyle default stroke:#585b70,stroke-width:2px;
```


Future profiling and contract generation components can consume the metadata catalogue directly, meaning the entire logical and physical schema inventory can be inspected in approximately 10 milliseconds without parsing millions of source records again, which would take substantially longer, and as the volume scales, would be quite computationally expensive and inefficient.

For example, payment amount metadata establishes that the declared logical type is Decimal, the observed physical type is string, all 240,837 properties are present, and no nulls were observed.

Further validation is still required to establish decimal parseability, monetary precision, scale and business constraints.

The catalogue records evidence but it does not grant contract approval eagerly.

## Limitations

The implementation deliberately remains lightweight at this stage.

It assumes stable source files during discovery, supports sequential rather than distributed publication idempotency, and does not independently fingerprint producer Python source code.

Full crash durability, authenticated audit records, automatic cache invalidation, discovery execution history and historical policy migration remain possible future considerations.

The JSON catalogue uses atomic publication. The generated Markdown report can be recreated if its separate write fails.

---

