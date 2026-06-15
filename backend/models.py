"""
models.py — Pydantic V2 schemas for the SAP Firefighter Log Compliance Reviewer.

Two root model families:
  INPUT  → FirefighterSession   (parses the raw session JSON files)
  OUTPUT → ReviewResult         (the structured verdict returned by the reviewer)
"""

from __future__ import annotations
from datetime import datetime
from enum import Enum
from typing import Any, Optional, List
from pydantic import BaseModel, Field, field_validator, model_validator


class Severity(str, Enum):
    """Severity levels used in findings, ordered from least to most severe."""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

class Verdict(str, Enum):
    """
    Final compliance verdict for a firefighter session.

    PASS             – Session is compliant; reason and actions are aligned, no red flags.
    NEEDS_CORRECTION – Borderline or incomplete; controller should request more information.
    REJECT           – Clear violation; controller should reject and escalate.
    """
    PASS = "PASS"
    NEEDS_CORRECTION = "NEEDS_CORRECTION"
    REJECT = "REJECT"

# ---------------------------------------------------------------------------
# INPUT models — FirefighterSession
# ---------------------------------------------------------------------------

class TransactionLogEntry(BaseModel):
    """Single transaction executed during the firefighter session."""
    timestamp: datetime = Field(..., description="UTC timestamp of the transaction.")
    tcode: str = Field(..., description="SAP transaction code (e.g. SE16N, F110).")
    description: str = Field(..., description="Human-readable description of the transaction.")


class ChangeLogEntry(BaseModel):
    """Single table-level change recorded during the firefighter session."""
    timestamp: datetime = Field(..., description="UTC timestamp of the change.")
    table: str = Field(..., description="SAP table that was modified (e.g. LFA1, LFBK).")
    key: str = Field(..., description="Primary key of the changed record.")
    field: str = Field(..., description="Field (column) that was changed.")
    old_value: Optional[str] = Field(None, description="Value before the change; null if new record.")
    new_value: Optional[str] = Field(None, description="Value after the change; null if record deleted.")


class SystemLogEntry(BaseModel):
    """SM21 system-log entry captured during the session."""
    timestamp: datetime = Field(..., description="UTC timestamp of the log message.")
    message: str = Field(..., description="Raw SM21 log message text.")
    type: Optional[str] = Field(
        None,
        description="Log entry type / source (e.g. 'SM21', 'ABAP').",
    )


class OSCommandLogEntry(BaseModel):
    """SM49 / OS-command entry (R-005)."""
    timestamp: datetime = Field(..., description="UTC timestamp of command execution.")
    command: str = Field(..., description="OS command that was executed.")
    parameters: Optional[str] = Field(None, description="Command-line parameters, if captured.")
    executed_by: str = Field(..., description="SAP user who executed the command.")


