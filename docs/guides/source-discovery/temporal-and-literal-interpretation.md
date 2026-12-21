# Temporal and Literal Interpretation Guide

## Objectives

This increment proceeds the decimal interpretation implementation, as exposed in the DuckDB experiment, temporal fields and literals warrant their own interpretation logic. Therefore, similar to the decimal interpretation increment, date, datetime, and literal policies are defined. This completes the pure logical interpretation components of the logical profiling aspect of source discovery. Next, this logical interpretation elements will be integrated into the catalogue driven execution engine in the next increment.

The core learning in this segment was:

- Distinguishing between a date, local civil time, numeric UTC offsets and instant.
- Recognizing where permissive parsing unintentionally discards information or injects data assumptions that were absent in the source data.
- Understanding representation precision and type sensitive membership.
- Extending the mergiable evidence pattern from decimal, to temporal and literal data domains.

## Dates: Representation VS Calendar Validity

An important distinction is to be made, an ISO-stype string is not necessarily a valid calendar date. Specifically, calendar and ISO date differ predominantly in whether they group days into uneven months or strict 7 day weeks. The date interpreter chacks the full ASCII lexical form `YYYY-MM-DD` before invoking the Grregorian calendar implementation. The supported range is years `0001-9999`, including the proleptic Gregorian calendar (the Gregorian calendar that elimates calendar shifts, simpler for software and database, and standardised ISO 8601 dates using a single unambiguous `YYYY-MM-DD`). A Gregorian leap year is divisible by four, except century years that must also be divisible by 400. This 400 year cycle contains a total of 97 leap years, which exposed an important independent test oracle for the data interpreter.

See below the table describing the reasoning between interpretation outputs, the related data input:

| Input | Outcome | Reason |
|---|---|---|
| 2024-02-29 | Valid | Gregorian leap day |
| 2026-02-29 | Invalid value | Impossible calendar day |
| 2026-2-1 | Invalid syntax | Noncanonical representation |
| 20260201 | Invalid syntax | Not the selected extended format |
| 2026-01-01T12:30:00 | Invalid syntax | Not a date-only representation |
| infinity | Invalid syntax | Database sentinel, not a v1 date |
| JSON integer 20260201 | Physical mismatch | Not a string |

This logic preserves the distinction between the lexical contract and the calendar semantics. This is the basis of the formalised data interpretation policy which is owned by Mercatura itself, since DuckDB was quite willing to convert certain noncanonical inputs, some restrictiveness in the Mercatura data interpretation policy is warranted for better control and faithful source data preservation.

## Temporal Semantics: On Local Time

A local civil timestamp contains a date and a clock reading, such as `2026-01-01T12:30:00` as an example. This in isolation does not identify a unique instant time on a global timeline, and just attaching a global temporal convension such as UTC would add information not present at the source, hence harming the faithfullness of the source representation that I want to preserve into the Bronze lakehouse layer.

A numeric UTC offset describes the temporal displacement of local time from UTC:

```txt
UTC time = local time - UTC offset
```

For example, the local time `2026-01-01T12:30:00+05:30` corresponds to `2026-01-01T07:00:00Z`.

The interpreter retains the local clock components and the declared UTC offset rather then immediately normalizing datetime to UTC. An offset aware observation can be related to an instant time when its range is representable, but a naive observation cannot be assigned an instant time without additional information.

A fixed numeric offset is also not a named IANA time zone. It provides no daylight saving or historical offset rules for other date. Eventually, later requirements inevitably involve local times in named timezones, so ambiguous and nonexistent civil times require explict policies to handle these cases. Understand that nothing in this specific increment makes inferences on geograpical timezones, daylight saving, or the intent of the source data producer.

Even the local timestamps around the bounds of years 0001 and 9999 are parsed as local values with offsets. A subsequent conversion to a bounded UTC can potentially overflow at the edges of these temporal bounds. Therefore, target conversion must have to ability to check its own temporal range.

## Strict Timestamp Interpretation and Precision 

The grammar defined in v1 of the policy is an intentionally restrictive extended representation:

```python
YYYY-MM-DDTHH:MM:SS[.fraction][Z|+HH:MM|-HH:MM]
```

Note that a complete timestamp is required, the offset is optional, the decimal fraction when present, contains ASCII digits. The acceptable clock ranges are hours `00-23`, with minutes and secounds bounded as `00-59`. Unknown offset marker `-00:00` is rejected under the v1 policy to avoid it being treated as a known zero offset. Z and `+00:00` are accepted under the policy.

Finally, the number of fractional digits is checked against the supported six-digit precision. More than six fractional digits is reported as an unsupported precision only when the rest of the value is valid. This ordering is intended to make the failure catagories seperate and reproducible.

