# Testing and Quality Engineering Guide

This guide serves to explain the techniques used in the initial hardening increment, and how different testing components complement each other. 

## Confidence 

A test executes an input and checks a rule, an independently calculated result, expected exceptions, or other evidence of correct behaviour. The test coverage describes which code was exercised, but does not in itself determine if the actual test suite is strong.

To illustrate, consider a payment being reconciled against an order total. A test on one matching payment and order pair may execute the validation, but proving that incorrect amounts are reliably rejected takes some more work than just unit tests. Branch coverage is used to reveal missing directions of a decision, and a mutation test removes the reconciliation condition and can reveal a weak test construction even if its statements were covered.

For the test hardening, I used three complementary measures to enhance the testing suite in a measurable and informed manner:

- Statement coverage: The executed measured statements divided by available statements.

- Branch coverage: Executed branch destinations divided by the available branch destinations as measured by `coverage.py`.

- Mutation score: Killed mutants divides by a mutation campaigns total mutant count, with incomplete outcomes being treated as invalid evidence in the CI quality gate.

At the closeout of this segment, the branch coverage was 2,393/2,906 = 82.35%, while statement coverage was 6,859/7,455 = 92.01%. Reporting only their combined percentage would hide the branch weakness. Coverage gains were useful when connected to risk: corrupted evidence, invalid financial states, unstable identity, partial fields and platform execution failures.

## Risk-based Examples and Contract Tests

Example-based tests are explicity and very easy to diagnose. Deterministic test fixtures can express a positive path and several targeted negative cases through parameterisation. I used small operational test fixtures instead of running the whole source estate for each test case.

For instance, the availability snapshot has a business invarient condition:

```txt
available_to_promise = sellable_on_hand - reserved_quantity
days_of_cover = rounded(available_to_promise / average_daily_demand)
```

Availability validation should reject invalid demand before computing the ratio above, and should respect the exception for unavailable assortmants and be able to distinguish zero availability from positive stock. 

Tests in this increment challenged these relationships, including the case for finite positive demand and the decimal rounding policy. The production fix was necessary since checking individual fields is substantially weaker than reconciling relationships across fields.

## Property-based Testing

A property describes a relationship that should hold across a class of inputs. I used the `hypothesis` library to generate examples from strategies, including edge cases. From these examples, `hypothesis` attempts to reduce a failing example into a simpler counterexample. 

A simplified version of the implemented field presence property tests:

```python
from hypothesis import given, strategies as st
from mercatura.profiling.model import FieldPresenceProfile

counts = st.integers(min_value=0, max_value=1_000_000)

@given(non_null=counts, null=counts, missing=counts)
def test_population_partition(non_null, null, missing):
    profile = FieldPresenceProfile(
        name="value",
        row_count=non_null + null + missing,
        present_count=non_null + null,
        missing_count=missing,
        null_count=null,
    )
    assert profile.non_null_count == non_null
    assert FieldPresenceProfile.model_validate_json(
        profile.model_dump_json()
    ) == profile
```

The generated counts establish the expected non-null population independently of the field presence model. The implemented test also checks rates, including undefined rates for an empty population, and seperate tests generate impossible counts that are to be rejected. The numeric profiler tests compare the DuckDB output against independent calculations, using the appropriate tolerances for floating point values as explored in previous hardening increments.

Properties added to the tests include:

- Canonical metadata identity survives serialization round trips and changes when content changes.
- Reordering nested mappings does not alter canonical fingerprints.
- Registry keys partition datasets correctly and duplicates are rejected.
- Present plus missing equals row count; null is a subset of present; missing, null and non-null measurements reconcile.
- Typed scalar counts match a Python reference counter. JSON boolean, numeric and textual identities must not silently collapse.
- Numeric distributions match an independent reference on bounded data; translation/reversal preserve relevant distribution properties.

## Fuzzing

Property-based testing (PBD) and fuzzing overlap in the sense that both of these testing approaches generate inputs, the destinction lays in how they search and what they check.

| Technique | Input strategy | Oracle | Typical finding |
| --- | --- | --- | --- |
| Example testing | Hand-selected | Explicit expected result | Known regression |
| Property testing | Structured generation plus shrinking | Invariant/reference | Unexpected mathematical or business counterexample |
| Coverage-guided fuzzing | Corpus and mutated inputs guided by execution feedback | No unexpected crash/hang, plus optional invariants | Parser failure, pathological input or state corruption |
| Mutation testing | Modified program, existing tests | Tests must reject faulty behaviour | A test suite weakness |

Structured inputs were explired with Hypothesis and explicit malformed examples, however at this point I have not yet conducted a coverage guided fuzz campaign. This becomes valuable later when ingesting untrusted JSONL, files, schemas, and other external payloads. The future fuzzer implementation can be used to distinguish intentional validation failures (errors documented for known invalid inputs) from unexpected exceptions, hangs, or unsafe states. For an accepted input, a fuzzing campaign can use check round-trip and count invarients. 

## Mutation Testing

Mutation testing was leveraged in this hardening segment. First, imagine the case when schema comparison stops after the detection of a missing field. A test that only asserts that the result of the schema comparison is incompatible, still could pass a conventional unit test suite. A stronger testing oracle is able to verify the complete ordered or appropriately normalised set of finding, their affected row counts, and the expected / observed types in the schema comparison. In the mutation testing conducted, surviving mutants were used to create assertions, such as canonical UTF-8 golden bytes, raw binary file digests, nonfinite metadata rejection, and full schema evidence.

