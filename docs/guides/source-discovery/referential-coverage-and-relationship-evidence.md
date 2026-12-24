# Referential Coverage and Relationship Coverage Guide

## Initial Experimental Findings

The previous increment regarded composite key discovery, which was verified with a test suite in conjunction with a verification experiment.

This experiment covered the application of the composite key discovery implementation over 3 datasets:

| Dataset | Search sets | Measured | Pruned | Minimal observed keys | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| oms.orders | 28 | 9 | 19 | 2 | 8.074 |
| oms.order_items | 36 | 19 | 17 | 6 | 42.853 |
| payments.payment_attempts | 45 | 12 | 33 | 4 | 22.262 |
| Total | 109 | 40 | 69 | 12 | 73.189 |

$63.3$% of all the sets were pruned, indicating a very successful scanning optimisation logic. Furthermore, of the 40 measured sets, 24 of them were singleton assessments, and 16 were composites. Six singleton and six composite sets were abserved as being unique and minimal within the configured scan scope. Most significantly, the expected order item `(line_number, order_id)` and payment-attempt `(attempt_number, order_id)` keys were discovered in the snapshot, confirming the functionality of the composite key profiling logic.

The for other minimal order-item pairs contain `order_id`, `assortment_id`, `product_id`, or `sku`. These likely reflect a simulator policty. A real order may allow seperate lines for the same product due to discounts, partial order fulfilment, or configuration. Therefore, I am not automatically enforcing those alternative pairs, since I am treating the simulator like a black box at this point, to reflect how real data engineering initiatives may not have complete information regarding the behaviour of the domain, being in this case, international retail.

The measured complete pair cardinalities also expose functional dependencies at the snapshot level, namely, if $D(X,Y)=D(X)$ on the same complete population, then $X$ determines $Y$ on that population. The order-item evidence suggests that `assortment_id` determines `product_id` and `sku`, and `price_id` determines `product_id` and `sku`. The payment-attempt evidence indicates `order_id` determines currency and `market_code` on the measured snapshot. These are useful future discovery opportunities, not established semantics or approved contracts.

The composite reference engine took approximately 3.32 times longer than the total key discovery processes (singleton and composite key candidate discovery), which can be largely accounted for by the additional source passes. 

## Uniqeness Leading Into Relationships

A candidate foreign key is directional, it references another table. If a child record references a parent identifier, then each eligible child key should also occur in the parent's corresponding domain. Essentially, the relationship between child and parent identifier references should be bidirectional. The two populations however, do not need to have the same cardinality. Several child rows can reference the same singular parent, and parents can also have zero children references.

For a source tuple set $S$ and target tuple set $T$, inclusion is represented as $S$ being a subset of $T$. A nonemptl and complete, and unique target solidifies the evidence that the target could indeed serve as a referenced key. However, just matching values alone does not address the underlying business meaning of the relationship, and an exact observed inclusion is not a declared foreign key constraint.

Take this following example:

- The target has eligible keys $A$, $B$, and $C$, all of which are observed as being unique.
- Source eligible keys are $A, A, B, Z, Z$, One additional source row has a null, and another possesses a missing field.

Five source rows are eligible, but only three match between source and target. The source has 3 distinct eligible keys, of which two match, that being $A$ and $B$. One target tuble $C$ is completely unreferenced in source. The row coverage is $3/5$ or $60$%, the distinct coverate is $2/3$ ($66.7$%). Reporting only one of these measures would end up concealing important evidence.

Moreover, equal distinct counts are insufficient: ${A,B,C}$ and ${X,Y,Z}$ have the same cardinality, but have zero actual overlap.

## The Evidence Model

`RelationshipMapping` identifies the source and target qualified dataset names and 1-3 explicit `ColumnPair` values. Pairs are canonical in source-name order, and the target components retain the aligned positional order. 

`RelationshipSnapshot` records catalogue identity, simulation ID, qualified dataset name, source SHA-256, byte size and row count for each side, Both snapshot must belong to the same catalogue and estate. Nontrivial self-relationships such as `parent_code ->` in the same table are supported, while a trivial identity mapping is rejected.

