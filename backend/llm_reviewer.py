"""
llm_reviewer.py — Semantic evaluation layer powered by Cloud Groq API.
Optimized for weak machines by offloading heavy inference to cloud TPUs.
Includes an asynchronous, cost-aware token bucket rate limiter.
"""

import asyncio
import json
import logging
import os
import time
from typing import List, Dict, Any, Optional
import httpx
from dotenv import load_dotenv

from backend.models import FirefighterSession, Finding, ReviewResult, Verdict, SuggestedCorrection, Severity
from backend.prompts import SYSTEM_AUDITOR_PROMPT_TEMPLATE

load_dotenv()

logger = logging.getLogger("firefighter_coe.llm_reviewer")

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_API_URL = os.getenv("GROQ_API_URL", "https://api.groq.com/openai/v1/chat/completions")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")
GROQ_MAX_RETRIES = int(os.getenv("GROQ_MAX_RETRIES", 3))
GROQ_BASE_DELAY = float(os.getenv("GROQ_BASE_DELAY", 10.0))
GROQ_LIMIT_TPM = int(os.getenv("GROQ_LIMIT_TPM", 5500))

if not GROQ_API_KEY:
    logger.critical("🚨 CRITICAL SECURITY ERROR: GROQ_API_KEY is missing from environment or .env file!")


class CloudTokenBucketLimiter:
    """
    Thread-safe async rate limiter that tracks token usage per minute.
    Prevents 429 HTTP errors without freezing parallel deterministic tasks.
    """

    def __init__(self, max_tokens: int):
        self.max_tokens = max_tokens
        self.available_tokens = max_tokens
        self.last_refill_time = time.monotonic()
        self.lock = asyncio.Lock()

    def _refill(self) -> None:
        """Refills tokens smoothly based on fraction of time elapsed (60s cycle)."""
        now = time.monotonic()
        elapsed = now - self.last_refill_time
        refill_amount = (self.max_tokens / 60.0) * elapsed

        if refill_amount > 0:
            self.available_tokens = min(self.max_tokens, self.available_tokens + refill_amount)
            self.last_refill_time = now

    async def consume(self, estimated_tokens: int) -> None:
        """Consumes tokens or yields execution until capacity limits allow entry."""
        while True:
            async with self.lock:
                self._refill()
                if self.available_tokens >= estimated_tokens:
                    self.available_tokens -= estimated_tokens
                    logger.info(
                        f"[RATE LIMITER] Consumed {estimated_tokens} tokens. Available pool: {int(self.available_tokens)}")
                    return

                tokens_needed = estimated_tokens - self.available_tokens
                wait_time = (tokens_needed / (self.max_tokens / 60.0)) + 0.5
                logger.warning(
                    f"[RATE LIMITER RATIO SATURATED] Inbound load too high. Throttling task for {wait_time:.1f}s...")

            await asyncio.sleep(wait_time)


groq_rate_limiter = CloudTokenBucketLimiter(max_tokens=GROQ_LIMIT_TPM)


def _build_semantic_prompt(session: FirefighterSession, code_findings: List[Finding]) -> str:
    """Generates a system prompt with context to assess session compliance."""
    executed_tcodes = [f"{t.tcode} ({t.description})" for t in session.transaction_log]
    table_changes = [f"Table: {c.table}, Field: {c.field}, Key: {c.key}" for c in session.change_log]
    pre_detected_rules = [f.rule_id for f in code_findings]

    return SYSTEM_AUDITOR_PROMPT_TEMPLATE.strip().format(
        session_id=session.session_id,
        firefighter_user=session.firefighter_user,
        reason_code=session.reason_code,
        pre_detected_rules=pre_detected_rules,
        executed_tcodes=executed_tcodes,
        table_changes=table_changes
    )