See the table brlow showing examples of input datetime and their corresponding outcome output under the implemented v1 policy:

| Input | Outcome |
|---|---|
| 2026-01-01T12:30:00 | Valid, naive |
| 2026-01-01T12:30:00Z | Valid, offset-aware |
| 2026-01-01T12:30:00+05:30 | Valid, offset-aware |
| 2026-01-01T12:30:00.123456789Z | Unsupported precision |
| 2026-02-30T12:30:00.123456789Z | Invalid value |
| 2026-01-01T12:30:00+00:60 | Invalid value |
| 2026-01-01T12:30:00-00:00 | Invalid value |
| 2026-01-01 12:30:00 | Invalid syntax |

Fractional precision refers to the representation in addition to numeric magnitude. The strings `.1` and `.1000000` encode the same fractional seconds but possess different scales. The interpreter returns an `InterpretedTimestamp` with the datetime and exact number of written fractional digits, where trailing zeros contribute to the observed maximum fractional digits.

The evidence retains aggregate maximum precision as opposed to the original source text. For instance, Z and `+00:00` map to the same numerical offset. The raw source date remains the ultimate authority for reproducing the original spelling.

A date or timestamp string exceeding 4,096 characters raises a `TemporalResourceLimitError` which is the operational budged aligned with the existing decimal interpreter. This is not a logical failure category, it instead refors to the abortion of the profiling process explicitly, rather than publishing an incomplete success result.

## Controlled Vocabulary and Type Identity

Literal declarations establish a finite set of admissable non-null values and define acceptable vocabulary. For a vocabulary of strings such as `OPEN` and `CLOSED`, matching should not quietly change case or remove any whitespace. A literal field may also contain integer and boolean declarations.

A Python issue that was encountered was that True compares equal to 1, and False compares equal to 0. Sets and dictionary keys can consequently collapse values of different types. Therefore using a set membership test against a set of untyped values would be incorrect for hetrogeneous JSON data.

The `LiteralInterpreter` stores typed keys:

```python
key(value) = (type(value), value)
```

With this implementation, the admissiable values True, and the admissable value 1, therefore have different keys, creating the needed distinction.

Consider the declared vocabulary `(True, 0, "1")`, see the table below describing the outcome of observed values considering that vocabulary:

| Observed value | Outcome |
|---|---|
| true | Valid |
| 0 | Valid |
| "1" | Valid |
| false | Invalid value (boolean type admitted, false not admitted) |
| 1 | Invalid value (integer type admitted, 1 not admitted) |
| 1.0 | Physical mismatch (floating-point type not admitted) |
| [] | Physical mismatch |
| {} | Physical mismatch |

This distinguishes an incompatible physical type from a correctly typed values outside the vocabulary. Null values still remain under the responsibility of the presence layer. None passed to the interpreter raises a caller error, just as in the decimal profiling implementation.

The interpreter validate its vocabulary once through the immutable `LiteralLogicalEvidence` contract, and builds to type lookup set. This avoids the repeated validation of the declaration or needing to allocate a Pydanic model for each observation. The evidence preserves the declared order, and merging partitions requires the exact same ordered and typed vocabulary.

## Aggregation as a Summary

A shared `LogicalOutcomeCounter` accumulates the five disjoint outcome categories and produces the existing validated `LogicalCounts` model. 

Date evidence is just the count vector. Timestamp evidence also requires: the accepted naive or offset aware counts whose sum equals the valid count, and the maximum written fractional digits, or None when no accepted values exist.

The previous DuckDB experiment becomes the following expected evidence under the v1 policy:

| Evidence | Date experiment | Timestamp experiment |
|---|---:|---:|
| Non-null observations | 9 | 5 |
| Valid | 2 | 3 |
| Invalid syntax | 5 | 0 |
| Invalid value | 2 | 1 |
| Unsupported precision | 0 | 1 |
| Offset-aware | Not applicable | 2 |
| Naive | Not applicable | 1 |
| Max accepted fractional digits | Not applicable | 0 |

## Verification

28 regression tests cover the original inputs, the 400 year Gregorial leap cycle, strict grammar and unicode handling, UTC offset boundaries and unknown offsets, failure precedence, written precision, typed membership, null preconditions, incompatible partition vocabularies, generated calendar / offset and membership examples, and partition merging.

Five Hypothesis properties also exercise the following:

- Canonical Gregorian data round tripping and impossible days
- Exact timestamp components and fraction precision under generated offsets
- Date and timestamp partition merge laws
- Typed literal membership against an independet test oracle and merge laws
- Arbitrary bounded strings stwing within the temporal outcome protocol

All 28 of these tests and the 46 previous logical schema nad decimal regression tests have passed.

