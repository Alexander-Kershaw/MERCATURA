# Logical Profiling Policies Guide

## Overview and Objectives

Following the initial hardening of security and the testing suite, I put my attention on logical data profiling. So far, I have a declared schema originating from the source estate generator definitions, physical discovery observing the actual source data that was produced, and descriptive profiling for uncovering the statistical properties of said data. Logical profiling intends to augment the source discovery to include observations of parsing validity (how a value in JSON, to python representation, to DuckDB changes), precision, scale, temporal semantics, and vocabulary compliance. The completion of the logical profiling development increment then feeds into establishing data contracts that can be explicitly approvied according to requirements derived from discovery evidence and business policy.

The core objective of this increment was to deeply understand why physical and logical type differ, and why a successful conversion does not establish complete faithfullness to the source representation. Furthermore, it was important to explore how a versioned evidence contract makes the logical interpretation and its limitations visible and auditable.

This increment defines the logical models and their invariants. I did not introduce a parser, alter the source data exports, make extentions to the profiling CLI, or produce data contracts automatically. The later increments will implement the logical interpretations and connect them to the existing discovery catalogue.

---

### Physical to Logical Target Types


Currently, Mercatura discovers declared data types from source model annotations, and observes physical JSON values in aquired source snapshots. The declared and observed types are different and for a number of important reasons. For one, a Decimal type, data, or datetime can arrive as a JSON string type. Therefore, a declared type is evidence of the source data producers intention, and the observed type is the physical representation describing what was actually received discovering types through observing actual emitted source data. 

The logical interpretation intends to test that physical representation against precise semantics. A target schema is another decision which specifies what a particular storage system can safely represent.

For example, a value of `12.345` may be valid as an exact decimal, while being incompatible with a two-decimal monetary column. Rounding to `12.35` before profiling execution would erase a very real data discrepancy that source discovery intends to uncover.

The separation is therefore:

```mermaid
flowchart TD
    classDef input fill:#0f172a,stroke:#38bdf8,stroke-width:2px,color:#e0f2fe
    classDef evidence fill:#1e1b4b,stroke:#818cf8,stroke-width:1.5px,color:#e0e7ff
    classDef proposal fill:#2e1065,stroke:#c084fc,stroke-width:2px,color:#f3e8ff
    classDef approved fill:#064e3b,stroke:#34d399,stroke-width:2px,color:#d1fae5

    A(["Declared schema + observed JSON"]):::input --> B["Presence and physical/descriptive evidence"]:::evidence
    B --> C["Logical interpretation evidence"]:::evidence
    C --> D["Target compatibility and proposed data contract"]:::proposal
    D --> E(["Reviewed/approved contract"]):::approved
```

The logical evidence is an important profiling step, rather than the actual approval decision. A value accepted under to logical parsers policy can still violate a business rule, an important declared constraint, or a target storage capability.

## Initial DuckDB Experiment

Initially, I investigated DuckDB 2.0.1 casting behaviour before starting any proper implementation of the logical profiler, as the behaviour of the DuckDB engine could result in unintentionaly decimal rounding impacting precision, and how date, timestamps and timezone information is handled.

```bash
DECIMAL PARSING EXPERIMENT
--------------------------------------------------------------------------------
'12.30'                   Python: 12.30                   DuckDB: 12.30
'12.345'                  Python: 12.345                  DuckDB: 12.35
'0.001'                   Python: 0.001                   DuckDB: 0.00
'1E-7'                    Python: 1E-7                    DuckDB: 0.00
'1.2E+3'                  Python: 1.2E+3                  DuckDB: 1200.00
'0012.30'                 Python: 12.30                   DuckDB: 12.30
'99999999999999999.99'    Python: 99999999999999999.99    DuckDB: None
'NaN'                     Python: NaN                     DuckDB: None
'Infinity'                Python: Infinity                DuckDB: None
'12.3O'                   Python: None                    DuckDB: None
''                        Python: None                    DuckDB: None

DATE PARSING EXPERIMENT
--------------------------------------------------------------------------------
'2026-02-28'                     2026-02-28
'2026-02-29'                     None
'2024-02-29'                     2024-02-29
'2026-02-30'                     None
'2026-2-1'                       2026-02-01
'20260201'                       None
'2026-01-01T12:30:00'            2026-01-01
'infinity'                       infinity
''                               None

TIMESTAMP PARSING EXPERIMENT
--------------------------------------------------------------------------------
'2026-01-01T12:30:00'                      2026-01-01 12:30:00+00
'2026-01-01T12:30:00Z'                     2026-01-01 12:30:00+00
'2026-01-01T12:30:00+05:30'                2026-01-01 07:00:00+00
'2026-01-01T12:30:00.123456789Z'           2026-01-01 12:30:00.123456+00
'2026-02-30T12:30:00Z'                     None
```

