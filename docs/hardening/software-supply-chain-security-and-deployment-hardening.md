# Hardening Documentation: Software Supply-chain Security and Deployment Hardening

| Increment | Implemented control | Evidence |
|---|---|---|
| 1 | Threat model and inventory of locked Python dependencies | Local inventory and audit outputs with 31 external locked Python packages at inventory baseline |
| 2 | `uv audit --locked`, CycloneDX 1.5 SBOM, security evidence artifact, scheduled Python CI | [PR 5](https://github.com/Alexander-Kershaw/MERCATURA/pull/5), [main CI](https://github.com/Alexander-Kershaw/MERCATURA/actions/runs/49309012638) |
| 3 | Full commit SHA references, aligned uv versions, Dependabot for uv, Actions and Terraform | [PR 6](https://github.com/Alexander-Kershaw/MERCATURA/pull/6), [deployment](https://github.com/Alexander-Kershaw/MERCATURA/actions/runs/49317573233) |
| 4 | Gitleaks 8.30.1 with pinned archive digest, reachable history and snapshot scans, executable local hook | [PR 15](https://github.com/Alexander-Kershaw/MERCATURA/pull/15), [main CI](https://github.com/Alexander-Kershaw/MERCATURA/actions/runs/49328134002) |
| 5 | Separate build and deployment jobs, OIDC isolation, main only environment, prebuilt wheel transfer, explicit CLI version | [PR 16](https://github.com/Alexander-Kershaw/MERCATURA/pull/16), [PR workflow](https://github.com/Alexander-Kershaw/MERCATURA/actions/runs/49845132961), [main deployment](https://github.com/Alexander-Kershaw/MERCATURA/actions/runs/49850025475) |
| 6 | Positive and negative acceptance experiments residual risk record | Evidence below |

The mandatory python quality gates check in the CI still retains its existing identity, and protects the main branch through the repository ruleset. The deployment workflow builds and audits seperately from its privileged job. A PR may build a Python wheel but does not deploy. The Databricks local development retains dynamic wheel versioning, the CI consumes an explicitly prebuilt wheel without dynamic version patching. 

### Acceptance Evidence

A series of experimentations were conducted to verify the acceptable security and deployment behaviours.

| ID | Experiment | Result and evidence |
|---|---|---|
| 1 | Locked dependency audit | Pass; remote CI audit step successful |
| 2 | SBOM generation | Pass; remote CI generation and publication successful; local inventory previously inspected |
| 3 | Snapshot secret scan | Pass; local exit 0 reported; remote step successful |
| 4 | Git history scan | Pass; local exit 0 reported; remote step successful |
| 5 | Isolated synthetic credential rejection | Pass |
| 6 | Immutable Action references | Pass; upstream commit resolution and committed workflow references checked |
| 7 | Dependency update proposals | Pass; Dependabot generated eight update PRs across configured ecosystems |
| 8 | PR deployment isolation | Pass; PR build successful and deploy job skipped |
| 9 | Wheel transfer and digest verification | Pass; remote logs show successful verification before and after deployment |
| 10 | Federated authentication and deployment | Pass; remote authentication, bundle deployment and catalog smoke test succeeded |
| 11 | Modified artifact rejection | Pass; successful local checksum experiment |
| 12 | Vulnerability service unavailability | Pass; nonzero audit result from unavailable local endpoint |
| 13 | Runtime version traceability | Pass; platform smoke test output matched CI wheel version |

Scheduled Python CI completed successfully, including scanner installation, both secret scans, dependency audit, SBOM publication, quality gates and package build.

### Deployment Evidence

- Source commit: `0c39719e738f73368b444ff832a987228965b1d7`
- Workflow run: `49850025475`, attempt 1
- Artifact: `mercatura-wheel-49850025475-1`, ID `17025605172`
- Wheel: `mercatura-0.1.0+ci.49850025475.1-py3-none-any.whl`
- Wheel SHA-256: `44e2a358bc757b11d5bf1e497e8aa3a1f6ac1258117592d65284f54e079fa111`
- GitHub artifact archive SHA-256: `7316875e7fe8d9e290fa39645c6cd4b429bced80c0271709704921625883c268`
- Catalog smoke: remote Databricks run `559502590095314`, SUCCESS.
- Platform smoke: developer-reported status: ok, version: `0.1.0+ci.49850025475.1`, at `2026-12-16T17:32:55.165879+00:00`.

### Identity assessment

The `databricks-dev` environment is restricted to main, the Entra application and federated credentials were inspected, and Azure RBAC enumeration returned no assignments for my Azure subscription.  The service principal `sp-mercatura-github-dev` is not a workspace administrator and belongs to the group`mercatura-dev-data-engineers` and `users`. Catalog access was exercised successfully. External location grant queries returned no rows. The combination of these observations demonstrate decently scoped permissions with adherence to least privilege access, although they are not completely exhastive, further least privilege and separation of responsibilities can be archieved, especially later in this project as complexity and permission requirements expand.

### Operational policy

- Keep required CI checks active. Review dependency update PRs individually, including upstream changes and relevant integration tests and never equate static Terraform validation with deployment compatibility.
- Retain full SHA pins and review pinned binary versions/checksums when updating tooling. The deployment CLI is explicitly 1.21.0 and uv 0.11.32; deployment build backend is constrained to 0.11.32.
- Activate the repository hook with `git config --local core.hooksPath .githooks` after checking for existing hook configuration. Local hooks are convenience controls, not authoritative enforcement.
- Maintain GitHub native secret scanning and push protection. For a suspected real exposure, revoke/rotate first, inspect affected access and logs, then assess historical removal. Do not publish scanner reports or live credentials.
- Inspect failed scheduled audits; distinguish unavailable services from genuine advisory findings. Do not silently bypass a failed gate. Retain non-sensitive evidence beyond artifact expiry where required.