def _estimate_token_weight(prompt: str) -> int:
    """
    Conservative token weight heuristic estimator.
    Standard baseline rule: 1 token is roughly 4 characters of text.
    """
    return (len(prompt) // 4) + 300


def _parse_llm_findings(payload_findings: List[Dict[str, Any]]) -> List[Finding]:
    """Isolates payload array mapping logic into a pure, highly testable unit."""
    llm_findings = []
    for f in payload_findings:
        llm_findings.append(Finding(
            rule_id=f.get("rule_id", "R-001"),
            severity=Severity(f.get("severity", "medium")),
            location=f.get("location", "reason_code"),
            description=f.get("description", "Semantic discrepancy detected."),
            evidence=f.get("evidence", "")
        ))
    return llm_findings


def _enforce_business_alignment(raw_verdict: str, llm_findings: List[Finding], session: FirefighterSession,
                                correction: Optional[SuggestedCorrection]) -> tuple[Verdict, Optional[SuggestedCorrection]]:
    """
    Business Logic Alignment Matrix. Enforces absolute structural consistency
    between findings arrays, corrections blocks and Pydantic SOX invariants.
    """
    if raw_verdict == "PASS" and llm_findings:
        logger.warning(
            f"[ALIGNMENT] Session {session.session_id} had findings but model returned PASS. Forcing NEEDS_CORRECTION.")
        raw_verdict = "NEEDS_CORRECTION"
        if not correction:
            correction = SuggestedCorrection(
                message_to_firefighter=f"Session {session.session_id} requires description clarification based on executed logs.",
                suggested_reason_rewrite=f"{session.reason_code.strip()}; investigated production log scope per ticket."
            )

    elif raw_verdict == "NEEDS_CORRECTION" and not llm_findings:
        logger.warning(
            f"[ALIGNMENT] Session {session.session_id} requested correction but findings array is empty. Forcing PASS.")
        raw_verdict = "PASS"
        correction = None

    return Verdict(raw_verdict), correction


async def review_session_semantics(session: FirefighterSession, code_findings: List[Finding]) -> ReviewResult:
    """
    Invokes cloud Groq API asynchronously with exponential backoff retry matrix.
    Highly isolated orchestration wrapper decoupled from mapping and prompt compilation.
    """
    if not GROQ_API_KEY:
        raise RuntimeError("Cannot orchestrate LLM evaluation layer: GROQ_API_KEY environment variable is unassigned.")

    prompt = _build_semantic_prompt(session, code_findings)

    token_weight = _estimate_token_weight(prompt)
    await groq_rate_limiter.consume(token_weight)

    payload = {
        "model": GROQ_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0,
        "response_format": {"type": "json_object"}
    }

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }

    max_retries = GROQ_MAX_RETRIES
    base_delay = GROQ_BASE_DELAY

    for attempt in range(max_retries):
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.post(GROQ_API_URL, json=payload, headers=headers)

                if response.status_code == 429:
                    retry_after = base_delay * (2 ** attempt)
                    logger.warning(
                        f"[RATE LIMIT 429 EXPO RETRY] Groq saturated. Retrying in {retry_after}s... (Attempt {attempt + 1}/{max_retries})")
                    await asyncio.sleep(retry_after)
                    continue

                if response.status_code != 200:
                    raise httpx.HTTPStatusError(f"Groq API error {response.status_code}: {response.text}",
                                                request=response.request, response=response)

                result_json = response.json()
                raw_content = result_json["choices"][0]["message"]["content"].strip()
                parsed_reply = json.loads(raw_content)

                llm_findings = _parse_llm_findings(parsed_reply.get("findings", []))

                correction_data = parsed_reply.get("suggested_correction")
                correction = None
                if correction_data and isinstance(correction_data, dict):
                    correction = SuggestedCorrection(
                        message_to_firefighter=correction_data.get("message_to_firefighter",
                                                                   "Clarify justification details."),
                        suggested_reason_rewrite=correction_data.get("suggested_reason_rewrite")
                    )

                final_verdict, final_correction = _enforce_business_alignment(
                    raw_verdict=parsed_reply.get("verdict", "PASS"),
                    llm_findings=llm_findings,
                    session=session,
                    correction=correction
                )

                return ReviewResult(
                    session_id=session.session_id,
                    verdict=final_verdict,
                    findings=llm_findings,
                    suggested_correction=final_correction,
                    confidence=float(parsed_reply.get("confidence", 0.95))
                )

        except (httpx.HTTPStatusError, json.JSONDecodeError, KeyError) as e:
            logger.error(
                f"[MALFORMED REPLIES] Intercepted corrupted response block from LLM on session {session.session_id}: {str(e)}")
            raise e
        except Exception as e:
            if attempt == max_retries - 1:
                raise e
            await asyncio.sleep(base_delay)

    raise RuntimeError(f"Exhausted maximum retries for session {session.session_id}")
