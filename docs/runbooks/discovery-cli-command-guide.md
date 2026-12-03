# Mercatura Discovery CLI — User Guide

## Purpose and Prerequesites

`mercatura-discovery` can be used to build, inspect, verify, and report and source discovery catalogues. 

Commands are to be run from the repository root using the project Python 3.12 environment and `uv`. For build and verify commands, a complete source estate (with a corresponding `manifest.json` and `data/*.jsonl`), the source registry and the source data producer packages are required.

Inspect and report commands require only a valid catalogue JSON file. No Azure credentials or additional compute are needed to run these. Furthermore, `jq` can be optionally used for querying JSON results.

**Help Commands:**

```bash
uv sync
uv run mercatura-discovery --help
uv run python -m mercatura.discovery --help
```

Help on commands is supported using `uv run mercatura-discovery <command> -- help`.

## Command Reference Table

| Command | Required arguments | Optional arguments |
|---|---|---|
| `build` | `--estate` | `--registry`, `--source-root`, `--output-root`, `--format` |
| `inspect` | `--catalogue` | `--dataset`, `--format` |
| `verify` | `--catalogue`, `--estate` | `--registry`, `--source-root`, `--format` |
| `report` | `--catalogue` | None beyond help |

| Option | Meaning | Default |
|---|---|---|
| `--estate` | Directory containing source manifest and data subdirectory | Required for build/verify |
| `--catalogue` | Exact path to a published catalogue.json | Required for inspect/verify/report |
| `--registry` | Source registry JSON | `configs/discovery/source_registry.json` |
| `--source-root` | Trusted Mercatura source package directory | `src/mercatura/source` |
| `--output-root` | Catalogue publication root | `artifacts/discovery` |
| `--dataset` | Qualified identity, e.g. `oms.orders` | Entire catalogue summary |
| `--format` | `text` or `json` | `text` |

## Quick Start

To illustrate a quick start using the canonical estate, I recommend declaring environment variables temporarily in bash. The example identifiers below refer to the verified December 2026 baseline implementation. Replace then when selecting from another estate or catalogue:

```bash
SIMULATION_ID="sim_v1_92d882c0b48f27782fa1"
CATALOGUE_ID="5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963"
ESTATE="artifacts/source-estate/$SIMULATION_ID"
CATALOGUE="artifacts/discovery/$SIMULATION_ID/$CATALOGUE_ID/catalogue.json"

uv run mercatura-discovery inspect --catalogue "$CATALOGUE"
uv run mercatura-discovery verify --catalogue "$CATALOGUE" --estate "$ESTATE"
```

For the baseline variable relevant to December 2026, the expected output is: 30 datasets, 2,967,839 records, 369 declared and observed dataset field definitions, 27 compatible datasets, zero incompatible datasets, and 3 inconclusive datasets.

## Building A Catalogue

Run:

```bash
uv run mercatura-discovery build --estate "$ESTATE"
```

This command reconciles the source registry, manifest, and flat JSONL delivery layoud, discovers declared and observed schemas, calculates file fingerprints, compares the schemas, and publishes the validated catalogue.

For custom paths:

```bash
uv run mercatura-discovery build \
  --estate "$ESTATE" \
  --registry configs/discovery/source_registry.json \
  --source-root src/mercatura/source \
  --output-root artifacts/discovery \
  --format json
```

The published catalogue layoud:

```bash
artifacts/discovery/<simulation_id>/<catalogue_id>/catalogue.json
```

Note that an unchanged payload reuses its original catalogue path and creation timestamp. The complete source scan still occurs, the publication process is just idempotent. If the payload has changed, the command publishes a new content-addressed version. Use the `catalogue_path` returned in JSON to select the new catalogue version.

The build command does not automatically produce a markdown report, the report is expecitly returned with the report command

Furthermore, a structurally incompatible delivery can still produce a valid published catalogue, in the case of incompatiblity, the command returns exit code 3 in that case rather than 0.

## Metadata Inspection

The catalogue summary can be inspected with:

```bash
uv run mercatura-discovery inspect --catalogue "$CATALOGUE"
```

For evidence down to the dataset level use:

```bash
uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE" \
  --dataset payments.payment_attempts
```

The dataset view includes information such as identity, grain, source model and module, file fingerprint, record count, structural status, expected and observed physical types, explicit null counts, missing property counts, and findings. Nulls and missing values have dedicated counters and are presented seperately in the dataset view.

Note that the terminal view is not the full logical schema listing, use JSON to inspect the logical type descriptors.

```bash
uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE" \
  --dataset fulfilment.inventory_reservations
```

## Query JSON with `jq`

The following are some common patterns that can be used to query JSON outputs with `jq`:

Displying row count:

```bash
uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE" --format json | jq '.row_count'
```

Displaying declared fields with "amount": 

```bash
uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE" \
  --dataset payments.payment_attempts --format json |
  jq '.dataset.declared.fields[] | select(.name == "amount")'
```

Listing nullable fields:

