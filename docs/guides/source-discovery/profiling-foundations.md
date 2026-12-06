# Profiling Foundations and DuckDB Execution - Guide

## Objective and Architecture

The source discovery establishes the physical structure of the source data schema and reconciles it with the expected architecture as implemented in the source producer declarations. The profiling step then investigates the characteristics of a delivered source population. Specifically, this increment establishes a catalogue driven analytical execution, that deduces the exact data field presence measurements, and independently reconciles those measurements against the native discovery information.

The new tool introduced in this increment is DuckDB, which is an embedded analytical engine that is suitable for the current JSONL source data estate. DuckDB uses vectorized execution processes, where batches of values are processed through DuckDBs own native operators. This is advantageous, as this avoids the larger overhead of a purely pythonic implementation, which would likely some sort of sequatial iteration through rows in a loop, which produces a larger python interpreter overhead compared to used DuckDB which is more effective for this sort of problem.

Vectorisation is NOT distributed execution. Although, spark can used vectorized operators while distributing work across worker nodes, DuckDB is purely vectorized execution, not distributed, and all remains in one machine. Regardless, JSONL parsing is still a notable computational cost regardless of if execution is vectorized or distributed (or a hybrid of both).

The diagram below describes the logical flow of this implementation:

```mermaid
%%{init: {
  'theme': 'base',
  'themeVariables': {
    'darkMode': true,
    'background': '#0d1117',
    'primaryColor': '#161b22',
    'primaryTextColor': '#e6edf3',
    'primaryBorderColor': '#30363d',
    'lineColor': '#8b949e',
    'secondaryColor': '#1f2428',
    'tertiaryColor': '#161b22',
    'fontFamily': 'ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica, Arial, sans-serif'
  }
}}%%

flowchart TD
    A(["Validated discovery catalogue"]):::source --> B("Select dataset and resolve file"):::process
    B --> C{"Initial fingerprint matches?"}:::decision

    C -->|"No"| X(["Reject profiling execution"]):::fail
    C -->|"Yes"| D("DuckDB JSON-object reader"):::compute

    P(["Profiling policy"]):::policy --> D

    subgraph Execution ["Profile Execution & Integrity Gates"]
        direction TB
        D --> E("Exact aggregate measurements"):::compute
        E --> F{"Final fingerprint matches?"}:::decision
        F -->|"No"| X
        F -->|"Yes"| G{"Counts reconcile with discovery?"}:::decision
        G -->|"No"| X
    end

    G -->|"Yes"| H(["Validated dataset profile"]):::pass
    H --> I(["Future profiling catalogue"]):::milestone

    %% Styling Definitions (GitHub Dark / Slate Palette)
    classDef source fill:#1f2937,stroke:#60a5fa,stroke-width:2px,color:#f3f4f6,font-weight:bold
    classDef policy fill:#2e1065,stroke:#a855f7,stroke-width:2px,color:#f3e8ff,font-weight:bold
    classDef process fill:#1e293b,stroke:#475569,stroke-width:1.5px,color:#e2e8f0
    classDef compute fill:#172554,stroke:#3b82f6,stroke-width:1.5px,color:#dbeafe
    classDef decision fill:#451a03,stroke:#f59e0b,stroke-width:2px,color:#fef3c7,font-weight:bold
    classDef pass fill:#064e3b,stroke:#10b981,stroke-width:2px,color:#d1fae5,font-weight:bold
    classDef milestone fill:#0f172a,stroke:#38bdf8,stroke-width:2px,color:#f0f9ff,font-weight:bold
    classDef fail fill:#450a0a,stroke:#ef4444,stroke-width:2px,color:#fee2e2,font-weight:bold

    %% Subgraph Container Styling
    style Execution fill:#0d1117,stroke:#30363d,stroke-width:1px,stroke-dasharray: 5 5,color:#8b949e

    %% Edge Highlights
    linkStyle default stroke:#64748b,stroke-width:1.5px
    linkStyle 2 stroke:#ef4444,stroke-width:2px
    linkStyle 3 stroke:#10b981,stroke-width:2px
    linkStyle 7 stroke:#ef4444,stroke-width:2px
    linkStyle 8 stroke:#10b981,stroke-width:2px
    linkStyle 9 stroke:#ef4444,stroke-width:2px
    linkStyle 10 stroke:#10b981,stroke-width:2px

```

The scripts part of this increment are `model.py` and `engine.py`. The first defines the execution policy, and the structure of the returned evidence models. The latter, implements the source verification, SQL query execution, and the reconciliation between profiling and discovery findings. The profile identifies its discovery catalogue, simulation ID, dataset, source digest, engine version, and profiling policy.

## Explicit Source Interpretation

