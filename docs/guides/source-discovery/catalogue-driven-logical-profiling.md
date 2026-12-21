# Catalogue-driven Logical Profiling Guide

## Learning objectives

Understand how a declared schema resolver, an independent physical presence measurement and an exact logical scan work together; why snapshot identity must be reconciled with evidence; and how bounded streaming execution retains the mathematical properties of the earlier interpreters.

This increment introduces the public Python entry point
`profile_logical_dataset` in `mercatura.profiling.logical`. It composes the existing discovery and profiling components without changing their persisted schema contracts.

## Composition

The previous three increments defined the contract and implemented four pure interpretation domains spanning literals, Decimal, and temporal domains. Those implementations have no knowledge of source system identities or which fields ought to be interpreted. The engine therefore must decide that from the source catalogue, not infer it from sample values.

```mermaid
flowchart TD
    classDef source fill:#0f172a,stroke:#38bdf8,stroke-width:2px,color:#e0f2fe
    classDef process fill:#1e1b4b,stroke:#818cf8,stroke-width:1.5px,color:#e0e7ff
    classDef stream fill:#164e63,stroke:#22d3ee,stroke-width:1.5px,color:#cffafe
    classDef reconcile fill:#2e1065,stroke:#c084fc,stroke-width:2px,color:#f3e8ff
    classDef output fill:#064e3b,stroke:#34d399,stroke-width:2px,color:#d1fae5

    Cat(["Verified DiscoveryCatalogue"]):::source
    Cat -->|declared schema| Plan["Logical assessment plan"]:::process
    Cat -->|observed schema| DuckDB["Existing DuckDB presence measurement"]:::process

    DuckDB --> Stream["Exact JSONL byte stream + presence evidence"]:::stream
    Plan -.-> Accum["Per-field streaming accumulators"]:::process
    Stream --> Accum

    Accum --> Reconcile["Digest, size, population reconciliation"]:::reconcile
    Reconcile --> Profile(["LogicalProfile"]):::output
```

The existing `profile_dataset` function verifies the source estate identity, source size and SHA-256 before and after querying DuckDB. It measures presence for the union of declared and observed field names, and checks the result against discovery. That function is being reused rather than creating a second presence system that could drift from the first.

The new scan does not use database casts or string projections to interpret values. Instead it uses the exact same strict JSON decoder that discovery uses. The previously internal `_parse_record` helper has been renamed `parse_jsonl_record` to expose that shared boundary. It still rejects duplicate JSON keys, non-standard numeric constants, invalid UTF-8, blank lines and non-object records. It parses JSON fractional numbers with Decimal rather than binary floating point.

This matters for the logical interpretation. A JSON integer, number, boolean and string must remain different physical types. In particular, a numeric JSON token is not a decimal string just because its value looks like one. A literal declaration must preserve true versus 1 and must distinguish "1" from a number.

## Resolving declared logical domains

A `TypeDescriptor` is a recursive representation of a source annotation. Logical profiling v1 recognises four top-level non-null domains:

| Declaration | Assessment |
|---|---|
| Decimal | Decimal evidence |
| date | Date evidence |
| datetime | Timestamp evidence |
| Literal["OPEN", "CLOSED"] | Typed literal evidence |
| Decimal or None | Decimal evidence; null handled by presence |
| Literal["OPEN", None] | Literal evidence for "OPEN" |
| date or datetime | UNSUPPORTED_DECLARATION |
| Decimal or str | UNSUPPORTED_DECLARATION |
| list[Decimal] | NOT_APPLICABLE |
| str, int, float, bool | NOT_APPLICABLE |
| None / Literal[None] | NOT_APPLICABLE |
| Observed-only field | UNDECLARED |

The resolver recursively flattens union descriptors, removes explicit null-only members and accepts a single remaining non-null domain. It does not guess which member of a genuinely multi-domain union an observation belongs to. It also does not recursively profile nested arrays or dictionaries. Unsupported declarations remain visible rather than being presented as successfully assessed. Empty literal/union descriptors are unsupported and malformed non-null literal vocabularies are rejected by the existing strict evidence validation.

A supported declared field absent from the entire dataset still receives empty measured evidence. This is different from an unassessed field: the engine knows how to interpret it, but there were no non-null observations. Logical accepted rate is undefined when the non-null denominator is zero.

## One pass, bounded aggregate state

The Python scan reads the source binary stream one record at a time. Each record is decoded once, and every observed top-level field is routed to its own state:

```mermaid
flowchart TD
    classDef input fill:#0f172a,stroke:#38bdf8,stroke-width:2px,color:#e0f2fe
    classDef count fill:#1e1b4b,stroke:#818cf8,stroke-width:1.5px,color:#e0e7ff
    classDef observe fill:#064e3b,stroke:#34d399,stroke-width:2px,color:#d1fae5
    classDef skip fill:#451a03,stroke:#fbbf24,stroke-width:1.5px,color:#fef3c7

    Rec(["Record is present"]):::input --> Present["Increment present_count"]:::count
    Rec -->|explicit null| NullCnt["Increment null_count"]:::count
    Rec -->|non-null and supported| Obs["observe(value)"]:::observe
    Rec -->|non-null and skipped| Skip["Retain presence only"]:::skip
```