`RelationshipProfile` retains exact `KeyCounts` for both populations, the resolved component kinds, matched source row counts, and the matched distinct tuple count. Additional relationship profiling metrics are derived from core counts and tuple sets:

- unmatched source rows = eligible source rows - matched source rows
- unmatched distinct tuples = distinct source tuples - matched distinct tuples
- unreferenced target tuples = distinct target tuples - matched distinct tuples

- row coverage = matched source rows / eligible source rows
- distinct coverage = matched distinct tuples / distinct source tuples
- target coverage = matched distinct tuples / distinct target tuples

A zero in any of the denominators produces an undefined metric (None).

The coverage status is `NO_ELIGIBLE_SOURCE`, `UNMATCHED_SOURCE_VALUES` or `FULL_ELIGIBLE_COVERAGE`. Independently, the target's KeyCounts status is `EMPTY_POPULATION`, `DUPLICATE`, `INCOMPLETE` or `OBSERVED_UNIQUE`.

Full eligible coverage is deliberately not equivalent to an approved foreign key. A duplicate target can produce full coverage and undesirable join fanout. Incomplete source rows remain separately recorded, and nullability must eventually be evaluated under the approved contract. A full match with an empty source is not inferred.

Pydantic validates cardinality bounds, provenance consistency, row counts and the matched/unmatched partition. Each duplicate group must belong entirely to the matched partition or entirely to the unmatched partition. If a partition has $E$ eligible rows and $D$ distinct tuples, the number of duplicate groups in it is between 1 (when $E>D$) and $min(D,E-D)$, or zero if $E=D$. Combining the two partition bounds ensures their aggregate duplicate count can reconcile with the source key evidence.

## Exact Measurement

First scan the target. Maintain a dictionary of exact eligible tuples and their saturated multiplicity state. Next scan the source and perform exact target membership tests. Record matched rows for each matching occurrence and matched distinct tuples only on first occurrence. A duplicate target identifier never inflates the matched source row count: this is a semi-join membership question, not an inner join whose result can multiply rows.

A row with multiple defects is classified once: missing takes precedence over explicit null, which takes precedence over physical type mismatch. The eligible tuple exists only when every mapped component is present, non-null and of the exact declared domain. Independent component counters are reconciled against discovery's observed marginals. Unlike minimal-key search, relationship profiling does measure incomplete composite populations because it needs their joint eligibility.

Both input files are read with a record-size bound. The scanner compares consumed bytes' SHA-256, byte size, row counts and mapped-field marginals with the catalogue. A source change or malformed record aborts the operation. The evidence records only aggregate counts and metadata, never raw key samples. It is not a transactional multi-file snapshot protocol; immutable delivery is still an assumption.

The scanner uses one shared distinct-entry and charged key-object byte budget across the retained target and source maps. This prevents the two maps from silently multiplying the configured limit, although object accounting excludes dictionary and interpreter overhead. If a budget is exceeded, no result is returned. Each explicitly mapped relationship incurs a target and source read; estate-wide candidate planning and caching are later decisions.

This increment intentionally does not call the DuckDB presence backend again: it performs strict original-byte scans of both sides, verifies the discovery counts, and independently recomputes exact target uniqueness rather than relying on a prior, potentially stale key result.

## Tests

The included focused tests exercise reversed target column order, joint defect precedence, nullable and empty populations, unequal domains, missing declarations, self-relationships, duplicate targets, corrupted source bytes, malformed records, budgets and invalid evidence. Tests demonstrate equal cardinalities with disjoint sets, and row coverage that differs from distinct coverage.

The property test compares the grouping/membership algorithm against an independent frequency and set-intersection oracle. Reversing either input does not affect counts; duplicating the target population does not change source-match coverage.

All 17 focused JSONL tests passed as did 25,649 differential comparisons with two metamorphic checks each (24,649 enumerated pairs of small populations and 1,000 seeded random cases).


