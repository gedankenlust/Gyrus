"""Pages that answer with a paywall, ad-blocker or bot-check notice."""
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.orm import sessionmaker

from models.bookmark import Bookmark
from services import bookmark_enrichment_service, brain_context_service, reader_quality
from services.scraper_service import scraper_service

AD_BLOCK_NOTICE = (
    "Summary: A trade magazine for the kids entertainment industry.\n\n"
    "Subscriptions and advertising are both necessary to fund the journalism we "
    "bring to you. Please, whitelist example.com in your ad blocker and refresh "
    "your browser."
)
BOT_CHECK = "Just a moment...\n\nChecking if the site connection is secure."
GERMAN_PAYWALL = "Dieser Artikel ist nur für Abonnenten.\n\nBereits Abonnent? Hier anmelden."
ARTICLE = "Rendered heading\n\nThe full article text, rendered by the browser."


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        (AD_BLOCK_NOTICE, reader_quality.BLOCKED),
        (BOT_CHECK, reader_quality.BOT_CHECK),
        (GERMAN_PAYWALL, reader_quality.BLOCKED),
        ("Subscribe now to continue reading.", reader_quality.BLOCKED),
        ("We noticed you're using an ad blocker.", reader_quality.BLOCKED),
    ],
)
def test_notices_are_recognized(text, kind):
    assert reader_quality.notice_kind(text) == kind


@pytest.mark.parametrize(
    "text",
    [
        # A page about an ad blocker is not an ad-blocker wall.
        "uBlock Origin is an efficient ad blocker that is easy on memory.",
        "A short note about the weather.",
        "",
        None,
        # A real article may mention subscriptions; its length rules it out.
        ("Paragraph about the topic. " * 120) + "Subscribe now to continue reading.",
    ],
)
def test_ordinary_text_is_not_a_notice(text):
    assert reader_quality.notice_kind(text) is None


@pytest.mark.asyncio
async def test_rendered_text_replaces_a_notice(monkeypatch):
    monkeypatch.setattr(
        scraper_service, "extract_content",
        AsyncMock(return_value={"content": AD_BLOCK_NOTICE, "error": None}),
    )
    rendered = AsyncMock(return_value={"content": ARTICLE, "error": None})
    monkeypatch.setattr(scraper_service, "extract_rendered_content", rendered)

    result = await scraper_service.extract_readable("https://news.example/a")

    assert result["content"] == ARTICLE
    assert result["notice"] is None
    rendered.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_rendered_page_that_repeats_the_notice_is_the_notice(monkeypatch):
    menus = "Home\nNews\nEvents\nPodcasts\nNewsletter\nAdvertise\nContact us\n" * 40
    monkeypatch.setattr(
        scraper_service, "extract_content",
        AsyncMock(return_value={"content": AD_BLOCK_NOTICE, "error": None}),
    )
    monkeypatch.setattr(
        scraper_service, "extract_rendered_content",
        AsyncMock(return_value={"content": menus + AD_BLOCK_NOTICE, "error": None}),
    )

    result = await scraper_service.extract_readable("https://news.example/a")

    assert result["content"] == ""
    assert result["notice"] == reader_quality.BLOCKED


@pytest.mark.asyncio
async def test_a_long_rendered_article_with_a_banner_is_kept(monkeypatch):
    article = ("A full paragraph of the actual article. " * 200) + AD_BLOCK_NOTICE
    monkeypatch.setattr(
        scraper_service, "extract_content",
        AsyncMock(return_value={"content": AD_BLOCK_NOTICE, "error": None}),
    )
    monkeypatch.setattr(
        scraper_service, "extract_rendered_content",
        AsyncMock(return_value={"content": article, "error": None}),
    )

    result = await scraper_service.extract_readable("https://news.example/a")

    assert result["content"] == article.strip()
    assert result["notice"] is None


@pytest.mark.asyncio
async def test_a_notice_is_never_returned_as_text(monkeypatch):
    monkeypatch.setattr(
        scraper_service, "extract_content",
        AsyncMock(return_value={"content": AD_BLOCK_NOTICE, "error": None}),
    )
    monkeypatch.setattr(
        scraper_service, "extract_rendered_content",
        AsyncMock(return_value={"content": "", "error": None}),
    )

    result = await scraper_service.extract_readable("https://news.example/a")

    assert result["content"] == ""
    assert result["notice"] == reader_quality.BLOCKED
    assert result["error"] == reader_quality.MESSAGES[reader_quality.BLOCKED]


@pytest.mark.asyncio
async def test_without_rendering_the_notice_is_still_dropped(monkeypatch):
    monkeypatch.setattr(
        scraper_service, "extract_content",
        AsyncMock(return_value={"content": BOT_CHECK, "error": None}),
    )
    rendered = AsyncMock()
    monkeypatch.setattr(scraper_service, "extract_rendered_content", rendered)

    result = await scraper_service.extract_readable("https://news.example/a", render=False)

    assert result["content"] == ""
    assert result["notice"] == reader_quality.BOT_CHECK
    rendered.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "renders"),
    [
        (None, True),
        ("Website returned HTTP 403", True),
        ("Website returned HTTP 404", False),
        ("Website could not be reached", False),
        ("Website request timed out", False),
    ],
)
async def test_chromium_is_tried_only_when_it_can_help(monkeypatch, error, renders):
    monkeypatch.setattr(
        scraper_service, "extract_content",
        AsyncMock(return_value={"content": "", "error": error}),
    )
    rendered = AsyncMock(return_value={"content": "", "error": None})
    monkeypatch.setattr(scraper_service, "extract_rendered_content", rendered)

    await scraper_service.extract_readable("https://news.example/a")

    assert rendered.await_count == (1 if renders else 0)


