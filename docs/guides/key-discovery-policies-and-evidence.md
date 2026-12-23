# Key Discovery Policies and Evidence Guide

## Objectives

With the establishment of source discovery and a more rich profiling capability, the next increment involved uncovering key relationships that underline future data modelling and connects to the planned ontology and knowledge graph implementations.

For this increment, the core objectives was understanding how key discovery differentiates itself from ordinary field profiling, why empirical measures of uniqueness is not a evidential of formal primary key declaration, and how a versioned evidence contract protects me from future measurement engines publishing mathematically impossible results.

## Grain, Superkeys, and Candidate Keys

Grain is one of the most significant concepts in data modelling and data engineering as a whole. The grain defines what one row represents in a dataset or a relation. For instance, in Mercatura, a singular row of payment attempts represents one attempt, not one order. In that case, a singular order can contain many payment attempts, thus repeating order identifiers. Declaring the order identifier field `order_id` as unique in this dataset would be wrong, and would express the incorrect business semantics.

The are many different kinds of keys considered in this increment, namely superkeys and candidate keys. A superkey identifies at most one row, it is any column that uniquely identifies a row in the table, and a candidate key is a minimal superkey, meaning you can't drop any column from it without losing uniqueness. Every candidate key is a superkey inherently, but not every superkey is a candidate key. To put more concicely, a superkey represents usually many data fields that have uniqueness, a candidate key is the minimised set of fields that can still reliably uniquely identify a row. The candidate key is also the pool from which a primary key can be chosen. In Mercatura, a more stricter empirical policy was introduced, requiring every observed row to possess an eligible, non-null key tuple and at least one observed row. A dataset with no rows supplies no meaningful uniqueness evidence.

For instance, if both `product_id` and `(market, product_id)` are unique across a snapshot, the second is not a minimal key because its subset already identifies every row. Composite minimality is a later discovery decision, the actual business identity, stability of keys, and future uniqueness of keys are yet to be tackled.

## Equality and Eligibility Policy

I key is inherently associated with some form of equality, therefore it is dependent on what equality means. In Python, true is treated as `True == 1`, SQL and some serialisation meachnisms can coerce unlike types. This is dangerous, as such coercions of types can cause false collisions or hide incorrect physical types.

Therefore, version 1 of the policy intentionally restricts eligible components to declared top level strings and integers (including a nullable declaration with one supported non-null domain). The actual values explicitly have to have the expected physical JSON kind value. Strongs are compared exactly, with no case folding, trimming, or normalisation. Integers use exact integer equality, this way booleans, fractional numbers and numeric strings are not considered interchangable with a pure integer. Then, empty string remain strings under this policy, although a future business rule may well disallow them.

Inference over decimals, temporal values, purely literal declarations, mixed domain unions, and nested structures has been deferred since these domains require some additional identity semantics to be reliable. Also note that, a declared type in itself is not a solid claim of business suitability. Future implementation will include a planner, which will use the catalogues declared descriptors to enforce this scope and report ineligible declarations rather then recasting them.

For an assessed tuple, the row classification has explicit precedence:

- Missing: at least one component is completely absent
- Null: no component is completely missing, but at least one is explicitly a null value
- Physical mismatch: all components are present and non-null, but at least one has an incorrect physical kind
- Eligible: all components are present, and all components are non-null and exactly of the expected kind

Note that these are disjoint row catagories. Therefore, a composite row containing both a missing field and a null field is counted just one, as missing. This is to avoid the issue of adding independent column failure counts and unintentionally exceeding the row population. 

The version 1 policy has a default configuration: maximum key width of two, with a permitted range of one to three keys, at most 256 completed assessments per dataset, with a hard configurable maximum assessment count of 4,096. These are just initial design guardrails. 

## The Mathematics of Exact Duplicate Evidence

Let $N$ be the complete row population, $M$ be missing rows, $L$ be null rows, $W$ physical type mismatch rows, and $E$ the eligible rows.

With these variables, consider the following invarient:

$$N = M + L + W + E$$

Now let $D$ represent the count of distinct eligible key tuples, and $G$ be the count groups of tuples occuring at least twice. Each eligible group has a positive integer frequency $f_i$. 

$$
\begin{aligned}
\sum_i f_i &= E \\
0 \le D &\le E \\
D = 0 &\iff E = 0 \\
0 \le G &\le \min(D, E - D) \\
G = 0 &\iff E - D = 0
\end{aligned}
$$

The following three measures follow:

- Duplicate excess = $E - D$, represent rows beyond a single representative per group
- Duplicate rows = $E - D + G$, represent all rows in duplicate groups, including their first representatives
- Singleton groups = $D - G$, represents groups having exactly one row

