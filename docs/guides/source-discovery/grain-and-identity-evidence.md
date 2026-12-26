# Dataset Grain and Identity Evidence Guide

## Grain as a Semantic Declaration

By definition, the grain of a dataset describes what a singular row represents. The existing source registry already describes the grain for each dataset, for example:

- `oms.orders`: one customer order.
- `oms.order_items`: one line within a customer order.
- `payments.payment_attempts`: one attempted payment transaction.
- `pricing.prices`: one effective price version for an assortment.

A key is used to answer a seperate question, which combination of attributes uniquely identifies a row in the assessed population. A number of distinct key can identify he same row. To reduce the set of keys that identify the row, the concept of the candidate key is introduced, which is minimised. A candidate key is such that removing any component loses row identification ability. So, minimal does not mean the shortest key, it just means the smallest set that can effectively be used to uniquely identify rows.

The previous experiments found `order_item_id`, `(line_number, order_id)` and `(order_id, product_id)` all observed unique in order items. The last may rely on a simulation assumption that a given product occurs at most once in an order; real orders might contain duplicate product lines. A technical ID and a business natural key can coexist. Likewise, city was unique in the 66-row stores snapshot, but it would be unreasonable to enforce one store per city solely on that observation.

## Model

The new module `src/mercatura/profiling/grain.py` has three immutable Pydantic models:

| Model | Purpose |
| --- | --- |
| GrainHypothesis | An explicit proposed identifier tuple and non-empty rationale |
| GrainHypothesisAssessment | Exactly one evidence basis: measured, pruned, or outside scope |
| GrainProfile | The catalogue dataset definition, complete bounded key search and explicit hypotheses |

The profile includes the original `KeySearchProfile` as its underlying evidence so that there is one representation of each measurement inside the model. Its content fingerprint is derived using the existing canonical JSON fingerprinting function. Minimal keys, summary status and hypothesis assessments are derived properties, not additional independent persisted assertions.

The grain profile is still not a formal data contract, as key are not ranked or selected to obtain a preferred identifier for rows. Instead its status is descriptive rather than assertive:
`EMPTY_POPULATION`, `NO_SUPPORTED_COLUMNS`, `NO_OBSERVED_MINIMAL_KEY`, `ONE_OBSERVED_MINIMAL_KEY` or `MULTIPLE_OBSERVED_MINIMAL_KEYS`. The search is complete only in the declared supported domain and configured maximum width.

Example using an existing catalogue and saved width-two key profile:

```python
from mercatura.profiling.grain import GrainHypothesis, interpret_dataset_grain

report = interpret_dataset_grain(
    catalogue,
    qualified_name="oms.order_items",
    key_search=key_profile,
    hypotheses=(
        GrainHypothesis(
            columns=("line_number", "order_id"),
            rationale="Candidate order-scoped line identity",
        ),
    ),
)

print(report.definition.grain)
print([key.column_names for key in report.minimal_keys])
print(report.assessments[0].status)
```

Columns are distinct, sorted, and properly declared. The builder canonicalises hypothesis ordering by key width and column names. Unknown or observed-only fields are rejected. A declared unsupported field is distinguished from an entirely unknown field. No automatic proposal is generated from column names or prose.

## Measurements

The following interpretation is deliberately bounded by the prior search.

| Evidence basis | Interpretation |
| --- | --- |
| Exact KeyEvidence | OBSERVED_UNIQUE, DUPLICATE, INCOMPLETE or EMPTY_POPULATION, with original counts |
| UNIQUE_PROPER_SUBSET | PROVEN_NONMINIMAL_UNIQUE: all components were eligible and a unique proper subset was observed |
| CARDINALITY_UPPER_BOUND | PROVEN_DUPLICATE_BY_BOUND: complete population but maximum possible tuple cardinality is below row count |
| INCOMPLETE_SINGLETON | PROVEN_INCOMPLETE: at least one component prevents complete eligibility; duplicates are not ruled out |
| EMPTY_POPULATION pruning | EMPTY_POPULATION, without measured composite counts |
| Unsupported declaration | UNASSESSED_UNSUPPORTED_DECLARATION |
| Wider than the key-search policy | UNASSESSED_OUTSIDE_SEARCH_WIDTH |

Notice that a unique proper subset is not sufficient by itself to establish full-population uniqueness if another component is nullable or malformed. The previous search checks completeness before unique-subset pruning. This is why a proposed `(order_id, store_id)` is an instructive control: `order_id` may identify an order, but optional `store_id` prevents the combined tuple from being a complete key.

A cardinality bound is a proof of non-uniqueness, not a measured number of duplicate groups. When a set was not physically measured, we preserve the `PrunedKeySet` reason and do not make up counts.

A hypothesis outside the search scope is not evidence against that hypothesis. Neither an empty population nor an unassessed field demonstrates uniqueness.

## Validation

The builder reconciles the grain profile with the catalogue:

- Dataset definition (including the grain text), catalogue ID, simulation ID, source fingerprint and row count.
- Full supported/skipped field scope and expected physical kinds.
- Exact missing/null/present marginals for all profiled fields.
- Exact singleton eligibility against the observed physical type counts.

This rejects stale or incompatible evidence and distinguishes the physical source snapshot from the prose semantic declaration. When loading a persisted `GrainProfile`, call `GrainProfile.model_validate_json(...)` and then `validate_grain_profile(catalogue, report)`. The first validates internal model invariants; the second reconciles the external evidence.

The grain interpreter reads no source JSONL and does not repeat the key measurements. Key cardinalities cannot be independently certified from catalogue marginal counts alone. A content fingerprint identifies the evidence object, not an attestation of its truth or authenticity. The model trusts validated exact key measurements from the earlier execution boundary. Future structural interpretation should combine this evidence with functional dependency and relationship profiles without treating incomplete discovery scopes as contradictions.

