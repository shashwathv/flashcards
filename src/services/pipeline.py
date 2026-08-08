import logging
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List

from dotenv import load_dotenv

from internal.image_processing import convert_heic_to_jpeg, prepare_image
from internal.llm import VisionEnhancer
from services.storage import download_file

load_dotenv()

logger = logging.getLogger(__name__)

enhancer = VisionEnhancer()


def _extract_from_one(s3_key: str, job_id: str, idx: int) -> list:
    local_input = f"/tmp/{job_id}_{idx}_input.jpg"
    img_path = None
    try:
        download_file(s3_key, local_input)
        img_path = convert_heic_to_jpeg(Path(local_input))
        img_path = prepare_image(img_path)
        return enhancer.extract_cards_from_image(str(img_path))
    except Exception as e:
        logger.warning("Extraction failed for %s: %s", s3_key, e)
        return []
    finally:
        for p in [local_input, img_path]:
            if p and os.path.exists(str(p)):
                try:
                    os.remove(p)
                except Exception:
                    pass


def run_pipeline_batch(s3_keys: List[str], job_id: str) -> dict:
    """Extract cards from one or more images and merge them into one deck's
    worth of cards, deduping repeated kanji across pages. Runs the (network
    bound) Gemini calls concurrently since each image is independent.
    """
    with ThreadPoolExecutor(max_workers=min(len(s3_keys), 5)) as pool:
        per_image_cards = list(pool.map(
            lambda args: _extract_from_one(*args),
            [(key, job_id, idx) for idx, key in enumerate(s3_keys)],
        ))

    seen_kanji = set()
    merged = []
    for cards in per_image_cards:
        for card in cards:
            if card.kanji in seen_kanji:
                continue
            seen_kanji.add(card.kanji)
            merged.append(card)

    if not merged:
        return {"status": "failed", "error": "No kanji detected or extraction failed"}

    return {
        "status": "done",
        "cards": [c.model_dump() for c in merged],
    }
