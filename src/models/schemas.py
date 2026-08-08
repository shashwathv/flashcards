from pydantic import BaseModel, Field
from typing import List, Optional
from enum import Enum

MAX_CARDS_PER_BUILD = 300
MAX_FIELD_LEN = 500

class JobResponse(BaseModel):
    job_id: str

class Status(str, Enum):
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"

class ProcessingStats(BaseModel):
    created: int
    skipped: int
    total_processed: int

class CardOut(BaseModel):
    kanji: str = Field(max_length=MAX_FIELD_LEN)
    meaning: str = Field(max_length=MAX_FIELD_LEN)
    on_yomi: str = Field(default="", max_length=MAX_FIELD_LEN)
    kun_yomi: str = Field(default="", max_length=MAX_FIELD_LEN)
    example: str = Field(default="", max_length=MAX_FIELD_LEN)

class JobStatus(BaseModel):
    status: Status
    error: Optional[str] = None
    cards: Optional[List[CardOut]] = None
    download_url: Optional[str] = None
    stats: Optional[ProcessingStats] = None

class BuildRequest(BaseModel):
    cards: List[CardOut] = Field(min_length=1, max_length=MAX_CARDS_PER_BUILD)
    job_id: Optional[str] = None
    deck_name: Optional[str] = Field(default=None, max_length=200)

class BuildResponse(BaseModel):
    download_url: str
    stats: ProcessingStats
    deck_id: Optional[str] = None

class DeckDownloadResponse(BaseModel):
    download_url: str