```bash
uv run mercatura-discovery inspect \
  --catalogue "$CATALOGUE" \
  --dataset payments.payment_attempts --format json |
  jq -r '.dataset.declared.fields[] | select(.nullable) | .name'
```

For automated shell pipelines, I recommend enabling:

```bash
set -o pipefail
```

in Bash or Zsh so a failure in the source discovery command is not obscured by a successful `jq` process. 

Inspection reads persisted evidence. Therefore, verify it seperately before relying on it as evidence of the current source delivery.


## Verify Catalogue Inputs

```bash
uv run mercatura-discovery verify \
  --catalogue "$CATALOGUE" --estate "$ESTATE"
```

Example of a successful catalogue verification report:

```bash
catalogue_integrity: PASS
registry_fingerprint: PASS
manifest_fingerprint: PASS
delivery_file_coverage: PASS
source_file_sizes: PASS
source_file_fingerprints: PASS
current_declared_schemas: PASS
```

`--format json` can be added for a JSON structured result with `verification`, `catalogue_id` and `checks` fields. 

Verification of the catalogue fails if the persisted evidence is invalid or the current inputs no longer match it. It reads and hashes source bytes and rediscoveres declared schemas, but does not reparse all of the JSONL records.

Importantly, verification is not a concrete structural compatability gate or proof of business correctness. For instance, it can pass for a valid catalogue containing structural incompatibilities. It establishes evidence consistency and applicability under the current implementation, rather that a complete source code identity or authenticity gate.

## Generate Markdown Reports

To print the report to the terminal run:

```bash
uv run mercatura-discovery report --catalogue "$CATALOGUE"
```

The report can also be saved. To save it without truncating an existing report if the command fails, use a temporary file in the destination directory:

```bash
REPORT="$(dirname "$CATALOGUE")/discovery_report.md"
TMP_REPORT=$(mktemp "${REPORT}.XXXXXX") || exit 1
if uv run mercatura-discovery report --catalogue "$CATALOGUE" > "$TMP_REPORT"; then
  mv "$TMP_REPORT" "$REPORT"
else
  rc=$?
  rm -f "$TMP_REPORT"
  exit "$rc"
fi
```

The generated report is a derived representation of the selected catalogue. I highly recommend NOT editing the authoritative JSON manually to change the report.

## Exit Code and Automation

| Exit code | Meaning | Recommended action |
|---:|---|---|
| 0 | Requested operation succeeded | Continue, subject to any separate quality policy |
| 1 | Handled operational or integrity failure | Investigate diagnostics; do not trust incomplete output |
| 2 | Argument parsing failure | Correct command syntax |
| 3 | Build published incompatible discovery evidence | Retain catalogue, investigate findings, block dependent quality gate |

Exit codes 0 and 3 from the build command return a summary in stdout. Inconclusive datasets in isolation do not cause an exit code of 3. Command-level diagnostics go to stderr, with JSON format they use `error_type`, `message`, and `details`. Parser diagnostics remain plain text and unhandled failures may produce a traceback error.

**Example Bash automation pattern (using `jq`):**

To be run inside a scropt of CI step...

```bash

if uv run mercatura-discovery build --estate "$ESTATE" \
    --format json > discovery-result.json; then
  rc=0
else
  rc=$?
fi

case "$rc" in
  0) jq -r '.catalogue_path' discovery-result.json ;;
  3) echo 'Structural incompatibilities; evidence retained.' >&2
     jq -r '.catalogue_path' discovery-result.json
     exit 3 ;;
  *) echo "Discovery failed (exit $rc)." >&2
     exit "$rc" ;;
esac
```

The `discovery-result.json` result is to be treated as a run output, not as a catalogue. I recommend retaining it, and the published catalogue as CI artifacts when needed.

Note that the above is an illustrative integration pattern, no actual CI workflow has been changed in this increment.

## Troubleshooting

| Symptom | Likely cause / action |
|---|---|
| Command not found | Run `uv sync`; check the console entry point in pyproject.toml or use module execution. |
| Required `--estate` or `--catalogue` missing | Use command-specific help; exit 2 is expected. |
| Unknown catalogue dataset | Use the exact qualified identity from the inventory. |
| Catalogue validation or fingerprint mismatch | Select the correct unmodified catalogue; inspect diagnostics. Rebuild from trusted inputs if necessary. |
| Missing or unexpected source files | Reconcile the flat JSONL layout against the registry and manifest. Do not delete files merely to pass verification. |
| Manifest row count mismatch | Investigate incomplete or incorrect delivery before rebuilding. |
| Source-file size or fingerprint mismatch | Delivery differs from persisted evidence. Investigate whether the change is legitimate; rebuild only after review. |
| Current declared schemas do not match | Check producer model and source package changes; regenerate metadata intentionally. |
| Unexpected catalogue ID after build | Compare registry, manifest, file fingerprints, declarations and policy. Preserve earlier evidence. |
| JSON parsing fails in a downstream script | Check the CLI exit status and stderr before parsing stdout. |
| INCONCLUSIVE status | Inspect informational findings; do not treat missing non-null evidence as an automatic defect. |

---





