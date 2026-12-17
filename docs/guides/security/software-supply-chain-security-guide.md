# Software Supply-chain Security and Workload Identity

## Security Basis

Predominantly, a data platform has a plethora of different dependencies and identities which interact in complex manners. For instance, Python libraries, and their transistive dependencies, package builders, CI actions, command line tools, deployment artifacts, cloud identities, and runtime compute, are all associated dependencies and identities that compromise the platform. A compromise anywhere in the elaborate chain of dependencies and identities can impact the platform even if the actual code implementation is sound.

To logically deconstruct the threats that exist, a threat model can be leveraged. Threat modelling enquires about what must be protected, who may modify or execute processes, where the trust boundaries exist, and what is projected to happen if one of these security sensitive components are compromised. For this project, as part of the first hardening endeavour, critical assets were identified. These critial assets include source intengrity, credentials, cloud permissions, and the wheel running against the data.

```mermaid
---
config:
  theme: base
  themeVariables:
    darkMode: true
    background: '#060d18'
    lineColor: '#38bdf8'
    primaryTextColor: '#e0f2fe'
---
flowchart TD
    subgraph Stage1 [Source & Security Controls]
        direction TB
        G[Dependabot proposals]:::source --> A[Source and dependency lock]:::source
        H[Secret scanning and push protection]:::source --> A
    end

    subgraph Stage2 [CI & Build Pipeline]
        direction TB
        B[Mandatory CI security and quality gates]:::build --> C[Unprivileged build runner]:::build
        C --> D[Versioned wheel and digest]:::build
    end

    subgraph Stage3 [Deployment & Runtime]
        direction TB
        E[OIDC-enabled deployment runner]:::deploy --> F[Databricks governed runtime]:::deploy
    end

    %% Cross-Stage Connections
    A --> B
    D --> E

    %% Cool Oceanic Node Classes
    classDef source fill:#0f172a,stroke:#6366f1,stroke-width:2px,color:#e0e7ff
    classDef build fill:#082f49,stroke:#0284c7,stroke-width:2px,color:#e0f2fe
    classDef deploy fill:#042f2e,stroke:#14b8a6,stroke-width:2px,color:#ccfbf1

    %% Cool Oceanic Subgraph Containers
    style Stage1 fill:#090d1e,stroke:#4f46e5,stroke-width:1.5px,stroke-dasharray: 4 4,color:#a5b4fc
    style Stage2 fill:#051b2c,stroke:#0369a1,stroke-width:1.5px,stroke-dasharray: 4 4,color:#7dd3fc
    style Stage3 fill:#031c1b,stroke:#0d9488,stroke-width:1.5px,stroke-dasharray: 4 4,color:#5eead4
```

## Dependency Graphs and Vulnerability Evidence

A dependency graph is a directed graph whose nodes represent packages and whose edges represent dependency relationships. Direct dependencies are declared in the project, where transitive dependencies are brought in by other packages. The lockfile resolves this graph to concrete versions and distributions.

Mercatura uses `uv lock --check` to test lockfile consistency, `uv sync --locked` to install without silently resolving a different lock, and `uv audit --locked` to compare locked dependencies against known advisory data. A successful audit is time dependent: a package considered safe today may acquire a published advisory tomorrow. Scheduling the audit addresses that changing knowledge without requiring a source change.

The CycloneDX SBOM describes the resolved Python component inventory and its dependency relationships. It helps answer impact questions when a vulnerability is disclosed. It is not itself a vulnerability scanner or a complete inventory of the operating system, Python build environment, Terraform providers or Databricks runtime.

## Immutable References and Controlled Evolution

A Git tag such as `v7.0.1` can be moved. A full commit SHA selects a specific commit. Pinning an Action to a SHA reduces the possibility of unexpected upstream changes, but it neither certifies the code nor automatically pins binaries the Action downloads.

For example, the Databricks setup action was already pinned to a commit whose bundled `VERSION` file contained `1.21.0`. I explicitly supplied the same version to remove ambiguity. The Gitleaks installation goes further by checking its release archive against a recorded SHA-256 digest.

Dependabot solves the maintenance side of pinning by proposing updates through pull requests. This separates discovery from approval. The correct response to an update is to inspect its release notes, risk and test results, not to assume that every newer version is automatically safer or compatible.

## Secrets Detection and Git History

Secrets are generally very important identifiers and authentication material, such as ClientIDs and tenant IDs in Azure, identify and application and directory. Client secrets, private keys, and access tokens are used to enable accessibility to parts of the platform. Infrastructure identifiers can still be sensitive information too.

Gitleaks was used to address secret detection. It combines patterns, context, and entropy heuristics. Empirical character entropy is

\(H(X)=-\sum_i p_i\log_2 p_i,\)

where $p_i$ is the observed relative frequency of symbol $i$. High entropy can indicate a randomly generated credential, but hashes and legitimate identifiers can also look random. A scanner's rules have false positives and false negatives.

A clean current snapshot is insufficient as a credential removed by a later commit may remain in reachable history. The CI scans both the exported snapshot and history reachable from HEAD; the initial local audit covered locally reachable refs. Neither scan establishes that forks, deleted refs, external copies or cloud logs are clean. The staged-file hook provides early feedback, while required CI and native push protection serve different enforcement roles.

## Federated Identities and Least Privilege

The Entra application registration defines an application; the service principal is its tenant specific security identity. Federation allows GitHub to present a signed OIDC identity token to Entra rather than store a long lived client secret. Entra validates issuer, audience and subject before issuing an access token.

An environment based subject establishes the trusted GitHub environment. It does not automatically prove that the workflow originated from main. The environment branch restriction and job condition address that separate concern.

Authentication establishes identity while authorisation determines capabilities. Azure RBAC, workspace entitlements and Unity Catalog grants are distinct systems. A service principal with no visible Azure RBAC assignments can still access governed Databricks resources. Mercatura's CI identity is non-administrative and belongs to the data engineering and users groups which has only limited permissions to complete the jobs its required to do and nothing more, adherning to least privilege accesss principals.

## Job Isolation and Artifact Integrity 

OIDC permission applies to the entire GitHib Actions job. Seperate runners were used to establish a trust boundary, where one runner handles verification and packaging execution without the OIDC permission, then another runner receives that package and deploys it with the OIDC permission.

The build job packages a clean committed snapshot with a unique version such as `0.1.0+ci.49850025475.1`. It passes the exact artifact ID and expected wheel digest as job outputs. The deployment runner independently hashes the downloaded bytes and compares the result with the expected digest.

\(h_b=\operatorname{SHA256}(W_b),\quad h_d=\operatorname{SHA256}(W_d)\)

\(\text{integrity check passes if }h_b=h_d.\)

For two distinct inputs modelled under an ideal 256-bit hash, the probability of a particular accidental digest match is approximately $2^{-256}$. The avalanche effect means a small input change tends to change many output bits. The tampering experiment demonstrates practical rejection of a modified wheel.

This verifies integrity relative to a trusted expected digest, not origin authenticity. A malicious builder could change both the artifact and its digest. Independent attestations and trusted build provenance would address a different threat.