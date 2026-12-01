from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from mercatura.discovery.observed_schema import JsonKind

"""
========================================================================================================

SCHEMA RECONCILIATION

========================================================================================================

This script involves the comparison of the observed and declared schemas, essentially combining two
distinct discovery systems, and structuring the evidence from both discovery sources.

The underlying method here is:

- Not throwing exceptions for every structural schema discprepency
- Instead, represent discrepencies as structural findings, like a schema discovery audit of sorts

Example format:

    {
      "code": "INCOMPATIBLE_PHYSICAL_TYPE",
      "field_name": "amount",
      "affected_rows": 17,
      "expected_types": ["string"],
      "observed_types": ["number", "string"]
    }

This is more concise and informative that a standard exception warning such as ERROR: Invalid 
Schema,The context and counts of discrepencies is important for profiling and potentially 
diagnosing source system discrepencies for repair.

Furthermore, schema reconciliation payloads like the example is useful, since it can be searched,
aggregated, and visualized, and eventually integrated into automated source onboarding workflows.

========================================================================================================
"""


FindingCode = Literal[
    "MISSING_DECLARED_FIELD",
    "PARTIALLY_MISSING_FIELD",
    "UNDECLARED_FIELD",
    "UNEXPECTED_NULL",
    "INCOMPATIBLE_PHYSICAL_TYPE",
    "NO_NON_NULL_EVIDENCE",
    "EMPTY_DATASET",
]


FindingLevel = Literal[
    "ERROR",
    "INFO",
]


ComparisonStatus = Literal[
    "COMPATIBLE",
    "INCOMPATIBLE",
    "INCONCLUSIVE",
]


class SchemaFinding(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
    )

    code: FindingCode
    field_name: str | None = None
    affected_rows: int = Field(ge=0)
    expected_types: tuple[JsonKind, ...] = ()
    observed_types: tuple[JsonKind, ...] = ()

    @property
    def level(self) -> FindingLevel:
        if self.code in (
            "NO_NON_NULL_EVIDENCE",
            "EMPTY_DATASET",
        ):
            return "INFO"

        return "ERROR"


class DatasetComparison(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
    )

    dataset_name: str
    source_system: str
    row_count: int = Field(ge=0)
    declared_field_count: int = Field(ge=0)
    observed_field_count: int = Field(ge=0)
    findings: tuple[SchemaFinding, ...]

    @property
    def qualified_name(self) -> str:
        return f"{self.source_system}.{self.dataset_name}"

    @property
    def error_count(self) -> int:
        return sum(finding.level == "ERROR" for finding in self.findings)

    @property
    def informational_count(self) -> int:
        return sum(finding.level == "INFO" for finding in self.findings)

    @property
    def status(self) -> ComparisonStatus:
        if self.error_count:
            return "INCOMPATIBLE"

        if self.informational_count:
            return "INCONCLUSIVE"

        return "COMPATIBLE"