@pytest.mark.asyncio
async def test_enrichment_stores_no_notice_and_reports_it(db, monkeypatch):
    bookmark = Bookmark(
        title="Paywalled",
        url="https://paywalled.example/report",
        metadata_status="ready",
        reader_status="pending",
    )
    db.add(bookmark)
    db.commit()
    monkeypatch.setattr(
        scraper_service, "extract_content",
        AsyncMock(return_value={"content": AD_BLOCK_NOTICE, "error": None}),
    )
    PipelineSession = sessionmaker(bind=db.get_bind())
    monkeypatch.setattr("services.bookmark_enrichment_service.SessionLocal", PipelineSession)

    await bookmark_enrichment_service.enrich_bookmark(bookmark.id)

    db.expire_all()
    updated = db.query(Bookmark).filter(Bookmark.id == bookmark.id).one()
    assert updated.scraped_content is None
    assert updated.reader_status == "failed"
    assert reader_quality.MESSAGES[reader_quality.BLOCKED] in updated.analysis_error


@pytest.mark.asyncio
async def test_bulk_enrichment_does_not_start_chromium(db, monkeypatch):
    bookmark = Bookmark(
        title="App shell",
        url="https://app-shell.example",
        metadata_status="ready",
        reader_status="pending",
    )
    db.add(bookmark)
    db.commit()
    monkeypatch.setattr(
        scraper_service, "extract_content",
        AsyncMock(return_value={"content": "", "error": None}),
    )
    rendered = AsyncMock(return_value={"content": ARTICLE, "error": None})
    monkeypatch.setattr(scraper_service, "extract_rendered_content", rendered)
    PipelineSession = sessionmaker(bind=db.get_bind())
    monkeypatch.setattr("services.bookmark_enrichment_service.SessionLocal", PipelineSession)

    await bookmark_enrichment_service.enrich_bookmark(bookmark.id, render_reader=False)

    rendered.assert_not_awaited()


def test_stored_notices_are_released_for_another_attempt(db, monkeypatch):
    from datetime import datetime, timezone

    notice = Bookmark(title="Notice", url="https://notice.example", scraped_content=AD_BLOCK_NOTICE,
                      reader_status="ready", index_status="ready")
    article = Bookmark(title="Article", url="https://article.example", scraped_content=ARTICLE,
                       reader_status="ready", index_status="ready")
    trashed = Bookmark(title="Trashed", url="https://trashed.example", scraped_content=BOT_CHECK,
                       reader_status="ready", deleted_at=datetime.now(timezone.utc))
    db.add_all([notice, article, trashed])
    db.commit()
    dropped = []
    monkeypatch.setattr(
        "services.bookmark_enrichment_service.SessionLocal", sessionmaker(bind=db.get_bind())
    )
    monkeypatch.setattr(
        "services.bookmark_service._drop_vectors", lambda ids: dropped.extend(ids)
    )

    assert bookmark_enrichment_service.release_stored_notices() == 1

    db.expire_all()
    released = db.query(Bookmark).filter(Bookmark.id == notice.id).one()
    assert released.scraped_content is None
    assert released.reader_status == "pending"
    assert released.index_status == "not_requested"
    assert db.query(Bookmark).filter(Bookmark.id == article.id).one().scraped_content == ARTICLE
    assert db.query(Bookmark).filter(Bookmark.id == trashed.id).one().scraped_content == BOT_CHECK
    assert dropped == [notice.id]
    # Nothing is left to match on the next start.
    assert bookmark_enrichment_service.release_stored_notices() == 0


def test_reader_explains_a_notice(client, db):
    created = client.post("/api/bookmarks", json={
        "title": "Paywalled report",
        "url": "https://paywalled-reader.example",
        "source": "manual",
    }).json()

    with patch(
        "routers.bookmarks.scraper_service.extract_content",
        new=AsyncMock(return_value={"content": AD_BLOCK_NOTICE, "error": None}),
    ):
        response = client.get(f"/api/bookmarks/{created['id']}/reader")

    assert response.status_code == 422
    assert response.json()["detail"] == reader_quality.MESSAGES[reader_quality.BLOCKED]
    bookmark = db.query(Bookmark).filter(Bookmark.id == created["id"]).one()
    assert bookmark.scraped_content is None
    assert bookmark.reader_status == "failed"


@pytest.mark.asyncio
async def test_ai_context_says_why_the_page_text_is_missing(db, monkeypatch):
    bookmark = Bookmark(title="Report", url="https://paywalled-ai.example", description="Teaser")
    db.add(bookmark)
    db.commit()
    monkeypatch.setattr(
        scraper_service, "extract_content",
        AsyncMock(return_value={"content": AD_BLOCK_NOTICE, "error": None}),
    )

    context = await brain_context_service.prepare_context(db, bookmark)

    assert "whitelist" not in context
    assert "Description: Teaser" in context
    assert reader_quality.MESSAGES[reader_quality.BLOCKED] in context
