# Discovery CLI and Execution Interface - Guide


## From library to application

The discovery package collects, reconciles and persists source metadata. The implemented CLI exposes those capabilities through an execution interface rather than requiring temporary Python scripts to run the source discovery processes.

```mermaid
%%{init: {'flowchart': {'curve': 'basis', 'nodeSpacing': 30, 'rankSpacing': 45}}}%%
flowchart LR
    A("Engineer or CI runner") --> B("CLI adapter")
    C("Future API or Databricks job") -.-> D("Application services")
    B --> D
    D --> E("Discovery & reconciliation")
    D --> F("Catalogue persistence")
    E --> G("Source estate")
    F --> H("Catalogue JSON")

    classDef actorNode fill:#1e1e2e,stroke:#89b4fa,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef futureNode fill:#181825,stroke:#6c7086,stroke-width:1.5px,stroke-dasharray: 4 4,color:#a6adc8,font-weight:500;
    classDef coreNode fill:#1e1e2e,stroke:#cba6f7,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef domainNode fill:#1e1e2e,stroke:#f9e2af,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef storageNode fill:#181825,stroke:#a6e3a1,stroke-width:1.5px,color:#a6e3a1,font-weight:600;

    class A,B actorNode;
    class C futureNode;
    class D coreNode;
    class E,F domainNode;
    class G,H storageNode;

    linkStyle default stroke:#585b70,stroke-width:2px;
    linkStyle 1 stroke:#6c7086,stroke-width:2px,stroke-dasharray: 4 4;
```


The CLI handles the input, presentation, and the semantics of a process. Then, the existing source discovery services are initiated depending on that input. This was designed in such a way that a future API or Databricks job can call the source discovery  services directly instead of duplicating their logic with their own specific implementations.

| Command | Responsibility |
|---|---|
| `build` | Discover, reconcile and publish metadata |
| `inspect` | Read existing catalogue or dataset evidence |
| `verify` | Verify delivery fingerprints and current declarations |
| `report` | Render a Markdown report from persisted metadata |

Argparse was chosen over Click or Typer at this stage since the CLI is composed of four relatively simple commands, hence why additional CLI dependencies were not added at this stage.

## Packaging and Process Interfaces

The source discovery console entry point defined in `pyproject.toml` makes the CLI an installed part of the package:

```toml
[project.scripts]
mercatura-discovery = "mercatura.discovery.cli:main"
```

The `__main__.py` module also simultaneously supports running directly with Python with `python -m mercatura.discovery`. Both interfaces invoke the `main()` module, which accepts an optional sequence of arguments, and returns a process exit code.

```mermaid
%%{init: {'flowchart': {'curve': 'basis', 'nodeSpacing': 25, 'rankSpacing': 40}}}%%
flowchart TD
    A("Shell command") --> B("Console entry point or module execution")
    B --> C("Argument parsing")
    C --> D("Command handler")
    D --> E("Application service")
    E --> F("stdout: result")
    E --> G("stderr: diagnostic on failure")
    E --> H("Process exit status")

    classDef inputNode fill:#1e1e2e,stroke:#89b4fa,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef cliNode fill:#1e1e2e,stroke:#f9e2af,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef coreNode fill:#1e1e2e,stroke:#cba6f7,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef successNode fill:#181825,stroke:#a6e3a1,stroke-width:1.5px,color:#a6e3a1,font-weight:600;
    classDef errorNode fill:#181825,stroke:#f38ba8,stroke-width:1.5px,color:#f38ba8,font-weight:600;
    classDef statusNode fill:#181825,stroke:#94e2d5,stroke-width:1.5px,color:#94e2d5,font-weight:600;

    class A inputNode;
    class B,C,D cliNode;
    class E coreNode;
    class F successNode;
    class G errorNode;
    class H statusNode;

    linkStyle default stroke:#585b70,stroke-width:2px;
    linkStyle 4 stroke:#a6e3a1,stroke-width:2px;
    linkStyle 5 stroke:#f38ba8,stroke-width:2px;
    linkStyle 6 stroke:#94e2d5,stroke-width:2px;
```


Standard output presents successful text or a JSON result payload, standard error presents diagnostics, and the exit status can be used to verify the outcome of an invoked process independently of either stream.

Furthermore, `jq` can be used for commands such as `inspect --format json` without introducing terminal formatting into the JSON document. Note that `jq` is just an optional external tool that was used, but is not an explicit Mercatura dependency.

## Exit Semantic and Quality Gates

