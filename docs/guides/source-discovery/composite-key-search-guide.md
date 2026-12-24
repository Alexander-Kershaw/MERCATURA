# Composite Key Search and Minimality Guide

## Revisiting Singoleton Measurements

Running a singleton measurement experiment on 3 core datasets (orders, order itmes, and payment attempts) 868,305 rows were scanned in total taking 22.042 seconds. No physical mismatches were recorded for any of the 24 assessed fields, and 25 fields were explicitly skipped.

| Dataset | Rows | Assessed | Observed unique | Seconds |
| --- | ---: | ---: | --- | ---: |
| oms.orders | 221,000 | 7 | order_id, order_number | 4.118 |
| oms.order_items | 406,468 | 8 | order_item_id | 6.776 |
| payments.payment_attempts | 240,837 | 9 | payment_id, payment_reference, processor_reference | 11.148 |

The observed unique fields in the observed unique column of the above table represent 6 observed singleton key candidates. These are not yet approved business keys. Order identifiers repeat in order lines and payment attempts, which is understandable since thats consistent with the grain of those tables. Order items have 221,000 distinct order IDs and 185,468 duplicate excess rows. Payment attempts also have 221,000 distinct order IDs and 19,837 duplicate excess rows. Equal disctinct counts do not prove set inclusion or equality across datasets, that will be investigated later to discover inclusion and equality of the actual values.

## Composite keys, Superkeys and Minimality 

A single column key is just one way to identify a row. However, a tuple of fields can also be unique, representing a composite key. For example:

| Order ID | Line number |
| --- | --- |
| O1 | 1 |
| O1 | 2 |
| O2 | 1 |
| O2 | 2 |

Neither column alone is unique, however the ordered tuple `(order_id, line_number)` is unique. In the key search, column sets have a canonical lexicographical order for deterministic evidence, as the standard was of expressing composite key candidates. 

A nonempty complete column set is observed as unique when its eligible tuple count and distinct tuple count both equal the number of rows. Any superset of a complete unique set is either defined as nonminimal (if its complete) or not an observed key (if its incomplete). A minimal observed key is an observed unique set with no proper observed unique subset.

The key search implementation search examines supported declared string and integer singleton fields and combinations up to a width of 2 or width 3 explicitly. It does not certify uniqueness across future delivieries however, or search unsupported domains, wider sets, or nested fields.

## Combinatorial Search and Pruning

For $k$ supported fields and a width limit of $w$, the search scope is the sum of the binomial coefficients $C(k,i) for i-1,...,w$. For instance, seven, eight, and nine supported fields gives 28, 36, and 45 possible column sets at width 2 respectively.

The sets are enumerated in increasing width and lexicographic order. This means that every strict subset lies earlier in the traversal. Four pruning rules apply to the composite sets, in deterministic priority order:

| Reason | Proof |
| --- | --- |
| EMPTY_POPULATION | An empty snapshot cannot demonstrate an observed key. |
| INCOMPLETE_SINGLETON | Any row ineligible for a component cannot be eligible for the tuple. Therefore the combination cannot identify all rows. |
| UNIQUE_PROPER_SUBSET | A proper subset already identifies all rows. Therefore the combination cannot be minimal. |
| CARDINALITY_UPPER_BOUND | The number of possible tuples cannot exceed the product of the distinct counts of the component fields. If that product is smaller than N, no exact tuple grouping can attain uniqueness. |

This pruning methodology serves to reduce the magnitude of a key scan, reducing the duration of the key profiling workflow by avoiding the complete scan of potentially massive source data table which can be unecessary.

The search is specialised for the identification of minimal complete keys, and avoids physically grouping incomplete composites. As a result, it cannot actually report the join null/missingness or exact cardinality of sets that were pruned.

## Engineering the Key Search

`profile_candidate_keys` composes the singleton profiled that was completed in the last increment, with the new key search logic. It uses a canonical plan from the catalogue. The strict parser measures each surviving composite using the decoded original strings and integers. Component checks reject booleans, numeric strings when an integer is expected, and non-integer JSON numbers. 

The grouping algorithm retains the same unseen/singleton/repeated state from the previous increment. It independently verifies each scans consumed byte digest, size, and row count against the singleton snapshot and catalogue. 

One source scan per surviving composite deliberately reduces peak retained group state. The method can be expensive: with m measured composites, it performs m additional full JSONL scans. This is a correctness-first reference implementation, not a production scalability guarantee. It reuses the D.2 distinct-entry and charged key-object byte limits per composite, charging the tuple and each component; accounting is conservative and is not total process RSS. Exhaustion aborts without a successful result. Future work can explore grouping batches, column projection, dictionary encoding, or a validated spill-capable backend after benchmarking.

The policy's assessment limit (256 default) bounds physically measured sets, including singletons. A separate fixed 4,096-set bound limits the entire manifest, including pruned sets. Scope or assessment exhaustion raises an exception rather than silently truncating the search.

## Evidence Contract and Correctness 

The provided tests cover empty populations, incomplete and duplicate evidence, minimal triples, unique-subset pruning, cardinality bounds, manifest tampering, resource limits, source integrity and real DuckDB composition. The property based test compares returned minimal keys against an independently exhaustive enumeration of all column sets in a small population.  The 15 tests all passed with 2,229 exact comparisons against the exhaustive oracle (1,029 enumerated small populations/widths and 1,200 seeded randomized cases).

