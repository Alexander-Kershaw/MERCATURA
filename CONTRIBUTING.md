# Contributing to Project Meridian

## Workflow

Changes should normally be developed on a focused branch created from `main`.

Example:

```bash
git switch main
git pull
git switch -c feat/source-simulator
```

## Branch Naming

Use the following naming conventions: 

```txt
feat/<purpose>
fix/<purpose>
test/<purpose>
docs/<purpose>
refactor/<purpose>
perf/<purpose>
ci/<purpose>
chore/<purpose>
```

Examples:

```txt
feat/order-lifecycle
test/customer-contract
perf/sales-skew
docs/data-quality-strategy
```

## Commit Discipline

Before committing run the following:

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run pyright
```

Also run additional SQL, integration, data quality or platform checks when relevant to the change applied.

### Testing quality gates

The required `Python quality gates` check enforces the full ordinary pytest
suite, separate statement and branch coverage floors, and the curated semantic
mutation campaign. The deployment build independently enforces these tests
before producing the wheel.

Initial coverage floors:

| Scope | Statement | Branch |
|---|---:|---:|
| Overall | 91% | 81% |
| Discovery | 96% | 90% |
| Profiling | 98% | 95% |
| Platform | 95% | 85% |
| Source | 90% | 79% |

These are minimum floors, not targets or an exact no-regression ratchet.
Review coverage evidence and unexplained drops during PR review. Changes to
floors require an explicit rationale and review. Do not lower them merely to
make a build pass.

Local verification:

```bash
mkdir -p artifacts/coverage
uv run --locked pytest --cov=mercatura --cov-branch \
    --cov-report=json:artifacts/coverage/coverage.json
uv run --locked python scripts/check_quality_evidence.py \
    coverage artifacts/coverage/coverage.json
uv run --locked python scripts/semantic_mutation.py \
    --output artifacts/mutation/h4d2-local
```

Use a fresh output directory for each semantic mutation campaign.

The separate **Mutation CI** workflow runs weekly and on demand. It measures
the scoped discovery Mutmut campaign, requires at least 95% raw mutation score
and rejects incomplete or anomalous results. Review surviving mutations before
changing that threshold. Do not make the scheduled job a required PR check.

The full-estate simulator and discovery tests remain opt-in because of their
execution cost. Run them explicitly when changing estate generation,
reconciliation or full discovery behaviour:

```bash
MERCATURA_RUN_FULL_ESTATE=1 MERCATURA_RUN_FULL_DISCOVERY=1 \
    uv run --locked pytest tests/integration/source/estate/test_complete_source_estate.py \
    tests/integration/discovery/test_full_discovery.py
```

### Commit Expectations

Please use small, coherent commits using the conventional prefixes.

For example:

```txt
feat: add deterministic customer generation
test: add temporal order invariants
fix: preserve late inventory events during deduplication
docs: record data quality architecture decision
perf: reduce sales aggregation shuffle
ci: validate bundle configuration on pull requests
```

Avoid using vague commit messages.

### Architecture Decisions

Create an ADR when any design decisions does the following:

- Materially shapes the architecture
- Establishes a new engineering policy
- Selects between alternative implementation choices
- Would otherwise be difficult to understand later

ADRs are not necessary for any trivial implementation decisions.

### Generated Files and Secrets

Avoid committing:

- Credentials
- Access tokens
- Private keys
- Local environment files
- Build outputs
- Caches
- Generated data unless used as a test fixture

