# Exact Single-Column Key Profiling Guide

## Objectives

To measure the exact uniqueness of declared string and integer fields in a verified source data snapshot. To demonstrate how hash grouping, missingness, physical type enforcement, bounded execution, and independent evidence reconciliation work together to effectively profile for keys. 

The increment before this, established the result contracts for key profiling, in this increment now generates the results from the source records.

The output is still being considered observation evidence rather than the explicit selection of primary keys, the actual decision policy and logic will be handled later as I want it to consider more than just uniqueness, but also to consider a wider context of business. 

## Relations

To illustrate the significance of relations, consider ten payment attempts made against orders. The same order may appear more than once since multiple attempts on one order can be made, since payment attempts can fail and be retried. A payment attempt ID field might identify every row uniquely, while an order ID identifies the parent order. Both of these fields can have the same physical type, but can have different cardinalities and semantics.

With this in mide, consider an eligible field, and let:

- $N$ be the number of source records
- $M$ be the number of missing records for the field
- $L$ be the number of records with explicit JSON null declarations
- $P$ be the number with a present and non-null value of the wrong physical type
- $E$ be the number with present and non-null value of the expected physical type
- $D$ be the number of distinct eligible values
- $G$ be the number of distinct eligible values occuring at least twice

Then:

$$
\begin{aligned}
N &= M + L + P + E \\
\text{duplicate excess} &= E - D \\
\text{duplicate rows} &= E - D + G \\
\text{singleton groups} &= D - G
\end{aligned}
$$

A complete and non-empty population is observed as unique given that $E = D = N$. The distinctness ($D/E$) alone would be insufficient. For instance, four unique values and 6 missing rows still may yield a distinctness rate of $100$% among eligible values, but the field is incomplete due to the missing rows. 

Example: the population `["a", "a", "a", "b", null, missing, 42]` for a declared string has $N=7, M=1, L=1, P=1, E=4, D=2$ and $G=1$. The excess is 2, and the number of rows participating in duplicates is 3. The status is `DUPLICATE`. Missingness is still recorded.

## A Catalogue Driven Plan

`plan_single_column_keys(dataset, policy=...)` traverses the union of declared and observed field names, in canonical name order.

| Declaration | Decision |
| --- | --- |
| str or int | Assess |
| str or None; int or None | Assess the single non-null domain |
| str or int | Unsupported declaration |
| Literal, float, decimal, date, datetime, bool, nested structures | Unsupported declaration in key policy v1 |
| Observed but undeclared field | Undeclared |
| Declared string/integer never observed | Assess, with missingness evidence |


## Scanner Behaviour

The scanner calls the strict discovery JSON decoder as opposed to using SQL casts or any schema inference. The parser then preserves integer values as Python arbitrary precision integers within the decoders accepted input limits. The parser also parses fractional and exponential JSON number as Decimal types, rejecting nonstandard numeric constants and duplicate object keys.

For a declared integer:

- JSON 1 is eligible.
- JSON true, 1.0, 1e0, and the string "1" are physically mismatched.
- Large neighbouring integers such as 280 and 280 + 1 remain different.
- JSON 0 and -0 are the same mathematical integer.

For a declared string:

- "A" and "a" remain different.
- "x" and " x" remain different.
- Composed é and its decomposed Unicode spelling remain different.
- Empty strings remain physically eligible; rejecting blank identifiers is a future business/design contract.

## Saturated Multiplicity State

A full frequency map could count occurrences of every distinct value. However, I only need to know the group state of each value: unseen, seen once, or seen at least twice. The eligible row counter is independent.

See code snippet:

```python
previous = groups.get(value)
if previous is None:
    groups[value] = False
elif not previous:
    groups[value] = True
    duplicate_group_count += 1
eligible_count += 1
```

This is the key transition in `_SingleColumnState.observe`. False represents a singleton, True represents a duplicate group. Third and later occurrences increase $E$ but not $G$. At completion, $D$ is `len(groups)`; all remaining counts are derived without full frequency storage.

A dictonary hashes values to locate entries efficiently but uses value equality to resolve any collisions. Two unequal integers with the same hash therefore remain two seperate groups. 

## Operational Limits and Provenance

The reference grouping engine uses a shared per-dataset budget:

- Maximum 2,000,000 distinct entries retained across all column group maps.
- Maximum 128 MiB of charged key-object bytes, using Python's getsizeof for each new retained string or integer. This is implementation-dependent accounting, not total process memory. Dictionary storage, counters, decoder objects, interpreter overhead and allocator behaviour contribute additional RSS.
- Maximum 8 MiB per source JSONL line, including its newline when present.

The profiler reuses the established DuckDB physical-presence backend, then scans original JSONL bytes for exact key grouping. The reported presence.engine remains DuckDB; it is not the key grouping backend. The independent Python pass accumulates SHA-256, byte length, row count, presence and null counts for all fields, and eligibility for measured fields. It reconciles the actual scan with the catalogue and presence snapshot, including the catalogue's observed physical type distributions for the eligible domains. It rejects unexpected fields, invalid records, mismatched provenance and inconsistent evidence.

The scan fingerprint binds the result to bytes actually consumed; verifying a file in a separate read alone would not establish that. It is not a distributed locking or transactional snapshot protocol. The assumption is an immutable delivered estate, and the checks fail closed on detected changes.

## Testing

The included tests exercise the planner, strict physical classification, exact group transitions, digest and count reconciliation, schema mismatches, fail-closed bounds and real DuckDB composition. Hypothesis generates mixed populations containing null, missing, string, integer, bool, Decimal and nested values. A separate Counter-based oracle computes complete frequencies, independently of the saturated grouping algorithm.

Key properties:

1. The grouping result equals the exact-frequency oracle.
2. Reordering records preserves grouping evidence but a reordered source file can have a different SHA-256.
3. Duplicating a population doubles eligible/missing/null/mismatched counts and preserves D. Every previously eligible group becomes a duplicate group; all eligible rows participate in duplicates.
4. Colliding hashes do not merge distinct values.
5. Resource exhaustion does not lead to an apparently successful but incomplete result.

All 17 focused tests passed.
