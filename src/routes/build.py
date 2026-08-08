import uuid
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from fastapi import APIRouter, HTTPException, Depends
from models.schemas import BuildRequest, BuildResponse, ProcessingStats
from internal.anki import AnkiGenerator
from services.storage import upload_file, get_presigned_url
from services.jobs_store import job_store
from internal.logging_config import set_job_id
from internal.supabase_client import get_optional_user_id, insert_deck
from internal.rate_limit import rate_limiter

router = APIRouter()

@router.post("/build", response_model=BuildResponse, dependencies=[Depends(rate_limiter("build", max_requests=30, window_seconds=3600))])
def build_deck(payload: BuildRequest, user_id: Optional[str] = Depends(get_optional_user_id)):
    if payload.job_id is not None:
        try:
            # Round-trip through uuid.UUID to reject anything that isn't a
            # well-formed UUID before it's used in a file path / S3 key.
            job_id = str(uuid.UUID(payload.job_id))
        except ValueError:
            raise HTTPException(400, "job_id must be a valid UUID.")
    else:
        job_id = str(uuid.uuid4())
    set_job_id(job_id)
    anki = AnkiGenerator()
    for c in payload.cards:
        anki.add_card(c.kanji, c.meaning, c.on_yomi, c.kun_yomi, c.example)

    output_path = Path(f"/tmp/{job_id}_output.apkg")
    try:
        if not anki.save_package(output_path):
            raise HTTPException(400, "No valid cards to build into a deck.")

        s3_key = f"outputs/{job_id}_output.apkg"
        if not upload_file(str(output_path), s3_key):
            raise HTTPException(502, "Failed to store the deck")

        url = get_presigned_url(s3_key)
        stats = anki.get_statistics()
        job = job_store.get(job_id) or {}
        job.update({
            "status": "done",
            "s3_key": s3_key,
            "download_url": url,
            "stats": stats,
        })
        job_store.set(job_id, job)

        deck_id = None
        if user_id:
            deck_name = payload.deck_name or f"Deck — {datetime.now(timezone.utc).strftime('%b %d, %Y')}"
            saved = insert_deck(user_id, deck_name, stats["created"], s3_key)
            if saved:
                deck_id = saved.get("id")

        return BuildResponse(
            download_url=url,
            stats=ProcessingStats(**stats),
            deck_id=deck_id,
        )
    finally:
        if output_path.exists():
            try:
                os.remove(output_path)
            except Exception:
                pass