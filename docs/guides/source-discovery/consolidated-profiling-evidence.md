# Consolidated Profiling Evidence Guide

## Purpose

At this point the actual measurement aspects of the source estate profiling is sufficiently complete. The next natural step was not to further discover any more statistics, but to collect all the individual elements of the profiling implementation increments into a consolidated structure that can be reasoned about. Therefore, this increment focused on delivering the existing observations and evidence to a consumer for global profiling reasoning that would educate data contract construction using automated data contract frameworks. This increment creates a versioned, self contained evidence artifact for automated candidate contract generation.

Note that the approval of contracts is not happening at this stage. Furthermore, just because evidence suggests one thing in a snapshot / catalogue, does not mean that this is static. Data changes, and therefore evolution of schemas and therefore data contract evolution in response, are future considerations.

## Architecture

The consolidated evidence artifact is represented by the existing evidence models contructed over the summation of the increments that make up the full profiling implenentation.

The general architecture is as follows:

```mermaid
%%{init: {'theme': 'dark', 'themeVariables': { 'darkMode': true, 'background': '#0d1117', 'primaryColor': '#1f2937', 'primaryTextColor': '#f3f4f6', 'primaryBorderColor': '#4b5563', 'lineColor': '#6b7280', 'secondaryColor': '#111827', 'tertiaryColor': '#1e293b' }}}%%
flowchart TD
    Root["<b>ProfilingEvidence</b>"]
    ID(["evidence_id<br/><i>(SHA-256 of payload)</i>"])
    Payload["<b>ProfilingEvidencePayload</b>"]

    Version["schema_version / policy_version"]
    Catalogue["<b>DiscoveryCatalogue</b><br/>• definition<br/>• declared schema<br/>• observed schema<br/>• comparison"]
    
    Datasets["<b>datasets</b><br/><i>(one DatasetEvidence per qualified dataset)</i>"]
    Desc["<b>DescriptiveProfile</b><br/><i>(including presence)</i>"]
    Logic["<b>LogicalProfile</b><br/><i>(including presence)</i>"]

    Struct["<b>StructuralProfile</b>"]
    Grain["grain & key search evidence"]
    Rel["relationship discovery results"]
    FD["functional dependency discovery results"]

    Root --> ID
    Root --> Payload

    Payload --> Version
    Payload --> Catalogue
    Payload --> Datasets
    Payload --> Struct

    Datasets --> Desc
    Datasets --> Logic

    Struct --> Grain
    Struct --> Rel
    Struct --> FD

    classDef rootStyle fill:#1e3a8a,stroke:#60a5fa,stroke-width:2px,color:#ffffff;
    classDef containerStyle fill:#1f2937,stroke:#9ca3af,stroke-width:1.5px,color:#f9fafb;
    classDef leafStyle fill:#111827,stroke:#4b5563,stroke-width:1px,color:#d1d5db;
    classDef hashStyle fill:#064e3b,stroke:#34d399,stroke-width:1.5px,color:#ecfdf5;

    class Root,Payload rootStyle;
    class Catalogue,Datasets,Struct containerStyle;
    class Version,Desc,Logic,Grain,Rel,FD leafStyle;
    class ID hashStyle;
```

### Thorough Reconciliation Evidence

Consitency and validity are core for the profiling implementation to be correct. Therefore there are three levels of checks:

1. Local consistency: existing Pydantic models know how to validate their own policies, counts, fields and statistics. For example, a scalar distribution cannot have more distinct values than observations.

2. Cross-evidence consistency: the consolidation must establish that all evidence belongs to the same catalogue, simulation, source-system/dataset, file hash and row population. Every declared or observed field must be represented and carry the exact same present, missing and explicit-null counts. Different presence execution policies (e.g. different thread counts or DuckDB versions) are permissible when these observations agree.

3. Estate consistency: every dataset must occur exactly once in canonical qualified-name order. The existing structural validator rebuilds candidate plans and reconciles key, relationship and functional dependency scope against the catalogue. The envelope then verifies the fingerprint of the complete payload during deserialization.

An incorrect catalogue ID or hash identifies stale evidence, a different set of fields is a scope error, equal row counts alone do not demonstrate identity. Missing evidence is never imputed with zeros. This combination of all these checks and hard consistency rules establishes a foundation of source data preservation during profiling, and trust in the evidence discovery.

## Applicability and Independent Corroboration

The descriptive profile preserves measured and skipped scalar evidence. Afield with observed objets or arrays gets skipped under the current descriptive profiling policy. The numerical policy remains explicitly scoped to declared integer fields with compatible observations. 

The logical validator reuses the interpreters decolaration resolver to check the expected assessment, evidence kind, and typed literal vocabulary. It reconciles physical mismatch counts against observed JSON type counts.

A significant cross check is that for a supported singleton string key with homogeneous observed JSON strings, the exact eligible population, distinct count, and singleton group count must agree with what was uncovered with the scalar frequency analysis.

The grain and structural validation preserves all earlier bounded searches, including the decisions that were pruned or never assessed.

## Evidence Identity

The evidence constructor orders datasets, validates the complete payload, and calculates its SHA-256 fingerprint using the canonical JSON serialiser. The persisted envelope contains the computed identity with the payload. Therefore, when loading it later, the same validation executes, and the recalculated fingerprint must match.

The fingerprint identifies the exact serialised evidence content, including the original catalogue metadata, policies, and execution verions.

## Verification

The implementation includes positive round-trip and order-invariance tests, empty-versus-skipped checks, a mixed physical decimal field, duplicate and missing scope tests, stale hashes and inconsistent field populations, wrong logical scope and vocabulary, incorrect numeric and scalar applicability, string frequency/key contradictions, changed execution metadata and tampered envelope IDs.

All tests passed including 179 compatible tests (16 new tests plus 163 existing regression tests), and a cache-only experiment using a two-dataset synthetic estate reconstructed the exact expected artifact.