Consequently, duplicate rows + singleton groups = $E$, the eligible rows. 

These constraints are necessary and sufficient for feasable group multiplicities in an unrestricted and finite poplulation: give each group one row, each duplicate group a second row, then allocate any remaining excess to a duplicate group.

Consider this example with the fields `market` (a string), and `product_id` (an integer):

| Record | Market | Product ID | Classification |
|---|---|---|---|
| 1 | UK | 1 | Eligible |
| 2 | UK | 1 | Eligible — repeated tuple |
| 3 | FR | 1 | Eligible |
| 4 | Absent | 2 | Missing |
| 5 | UK | null | Null |
| 6 | UK | "3" | Physical mismatch |
| 7 | DE | 2 | Eligible |

$N=7, M=1, L=1, W=1, E=4, D=3, G=1$. The duplicate excess is one, but two rows belong to the duplicate group. Eligible rate is $4/7$; distinctness rate is $3/4$. The two ratios answer different questions. A distinctness rate of $100$% among only a subset of eligible rows does not establish a key.

The derived status uses the following priority:

| Status | Meaning |
|---|---|
| `EMPTY_POPULATION` | No rows were observed; no positive uniqueness evidence. |
| `DUPLICATE` | At least one repeated eligible tuple is a decisive counterexample. |
| `INCOMPLETE` | Nonempty snapshot, no duplicate witness, but some rows are ineligible. |
| `OBSERVED_UNIQUE` | Nonempty snapshot, all rows eligible, all tuples distinct. |


## Reusing the Existing Evidence Contracts

The new `mercatura.profiling.key_schema` module contains 5 pydantic models:

| Model | Responsibility |
|---|---|
| `KeyDiscoveryPolicy` | Versioned exact equality, eligibility, bounds and existing physical profiling policy. |
| `KeyColumn` | Field name and expected physical kind. |
| `KeyCounts` | Exact disjoint populations, multiplicity counts and derived evidence metrics. |
| `KeyEvidence` | One nonempty canonical column set and its count evidence. |
| `KeyDiscoveryProfile` | Dataset identity, presence evidence and bounded completed assessments. |

Column names are sorted and cannot repeat. This avoids treating `(market, product_id)` and `(product_id, market)` as separate uniqueness assessments. Later foreign key matching will use an explicit ordered source-to-target mapping, rather than sorting independently on both sides. Assessment ordering is deterministic by width and then names.

The profile composes the existing `DatasetProfile`, preserving catalogue ID, simulation ID, dataset identity, source hash, presence execution policy and row count. It rejects unknown fields, repeated assessments, inconsistent expected kinds, contradictory row populations, policy mismatches and exceeded budgets. Counts are strict nonnegative integers: strings, booleans and floats cannot become counts.

Single field missing and null counts must match its independent presence evidence exactly. Multi-field counts are not added for the sake of it as the same row can be missing multiple fields. For field $j$ let $M_j$ and $L_j$ be its missing and null row sets. The composite $M$ is the size of the union of $M_j$, and $M+L$ the size of the union of $M_j$ ∪ $L_j$. A union's cardinality lies between the largest member set cardinality and the sum of the member cardinalities (also bounded by $N$). The null-only population cannot exceed the sum of individual null counts. The profile validates these bounds without pretending that marginal counts reveal which rows overlap.

The contract validates internal consistency, not the truth of a measurement. It does not open the source or the catalogue and cannot infer overlap, verify the actual bytes, or prove the declared type from a presence profile. The later executor must bind the profile to the actual catalogue, select supported declared fields, measure exact tuple identity, reconcile fingerprints and fail on any input mismatch. No raw key values are included in persisted evidence. An absent assessment means unassessed; this model is not a complete search manifest.

## Verification

A number of test were introduced. The deterministic unit suite covers exact metrics, zero and ineligible populations, strict validation, impossible group counts, canonical column sets, round trips, scope and presence reconciliation. It also enumerates all distinct/group-count possibilities for populations of up to four rows and compares the validator against explicitly enumerated concrete populations.

All 13 unit test methods passed including a small exhaustive feasibility check which was an additional independent exhaustive experiment over 651 concrete two-column populations of up to two rows reconciled and round-tripped.

The Hypothesis property test generates two-column populations with typed values, missing/null overlap, boolean/integer collisions and duplicate tuples, then compares the model to a simple independent grouping reference and rejects a deliberately corrupted count.

The next increment will measure exact single-column uniqueness against the original verified JSONL values.