# Exact Decimal Interpretation and Mergeable Profiling

## Objectives

This increment implements the decimal policy uncovered after the initial experimentation into the logical profiling layer which exposed that conversion policies were fundamental for data to be discovered and profiled, traversing from raw JSONL, to Python and Pydantic basemodels, to statistical querying in DuckDB. This guide serves to provide appropriate context for the following:

- Understanding the representation of finite decimals and why binary floating point or fixed scale type casting is inappropriate for exact data discovery.

- Deriving a complete dataset fixed point capacity bound without need for rounding.

- Distinguishing between interpretation failures from operational resource exhaustion.

- Understanding the algebra associated with mergeable summaries and the verification properties that make distributed data profiling possible.

The implementation being discussed os a pure interpreter and aggregation component that is independent from an analytics engine. At this stage, resolving the logical profiling with the rest of the profiling catalogue, source scanning, temporal field interpretation, and target schema approval remain future increments.

## Representation Preservation

The source representation of a data field is intentionally being preserved before any logical interpretations are conducted. Consider a JSONL string type in the source estate data such as `12.345`, this can be a perfectly valid decimal even though a particular fixed point column would round it. The preceding DuckDB experiment made this distinction visible, especially when `1E-7` became zero at scale two.

To interpret decimals, a new `interpret_decimal` function was implemented, that accepts an already decoded, present, and non-null JSON value. If initially checks the physical type as defined in the declared source profile. Then, the v1 decimal policy expects a string; a JSON number, boolean, list, or an object is a mismatch, not a decimal. This policy expectation serves to stop decimal values from mistakenly being converted to text. None is a caller error since nulls must be accounted for by presence profiling, rather than an logical interpretation failure.

To accomplish this task, a full string ASCII grammer is used to seperate valid decimal syntax from malformed text configurations. It allows optional signs, decimal points, and scientific notations; and it rejects whitespace, unicode digets, grouping separators, underscores, and locale specific forms, rather than attempting to normalise them. Recognised ASCII ninfinite spellings (`NaN`, `sNaN`, `Inf`, `Infinity`, including signs and case variants and optional NaN payload digets) as considered invalid values instead of invalid syntax.

Only after logical validation does the code construct a Python Decimal type directly from the original JSON string. This conversion does not perform any context-dependent decimal arithmatic, normalise the representation or pass through a float type.

## Decimal Mathematics

A finite Decimal is defined to consist of a sign, a tuple of coefficient digets and an integer exponent. The represented value is:

$x = (-1)^{\text{sign}} \times \text{coefficient} \times 10^{\text{exponent}}$

Let $d$ be the number of coefficient digets. For a nonzero values, the number of integer digits required is:

$I = max(0, d + exponent)$

For zero, $I$ is zero regardless of the exponent. The representation scale is:

$S = max(0, -exponent)$

The scale is taken from the Decimals actual exponent after interpreting scientific notation. It is not just the count of visible characters after the decimal point in the input string.

See the following examples:

| Value | Coefficient digits | Exponent | Integer digits | Scale |
|---|---:|---:|---:|---:|
| 12.30 | 4 | -2 | 2 | 2 |
| 0.001 | 1 | -3 | 0 | 3 |
| 1.2E+3 | 2 | 2 | 4 | 0 |
| -0.00 | 1 | -2 | 0 | 2 |
| 0E+20 | 1 | 20 | 0 | 0 |
| 1E-7 | 1 | -7 | 0 | 7 |

The `decimal_dimensions` helper function derives both dimensions from the Decimal tuple without constructing a potentially enormous fixed point string. Zeros and handled seperately and nonfinite Decimals are rejected.

A most predominant fixed point shape uses the maxima across all accepted values:

$$I_{\max} = \max(I_1, \dots, I_n)$$
$$S_{\max} = \max(S_1, \dots, S_n)$$
$$\text{required\_precision} = \max(1, I_{\max} + S_{\max})$$

For `999.1` and `0.001`, this gives `DECIMAL(6,3)`. The largest individual precision is only 4; it is not sufficient for the combined population.

A mathematical check is to multiply every exact values by 10 raised by $S_{max}$. The resulting scaled coefficient must be an integer whose absolute values is strictly below 10 raised to the required decimal precision. The tests that have been implemented use Python Fraction as an independent rational arithmetic test oricale to estahlish this key relationship without rounding.

