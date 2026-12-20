# Testing and Quality Engineering Hardening

After the statistical correctness, repository governance, and software supply chain security hardening, I started with significantly improving the testing and quality suite. The purpose of this increment was to increase confidence in the existing source estate, discovery, profiling, and the platform boundaries before introdiucing data ingestion and more sophisticated data contracts. The ultimate objective waz to establish defect detection, repeatable evidence, and a more deep testing suite beyond a large unit testing suite.

## Implementation Records

| Increment | Control or experiment | Outcome |
| --- | --- | --- |
| 1 | Establish statement and branch coverage baseline with pytest-cov, inspect uncovered risks and retain JSON evidence. | 161 Python files measured; 88.54% statement and 76.26% branch coverage at the initial baseline. |
| 2 | Add profiling engine tests around the file and catalogue boundary. | Stronger verification of provenance, reconciliation and execution failure behaviour. |
| 3 | Add discovery catalogue and reconciliation tests. | Increased testing of identity, integrity and observed/declared compatibility paths. |
| 4 | Test source system invariants with small deterministic fixtures. | Opening inventory, reservation, fulfilment, availability and payment validation; corrected availability demand and days-of-cover validation. |
| 5 | Test platform entry points and dependency failures. | Validate smoke output, package metadata, Spark context, volume accessibility and error propagation; catalogue smoke checks were strengthened. |
| 6 | Add Hypothesis as a development dependency and structured property tests. | Discovery identity/registry properties; presence, typed scalar distributions and numeric reference/metamorphic properties. |
| 7 | Scoped Mutmut pilot in discovery, inspect survivors, add contract assertions, repeat. | Raw score improved from 260/296 to 286/296. |
| 8 | Curated semantic mutation testing of profiling. | All 18 selected defects killed; original source verified unchanged locally; CI independently passed. |
| 9 | Independently enforce coverage floors and mutation quality, publish evidence and extend build validation. | Required Python quality gates and deployment build pass; scheduled/manual mutation workflow verified on Linux. |

## Baseline and Final Measurements

The below table is part of the initial testing coverage report along side the noted improvement in test coverage after the inclusion of property and mutation testing.

| Metric | Initial local Result | Final post-merge Linux CI | Change |
| --- | ---: | ---: | ---: |
| Statement coverage | 88.54% | 92.01% (6,859/7,455) | +3.46 percentage points |
| Branch coverage | 76.26% | 82.35% (2,393/2,906) | +6.09 percentage points |
| Measured Python files | 161 | 161 | No missing files |
| Combined coverage (lines + branches, rounded from local JSON) | 85.10% | 89.30% | +4.19 percentage points |

Coverage thresholds were established by use of a coverage lower bound (floor) as a core quality gate requirement. The floor is to be exceeded if the pull into the main branch is to be accepted. 

| Scope | Final statements | Floor | Final branches | Floor |
| --- | ---: | ---: | ---: | ---: |
| Overall | 92.01% (6,859/7,455) | 91% | 82.35% (2,393/2,906) | 81% |
| Discovery | 97.01% (876/903) | 96% | 91.84% (270/294) | 90% |
| Profiling | 98.73% (466/472) | 98% | 96.84% (184/190) | 95% |
| Platform | 97.37% (37/38) | 95% | 87.50% (7/8) | 85% |
| Source | 90.70% (5,480/6,042) | 90% | 80.03% (1,932/2,414) | 79% |

## Mutation

For mutation testing, I used Mutmut 3.10.0, running an automated discovery campaign. The initial scope was limited to source discovery fingerprinting logic and schema comparisons `src/mercatura/discovery/fingerprint.py` and `comparison.py`. Focused discovery tests are selected in `pyproject.toml`.

| Run | Killed | Survived | Total | Raw score |
| --- | ---: | ---: | ---: | ---: |
| Initial local pilot | 260 | 36 | 296 | 87.84% |
| After eight contract tests | 286 | 10 | 296 | 96.62% |
| Independent Linux CI | 286 | 10 | 296 | 96.62% |

### Curated Profiling Semantic Campaign 

`scripts/semantic_mutation.py` tests higher level defects that ordinary Python mutation operators may not generate, particularly SQL embedded in strings and mathematical constraints. It measures a passing baseline, makes one intentional edit at a time in a temporary copy of the package, executes selected tests in a fresh subprocess, records the patch and test log, restores the shadow copy, and checks source digests. Setup/test errors and timeouts are not credited as kills.

