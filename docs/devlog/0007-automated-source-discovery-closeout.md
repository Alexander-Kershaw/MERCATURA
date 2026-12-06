# Automated Source Discovery - Closeout

This closeout documents the automated source discovery implementation, further details are found in the respective guides and runbooks for this increment. This increment has been considered accepted as of 6th December 2026.

## Delivered Capabilities

| Increment | Capability |
|---|---|
| 2.0A | Validated source registry, operational/internal scope and dataset grain |
| 2.0B | AST-assisted trusted model resolution and declared type descriptors |
| 2.0C | Strict streaming JSONL inspection, presence/null counts and physical types; complementary DuckDB experiments |
| 2.0D | Explicit serialization compatibility, structured findings and three comparison outcomes |
| 2.0E | Manifest reconciliation, incremental SHA-256, content-addressed catalogue, local publication and reporting |
| 2.0F | Installed CLI with build, inspect, verify and report; text/JSON interfaces and exit semantics |
| 2.0G | Optional full-estate subprocess integration test and canonical regression baseline |


## Acceptance Evidence

Simulation identity used: `sim_v1_92d882c0b48f27782fa1`

Catalogue: `5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963`

| Measurement | Result |
|---|---:|
| Operational datasets / source systems | 30 / 14 |
| Records | 2,967,839 |
| Declared / observed field definitions | 369 / 369 |
| Compatible / incompatible / inconclusive | 27 / 0 / 3 |
| Source file fingerprints | 30 |
| Source estate size | 1.503 GiB |
| Catalogue size | 289.17 KiB |
| CLI unit tests | 12 passed  |
| Full estate integration test | Passed |

The CLI experiments successfully reproduced the original catalogue identity and publication timestamp, passing all seven of the verification checks, returned the expected error codes and reproduced the Markdown report as anticipated. The complete full estate integration tests also passed without any issue.

## Reproduction

Run:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
MERCATURA_RUN_FULL_DISCOVERY=1 uv run pytest tests/integration/discovery/test_full_discovery.py -v --durations=5
uv build
uv run mercatura-discovery --help
```

See the discovery CLI guide for deeper instruction on CLI commands and functionality.

## Handoff

The next development increment will consune the verified discovery metadata and investigate a number of statistcal, logical, and relational characteristics using DuckDB. Profiling evidence will support reviewed data contract candidates.

---