The results of the above experiment demonstrate the importance of considering the logical profiling segment. for example, `12.345` becomes `12,35` when parsing from Python to DuckDB, signifyling that a successful cast does not guarantee the numerical precision or accuracy being preserved.

`1E-7` becomes `0.00` demonstrates that casting evan can destroy information entirely, which was important to address.

Large finite decimals became null, and `2026-2-1` was accepted even if the format was at source, not valid, so DuckDB parsing can be more permissive than what would be intended in the data contract.

Timestamps was accepted as a date, also implying that casting can inconspicuously discard valid temporal information. `infinity` was also accepted as a date, so specific values needed explicit treatment.

For timestamps and timezones, it was found that a timezone native timestamp recieved UTC, meaning that interpretation of timezones by DuckDB can introduce assumptions that were not present at the source data level. Furthermore, a nine fractional second digit became reduced to six with parsing into DuckDB, demonstrating that successful parsing can conceal a loss of temporal precision.

Summing this up into a more cohesive table:

| Input | Observed conversion | Design implication |
|---|---|---|
| `12.345` | `12.35` | Fixed scale can round valid values. |
| `1E-7` | `0.00` | Casting can lose a nonzero value. |
| `99999999999999999.99` | NULL | A finite exact decimal may exceed the tested target width. |
| `NaN`, `Infinity` | NULL | Python Decimal's acceptance is broader than finite-decimal policy. |
| `2026-2-1` | `2026-02-01` | A permissive parser can accept noncanonical dates. |
| `2026-01-01T12:30:00` as DATE | `2026-01-01` | Conversion can discard a time component. |
| `infinity` as DATE | `infinity` | An engine sentinel is not a normal business calendar date. |
| Naive timestamp | UTC offset attached | Conversion can infer a timezone from session configuration. |
| Timestamp with nine fractional digits | Six fractional digits | Conversion can discard precision. |

DuckDB is understandably applying its conversion rules, this is DuckDB behaving exactly as intended, however those rules are insufficient as an independent tost of the exact received data representation.

---

### Versioned Logical Interpretation Policy

`LogicalPolicy` is a dataclass that records the semantics against the produced evidence. The version identifies are fixed enumerations as opposed to unconstrained strings so an unsupported policy can not secretly become active. The existing `ProfilingPolicy` remains the basis of the data presence population.

The version 1 of the logical interpretation policy implements the following policies:

- Decimal: require a JSON string with finite ASCII decimal syntax, accepting optional signs, decimal points, and scientific notation. No whitespace trimming, thousands separators, Unicode digits, underscores, floating-point conversion, or rounding. The grammar is `[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?`, matched against the complete string. Recognized nonfinite decimal tokens are invalid values; other malformed strings are invalid syntax.

- Date: require exactly `YYYY-MM-DD`, using valid Gregorian calendar
  dates in years `0001–9999`. Noncanonical date formats, timestamps and engine sentinels are invalid syntax. Impossible calendar dates are invalid values.

- Datetime: require an extended representation
  `YYYY-MM-DDTHH:MM:SS[.fraction][Z|±HH:MM]`, with optional offset and at most six fractional digits for the v1 implementation. Calendar and clock components must be valid; numeric offsets must have hours 00–23 and minutes 00–59. Do not treat the special unknown-offset spelling. -00:00 as known UTC; v1 rejects it as an invalid value. Distinguish offset-aware and naive values without assigning a timezone to naive input. An otherwise valid timestamp with more than six fractional digits has unsupported precision. For this definition, check lexical form and calendar/clock/offset validity before the precision cutoff.
- Literal: require exact membership of the original non-null JSON scalar in the declared vocabulary, using both type and value. Do not coerce a number or boolean to a string, trim strings, or ignore case. Null belongs to presence evidence, not the non-null literal vocabulary.


The logical profile is quite bounded, and does not support every legal ISO 8601 representation that exists. In particular, six fractional digits is an explicit implementation capability of v1, but is not considered a universal definition of timestamp validity. Naive timestamps can be accepted under the interpretation policy while still requiring a later definite timezone decision to be made. Ultimately, these factors can be revised with a new policy version and a new evidence run.

## Counting Outcomes Unambiguously

For earch measured data field, `LogicalCounts` partitions all present non-null values into mutually exclusive outcomes:

```txt
non_null_count
    = valid_count
    + physical_mismatch_count
    + invalid_syntax_count
    + invalid_value_count
    + unsupported_precision_count
```

A physical mismatch means the observed JSON type is incompatible with the interpretation (for a literal, the scalar type is absent from the declared non-null vocabulary). Invalid syntax means the string fails the lexical grammar. Invalid value means a value is outside the accepted domain despite its recognized form, or a correctly typed literal is not in the vocabulary. Unsupported precision distinguishes an otherwise valid temporal value from one that can be represented by our v1 interpretation without truncation.