## Reproducing the DuckDB Experiment

Running the profiling experiment on the eleven taxt values produces the following:

| Metric | Expected evidence |
|---|---:|
| Non-null observations | 11 |
| Valid finite decimals | 7 |
| Physical mismatches | 0 |
| Invalid syntax | 2 |
| Invalid values | 2 |
| Unsupported precision | 0 |
| Maximum integer digits | 17 |
| Maximum scale | 7 |
| Required precision | 24 |

The original finte decimal with the 17 integer digits is a valid decimal despite failing the tested DuckDB cast. The value `1E-7` is preserved and contributes scale seven. Therefore `DECIMAL(24,7)` is the candidate observed capacity bound.

## Execution Budgets

An exact parser can face adversarious or an unintentionally enourmous input. To make the logical interpretation computationally cheaper, the implementation bounds text length to 4,096 characters, and the absolute explititly written exponent to 1,000,000. The exponent guard strips is sign and any redundant leading zeros, and compares digit lengths and lexical order. I am not converting an exponent with many thousands of digits to an integer or an expanded scientific notation. A value such as `1e1000000` is still cheap to inspect as a Decimal tuple, and reports 1,000,001 integer digits, and no million digit output string is contructed/

Oversized strings fail before parsing commences. A syntactically finite string with an exponent exceeding the execution guard also fails. The `DecimalResourceLimitError` aborts profiling explicitly, this abortion is not reported as invalid syntax, an invalid value, or target incompatibility. No partial successful evidence is returned either.

## Aggregation and Partition Algebra

`profile_decimal_values` consumes any iterable of present non-null values. It maintains only the accepted count, three failure counters and the two dimension maxima. The internal mutable accumulator avoids allocating a Pydantic evidence model per observation. It emits a validated immutable
DecimalLogicalEvidence once, at the end.

Memory for aggregate state does not grow with row count, apart from the size of the integer counters
per-value transient work is bounded by the input budget. Each observation is visited once. The public function does not load an entire iterable into a list.

Every partition can be represented by the same summary. Define a merge:

```python
merge(A, B):
    counts = A.counts + B.counts     # componentwise
    I_max  = max(A.I_max, B.I_max)
    S_max  = max(A.S_max, B.S_max)
```

An empty or fully rejected partition has no decimal shape. It contributes no valid dimension maxima but does contribute its rejection counts, if any.

Addition and maximum are both associative and commutative. Empty evidence is the identity element. The summary is therefore a monoid:

$$
\operatorname{merge}(\operatorname{merge}(A, B), C) = \operatorname{merge}(A, \operatorname{merge}(B, C))
$$
$$
\operatorname{merge}(A, B) = \operatorname{merge}(B, A)
$$
$$
\operatorname{merge}(A, \text{empty}) = A
$$


Important: merge is not idempotent. Combining the same partition twice duplicates its counts. It cannot identify duplicate records, overlapping partitions, different fields or mixed snapshots from aggregates alone. The caller must establish disjointness, common policy, field identity and snapshot provenance. The later engine must enforce these conditions before publishing a dataset profile; associativity alone does not guarantee exactly-once processing.

## Verification

Regression tests cover the original experiment, grammar and Unicode rejection, nonfinite values, physical mismatches, signed zero, no-value populations, scale-vs-width, resource boundaries, exact conversion under a deliberately hostile Decimal context, and merge behavior. Seeded generated cases independently check rational exactness, shape capacity and partition laws. Property-based tests extend this with three Hypothesis properties:

1. Exact value and representation scale for generated coefficient/exponent combinations, compared against a Fraction oracle.
2. Common fixed-point capacity sufficient for every accepted generated value.
3. Associativity, commutativity, identity, order-independence and count reconciliation for mixed valid and invalid populations. This is not simply random testing for crashes. Each generated input is
checked against a correctness property, and Hypothesis can shrink a failing case to a smaller counterexample.

In the isolated preparation environment, all 18 decimal regression tests (including seeded generation) and the 28 earlier logical schema tests passed.

The next increment applies the same outcome discipline to dates, timestamps and controlled vocabularies, including timezone ambiguity, calendar validity, fractional precision and strict typed membership.