| Code | Meaning |
|---:|---|
| 0 | Requested operation succeeded |
| 1 | Handled operational, metadata or integrity failure |
| 2 | Invalid command line arguments |
| 3 | Build published evidence of structural incompatibility |

```mermaid
%%{init: {'flowchart': {'curve': 'basis', 'nodeSpacing': 30, 'rankSpacing': 45}}}%%
flowchart TD
    A("Build catalogue") --> B{"Construction & publication succeeded?"}
    B -->|No| C("Exit 1: Handled failure")
    B -->|Yes| D{"Structural incompatibilities?"}
    D -->|Yes| E("Keep published evidence & exit 3")
    D -->|No| F("Exit 0: Clean success")

    classDef processNode fill:#1e1e2e,stroke:#89b4fa,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef decisionNode fill:#1e1e2e,stroke:#cba6f7,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef errorNode fill:#181825,stroke:#f38ba8,stroke-width:1.5px,color:#f38ba8,font-weight:600;
    classDef warnNode fill:#181825,stroke:#fab387,stroke-width:1.5px,color:#fab387,font-weight:600;
    classDef successNode fill:#181825,stroke:#a6e3a1,stroke-width:1.5px,color:#a6e3a1,font-weight:600;

    class A processNode;
    class B,D decisionNode;
    class C errorNode;
    class E warnNode;
    class F successNode;

    linkStyle default stroke:#585b70,stroke-width:2px;
    linkStyle 1 stroke:#f38ba8,stroke-width:2px;
    linkStyle 3 stroke:#fab387,stroke-width:2px;
    linkStyle 4 stroke:#a6e3a1,stroke-width:2px;
```


When discovery evidence finds instances of incompatibility, this evidence is preserved as it is still valuable for diagnostics. Returning a non-zero exit status (exit code 3 for structural incompatibility) prevents automated callers form interpreting that evidence as a successful structural quality gate.

The current quality gate policy considers inconclusive findings as non-blocking. A successful `inspect`, `verify`,  or `report` call means that the requested operation did succeed, but is not to be interpreted directly that every discovered dataset is compatible. Unexpected programmatic defects sill have the potential to raise a traceback error; the four documented status describe the intended handled cases.

## Explicit Version Selection and Verification

The CLI requires the intended catalogue path rather than implicitly selecting the newest catalogue publication. This is designed so that dependencies are reproducible, as the latest discovery snapshot is not always necessarily the reviewed or desired one.

The verify command extends on the input fingerprint checks by rediscivering current producer declarations.

```mermaid
%%{init: {'flowchart': {'curve': 'basis', 'nodeSpacing': 30, 'rankSpacing': 45}}}%%
flowchart TD
    A("Load & validate catalogue") --> B("Verify registry & manifest hashes")
    B --> C("Verify file coverage, sizes & hashes")
    C --> D("Rediscover current declared schemas")
    D --> E{"Declarations equal persisted schemas?"}
    E -->|Yes| F("Verification PASS")
    E -->|No| G("Report mismatch")

    classDef inputNode fill:#1e1e2e,stroke:#89b4fa,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef checkNode fill:#1e1e2e,stroke:#f9e2af,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef decisionNode fill:#1e1e2e,stroke:#cba6f7,stroke-width:2px,color:#cdd6f4,font-weight:600;
    classDef successNode fill:#181825,stroke:#a6e3a1,stroke-width:1.5px,color:#a6e3a1,font-weight:600;
    classDef failNode fill:#181825,stroke:#f38ba8,stroke-width:1.5px,color:#f38ba8,font-weight:600;

    class A inputNode;
    class B,C,D checkNode;
    class E decisionNode;
    class F successNode;
    class G failNode;

    linkStyle default stroke:#585b70,stroke-width:2px;
    linkStyle 4 stroke:#a6e3a1,stroke-width:2px;
    linkStyle 5 stroke:#f38ba8,stroke-width:2px;
```

This logical flow distinguishes delivery identity from logical declaration equivalence. The inspect and report commands require only the persisted catalogue and may also be used to describe historical evidence even when the original delivery is unavailable.

## Verification Results

| Measurement | Result |
|---|---:|
| CLI tests | 12 passed |
| Ruff, Pyright and regression suite | Passed |
| Operational datasets | 30 |
| Source records represented | 2,967,839 |
| Declared / observed fields | 369 / 369 |
| Compatible / incompatible / inconclusive | 27 / 0 / 3 (as expected)|
| Verification checks | 7 / 7 passed |
| CLI build elapsed time | 26.965 seconds |

#### Complete Verification Outputs:

