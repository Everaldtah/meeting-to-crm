"""
meeting-to-crm: FastAPI application that converts meeting transcripts into
structured CRM field updates for Salesforce, HubSpot, and Pipedrive.
"""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import List, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware

from extractor import extract_crm_fields
from exporters import export_to_hubspot, export_to_csv, format_for_salesforce, format_for_pipedrive
from models import (
    TranscriptRequest,
    ExtractionResult,
    ExportRequest,
    HubSpotExportResult,
    ExtractionListItem,
)

load_dotenv()

app = FastAPI(
    title="meeting-to-crm",
    description="Convert meeting transcripts into structured CRM field updates for Salesforce, HubSpot, and Pipedrive.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DATABASE_URL = os.getenv("DATABASE_URL", "meeting_to_crm.db")


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db_path() -> str:
    return DATABASE_URL if not DATABASE_URL.startswith("sqlite:///") else DATABASE_URL.replace("sqlite:///", "")


@contextmanager
def get_db():
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS extractions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                contact_name TEXT,
                company TEXT,
                email TEXT,
                phone TEXT,
                pain_points TEXT,
                next_steps TEXT,
                deal_stage TEXT,
                budget TEXT,
                timeline TEXT,
                competitors_mentioned TEXT,
                sentiment TEXT,
                summary TEXT,
                crm_type TEXT,
                raw_transcript TEXT,
                created_at TEXT
            )
        """)
        conn.commit()


def save_extraction(extraction: ExtractionResult) -> int:
    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO extractions (
                contact_name, company, email, phone,
                pain_points, next_steps, deal_stage,
                budget, timeline, competitors_mentioned,
                sentiment, summary, crm_type, raw_transcript, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                extraction.contact_name,
                extraction.company,
                extraction.email,
                extraction.phone,
                json.dumps(extraction.pain_points),
                json.dumps(extraction.next_steps),
                extraction.deal_stage,
                extraction.budget,
                extraction.timeline,
                json.dumps(extraction.competitors_mentioned),
                extraction.sentiment,
                extraction.summary,
                extraction.crm_type,
                extraction.raw_transcript,
                datetime.utcnow().isoformat(),
            ),
        )
        conn.commit()
        return cursor.lastrowid


def row_to_extraction(row: sqlite3.Row) -> ExtractionResult:
    return ExtractionResult(
        id=row["id"],
        contact_name=row["contact_name"],
        company=row["company"],
        email=row["email"],
        phone=row["phone"],
        pain_points=json.loads(row["pain_points"] or "[]"),
        next_steps=json.loads(row["next_steps"] or "[]"),
        deal_stage=row["deal_stage"],
        budget=row["budget"],
        timeline=row["timeline"],
        competitors_mentioned=json.loads(row["competitors_mentioned"] or "[]"),
        sentiment=row["sentiment"],
        summary=row["summary"],
        crm_type=row["crm_type"],
        raw_transcript=row["raw_transcript"],
        created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else None,
    )


def fetch_extraction_by_id(extraction_id: int) -> Optional[ExtractionResult]:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM extractions WHERE id = ?", (extraction_id,)
        ).fetchone()
    if row is None:
        return None
    return row_to_extraction(row)


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------

@app.on_event("startup")
def startup_event():
    init_db()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health", tags=["system"])
def health_check():
    """Returns service health status."""
    return {
        "status": "ok",
        "service": "meeting-to-crm",
        "version": "1.0.0",
        "timestamp": datetime.utcnow().isoformat() + "Z",
    }


@app.post("/extract", response_model=ExtractionResult, tags=["extraction"])
def extract_crm_data(request: TranscriptRequest):
    """
    Extract structured CRM fields from a meeting transcript.

    Provide the raw transcript text, target CRM type, and optionally an OpenAI
    API key (falls back to the OPENAI_API_KEY environment variable).

    Returns all extracted fields and saves the result to the local SQLite database.
    """
    if request.crm_type not in ("salesforce", "hubspot", "pipedrive"):
        raise HTTPException(
            status_code=422,
            detail=f"Invalid crm_type '{request.crm_type}'. Must be one of: salesforce, hubspot, pipedrive.",
        )

    try:
        extraction = extract_crm_fields(
            transcript=request.transcript,
            crm_type=request.crm_type,
            openai_key=request.openai_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"OpenAI extraction failed: {str(exc)}",
        )

    row_id = save_extraction(extraction)
    extraction.id = row_id
    extraction.created_at = datetime.utcnow()
    return extraction


@app.get("/extractions", response_model=List[ExtractionListItem], tags=["extraction"])
def list_extractions(limit: int = 50, offset: int = 0):
    """
    List saved extractions in reverse chronological order.

    Returns a paginated list of extraction summaries (not full transcripts).
    Use GET /extractions/{id} (not yet implemented) to fetch full detail.
    """
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id, contact_name, company, deal_stage, crm_type, created_at, summary
            FROM extractions
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        ).fetchall()

    results = []
    for row in rows:
        results.append(
            ExtractionListItem(
                id=row["id"],
                contact_name=row["contact_name"],
                company=row["company"],
                deal_stage=row["deal_stage"],
                crm_type=row["crm_type"],
                created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else None,
                summary=row["summary"],
            )
        )
    return results


@app.get("/extractions/{extraction_id}", response_model=ExtractionResult, tags=["extraction"])
def get_extraction(extraction_id: int):
    """Retrieve full detail for a single extraction by ID."""
    extraction = fetch_extraction_by_id(extraction_id)
    if extraction is None:
        raise HTTPException(status_code=404, detail=f"Extraction {extraction_id} not found.")
    return extraction


@app.post("/export/hubspot", response_model=HubSpotExportResult, tags=["export"])
def export_hubspot(request: ExportRequest):
    """
    Push an extraction to HubSpot via the REST API.

    Creates (or updates) a Contact and an associated Deal, then attaches a note
    with the meeting summary, pain points, and next steps.

    Requires a HubSpot private app token either in the request body or via the
    HUBSPOT_API_KEY environment variable.
    """
    extraction = fetch_extraction_by_id(request.extraction_id)
    if extraction is None:
        raise HTTPException(status_code=404, detail=f"Extraction {request.extraction_id} not found.")

    try:
        result = export_to_hubspot(
            extraction=extraction,
            api_key=request.hubspot_api_key,
            owner_id=request.owner_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"HubSpot API error: {str(exc)}",
        )

    return result


@app.post("/export/csv", tags=["export"])
def export_csv(request: ExportRequest):
    """
    Export an extraction as a downloadable CSV file.

    Returns a text/csv response that can be saved locally or imported into any
    spreadsheet or CRM that accepts CSV uploads.
    """
    extraction = fetch_extraction_by_id(request.extraction_id)
    if extraction is None:
        raise HTTPException(status_code=404, detail=f"Extraction {request.extraction_id} not found.")

    csv_content = export_to_csv(extraction)

    filename = f"extraction_{extraction.id}_{extraction.company or 'unknown'}.csv".replace(" ", "_")
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/export/salesforce/{extraction_id}", tags=["export"])
def export_salesforce_format(extraction_id: int):
    """
    Return extraction data formatted as Salesforce REST API payloads.

    Returns a JSON object with `Contact` and `Opportunity` dicts ready to POST
    to your Salesforce org's /services/data/vXX.0/sobjects/ endpoints.
    """
    extraction = fetch_extraction_by_id(extraction_id)
    if extraction is None:
        raise HTTPException(status_code=404, detail=f"Extraction {extraction_id} not found.")

    return format_for_salesforce(extraction)


@app.get("/export/pipedrive/{extraction_id}", tags=["export"])
def export_pipedrive_format(extraction_id: int):
    """
    Return extraction data formatted as Pipedrive REST API payloads.

    Returns a JSON object with `Person`, `Deal`, and `Note` dicts ready to POST
    to your Pipedrive instance's /v1/ endpoints.
    """
    extraction = fetch_extraction_by_id(extraction_id)
    if extraction is None:
        raise HTTPException(status_code=404, detail=f"Extraction {extraction_id} not found.")

    return format_for_pipedrive(extraction)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
