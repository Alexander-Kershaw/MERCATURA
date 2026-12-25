# Functional Dependency Measurement Guide

## Purpose

The previous increment involved the establishment of a validated, and snapshot-bound evidence contract for directional functional dependencies. In this increment, I build on top of this by introducing exact functional dependency measurements. Specifically, the implementation measures one explicitly requested nontrivial functional dependency against the original JSONL in the verified catalogue.

A functional dependency $X → Y$ holds on an elibigle population when any two rows with equivalent tuples $X$ have equal dependent values $Y$. The determinant can repeat, and this repetition is not a violation of the functional dependency. One determinant group with two distinct dependent values provides a counterexample for a proposed functional dependency.

Note that I am not infering a declared contrain or semantic truth from this evidence. Automated functionial dependence planning, pruning, and complete estate scans are deferred to later increments.

## Resolution Driven by Catalogue and Joint Eligibility

The entry point:

```python
from mercatura.profiling.dependency_engine import profile_functional_dependency
from mercatura.profiling.dependency_schema import FunctionalDependencyRequest

request = FunctionalDependencyRequest(
    qualified_name="oms.order_items",
    determinant_columns=("product_id",),
    dependent_column="sku",
)

result = profile_functional_dependency(
    catalogue,
    estate_directory=estate,
    request=request,
)
```

The engine resolves every requested column using the catalogue's declared schema and the exact supported domain resolver already implemented for key discovery. The determinant may contain up to three canonically ordered distinct fields; the dependent is one other field. Domains are declared strings or integers (including nullable declarations that resolve to exactly one of those kinds). Unsupported or undeclared columns in explicit requests are rejected.

Each row is classified once using the previous increments priority:
1. `MISSING`: a requested field is absent.
2. `NULL`: otherwise, a requested value is null.
3. `PHYSICAL_MISMATCH`: otherwise, a requested value has an incompatible physical kind.
4. `ELIGIBLE`: otherwise, all values are present and well typed.

The last component is the dependent; the preceding components form the determinant tuple. JSON numbers with fractional or exponent syntax are not integer-kind values merely because their numeric magnitude is integral. Boolean is never accepted as an integer. String equality is exact, including case, whitespace and empty strings. A compound determinant does not concatenate values or use a lossy hash; Python's dictionary compares the typed tuple keys for exact equality even if hash values collide.

The joint population is particularly significant as a standalone key assessment of the determinants is not sufficient to determine the repeated group support when the dependent is potentially sometimes null or invalid.

## Exact Aggregation

The scanner maintains one dictionary entry for each distinct eligible determinant. The value is a small mutable group state:

- First dependent value.
- Total number of eligible rows with this determinant.
- A set of further distinct dependent values, allocated only if a conflict occurs.

For a new determinant, create a group with one row and the observed dependent. For an existing determinant, increment its row frequency. If the new dependent matches the first value or an already retained conflicting value, it does not increase the distinct combined count. Otherwise add it to the set.

This avoids allocating one set for every determinant in the common consistent or unique case. It retains exact dependent values internally only for measuring equality, and returns aggregate evidence rather than exposing identifiers.

At the end, the number of groups is the distinct determinant count; count groups with more than one row to obtain repeated determinant support. Sum each group's number of distinct dependent values to obtain the distinct combined tuple count. A group with more than one distinct dependent is a violating group. All of that group's rows, including those seen before the first contradiction, contribute to violating-row count.

Example:

| Determinant | Dependent | Frequency |
| --- | --- | ---: |
| A | X | 100 |
| A | Y | 1 |
| B | X | 3 |

The resulting evidence: 104 eligible rows, 2 distinct determinants, 2 repeated determinant groups, 3 distinct combined tuples, 1 violating group, 101 violating rows. It is not 1 violating row. The data does not tell us that $X$ is authoritative or that $Y$ is necessarily wrong.

## Verification 

Tests cover exact counts, directional and composite requests, strict type identity, joint eligibility precedence, statuses and vacuity, absent declared fields, rejected unsupported domains, snapshot binding, all rows in violating groups including late conflicts, distinct-entry and byte-budget boundaries, record limits, tampered content, malformed records, forged marginal metadata and privacy of aggregate outputs.

An independent small-data oracle checks each eligible determinant against every eligible row.

All fourteen engine tests plus thirteen preceding evidence-schema tests passed