Verifying catalogue inspection:

```bash
 uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE"
====================================================================================================
MERCATURA DISCOVERY CATALOGUE
====================================================================================================
Catalogue: 5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963
Simulation: sim_v1_92d882c0b48f27782fa1
Path: artifacts/discovery/sim_v1_92d882c0b48f27782fa1/5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963/catalogue.json
Created: 2026-12-01T19:56:01.923267+00:00
====================================================================================================

Datasets: 30
Records: 2,967,839
Declared fields: 369
Observed fields: 369
====================================================================================================

Compatible: 27
Incompatible: 0
Inconclusive: 3
====================================================================================================
```

Verifying the display of specific dataset within catalogue:

```bash
(base) ➜  mercatura git:(main) ✗ uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE" \
  --dataset payments.payment_attempts
====================================================================================================
DATASET: payments.payment_attempts
====================================================================================================
Grain: One attempted payment transaction
Model: PaymentAttempt
Module: mercatura.source.systems.payments.model
Records: 240,837
File: payment_attempts.jsonl
SHA-256: 0c6c20198567a6a0f48dfd45dd042d8bc3cd4e82b03ff20fc1ff9554bac3838b
Status: COMPATIBLE
====================================================================================================

FIELD                       EXPECTED              OBSERVED                     NULLS     MISSING
====================================================================================================
amount                      string                string                           0           0
attempt_number              integer               integer                          0           0
authentication_result       string                string                           0           0
authorized_at               null, string          null, string                19,837           0
bank_payment_rail           null, string          null, string               225,649           0
captured_at                 null, string          null, string                27,593           0
card_funding_type           null, string          null, string               100,146           0
card_last_four              null, string          null, string               100,146           0
card_network                null, string          null, string               100,146           0
card_presence               null, string          null, string               100,146           0
currency                    string                string                           0           0
decline_reason              null, string          null, string               221,000           0
decline_type                null, string          null, string               221,000           0
declined_at                 null, string          null, string               221,000           0
entry_mode                  string                string                           0           0
initiated_at                string                string                           0           0
market_code                 string                string                           0           0
order_id                    string                string                           0           0
payment_id                  string                string                           0           0
payment_method              string                string                           0           0
payment_reference           string                string                           0           0
payment_status              string                string                           0           0
payment_token               null, string          null, string                15,188           0
processor                   string                string                           0           0
processor_reference         string                string                           0           0
voided_at                   null, string          null, string               233,081           0
wallet_provider             null, string          null, string               155,879           0

====================================================================================================
FINDINGS
----------------------------------------------------------------------------------------------------
```

Verifying display of a different dataset summary within a catalogue:

```bash
(base) ➜  mercatura git:(main) ✗ uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE" \
  --dataset fulfilment.inventory_reservations
====================================================================================================
DATASET: fulfilment.inventory_reservations
====================================================================================================
Grain: One inventory reservation per allocation
Model: InventoryReservation
Module: mercatura.source.systems.fulfilment.reservation_model
Records: 191,850
File: inventory_reservations.jsonl
SHA-256: 1982a7f31f343da700f1a2c7c3ddf87669664ff19f8c7a106406cc46f88fbcc5
Status: INCONCLUSIVE
====================================================================================================

FIELD                       EXPECTED              OBSERVED                     NULLS     MISSING
====================================================================================================
allocation_id               string                string                           0           0
assortment_id               string                string                           0           0
consumed_date               null, string          string                           0           0
fulfilment_request_id       string                string                           0           0
market_code                 string                string                           0           0
order_id                    string                string                           0           0
order_item_id               string                string                           0           0
product_id                  string                string                           0           0
released_date               null, string          null                       191,850           0
reservation_id              string                string                           0           0
reservation_status          string                string                           0           0
reserved_date               string                string                           0           0
reserved_quantity           integer               integer                          0           0
sku                         string                string                           0           0
warehouse_assortment_id     string                string                           0           0
warehouse_code              string                string                           0           0
warehouse_id                string                string                           0           0

====================================================================================================
FINDINGS
----------------------------------------------------------------------------------------------------
INFO: NO_NON_NULL_EVIDENCE | released_date | Affected rows: 191,850
```

Verifying catalogue inspection in JSON format:

