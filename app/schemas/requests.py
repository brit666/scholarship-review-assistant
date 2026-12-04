"""Request models: strict (unknown fields rejected), length-bounded (section 13 INPUT)."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Email = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")]
Password = Annotated[str, StringConstraints(min_length=12, max_length=256)]
Score = StrictInt | Annotated[float, Field(strict=True, allow_inf_nan=False)]
Money = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginIn(Strict):
    email: Email
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    tenant_id: uuid.UUID | None = None


class RegisterIn(Strict):
    email: Email
    password: Password


class UserIn(Strict):
    email: Email
    password: Password
    role: Literal["admin", "committee", "reviewer", "applicant"]


class ScholarshipIn(Strict):
    name: ShortText
    rule_version: ShortText
    budget: Money
    rules: dict[str, Any]
    rubric: dict[str, Any]
    mask_fields: list[ShortText] = Field(default_factory=list, max_length=50)


class ApplicationIn(Strict):
    scholarship_id: uuid.UUID
    evidence: dict[str, Any]
    requested_amount: Money


class EligibilityCheckIn(Strict):
    application_id: uuid.UUID
    rule_version: ShortText


class AwardPlanIn(Strict):
    scholarship_id: uuid.UUID
    reviewed_scores_snapshot: uuid.UUID


class DecisionIn(Strict):
    resource_id: uuid.UUID
    expected_version: int = Field(ge=1)
    decision: Literal["approve", "reject"]
    reason: Text


class ApproveIn(Strict):
    expected_version: int = Field(ge=1)


class ConflictIn(Strict):
    reviewer_id: uuid.UUID
    application_id: uuid.UUID | None = None
    applicant_ref: ShortText | None = None
    reason: Text


class ScoresIn(Strict):
    scores: dict[ShortText, Score]


class AppealIn(Strict):
    expected_version: int = Field(ge=1)
    evidence: dict[str, Any]


class ConfirmExtractionIn(Strict):
    expected_version: int = Field(ge=1)
    values: dict[Annotated[str, StringConstraints(max_length=40)], Annotated[str, StringConstraints(max_length=64)] | Score]