Missing fields and explicit null values are not being considered parsing failures as they are already counted by the presence layer. For a dataset with 100 rows, 10 missing values, 5 explicit nulls, 80 valid non-null valies, and 5 non-null failures, the logical acceptance rate is 80/85 as opposed to 80/100. The measure of data completeness and logical acceptance are two different concepts.

The denominator is checked against the nested `DatasetProfile`. Counts are strictly positive integers, a boolean, float or a numeric string cannot be secretly coerced into a count measurement. The acceptance rate is derived and is underfied with `None` when there are no non-null observations. 

## Decimal Shape and Precision

The use of a fixed-point target `DECIMAL(p,s)` provides p number of total digits, of which s are fractional digts.

`DecimalShape` stores tow independent maxima over accepted values: `max_integer_digits` and `max_scale`. The first is the number of base-10 integer digiets needed for the magnitude, excluding sign and leading padding zeros (zero integer digets for values whose absolute magnitude is less than one, including zero). The second is the nonnegative fraction scale derived directly from the exact decimal exponent, including representation of any trailing zeros. Positive decimal exponents contribute zero scale effect.

See example table:

| Value | Integer digits | Scale |
|---|---:|---:|
| `12.30` | 2 | 2 |
| `999.1` | 3 | 1 |
| `0.001` | 0 | 3 |
| `1E-7` | 0 | 7 |
| `1.2E+3` | 4 | 0 |
| `0.00` | 0 | 2 |

The common fixed-point shape uses:

```txt
required_precision = max(1, max_integer_digits + max_scale)
```

For 999.1 and 0.001 together as an example, the maxima are 3 and 3, so the common shape is DECIMAL(6,3). Just taking the largest per-value precision would produce an incorrect result.

For the seven finite decimal strings in the DuckDB experiment, the expected maxima are the 17 integer digets and 7 scale digets, requiring a precision of 24. The observation that the tested DuckDB cast could not store one of those values realy says nothing about the values own logical validity. The required decimal shape is not deliberately capped at any engine (such as DuckDB') maximum precision.

## Temporal and Literal Evidence

`TimestampLogicalEvidence` reconciles offset aware and naive counts with the accepted population. The maximum observed fractional precision is defined only when there is a loast on accepted timestamp present, and it may be zero. It measures the number of fractional digits written, as opposed to whether their numeric value just happens to be zero. No UTC conversion or timezone inference has been implemented inside the logical evidence model.

`LiteralLogicalEvidence` stores the non-null declared vocabulary and its aggregated outcome counts. Note that an ordinary Python equality has a certain quality where `True == 1` evaluates to true. Typed identity such as `(type(value), value)` distinguishes them. The evidence model uses the latter identity for vocabulary uniqueness and strict types for scalar values.

## Dataset-level Invariants

`LogicalFieldProfile` contains either a measured, discriminated evidence variant (decimal, date, datetime, literal), or a skip reason, but never both a evidence varient and a skip reason. Supported data fields with no observations are measured with zero counts, but they are not skipped. An undeclared field, an irrelevant declared type, and an unsupported declaration is to be distinguishable with:

- `UNDECLARED`: no corresponding declaration exists.
- `NOT_APPLICABLE`: a declaration exists but is outside logical profiling's
  current target types.
- `UNSUPPORTED_DECLARATION`: a declaration cannot be interpreted unambiguously by the v1 resolver, such as a complex heterogeneous union of types.

`LogicalProfile` carries the existing presence profile, including its catalogue ID, source digest, and execution metadata. Every presence field must appear exactly once in the logical profile. The measured counts must match the field's non-null count, and the interpretation and presence execution policies must also be in aggreement with eachother. The futur ecatalogue resolver is responsible for ensuring that the selected evidence variant and literal vocabulary match that what is in the declared schema. 

The discriminator (kind) makes variants unambiguous when reconstructing erialized JSON. Keeping the models frozen and rejecting extra properties also helps prevent accidental alteration and silent schema drift.

## Verification and Next Increment

This increment also consisted of a set of unit tests, and introdued no new dependencies.

The new standard-library unittest cases are discoverable by pytest. They exercise valid and malformed outcome counts, strict scalar types, impossible combinations, decimal shape, empty populations, temporal precision, typed vocabulary, serialization, field coverage, provenance-policy mismatch and lookup behavior. All 28 tests passed in a scratch environment against the existing presence model (Python 3.12.16, Pydantic 2.13.4).

The next increment phase will involve the computation of the exact decimal evidence from source values rather than using DuckDB's databast casting conventions for the reasons described in this document. In addition to example tests, use of property based tests for exactness.