```bash
(base) ➜  mercatura git:(main) ✗ uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE" \
  --format json
{
  "catalogue_id": "5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963",
  "catalogue_path": "artifacts/discovery/sim_v1_92d882c0b48f27782fa1/5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963/catalogue.json",
  "simulation_id": "sim_v1_92d882c0b48f27782fa1",
  "created_at": "2026-12-01T19:56:01.923267+00:00",
  "schema_version": 1,
  "policy_version": "mercatura-jsonl-v1",
  "dataset_count": 30,
  "row_count": 2967839,
  "declared_field_count": 369,
  "observed_field_count": 369,
  "compatible_count": 27,
  "incompatible_count": 0,
  "inconclusive_count": 3
}
```

Using `jq` for catalogue inspections:

```bash
(base) ➜  mercatura git:(main) ✗ uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE" \
  --format json |
  jq '.row_count'
2967839
(base) ➜  mercatura git:(main) ✗ uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE" \
  --format json |
  jq '{
    datasets: .dataset_count,
    compatible: .compatible_count,
    incompatible: .incompatible_count,
    inconclusive: .inconclusive_count
  }'
{
  "datasets": 30,
  "compatible": 27,
  "incompatible": 0,
  "inconclusive": 3
}
(base) ➜  mercatura git:(main) ✗ uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE" \
  --dataset payments.payment_attempts \
  --format json |
  jq '.dataset.declared.fields[]
      | select(.name == "amount")'
{
  "name": "amount",
  "data_type": {
    "kind": "decimal",
    "arguments": [],
    "literal_values": [],
    "variadic": false
  },
  "nullable": false,
  "default_kind": "none"
}
(base) ➜  mercatura git:(main) ✗ uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE" \
  --dataset payments.payment_attempts \
  --format json |
  jq -r '.dataset.declared.fields[]
         | select(.nullable == true)
         | .name'
card_network
card_funding_type
card_last_four
card_presence
wallet_provider
bank_payment_rail
payment_token
decline_reason
decline_type
authorized_at
captured_at
declined_at
voided_at
```

Verifying catalogue verification CLI output and exit code:

```bash
(base) ➜  mercatura git:(main) ✗ uv run mercatura-discovery verify \
  --catalogue "$CATALOGUE" \
  --estate "$ESTATE"
====================================================================================================
MERCATURA CATALOGUE VERIFICATION
====================================================================================================
Catalogue: 5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963
====================================================================================================

catalogue_integrity: PASS
registry_fingerprint: PASS
manifest_fingerprint: PASS
delivery_file_coverage: PASS
source_file_sizes: PASS
source_file_fingerprints: PASS
current_declared_schemas: PASS
(base) ➜  mercatura git:(main) ✗ echo $?
0
```

Verifying correct error when an nonexistent dataset is inspected in a catalogue, with correct exit code, and in JSON format:

```bash
(base) ➜  mercatura git:(main) ✗ uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE" \
  --dataset oms.nonexistent
ERROR [KeyError]: 'unknown catalogue dataset: oms.nonexistent'
(base) ➜  mercatura git:(main) ✗ echo $?
1
(base) ➜  mercatura git:(main) ✗ uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE" \
  --dataset oms.nonexistent \
  --format json
{"error_type": "KeyError", "message": "'unknown catalogue dataset: oms.nonexistent'", "details": []}
```

Verify build command invocation via CLI fails with incomplete arguments:

```bash
(base) ➜  mercatura git:(main) ✗ uv run mercatura-discovery build
usage: mercatura-discovery build [-h] --estate ESTATE [--registry REGISTRY] [--source-root SOURCE_ROOT]
                                 [--format {text,json}] [--output-root OUTPUT_ROOT]
mercatura-discovery build: error: the following arguments are required: --estate
(base) ➜  mercatura git:(main) ✗ echo $?
2
```

Verifying discovery report for catalogue:

