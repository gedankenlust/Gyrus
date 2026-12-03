import base64
import html as html_lib
import re
from datetime import datetime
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


@router.get("/ai", response_class=Response)
def export_for_ai(collection_id: str | None = None, include_notes: bool = False,
                  db: Session = Depends(get_db)):
    """The library as one Markdown file for a language model to read.

    Grouped by folder path, one compact block per bookmark: title, URL, tags,
    date, the page's description and Gyrus's AI summary. The user's own notes
    are private and only included on request, since this file is meant to be
    handed to an AI service. Page text is left out: it would multiply the size
    and outgrow a model's context long before the list does."""
    from datetime import date
    from sqlalchemy.orm import selectinload
    from models.tag import BookmarkTag

    collections = {c.id: c for c in db.query(Collection).all()}
    query = db.query(Bookmark).options(
        selectinload(Bookmark.bookmark_tags).selectinload(BookmarkTag.tag),
        selectinload(Bookmark.bookmark_notes),
    ).filter(Bookmark.deleted_at.is_(None))
    if collection_id is not None:
        query = query.filter(Bookmark.collection_id.in_(collection_scope(db, collection_id)))
    bookmarks = query.order_by(Bookmark.created_at, Bookmark.id).all()

    paths: dict[str | None, str] = {}

    def folder_path(cid: str | None) -> str:
        if cid not in paths:
            parts, current, seen = [], cid, set()
            while current in collections and current not in seen:
                seen.add(current)
                parts.insert(0, _one_line(collections[current].name) or "Untitled folder")
                current = collections[current].parent_id
            paths[cid] = " / ".join(parts) if parts else "Unsorted"
        return paths[cid]

    groups: dict[str, list[Bookmark]] = {}
    for bm in bookmarks:
        groups.setdefault(folder_path(bm.collection_id), []).append(bm)

    fields = "title, URL, tags, the date it was saved, the page's description and an AI summary"
    if include_notes:
        fields += ", and the owner's notes"
    scope = (f' from the folder "{folder_path(collection_id)}" and its subfolders'
             if collection_id is not None else "")
    lines = [
        "# Gyrus bookmarks",
        "",
        f"{len(bookmarks)} bookmark{'' if len(bookmarks) == 1 else 's'}{scope}, exported from Gyrus on {date.today().isoformat()}.",
        f"They are grouped by folder (subfolders are written as \"Parent / Child\"). "
        f"Each bookmark is a level-3 heading followed by its {fields}, where available.",
        "",
    ]
    for path in sorted(groups, key=lambda p: (p == "Unsorted", p.lower())):
        items = groups[path]
        lines += [f"## {path} ({len(items)})", ""]
        for bm in items:
            lines.append(f"### {_one_line(bm.title) or 'Untitled'}")
            lines.append(bm.url)
            details = []
            tags = sorted(bt.tag.name for bt in bm.bookmark_tags)
            if tags:
                details.append("Tags: " + ", ".join(tags))
            if bm.created_at:
                details.append("Saved: " + bm.created_at.date().isoformat())
            if details:
                lines.append(" · ".join(details))
            if bm.description and _one_line(bm.description):
                lines.append("Description: " + _one_line(bm.description))
            for note in _notes(bm.bookmark_notes, source="ai"):
                lines.append("Summary: " + note)
            if include_notes:
                own = [_one_line(bm.notes)] if bm.notes and _one_line(bm.notes) else []
                for note in own + _notes(bm.bookmark_notes, source="user"):
                    lines.append("Note: " + note)
            lines.append("")

    return Response(
        content="\n".join(lines).rstrip() + "\n",
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="gyrus-ai.md"'},
    )


def _one_line(text: str | None) -> str:
    """Collapse whitespace, so a title or note cannot start a new heading or
    block and break the file's structure."""
    return " ".join((text or "").split())


def _notes(notes, source: str) -> list[str]:
    wanted = [n for n in notes if (n.source == "ai") == (source == "ai")]
    wanted.sort(key=lambda n: (n.created_at is None, n.created_at or datetime.min))
    return [line for line in (_one_line(n.content) for n in wanted) if line]