The baseline had 58 passing tests, no failures or skips. All 18 mutations were successfully killed and the original source was left unchanged as a result. Some examples of mutations include: dropping JSON type identities, changing the entropy logarithm base, replacing the population with sample variance, dropping quantile interpolation, inclusive outlier fences, and many more... The Linux CI reported the same 18 mutants killed as the logcal baseline post merge.

Note that the score of 18/18 mutants being killed does not claim that absolutely all of the possible source profiling defects have been thoroughly tested. Further hardening may be implemented at a later stage.

## Quality Gate Architecture and Enforcement

- `scripts/check_quality_evidence.py` reads coverage JSON and verifies branch measurement, complete source inventory, unique resolved paths, valid integer counts and reconciled aggregated totals. Ratios are compared using integer arithmetic instead of rounded display values. It also validates mutation counts, the raw minimum and anomaly fields.

- Eleven tests in `tests/unit/quality/test_quality_evidence.py` directly exercise successful and unsuccessful gate scenarios: missing files, disabled branch collection, inconsistent totals, malformed counts, independent package floors and incomplete/empty/weak mutation campaigns.

- Python CI runs on PRs, pushes to main, manual invocation and daily schedule. Its existing required job name remains Python quality gates. It audits dependencies, scans history and snapshot, performs static analysis, runs the ordinary suite and enforces coverage and semantic mutation before building. Security, coverage and semantic mutation evidence are published for 30 days.

- Databricks Development Deployment independently runs ordinary tests, coverage and semantic mutation before building the versioned wheel; only a main-branch non-PR deployment can acquire the OIDC identity. The artifact integrity check and governed smoke test remain in place.

- The dedicated Mutation CI runs manually or Mondays at 05:37 UTC, with the slower scope, evidence and threshold. It is intentionally not a required PR check. It has no cloud credentials.

- The main ruleset requires a PR, a successful required Python quality check and an up-to-date branch, with no configured bypass actors.

The pre-commit hook also demonstrated its intended fail-closed behaviour: it stopped an attempted commit due to one generic API key finding on a payment authentication fixture. The field's actual value was the non-secret, defined domain status `3DS_FRICTIONLESS`. The subsequent commit used a line specific Gitleaks annotation, leaving the hook and generic rule enabled; post-merge history and committed snapshot scans passed.

## Evidence

| Evidence | Result |
| --- | --- |
| [PR #18 — initial coverage improvements](https://github.com/Alexander-Kershaw/MERCATURA/pull/18) | Merged |
| [PR #19 — remaining H4 implementation](https://github.com/Alexander-Kershaw/MERCATURA/pull/19) | Merged 17 December 2026 |
| [Post-merge Python CI](https://github.com/Alexander-Kershaw/MERCATURA/actions/runs/50084457020) | 1,431 passed, two skipped, security, coverage, semantic mutation, static checks and build successful |
| [Post-merge Databricks deployment](https://github.com/Alexander-Kershaw/MERCATURA/actions/runs/50084457113) | Artifact quality checks, identity, deployment, resource verification and governed smoke test successful |
| [Manual Mutation CI on main](https://github.com/Alexander-Kershaw/MERCATURA/actions/runs/50099212189) | 286/296, 96.62%; mutation threshold passed |
| Local evidence retained | Coverage JSON baselines, Mutmut statistics and survivor diffs, semantic mutation JSON and experiment outputs |

## Final Notes

The hardening increment is now considered closed. The coverage of tests still do not completely prove correct assertitions, furthermore mutation testing is scoped to profiling, and the property strategies are not exhastive. Expanding further at this point will likely result in diminishing returns as I want to further develop the platform itself. Eventually, a repertoir of opt-in estate checks, more sopisticated Spark / Delta workloads, adversarial parsing, distributed recovery, concurrency, runtime data quality, performance, and data contract evolution are to be implemented. Moreover, A coverage-guided fuzzer or chaos testing suite has been considered for a later hardening increment to further strengthen testing.

I am now departing from the hardening increment and returning to the catalogue driven logical profiling and data contract development as to not further delay engineering deliverables. The next hardening increment is intended to expand further, after a pipeline has been produced and the infrastructure has matured.