```bash
(base) ➜  mercatura git:(main) ✗ uv run mercatura-discovery report \
  --catalogue "$CATALOGUE"
# Mercatura Source Discovery Report

- Simulation: `sim_v1_92d882c0b48f27782fa1`
- Catalogue: `5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963`
- Created: 2026-12-01T19:56:01.923267+00:00
- Schema version: 1
- Policy version: `mercatura-jsonl-v1`

## Summary

| Metric | Result |
|---|---:|
| Datasets | 30 |
| Records | 2,967,839 |
| Declared fields | 369 |
| Observed fields | 369 |
| Compatible | 27 |
| Incompatible | 0 |
| Inconclusive | 3 |

## Dataset inventory

| Dataset | Rows | Declared fields | Observed fields | Errors | Information | Status |
|---|---:|---:|---:|---:|---:|---|
| assortment.assortments | 4,404 | 6 | 6 | 0 | 0 | COMPATIBLE |
| availability.availability_snapshots | 4,404 | 13 | 13 | 0 | 0 | COMPATIBLE |
| crm.customers | 50,100 | 13 | 13 | 0 | 0 | COMPATIBLE |
| fulfilment.fulfilment_allocations | 191,850 | 14 | 14 | 0 | 0 | COMPATIBLE |
| fulfilment.fulfilment_requests | 193,218 | 15 | 15 | 0 | 0 | COMPATIBLE |
| fulfilment.inventory_reservations | 191,850 | 17 | 17 | 0 | 1 | INCONCLUSIVE |
| fulfilment.outbound_shipments | 191,850 | 17 | 17 | 0 | 0 | COMPATIBLE |
| loyalty.loyalty_memberships | 20,936 | 7 | 7 | 0 | 0 | COMPATIBLE |
| oms.order_items | 406,468 | 10 | 10 | 0 | 0 | COMPATIBLE |
| oms.orders | 221,000 | 12 | 12 | 0 | 0 | COMPATIBLE |
| payments.payment_attempts | 240,837 | 27 | 27 | 0 | 0 | COMPATIBLE |
| payments.refunds | 15,293 | 14 | 14 | 0 | 0 | COMPATIBLE |
| pim.products | 500 | 17 | 17 | 0 | 0 | COMPATIBLE |
| pricing.prices | 8,635 | 10 | 10 | 0 | 0 | COMPATIBLE |
| procurement.goods_receipts | 65,805 | 9 | 9 | 0 | 0 | COMPATIBLE |
| procurement.purchase_order_line_fulfilments | 62,154 | 4 | 4 | 0 | 0 | COMPATIBLE |
| procurement.purchase_order_lines | 62,154 | 11 | 11 | 0 | 0 | COMPATIBLE |
| procurement.purchase_orders | 39,072 | 7 | 7 | 0 | 0 | COMPATIBLE |
| procurement.sourcing_agreements | 7,535 | 14 | 14 | 0 | 0 | COMPATIBLE |
| procurement.supplier_shipments | 65,805 | 13 | 13 | 0 | 0 | COMPATIBLE |
| returns.customer_returns | 15,293 | 18 | 18 | 0 | 0 | COMPATIBLE |
| returns.return_dispositions | 15,293 | 15 | 15 | 0 | 0 | COMPATIBLE |
| store.stores | 66 | 12 | 12 | 0 | 1 | INCONCLUSIVE |
| supplier.supplier_capabilities | 238 | 5 | 5 | 0 | 0 | COMPATIBLE |
| supplier.suppliers | 72 | 10 | 10 | 0 | 0 | COMPATIBLE |
| wms.inbound_receipt_routes | 62,154 | 12 | 12 | 0 | 0 | COMPATIBLE |
| wms.inventory_locations | 155 | 8 | 8 | 0 | 0 | COMPATIBLE |
| wms.inventory_movements | 823,107 | 16 | 16 | 0 | 0 | COMPATIBLE |
| wms.warehouse_assortments | 7,560 | 10 | 10 | 0 | 0 | COMPATIBLE |
| wms.warehouses | 31 | 13 | 13 | 0 | 1 | INCONCLUSIVE |

## Findings

| Dataset | Field | Finding | Level | Affected rows |
|---|---|---|---|---:|
| fulfilment.inventory_reservations | released_date | NO_NON_NULL_EVIDENCE | INFO | 191,850 |
| store.stores | closed_at | NO_NON_NULL_EVIDENCE | INFO | 66 |
| wms.warehouses | closed_at | NO_NON_NULL_EVIDENCE | INFO | 31 |

## Interpretation

This report describes structural compatibility, not the complete logical or business contract compliance.
```

Verifying CLI build command is successful for correct arguments:

```bash
(base) ➜  mercatura git:(main) ✗ time uv run mercatura-discovery build \
  --estate "$ESTATE"
====================================================================================================
MERCATURA DISCOVERY CATALOGUE
====================================================================================================
Catalogue: 5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963
Simulation: sim_v1_92d882c0b48f27782fa1
Path: artifacts/discovery/sim_v1_92d882c0b48f27782fa1/5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963/catalogue.json
Created: 2026-12-01T19:56:01.923267+00:00
====================================================================================================

Datasets: 30
Records: 2,967,839
Declared fields: 369
Observed fields: 369
====================================================================================================

Compatible: 27
Incompatible: 0
Inconclusive: 3
====================================================================================================
uv run mercatura-discovery build --estate "$ESTATE"  25.75s user 0.68s system 98% cpu 26.965 total
```

---

