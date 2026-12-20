from enum import Enum
from typing import Any, Optional, TypedDict

from pydantic import BaseModel, Field, field_validator


class RootCause(str, Enum):
    GSTIN_TYPO = "gstin_typo"
    INVOICE_FORMAT = "invoice_format"
    ROUNDING = "rounding"
    TAX_SPLIT = "tax_split"
    SUPPLIER_NOT_FILED = "supplier_not_filed"
    PERIOD_MISMATCH = "period_mismatch"
    DUPLICATE = "duplicate"
    UNKNOWN = "unknown"


class CitedPassage(BaseModel):
    source: str
    section: str
    excerpt: str
    score: float = 0.0
    url: Optional[str] = None


class Diagnosis(BaseModel):
    root_cause: RootCause
    confidence: float = Field(ge=0.0, le=1.0)
    explanation: str
    recommended_action: str
    citations: list[str] = Field(default_factory=list)

    @field_validator("citations", mode="before")
    @classmethod
    def _coerce_citations(cls, value: Any) -> Any:
        if value is None:
            return []
        if not isinstance(value, list):
            return value
        normalized: list[str] = []
        for item in value:
            if isinstance(item, dict):
                text = str(item.get("section") or item.get("source") or item.get("title") or item).strip()
            else:
                text = str(item).strip()
            if text:
                normalized.append(text)
        return normalized


class EmailDraft(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1)


class DiscrepancyGraphState(TypedDict, total=False):
    discrepancy_id: int
    tenant_id: int
    evidence: dict[str, Any]
    diagnosis: Optional[Diagnosis]
    cited_passages: list[dict[str, Any]]
    email_draft: Optional[str]
    email_draft_structured: Optional[dict[str, str]]
    decision: Optional[dict[str, Any]]
    tool_calls: list[dict[str, Any]]
    step_count: int
    max_steps: int
    tokens: int
    model: str
    used_fallback: bool
    needs_email: bool


class ChatGraphState(TypedDict, total=False):
    tenant_id: int
    period: str
    question: str
    mode: str  # client_sop | gst_rules
    history: list[dict[str, str]]
    tool_calls: list[dict[str, Any]]
    citations: list[dict[str, Any]]
    answer: str
    suggested_questions: list[str]
    referenced_discrepancy_ids: list[int]
