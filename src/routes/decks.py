from fastapi import APIRouter, HTTPException, Depends
from models.schemas import DeckDownloadResponse
from services.storage import get_presigned_url, delete_file
from internal.supabase_client import require_user_id, get_deck, delete_deck

router = APIRouter()

@router.get("/decks/{deck_id}/download", response_model=DeckDownloadResponse)
def download_deck(deck_id: str, user_id: str = Depends(require_user_id)):
    deck = get_deck(deck_id, user_id)
    if not deck:
        raise HTTPException(404, "Deck not found.")

    url = get_presigned_url(deck["s3_key"])
    if not url:
        raise HTTPException(502, "Failed to generate a download link.")

    return DeckDownloadResponse(download_url=url)

@router.delete("/decks/{deck_id}", status_code=204)
def remove_deck(deck_id: str, user_id: str = Depends(require_user_id)):
    deck = get_deck(deck_id, user_id)
    if not deck:
        raise HTTPException(404, "Deck not found.")

    delete_file(deck["s3_key"])
    if not delete_deck(deck_id, user_id):
        raise HTTPException(502, "Failed to delete the deck.")