Automatic relational inference is undeniably convenient, but may lack nuance, and could potentially obsure important physical schema distinctions. For instance, a quoted monetary value, and identifier with leading zeros, or an offset aware timestamp, should not be converted before the relevant profiling policy is established. Hence, this is why I am not simply using inference, since more nuanced physical values may need extra consideration beyond basic type inference.

DuckDB has a useful `read_ndjson_objects` function, which exposes reach record as JSON rather than forcing an inferred column schema. This effectively is what avoids inferrence before a profiling policy is attached, and keeps the raw JSONL payload persistant and unmutated into this initial part of the profiling process. JSON pointer paths identify properties. The paths and filenames are bound as SQL parameters, and not interpolated into SQL expressions.

Performing a short semantics experiment on the DuckDB 2.0.1 installation confirmed the following:

| Source property | `json_exists` | `json_type` | `json_extract_string` |
|---|---|---|---|
| `"reference": null` | True | `'NULL'` | SQL NULL |
| Absent | False | SQL NULL | SQL NULL |
| `"reference": "ABC"` | True | `'VARCHAR'` | `ABC` |


The string `NULL` is a JSON type label, whereas the SQL NULL represents the absence of a SQL value. Therefore, extracting only the text would likely collapse the distinction between a genuinely missing or explicitly stated null property.

A combined aggregate query was used to measure multiple fileds in a single source reading statement, rather than using multiple queries, and thus, multiple scans per field. Such a query was:

```sql
SELECT
    COUNT(*) AS row_count,
    COUNT(*) FILTER (WHERE json_exists(json, '/amount')) AS present_count,
    COUNT(*) FILTER (WHERE json_type(json, '/amount') = 'NULL') AS null_count
FROM read_ndjson_objects(?, ignore_errors=false);
```

## Presence and Completeness

The presence and completeness of a data field was quantified, as these are useful profiling measurements.

Let N be the row count, P be the present property count, M be the missing count, and Z be the explicit null count, and V be the present non-null count.

The complete row count can be represented as:

$$N = P + M = V + Z + M$$

The presence and completeness metrics are defined as:

$$R_{\text{presence}} = P/N, \qquad R_{\text{completeness}} = V/N$$

The presence and completeness use the entire dataset as the denominator. Empty populations have undefined rates, and are represented by `None`. The non-null values are not necessarily value values, for instance, empty strings, malformed decimals, and placeholder values may all count as complete under this current definition.

Pydantic validates the relationships and dataset field row counts. The engine profiles the union of declared and observed field names so that entirely absent declared properties and undeclared observed properties still remain visible. A structurally incompataible source data delivery may still present useful evidence, hence why visibility is important even with incompatible sources.

## Integrity and Operational Boundaries

The selected source file is hashed before and after the profiling process, and is checked against the discovery metadata. DuckDB counts are independently reconciled with the native scanner. This helps detect stale or inconsistent evidence, but is not transactional snapshot isolation: transient modifications between checks remain possible.

The selected file check does not reverify the entire registry, manifest, or current producer declarations. Use `mercatura-discovery verify` for that broader check. Stable source files and trusted catalogue inputs remain prerequisites. Profiling returns aggregate evidence rather than raw record values.

## Verification Experiments

Three datasets were selected for reconciliation tests, all three had bassed using two DuckDB execution threads:

| Dataset | Rows | Fields | Elapsed (s) |
|---|---:|---:|---:|
| `payments.payment_attempts` | 240,837 | 27 | 6.7273 |
| `fulfilment.inventory_reservations` | 191,850 | 17 | 2.7446 |
| `wms.inventory_movements` | 823,107 | 16 | 8.3722 |
| **Total** | **1,255,794** | **60** | **17.8441** |

**Actual returned experiment results:**

