from hashlib import sha256
from secrets import token_urlsafe
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import and_
from sqlalchemy.orm import Session

from database import get_db
from models.bookmark import Bookmark
from models.collection import Collection
from security import is_trusted_extension_origin

router = APIRouter(prefix="/api/browser-sync", tags=["browser-sync"])
SNAPSHOT_PATH = "/api/browser-sync/snapshot"


class PairingRequest(BaseModel):
    collection_id: str
    action: Literal["pair", "revoke"]


@router.post("/pair")
def pair(payload: PairingRequest, response: Response, db: Session = Depends(get_db)):
    folder = db.get(Collection, payload.collection_id)
    if folder is None:
        raise HTTPException(404, "Collection not found")
    code = token_urlsafe(32) if payload.action == "pair" else None
    folder.browser_sync_digest = sha256(code.encode()).hexdigest() if code else None
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"code": code}


@router.post("/snapshot")
def snapshot(request: Request, response: Response, db: Session = Depends(get_db)):
    if not is_trusted_extension_origin(request.headers.get("origin")):
        raise HTTPException(403, "Browser sync is only available to the Gyrus extension")
    code = request.headers.get("x-gyrus-token", "")
    if len(code) != 43:
        raise HTTPException(401, "Invalid browser sync code")
    # One statement gives us a consistent snapshot, including an empty paired folder.
    rows = (
        db.query(Collection.id, Collection.name, Bookmark.id, Bookmark.url)
        .outerjoin(Bookmark, and_(Bookmark.collection_id == Collection.id, Bookmark.deleted_at.is_(None)))
        .filter(Collection.browser_sync_digest == sha256(code.encode()).hexdigest())
        .order_by(Bookmark.created_at, Bookmark.id)
        .all()
    )
    if not rows:
        raise HTTPException(401, "Invalid browser sync code")
    folder_id, name, _, _ = rows[0]
    response.headers["Cache-Control"] = "no-store"
    return {
        "folder_id": folder_id,
        "name": name,
        "links": [{"id": item, "url": url} for _, _, item, url in rows if item is not None],
    }
