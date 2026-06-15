"""
main.py — FastAPI production application server for Seargin AI/ML CoE challenge.
Exposes REST endpoints to trigger individual SAP Firefighter log evaluations.

Run locally via:
    uvicorn backend.main:app --reload --port 8000
"""

import logging
import time
from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware

from backend.models import FirefighterSession, ReviewResult
from backend.aggregator import analyze_single_session

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler()]
)
logger = logging.getLogger("firefighter_coe.api")

app = FastAPI(
    title="Seargin AI/ML CoE — SAP Firefighter Log Compliance Reviewer",
    description="Hybrid Deterministic-Semantic Engine for Automated SOX Privilege Access Auditing.",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", status_code=status.HTTP_200_OK, tags=["Infrastructure"])
async def health_check():
    """A simple health check endpoint for monitoring server health."""
    return {
        "status": "healthy",
        "timestamp": time.time(),
        "engine": "Seargin Hybrid Compliance Engine v1"
    }


@app.post(
    "/api/review",
    response_model=ReviewResult,
    status_code=status.HTTP_200_OK,
    summary="Analyze a single Firefighter Session log",
    tags=["Compliance Evaluation"]
)
async def review_session(session: FirefighterSession):
    """
    Ingests a single raw SAP Firefighter session log, orchestrates evaluation
    through the hybrid validation matrix (Rules -> LLM Core), and yields a final verdict.
    """
    logger.info(f"API Request received for evaluation of session: {session.session_id}")

    start_time = time.time()
    try:
        result: ReviewResult = await analyze_single_session(session)

        execution_time = time.time() - start_time
        logger.info(
            f"Successfully evaluated session {session.session_id}. "
            f"Verdict: {result.verdict.value} (Confidence: {result.confidence:.2f}). "
            f"Execution time: {execution_time:.3f}s"
        )
        return result

    except ValueError as val_err:
        logger.error(f"Validation context corruption on session {session.session_id}: {str(val_err)}")
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Semantic structural layer mapping failed: {str(val_err)}"
        )

    except Exception as exc:
        logger.error(f"Uncaught critical server crash for session {session.session_id}: {str(exc)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Internal Compliance Engine Execution Error: {str(exc)}"
        )