```bash
==============================================================================================================
DATASET PROFILE: payments.payment_attempts
==============================================================================================================
Records: 240,837
Fields: 27
DuckDB version: 2.0.1
Execution threads: 2
Elapsed: 6.7273s
Source fingerprint: PASS
Discovery reconciliation: PASS

FIELD                              PRESENT     MISSING        NULL    NON-NULL    COMPLETE
------------------------------------------------------------------------------------------
amount                             240,837           0           0     240,837     100.00%
attempt_number                     240,837           0           0     240,837     100.00%
authentication_result              240,837           0           0     240,837     100.00%
authorized_at                      240,837           0      19,837     221,000      91.76%
bank_payment_rail                  240,837           0     225,649      15,188       6.31%
captured_at                        240,837           0      27,593     213,244      88.54%
card_funding_type                  240,837           0     100,146     140,691      58.42%
card_last_four                     240,837           0     100,146     140,691      58.42%
card_network                       240,837           0     100,146     140,691      58.42%
card_presence                      240,837           0     100,146     140,691      58.42%
currency                           240,837           0           0     240,837     100.00%
decline_reason                     240,837           0     221,000      19,837       8.24%
decline_type                       240,837           0     221,000      19,837       8.24%
declined_at                        240,837           0     221,000      19,837       8.24%
entry_mode                         240,837           0           0     240,837     100.00%
initiated_at                       240,837           0           0     240,837     100.00%
market_code                        240,837           0           0     240,837     100.00%
order_id                           240,837           0           0     240,837     100.00%
payment_id                         240,837           0           0     240,837     100.00%
payment_method                     240,837           0           0     240,837     100.00%
payment_reference                  240,837           0           0     240,837     100.00%
payment_status                     240,837           0           0     240,837     100.00%
payment_token                      240,837           0      15,188     225,649      93.69%
processor                          240,837           0           0     240,837     100.00%
processor_reference                240,837           0           0     240,837     100.00%
voided_at                          240,837           0     233,081       7,756       3.22%
wallet_provider                    240,837           0     155,879      84,958      35.28%

==============================================================================================================
DATASET PROFILE: fulfilment.inventory_reservations
==============================================================================================================
Records: 191,850
Fields: 17
DuckDB version: 2.0.1
Execution threads: 2
Elapsed: 2.7446s
Source fingerprint: PASS
Discovery reconciliation: PASS

FIELD                              PRESENT     MISSING        NULL    NON-NULL    COMPLETE
------------------------------------------------------------------------------------------
allocation_id                      191,850           0           0     191,850     100.00%
assortment_id                      191,850           0           0     191,850     100.00%
consumed_date                      191,850           0           0     191,850     100.00%
fulfilment_request_id              191,850           0           0     191,850     100.00%
market_code                        191,850           0           0     191,850     100.00%
order_id                           191,850           0           0     191,850     100.00%
order_item_id                      191,850           0           0     191,850     100.00%
product_id                         191,850           0           0     191,850     100.00%
released_date                      191,850           0     191,850           0       0.00%
reservation_id                     191,850           0           0     191,850     100.00%
reservation_status                 191,850           0           0     191,850     100.00%
reserved_date                      191,850           0           0     191,850     100.00%
reserved_quantity                  191,850           0           0     191,850     100.00%
sku                                191,850           0           0     191,850     100.00%
warehouse_assortment_id            191,850           0           0     191,850     100.00%
warehouse_code                     191,850           0           0     191,850     100.00%
warehouse_id                       191,850           0           0     191,850     100.00%

==============================================================================================================
DATASET PROFILE: wms.inventory_movements
==============================================================================================================
Records: 823,107
Fields: 16
DuckDB version: 2.0.1
Execution threads: 2
Elapsed: 8.3722s
Source fingerprint: PASS
Discovery reconciliation: PASS

FIELD                              PRESENT     MISSING        NULL    NON-NULL    COMPLETE
------------------------------------------------------------------------------------------
assortment_id                      823,107           0           0     823,107     100.00%
event_date                         823,107           0           0     823,107     100.00%
inventory_location_id              823,107           0           0     823,107     100.00%
location_code                      823,107           0           0     823,107     100.00%
market_code                        823,107           0           0     823,107     100.00%
movement_group_id                  823,107           0           0     823,107     100.00%
movement_id                        823,107           0           0     823,107     100.00%
movement_sequence                  823,107           0           0     823,107     100.00%
movement_type                      823,107           0           0     823,107     100.00%
product_id                         823,107           0           0     823,107     100.00%
quantity_delta                     823,107           0           0     823,107     100.00%
sku                                823,107           0           0     823,107     100.00%
source_reference_id                823,107           0           0     823,107     100.00%
source_reference_type              823,107           0           0     823,107     100.00%
warehouse_code                     823,107           0           0     823,107     100.00%
warehouse_id                       823,107           0           0     823,107     100.00%
```

All of the selected files fingerprints and discovery reconciliation checks had passed. No partially missing properties were observed. The inventory movement had no explicit nulls, and reservations had one entirely null field which was `released_date`.

The payment experiment illustrates the function of conditional completeness, as `card_network`, `wallet_provider`, and `back_payment_rail` had different non-null occurrences. The summation of their counts sum to the total payment population, suggesting a canditate partition.

## Summary

Mercatura, after this increment, now has a catalogue driven DuckDB execution foundation, complete with exact completeness and presence measurements, and independently reconciled evidence. After this, the next logical step is to extend the profiling with measurements of cardinality (useful for extracting potential candidate primary keys), frequency distributions, and explicitly interpreted logical values.

---