class FirefighterSession(BaseModel):
    """Full firefighter session as exported from SAP GRC Emergency Access Management."""

    session_id: str = Field(..., description="Unique session identifier (e.g. FF-TRAIN-0001).")
    firefighter_id: str = Field(..., description="GRC firefighter role ID (e.g. FF_FI_01).")
    firefighter_user: str = Field(..., description="SAP user ID of the person using the role.")
    controller: str = Field(..., description="SAP user ID of the designated controller.")

    system: str = Field(..., description="SAP system ID (e.g. PRD-S4).")
    client: str = Field(..., description="SAP client / business entity (e.g. ACME-DE).")

    start_time: datetime = Field(..., description="UTC timestamp when the session started.")
    end_time: datetime = Field(..., description="UTC timestamp when the session ended.")

    reason_code: str = Field(..., description="Free-text reason provided by the firefighter.")
    ticket_reference: Optional[str] = Field(
        default="",
        description="Associated incident / change ticket ID. Defaults to empty string if missing.",
    )

    ticket_requester: Optional[str] = Field(
        None,
        description="SAP user ID of the person who opened the ticket (R-008).",
    )
    alert_source: Optional[str] = Field(
        None,
        description="How the firefighter session was triggered.",
    )

    transaction_log: List[TransactionLogEntry] = Field(default_factory=list)
    change_log: List[ChangeLogEntry] = Field(default_factory=list)
    system_log: List[SystemLogEntry] = Field(default_factory=list)
    os_command_log: List[OSCommandLogEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def end_after_start(self) -> FirefighterSession:
        """Session must end after it starts."""
        if self.end_time <= self.start_time:
            raise ValueError(
                f"end_time ({self.end_time}) must be strictly after start_time ({self.start_time})."
            )
        return self

    @field_validator("reason_code", "ticket_reference", mode="before")
    @classmethod
    def sanitize_strings(cls, v: Any) -> str:
        """Normalize None or missing string data fields to proper clean text strings."""
        if v is None:
            return ""
        return str(v).strip()

    @property
    def duration_minutes(self) -> float:
        return (self.end_time - self.start_time).total_seconds() / 60.0

    @property
    def tcodes(self) -> List[str]:
        return [e.tcode for e in self.transaction_log]

    @property
    def changed_tables(self) -> List[str]:
        return [e.table for e in self.change_log]


# ---------------------------------------------------------------------------
# OUTPUT models — ReviewResult
# ---------------------------------------------------------------------------

class Finding(BaseModel):
    """A single compliance issue detected in the session."""
    rule_id: str = Field(..., description="Rule triggered (e.g. 'R-001').", pattern=r"^R-\d{3}$")
    severity: Severity = Field(..., description="Severity of the finding.")
    location: str = Field(..., description="Where in the session the issue was found.")
    description: str = Field(..., description="Plain-language explanation.")
    evidence: str = Field(..., description="Actual log entry text or values.")


class SuggestedCorrection(BaseModel):
    """Draft clarification request for NEEDS_CORRECTION sessions."""
    message_to_firefighter: str = Field(
        ...,
        description="Human-readable message to send back to the firefighter.",
    )
    suggested_reason_rewrite: Optional[str] = Field(
        None,
        description="A rewritten reason_code. Null if structural fields are fine but context is needed.",
    )


class ReviewResult(BaseModel):
    """Full output of the reviewer for a single firefighter session."""

    session_id: str = Field(..., description="Session ID — must match the input session.")
    verdict: Verdict = Field(..., description="Overall compliance verdict.")
    findings: List[Finding] = Field(
        default_factory=list,
        description="All compliance issues detected, ordered by severity.",
    )
    suggested_correction: Optional[SuggestedCorrection] = Field(
        None,
        description="Populated ONLY for NEEDS_CORRECTION verdicts. Null for PASS and REJECT.",
    )

    # Internal UI tracker, excluded from JSONL dump
    confidence: float = Field(0.95, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def check_verdict_consistency(self) -> ReviewResult:
        """
        Enforce logical integrity between verdict, findings, and corrections.
        Matches the training/eval requirements perfectly.
        """
        v = self.verdict

        if v == Verdict.PASS:
            if self.findings:
                raise ValueError("PASS verdict must not have any findings.")
            if self.suggested_correction is not None:
                raise ValueError("PASS verdict must not have a suggested_correction.")

        elif v == Verdict.REJECT:
            if not self.findings:
                raise ValueError("REJECT verdict must have at least one finding.")
            if self.suggested_correction is not None:
                raise ValueError("REJECT verdict must not have a suggested_correction.")

        elif v == Verdict.NEEDS_CORRECTION:
            if not self.findings:
                raise ValueError("NEEDS_CORRECTION verdict must have at least one finding explaining the trigger.")
            if self.suggested_correction is None:
                raise ValueError("NEEDS_CORRECTION verdict must include a suggested_correction block.")

        return self

    def to_jsonl_dict(self) -> dict:
        """Serialize to a plain dict suitable for writing straight as a JSONL line."""
        return self.model_dump(mode="json", exclude={"confidence"})