See the automated mutation ampaign flow below:

```mermaid
flowchart LR
    classDef base fill:#0f172a,stroke:#38bdf8,stroke-width:2px,color:#e0f2fe
    classDef action fill:#1e1b4b,stroke:#818cf8,stroke-width:1.5px,color:#e0e7ff
    classDef decision fill:#2e1065,stroke:#c084fc,stroke-width:2px,color:#f3e8ff
    classDef killed fill:#064e3b,stroke:#34d399,stroke-width:2px,color:#d1fae5
    classDef danger fill:#4c0519,stroke:#fb7185,stroke-width:2px,color:#ffe4e6
    classDef warn fill:#451a03,stroke:#fbbf24,stroke-width:1.5px,color:#fef3c7

    A(["Passing baseline"]):::base --> B["Create one code mutant"]:::action
    B --> C["Run selected tests"]:::action
    C --> D{"Expected defect detected?"}:::decision
    D -->|Yes| E["Killed"]:::killed
    D -->|No| F["Survived: investigate"]:::danger
    C -.->|Error / Hang| G["Timeout or anomaly: investigate"]:::warn
    E --> B
    F --> H["Strengthen contract test if meaningful"]:::action
    H --> A
```

Proceeding the implemented tests educated by the mutant campaign results, the scoped Mutmut score increased from 260/296 (87.84%) to 286/296 (96.62%). Not every survivor is a missing behavioural test: some modifications are equivalent under the current runtime, while others change non-contractual diagnostics. Removing such survivors from the denominator without a transparent policy would misrepresent the campaign. I kept all ten in the raw score and required at least 95%, with no incomplete outcomes.

### Semantic Mutation and its Significance

A generic python mutation engine is not a comprehensive SQL and statistical mutation engine. A generic engine may not have awareness that changing population variance to sample variance, losing type identity in GROUP BY statements, or treating a Tukey fence inclusively inherently changes the meaning of a source profile.

The mutation campaign functions by injecting these specific domain changes one at a time in an isolated copy of the source. It starts from a passing baseline, tests assertion failures, and detects changed behaviour. Tocal baseline test suite contained 58 scoped passing tests, and all 18 of the curated defects were detected and then reproduced in CI.

Importantly, code mutation and data mutation are different concepts. A future data mutation harness would hold code fixed and alter the source records underneath to measure how reliably a pipeline contracts and quarantine policies detect and handle them.

## Continuous Quality Enfocement 

The CI workflow was modified quite substantially in this increments, see the below flowchart:

```mermaid
flowchart TD
    classDef trigger fill:#0f172a,stroke:#38bdf8,stroke-width:2px,color:#e0f2fe
    classDef gate fill:#1e1b4b,stroke:#818cf8,stroke-width:1.5px,color:#e0e7ff
    classDef merge fill:#064e3b,stroke:#34d399,stroke-width:2px,color:#d1fae5
    classDef artifact fill:#164e63,stroke:#22d3ee,stroke-width:1.5px,color:#cffafe
    classDef deploy fill:#2e1065,stroke:#c084fc,stroke-width:2px,color:#f3e8ff
    classDef mutation fill:#451a03,stroke:#fbbf24,stroke-width:1.5px,color:#fef3c7

    subgraph PR_Stage ["1. Pull Request Verification"]
        direction TB
        PR(["Pull request"]):::trigger --> CI["Required Python quality gates"]:::gate
        PR --> BuildPR["Deployment artifact verification"]:::gate
        BuildPR --> Review["Review build evidence"]:::gate
    end

    subgraph Main_Stage ["2. Main Branch & Privileged Deployment"]
        direction TB
        Merge["Protected main merge"]:::merge --> MainCI["Python CI on main"]:::gate
        Merge --> Build["Independent deployment build"]:::gate
        Build --> Wheel["Versioned wheel + SHA-256"]:::artifact
        Wheel --> OIDC["Main-only privileged deployment"]:::deploy
        OIDC --> Smoke["Governed Databricks smoke test"]:::merge
    end

    subgraph Mut_Stage ["3. Scheduled Mutation Testing"]
        direction TB
        S(["Manual/weekly schedule"]):::trigger --> M["Scoped Mutmut campaign"]:::mutation
        M --> Evidence["Mutation evidence and review"]:::artifact
    end

    CI --> Merge

    style PR_Stage fill:#090d16,stroke:#38bdf8,stroke-width:1.5px,stroke-dasharray: 4 4,color:#7dd3fc
    style Main_Stage fill:#090d16,stroke:#c084fc,stroke-width:1.5px,stroke-dasharray: 4 4,color:#d8b4fe
    style Mut_Stage fill:#090d16,stroke:#fbbf24,stroke-width:1.5px,stroke-dasharray: 4 4,color:#fde68a
```

A gate is set to fail if evidence is missing or malformed, this avoids producing a misleading percentage for coverage. Therefore, coverage inventory is checked, including counts as well as core ratios. Group floors prevent a large and well tested domain from maksing regressions in a smaller but critical package. The dedicated mutation workflow is kept seperated from the rapid PR path because of its computational expensiveness. A short semaantic campaign remains in the PR workflow and deployment build checks.

