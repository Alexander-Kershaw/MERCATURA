# Functional Dependency Policies and Evidence Guide

## Purpose

By this point the source discovery implementation measures a multitude of things as part of the profiling process such as: the presence of fields, statistical characteristics, logical type interpretation, candidate key discovery and referential coverage. The next logical step to further enrich the profiling such that it lends to future automated data contract construction and data ontology layers, is introducing functional dependency profiling. 

Functional dependency evidence serves to ask a different sort of question regarding incoming source data, that being: does the knowlege of one attribute set determine another attribute in the observed population?

A functional dependency is at its core a directional statement $X → Y$. For every pair of eligibel rows $r$ and $s$, the equality of the determinant tuples $r[X]$ and $s[X]$ implies a corresponding equality of their dependent values $r[Y]$ and $s[Y]$. Two rows the with same $X$ and a different $Y$ are known as a counterexample, meaning there is no corresponding equality between the determinant tuples and their dependent values, thus providing evidence of no functional dependency between them. Repeating a completely identical $(X, Y)$ tuple is not a counterexample.

A functional dependency observed in a finite source data snapshot is not automatically being considered a database constraint, a future data guarantee, evidence of an underlying causal relationship, or an assertion of semantics. Ultimately, the data ontology implementation will retain these distinctions.

This increment as a whole serves to establish the evidence contract only, rather than make any formal assertions regarding the profiled data. The increment does nopt measure any rows, discovery dependencies automatically, approve proposed database constraints, or make any alterations to the canonical source estate. The exact measurement engine is intended to be creating in the immediate next increment.

## An Example

Consider the following example set of values:

| Order ID | Customer ID |
| --- | --- |
| A | C1 |
| A | C1 |
| A | C2 |
| B | C3 |
| B | C3 |
| B | C3 |
| C | C4 |

For the directional relationship `order_id` → `customer_id`:

- Eligible rows: 7.
- Distinct determinant tuples: 3 (orders A, B and C).
- Repeated determinant groups: 2 (A and B).
- Distinct combined tuples (determinant plus dependent): 4.
- Violating determinant groups: 1 (A has two distinct dependents).
- Violating rows: 3 (every row in group A).
- Nonviolating groups: 2; nonviolating rows: 4.

The violating-group rate is $1/3$ and the violating-row rate is $3/7$. Neither is the minimum proportion of rows to remove or repair. We could make the example satisfy the dependency by removing just the C2 row, but we do not know whether C1 or C2 is correct. 

A comparison with uniqueness is useful: duplicate order IDs prevent `order_id` from being a key, but repeated identical customer values do not prevent the functional dependency. Conversely, if the determinant is unique, every possible supported dependent satisfies the functional dependency on that snapshot. That is a logically correct but potentially uninformative observation.

## Requests and Policy

`FunctionalDependencyRequest` specifies:

- The catalogue-qualified dataset name.
- A nonempty determinant tuple of one to three top-level column names.
- Exactly one dependent column, distinct from every determinant column.

The determinant is a set semantically; its field names must be in canonical sorted order and cannot repeat. The dependent is directional. Trivial dependencies such as `(order_id, line_number)` → `order_id` are outside the explicit assessment scope because they hold by definition, without measuring data.

The profile records the versioned policies `mercatura-functional-dependency-v1`, `strict-declared-string-integer-v1` and `missing-null-type-priority-v1`. Reusing the key policy vocabulary enables comparable exact identity semantics.

For the future functional dependency measurement engine, only explicitly declared string and integer domains (including nullable versions of otherwise supported type declarations) will participate. Boolean values will not be counted as integers, strings will not be normalised, stripped, or converted to integers. Decimals, dates, timestamps, mixed unions, undeclared and unsupported fields are outside this initial scope, but nonetheless will be addressed.

## Joint Eligibility and Evidence

Eligibility is evalulated jointly over all determinant components and dependent values. Every source row velongs to exactly one category, in this following priority order:

1. `MISSING:` at least one requested field is absent.
2. `NULL:` no requested field is missing; at least one is null.
3. `PHYSICAL_MISMATCH:` no field is missing or null; at least one has an incompatible physical kind.
4. `ELIGIBLE:` all requested values are present, non-null and of their expected physical kinds.

This is the policy attached to complete cases. For the null case, a null does not equal an ordinary value, and excluded values cannot effectively supply proof of functional dependency satisfaction or provide a basis for counterexamples under this policy. This classification will be implemented formall when the functional dependency counting engine is implemented at a later increment, for now, this current implementation focuses on the enforcement of the reconciled aggregate contract.

The source population $N$ is the sum of the four mutually exclusive counts: the distinct determinant counts, combined tuple counts, repeated groups, and violating groups are all computed over the same eligibel population.

### Status Precedence

| Status | Meaning |
| --- | --- |
| EMPTY_POPULATION | Source snapshot contains no rows. |
| VIOLATED | At least one eligible determinant group contains multiple distinct dependents; any ineligible rows do not erase the counterexample. |
| NO_ELIGIBLE_ROWS | The source is nonempty but no rows support this assessment. |
| INCOMPLETE | Eligible rows contain no counterexample, but some source rows were excluded. |
| OBSERVED_HOLDS | All rows are eligible and no determinant has multiple distinct dependents. |

The derived property `holds_on_eligible_rows` is None for zero eligible rows; otherwise it reports whether the observed eligible population contains a counterexample. `vacuous_on_eligible_rows` is also None for zero eligible rows, True when every eligible determinant occurs exactly once, and False when at least one determinant occurs more than once.

Vacuity here specifically means lack of repeated determinant support. Even a nonvacuous dependency remains snapshot evidence, not a universal business rule.

## Mathematical Invariants

Let $n$ be eligible rows, $g$ be distinct determinants, $d$ be repeated determinant groups, $p$ be distinct combined tuples, $v$ be violating determinant groups, and $r$ be the number of rows in the violating groups.

The mathematical invarients that must hold are the following:

- $0 ≤ g ≤ p ≤ n; g = 0$ exactly when $n = 0$.
- 0 ≤ d ≤ min(g, n − g) ; $d = 0$ exactly when $n − g = 0$.
- 0 ≤ v ≤ min(d, p − g); $v = 0$ exactly when $p − g = 0$.
- 0 ≤ r ≤ n; r = 0 exactly when $v = 0$.
- $r ≥ v + (p − g)$: every distinct combined tuple in a violating group must occur on a row.
- $n − r ≥ (g − v) + (d − v)$: nonviolating groups each require one row, plus a further row for each repeated nonviolating group.
- If $d − v = 0$, then $n − r = g − v$: without repeated nonviolating groups, that partition has exactly one row per group.

The combination of these constraints serve to rule out impossible evidence such as: two different dependent values in a determinant group containing only one row. Metrics such a rates and group/row complements are derived from validated counts.




