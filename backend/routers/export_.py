import base64
import html as html_lib
import re
from io import BytesIO

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from PIL import Image
from sqlalchemy.orm import Session
from database import DATA_DIR, get_db
from models.bookmark import Bookmark
from models.collection import Collection
from services.metadata_service import MAX_FAVICON_BYTES

router = APIRouter(prefix="/api/export", tags=["export"])


@router.get("/html", response_class=Response)
def export_html(
    collection_id: str | None = None, icon_only: bool = False, db: Session = Depends(get_db)
):
    if icon_only and collection_id is None:
        raise HTTPException(422, "Choose a folder for the bookmarks bar")

    # Order by the user's manual folder order so the export mirrors the sidebar.
    collections = db.query(Collection).order_by(Collection.position, Collection.created_at).all()
    bookmarks   = db.query(Bookmark).filter(Bookmark.deleted_at.is_(None)).order_by(Bookmark.created_at).all()

    if collection_id is not None:
        scope = collection_scope(db, collection_id)
        collections = [c for c in collections if c.id in scope]
        bookmarks = [b for b in bookmarks if b.collection_id in scope]
    visited = set()
    icons: dict[str | None, str] = {}
    bms_by_col: dict[str | None, list[Bookmark]] = {}
    for bm in bookmarks:
        bms_by_col.setdefault(bm.collection_id, []).append(bm)

    lines = [
        "<!DOCTYPE NETSCAPE-Bookmark-file-1>",
        "<!-- This is an automatically generated file.",
        "     It will be read and overwritten.",
        "     DO NOT EDIT! -->",
        '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
        "<TITLE>Bookmarks</TITLE>",
        "<H1>Bookmarks</H1>",
        "<DL><p>",
    ]

    def _esc(s: str) -> str:
        return html_lib.escape(s or "", quote=True)

    def _write_bookmarks(col_id: str | None, indent: int) -> None:
        pad = "    " * indent
        for bm in bms_by_col.get(col_id, []):
            ts = int(bm.created_at.timestamp()) if bm.created_at else 0
            mod = int(bm.updated_at.timestamp()) if bm.updated_at else ts
            compact = icon_only and col_id == collection_id
            title = "" if compact else _esc(bm.title)
            icon = ""
            if compact:
                if bm.favicon_path not in icons:
                    icons[bm.favicon_path] = _export_icon(bm.favicon_path)
                icon = icons[bm.favicon_path]
            lines.append(
                f'{pad}<DT><A HREF="{_esc(bm.url)}" ADD_DATE="{ts}" LAST_MODIFIED="{mod}"{icon}>{title}</A>'
            )

    def _write_folder(col: Collection, indent: int) -> None:
        if col.id in visited:
            return
        visited.add(col.id)
        pad = "    " * indent
        ts  = int(col.created_at.timestamp()) if col.created_at else 0
        toolbar = ' PERSONAL_TOOLBAR_FOLDER="true"' if icon_only and col.id == collection_id else ""
        lines.append(f'{pad}<DT><H3 ADD_DATE="{ts}" LAST_MODIFIED="{ts}"{toolbar}>{_esc(col.name)}</H3>')
        lines.append(f"{pad}<DL><p>")
        _write_bookmarks(col.id, indent + 1)
        children = [c for c in collections if c.parent_id == col.id]
        for child in sorted(children, key=lambda c: c.position):
            _write_folder(child, indent + 1)
        lines.append(f"{pad}</DL><p>")

    # Root bookmarks (no collection)
    _write_bookmarks(None, 1)

    # Top-level folders
    roots = [c for c in collections if c.id == collection_id] if collection_id else [c for c in collections if c.parent_id is None]
    for col in sorted(roots, key=lambda c: c.position):
        _write_folder(col, 1)

    lines.append("</DL><p>")
    content = "\n".join(lines)

    return Response(
        content=content,
        media_type="text/html",
        headers={"Content-Disposition": 'attachment; filename="gyrus-export.html"'},
    )


def _export_icon(filename: str | None) -> str:
    # Only accept filenames written by the favicon cache, not paths from an import.
    if not filename or not re.fullmatch(r"[a-f0-9]{16}\.(png|ico|jpg|gif|webp)", filename):
        return ""
    try:
        cache = DATA_DIR / "favicons"
        path = (cache / filename).resolve()
        if path.parent != cache.resolve() or not path.is_file():
            return ""
        with path.open("rb") as source:
            raw = source.read(MAX_FAVICON_BYTES + 1)
        if len(raw) > MAX_FAVICON_BYTES:
            return ""
        with Image.open(BytesIO(raw), formats=["PNG", "ICO", "JPEG", "GIF", "WEBP"]) as image:
            if image.width > 1024 or image.height > 1024:
                return ""
            image.thumbnail((32, 32))
            output = BytesIO()
            image.convert("RGBA").save(output, format="PNG")
        encoded = base64.b64encode(output.getvalue()).decode("ascii")
        return f' ICON="data:image/png;base64,{encoded}"'
    except (OSError, RuntimeError, ValueError, SyntaxError, Image.DecompressionBombError):
        return ""


def collection_scope(db: Session, collection_id: str) -> set[str]:
    rows = db.query(Collection.id, Collection.parent_id).all()
    if not any(row.id == collection_id for row in rows):
        raise HTTPException(404, "Collection not found")
    children = {}
    for row in rows:
        children.setdefault(row.parent_id, []).append(row.id)
    scope = {collection_id}
    queue = [collection_id]
    for ident in queue:
        for child in children.get(ident, []):
            if child not in scope:
                scope.add(child)
                queue.append(child)
    return scope


@router.get("/bookmarks")
def export_bookmarks(collection_id: str | None = None,
                     limit: int = Query(200, ge=1, le=200),
                     offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    from schemas.bookmark import BookmarkSummaryOut
    from services.bookmark_response_service import enrich_bookmark_summary
    from sqlalchemy.orm import selectinload
    from models.tag import BookmarkTag
    query = db.query(Bookmark).options(
        selectinload(Bookmark.bookmark_tags).selectinload(BookmarkTag.tag)
    ).filter(Bookmark.deleted_at.is_(None))
    if collection_id is not None:
        query = query.filter(Bookmark.collection_id.in_(collection_scope(db, collection_id)))
    rows = query.order_by(Bookmark.created_at, Bookmark.id).offset(offset).limit(limit).all()
    return [enrich_bookmark_summary(row) for row in rows]
