from fastapi import APIRouter, UploadFile, File, BackgroundTasks, HTTPException, Depends
from pathlib import Path
from typing import List
from models.schemas import JobResponse
from services.pipeline import run_pipeline_batch
from services.storage import upload_file
from services.jobs_store import job_store
from internal.logging_config import set_job_id
from internal.image_processing import VALID_IMAGE_EXTENSIONS
from internal.rate_limit import rate_limiter
import logging
import os
import uuid
import asyncio

logger = logging.getLogger(__name__)

router = APIRouter()

MAX_IMAGES_PER_JOB = 5
MAX_IMAGE_BYTES = 15 * 1024 * 1024  # 15 MB per image


@router.post(
    "/process",
    response_model=JobResponse,
    dependencies=[Depends(rate_limiter("process", max_requests=20, window_seconds=3600))],
)
async def process_images(background_tasks: BackgroundTasks, images: List[UploadFile] = File(...)):
    if not images:
        raise HTTPException(400, "No images provided.")
    if len(images) > MAX_IMAGES_PER_JOB:
        raise HTTPException(400, f"Up to {MAX_IMAGES_PER_JOB} images per upload.")

    job_id = str(uuid.uuid4())
    set_job_id(job_id)
    logger.info("New job from upload: %d image(s)", len(images))
    job_store.set(job_id, {"status": "processing"})

    s3_keys = []
    for idx, image in enumerate(images):
        suffix = Path(image.filename or "").suffix.lower()
        if suffix not in VALID_IMAGE_EXTENSIONS:
            raise HTTPException(400, f"Unsupported file type: {suffix or 'unknown'}")

        # job_id is a server-generated UUID and idx a loop counter, so this
        # path cannot escape /tmp even though suffix comes from user input
        # (validated against an allow-list above).
        tmp_path = f"/tmp/{job_id}_{idx}{suffix}"
        try:
            size = 0
            with open(tmp_path, "wb") as f:
                while chunk := await image.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_IMAGE_BYTES:
                        raise HTTPException(400, "Each image must be under 15MB.")
                    f.write(chunk)

            s3_key = f"inputs/{job_id}_{idx}{suffix}"
            upload_file(tmp_path, s3_key)
            s3_keys.append(s3_key)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    background_tasks.add_task(run_and_store, job_id, s3_keys)
    return JobResponse(job_id=job_id)


async def run_and_store(job_id: str, s3_keys: List[str]):
    set_job_id(job_id)
    logger.info("Pipeline starting....")
    result = await asyncio.to_thread(run_pipeline_batch, s3_keys, job_id)
    job_store.set(job_id, result)
    logger.info("Pipeline finished: status=%s", result.get("status"))
