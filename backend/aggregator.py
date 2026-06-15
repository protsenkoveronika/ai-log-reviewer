"""
aggregator.py — Orchestration hub for the SAP Firefighter Log Compliance Reviewer.
Implements the cost-aware hybrid pipeline by routing sessions through deterministic
rules first, then conditionally dispatching to the semantic LLM layer.
"""

import logging
from typing import List, Set, Tuple, Optional
from backend.models import FirefighterSession, ReviewResult, Verdict, SuggestedCorrection, Finding, Severity
from backend.rules import evaluate_deterministic_rules
from backend.llm_reviewer import review_session_semantics

logger = logging.getLogger("firefighter_coe.aggregator")


class ComplianceAggregator:
    """
    Coordinates data flow between pure code checks and LLM evaluation.
    Enforces absolute structural consistency and short-circuit optimization.
    """

    def __init__(self, session: FirefighterSession):
        self.session = session

    def _smart_merge_findings(self, code_findings: List[Finding], llm_findings: List[Finding]) -> List[Finding]:
        """
        Executes an uncorrupted horizontal merge of deterministic and semantic findings.
        Deduplicates records utilizing rule_id as the primary unique asset key.
        """
        final_findings = code_findings.copy()
        existing_rule_ids: Set[str] = {f.rule_id for f in final_findings}

        for llm_finding in llm_findings:
            if llm_finding.rule_id not in existing_rule_ids:
                final_findings.append(llm_finding)

        return final_findings

    def _align_final_compliance_verdict(
            self,
            final_findings: List[Finding],
            llm_verdict: Verdict,
            llm_correction: Optional[SuggestedCorrection]
    ) -> Tuple[Verdict, Optional[SuggestedCorrection]]:
        """
        Enforces corporate SOX constraints on top of the integrated findings footprint.
        Allows the LLM to sustain a PASS for legitimately contextualized medium rules (e.g., R-007, R-006),
        while ensuring critical violations force a REJECT and unpardonable gaps force NEEDS_CORRECTION.
        """
        # Severity.CRITICAL - REJECT.
        if any(f.severity == Severity.CRITICAL for f in final_findings):
            logger.critical(
                f"[AGGREGATOR CORRUPTION GUARD] Intercepted severe alignment mismatch for session {self.session.session_id}! "
                f"Critical framework breaches detected, but LLM suggested raw verdict: {llm_verdict.value}. "
                f"Forcing absolute REJECT and neutralizing suggested correction templates."
            )
            return Verdict.REJECT, None

        final_verdict = llm_verdict
        final_correction = llm_correction

        # List of rules that the LLM has the right to legally excuse with its PASS verdict
        PARDONABLE_RULES = {"R-004", "R-006", "R-007", "R-009"}

        has_unpardonable_rules = any(f.rule_id not in PARDONABLE_RULES for f in final_findings)

        # NEEDS_CORRECTION if there are severe violations
        if final_findings and final_verdict == Verdict.PASS and has_unpardonable_rules:
            logger.warning(
                f"[AGGREGATOR ALIGNMENT] Session {self.session.session_id} has accumulated unpardonable structural findings "
                f"but LLM suggested PASS. Overriding verdict to NEEDS_CORRECTION to preserve SOX integrity."
            )
            final_verdict = Verdict.NEEDS_CORRECTION

            if not final_correction:
                final_correction = SuggestedCorrection(
                    message_to_firefighter=f"Session {self.session.session_id} requires description updates due to pre-detected compliance flags.",
                    suggested_reason_rewrite=f"{self.session.reason_code.strip()}; addressed support ticket requirements."
                )
        # LLM excuse with PASS verdict
        elif final_findings and final_verdict == Verdict.PASS and not has_unpardonable_rules:
            logger.info(
                f"[AGGREGATOR PARDON] LLM successfully validated context for rules {[f.rule_id for f in final_findings]}. Maintaining PASS verdict.")

        return final_verdict, final_correction

    async def run_analysis(self) -> ReviewResult:
        logger.info(f"Starting compliance review pipeline for session: {self.session.session_id}")

        # -------------------------------------------------------------------
        # STAGE 1: Deterministic Analysis (Python Rule Engine)
        # -------------------------------------------------------------------
        deterministic_verdict, code_findings = evaluate_deterministic_rules(self.session)

        # Short-Circuit
        if deterministic_verdict == Verdict.REJECT:
            logger.warning(f"[SHORT-CIRCUIT ALERT] Session {self.session.session_id} rejected via code rules.")
            return ReviewResult(
                session_id=self.session.session_id,
                verdict=Verdict.REJECT,
                findings=code_findings,
                suggested_correction=None,
                confidence=1.0
            )

        # -------------------------------------------------------------------
        # STAGE 2: Semantic Analysis (Conditional LLM Review)
        # -------------------------------------------------------------------
        try:
            llm_result: ReviewResult = await review_session_semantics(self.session, code_findings)

            final_findings = self._smart_merge_findings(code_findings, llm_result.findings)

            final_verdict, final_correction = self._align_final_compliance_verdict(
                final_findings=final_findings,
                llm_verdict=llm_result.verdict,
                llm_correction=llm_result.suggested_correction
            )

            return ReviewResult(
                session_id=self.session.session_id,
                verdict=final_verdict,
                findings=final_findings,
                suggested_correction=final_correction,
                confidence=llm_result.confidence
            )

        except Exception as exc:
            logger.error(f"[FALLBACK] LLM crashed for session {self.session.session_id}: {str(exc)}", exc_info=True)

            if code_findings:
                fallback_correction = SuggestedCorrection(
                    message_to_firefighter=f"Session {self.session.session_id} triggered compliance flags. Please verify details manually.",
                    suggested_reason_rewrite=None
                )
                return ReviewResult(
                    session_id=self.session.session_id,
                    verdict=Verdict.NEEDS_CORRECTION,
                    findings=code_findings,
                    suggested_correction=fallback_correction,
                    confidence=1.0
                )

            return ReviewResult(
                session_id=self.session.session_id,
                verdict=Verdict.PASS,
                findings=[],
                suggested_correction=None,
                confidence=1.0
            )


async def analyze_single_session(session_data: FirefighterSession) -> ReviewResult:
    """
    Convenience entry point for FastAPI routes or standalone scripts.
    Instantiates the aggregator and dispatches processing asynchronously.
    """
    aggregator = ComplianceAggregator(session_data)
    return await aggregator.run_analysis()
