# Discovery Acceptance: Integration Test - Guide

## Purpose

With the completion of the core source discovery functionality, the final acceptance established whether the integrated discovery application satisfies the intended requirements. Therefore, an integration test was performed, as opposed to continually assuming complete intended functionality from the passing unit tests which verified that individual functional components behaved correctly. The canonical source estate provided a reproducible regression baseline for this purpose.

Unit testing isolates algorithms, component tests verify cooperating servies with controlled test fixtures. The full estate integration test actually exercises the complete discovery workflow without replacing its components with test fixtures. This test acted as an acceptance gate for the current canonical delivery. Future deliveries may require adjustments of the test depending on the potential evolution of the workflow at later iterations of the project.

## Execution Boundary and Isolation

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
    A(["Canonical source estate"]):::source --> B("Registry and manifest reconciliation"):::process

    subgraph Discovery ["Discovery & Reconciliation"]
        direction TB
        B --> C("Declared discovery"):::discovery
        B --> D("Observed discovery and hashing"):::discovery
        C --> E("Schema reconciliation"):::reconcile
        D --> E
    end

    E --> F(["Catalogue construction and publication"]):::milestone

    subgraph Verification ["Verification & Gate"]
        direction TB
        F --> G("CLI inspection and reporting"):::verify
        F --> H("Delivery and declaration verification"):::verify
        G --> I("Acceptance assertions"):::verify
        H --> I
        I --> J{"All requirements satisfied?"}:::decision
    end

    J -->|"Yes"| K(["PASS"]):::pass
    J -->|"No"| L(["Investigate regression"]):::fail

    %% Styling Definitions (GitHub Dark / Slate Palette)
    classDef source fill:#1f2937,stroke:#60a5fa,stroke-width:2px,color:#f3f4f6,font-weight:bold
    classDef process fill:#1e293b,stroke:#475569,stroke-width:1.5px,color:#e2e8f0
    classDef discovery fill:#172554,stroke:#3b82f6,stroke-width:1.5px,color:#dbeafe
    classDef reconcile fill:#2e1065,stroke:#a855f7,stroke-width:1.5px,color:#f3e8ff
    classDef milestone fill:#0f172a,stroke:#38bdf8,stroke-width:2px,color:#f0f9ff,font-weight:bold
    classDef verify fill:#1e1b4b,stroke:#818cf8,stroke-width:1.5px,color:#e0e7ff
    classDef decision fill:#451a03,stroke:#f59e0b,stroke-width:2px,color:#fef3c7,font-weight:bold
    classDef pass fill:#064e3b,stroke:#10b981,stroke-width:2px,color:#d1fae5,font-weight:bold
    classDef fail fill:#450a0a,stroke:#ef4444,stroke-width:2px,color:#fee2e2,font-weight:bold

    %% Subgraph Container Styling
    style Discovery fill:#0d1117,stroke:#30363d,stroke-width:1px,stroke-dasharray: 5 5,color:#8b949e
    style Verification fill:#0d1117,stroke:#30363d,stroke-width:1px,stroke-dasharray: 5 5,color:#8b949e

    %% Edge Highlights
    linkStyle default stroke:#64748b,stroke-width:1.5px
    linkStyle 11 stroke:#10b981,stroke-width:2px
    linkStyle 12 stroke:#ef4444,stroke-width:2px
```

The test being used is `tests/integration/discovery/test_full_discovery.py` which invokes the actual mercatura discovery CLI in seperate processes using `sys.executable`. This tests the interpreter startup, import resolution, argument parsing, output streams, and the process exit codes. 

Note that this tests, although it runs the complete source discovery workflow, the catalogue publication is redirected to a pytest temporary directory, this is so the existing canonical catalogue is preserved so the integration test does not interact with the existing extablished catalogue unintentionally.

## Golden Master Regression

The expected SHA-256 catalogue identifier is a golden master reference for the canonical simulation and policy. A matching fingerprint establishes the reproducibility of the fingerprinted metadata payload.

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
    A(["Rebuild catalogue"]):::source --> B("Calculate payload fingerprint"):::process
    C(["Approved baseline fingerprint"]):::baseline --> D{"Match?"}:::decision
    B --> D

    D -->|"Yes"| E(["Identity regression passes"]):::pass
    D -->|"No"| F("Investigate changed inputs or semantics"):::investigate

    subgraph Triage ["Drift & Change Triage"]
        direction TB
        F --> G{"Intentional change?"}:::decision
        G -->|"Yes"| H(["Review and approve revised baseline"]):::approve
        G -->|"No"| I(["Correct regression"]):::fail
    end

    %% Styling Definitions (GitHub Dark / Slate Palette)
    classDef source fill:#1f2937,stroke:#60a5fa,stroke-width:2px,color:#f3f4f6,font-weight:bold
    classDef baseline fill:#0f172a,stroke:#38bdf8,stroke-width:2px,color:#f0f9ff,font-weight:bold
    classDef process fill:#172554,stroke:#3b82f6,stroke-width:1.5px,color:#dbeafe
    classDef investigate fill:#1e1b4b,stroke:#818cf8,stroke-width:1.5px,color:#e0e7ff
    classDef decision fill:#451a03,stroke:#f59e0b,stroke-width:2px,color:#fef3c7,font-weight:bold
    classDef pass fill:#064e3b,stroke:#10b981,stroke-width:2px,color:#d1fae5,font-weight:bold
    classDef approve fill:#2e1065,stroke:#a855f7,stroke-width:2px,color:#f3e8ff,font-weight:bold
    classDef fail fill:#450a0a,stroke:#ef4444,stroke-width:2px,color:#fee2e2,font-weight:bold

    %% Subgraph Container Styling
    style Triage fill:#0d1117,stroke:#30363d,stroke-width:1px,stroke-dasharray: 5 5,color:#8b949e

    %% Edge Highlights
    linkStyle default stroke:#64748b,stroke-width:1.5px
    linkStyle 3 stroke:#10b981,stroke-width:2px
    linkStyle 4 stroke:#f59e0b,stroke-width:2px
    linkStyle 6 stroke:#a855f7,stroke-width:2px
    linkStyle 7 stroke:#ef4444,stroke-width:2px
```

Assertions were used to check the exact informational finding identities, as aggregate counts alone may conceal expected findings being replaced by an unexpected one.

## Execution Policy

```bash
uv run pytest tests/integration/discovery -v
MERCATURA_RUN_FULL_DISCOVERY=1 uv run pytest tests/integration/discovery/test_full_discovery.py -v --durations=5
```

This integration test is rather expensive as it includes running the full source discovery application, which involves the scanning of the source estate, invoking a more significant computational expense. Therefore, the integration test requires explicit enabling, and when it is enabled, a missing canonical estate is a failure rather than a skipped test.

## Verified Baseline

| Measurement | Result |
|---|---:|
| Operational datasets | 30 |
| Source systems | 14 |
| Records | 2,967,839 |
| Declared / observed fields | 369 / 369 |
| Compatible / incompatible / inconclusive | 27 / 0 / 3 |
| Informational findings | 3 |
| Input and declaration checks | 7 |

The full source estate integration test passed on 6th December 2026.

---