Each field has independent aggregate state. The decimal and timestamp accumulators from the earlier increments are now publicly named `DecimalAccumulator` and `TimestampAccumulator`, enabling the engine to reuse the same streaming logic. Date and literal adapters compose the existing interpretation functions and shared `LogicalOutcomeCounter`. Literal vocabularies are validated and compiled once, not for every row.

At completion, each state becomes a validated immutable `LogicalFieldProfile` Field order is deterministic (sorted by name). The logical evidence does not retain observed raw values. The declared literal vocabulary s part of metadata and is retained.

The scanner limits each JSONL record to 8 MiB, including the newline if one is present, using a bounded binary readline. Oversized records raise `LogicalScanResourceLimitError`, not a logical data quality outcome. The existing per-value decimal and temporal execution budgets still apply. These are explicit execution limits, rather than target database constraints.

For n records and k total key occurrences, this scan performs $O(k)$ field routing plus byte decoding, hashing and interpretation work. Aggregate state depends on the number of fields, declared vocabularies and counter widths, not on $n$. Transient decoding memory depends on the bounded record and parser representation. This is not a whole pipeline memory bound: discovery and the preceding DuckDB presence pass have their own resource behaviour. The 8 MiB guard applies to only to this logical scan.

## Snapshot integrity and reconciliation

A SHA-256 fingerprint is a content identity, as opposed to an authentication or transactional storage mechanism. The key improvement in this increment is that the logical scan hashes the same bytes it actually consumes, rather than hashing a separate read and assuming subsequent bytes are unchanged. A concurrent update that changes the consumed stream cannot be mistaken for a verified snapshot unless the consumed bytes still match the expected digest.

Before processing observations, the engine checks that presence field coverage, total rows and individual present/null counts agree with the catalogue. During the scan it independently tracks row count, byte count, digest, field presence and explicit nulls. It refuses a field absent from the expected name set.

Only after the entire stream has been read does it reconcile:

- Actual consumed SHA-256 equals the catalogue and presence digest.
- Actual consumed bytes equal the discovered file size.
- Actual decoded row count equals the presence row count.
- Every actual present and null count equals that field's presence evidence.
- Every measured logical outcome population equals the non-null count through the existing LogicalProfile validator.

If any check fails, no successful profile is returned.

This is substantially stronger than checking row count alone. For example, changing `12.345` to `92.345` leaves the row count, file size, field names and physical types unchanged. But, the actual byte digest still differs.

## Example of actual evidence

The regression fixture contains a decimal string, a decimal with scientific notation, an explicit null, a missing field, and a JSON number in a declared nullable Decimal field. It yields:

| Metric | Value |
|---|---:|
| Dataset rows | 5 |
| Field present | 4 |
| Field missing | 1 |
| Field null | 1 |
| Non-null logical observations | 3 |
| Accepted exact decimals | 2 |
| Physical mismatches | 1 |
| Maximum integer digits | 2 |
| Maximum scale | 7 |
| Required common precision | 9 |

The amount's accepted rate is 2/3, not 2/5. The completeness rate is 3/5. These metrics describe different populations.

An observed-only field with a slash and tilde in its name is preserved as an `UNDECLARED` assessment, and a declared field that never appears has zero-population measured evidence. The fixture also checks all four logical domains and boolean/integer literal vocabulary identity.

The public entry point can be used with a persisted catalogue:

```python
from pathlib import Path

from mercatura.discovery.catalogue_store import load_catalogue
from mercatura.profiling.logical import profile_logical_dataset

catalogue = load_catalogue(Path("path/to/catalogue.json"))
profile = profile_logical_dataset(
    catalogue,
    estate_directory=Path("path/to/sim_estate"),
    qualified_name="oms.orders",
)
print(profile.model_dump_json(indent=2))
```

## Trade-offs and future scaling

Reusing the existing DuckDB presence engine and a separate strict Python scan is deliberately conservative. It preserves a known physical measurement and makes logical interpretation independent of SQL coercion. It does require more I/O: existing verification hashes and the DuckDB measurement are followed by the logical pass. A single integrated scan or a verified columnar scan could be considered when benchmarks justify it, provided the same provenance and type-preservation invariants remain intact.

The earlier merge laws remain available for distributed execution, but the engine does not yet perform partitioned reads or promise exactly-once processing. A distributed engine needs explicit partition identity, immutable source versions, deterministic plans, failure handling and deduplication at the publication boundary.

## Verification

The implementation adds the logical engine and its regression/integration tests. It also exposes the existing strict JSON decoder and two streaming
accumulators (renaming only, without changing their behaviour). There are no added dependencies or workflow changes.

The tests cover:

- Nested nullable union resolution and explicit unsupported/irrelevant domains.
- All four logical domains, declared-only and observed-only fields.
- Missing, null, rejected and empty populations.
- Strict decoder failures, bounded records and unexpected fields.
- Same-size source tampering and changed input bytes.
- Catalogue-versus-presence and scan-versus-presence reconciliation.
- Generated row permutations: identical aggregate evidence, different content identities.
- Real DuckDB integration, empty snapshots with an explicit policy, and source alteration between the presence and logical passes.

Thirteen resolver/scan regression tests and 74 previous logical
regression tests passed.


