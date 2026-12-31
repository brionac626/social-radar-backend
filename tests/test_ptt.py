import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from app.collectors.base import CollectionError
from app.collectors.ptt.client import PttCollector
from app.collectors.ptt.parser import TZ, article, index_page
from app.core.config import Settings
from app.services.pseudonym import pseudonym
from app.services.seed import BOARDS

FIX = Path(__file__).parent / "fixtures/ptt"
INDEX = (FIX / "index.html").read_text()
HTML = (FIX / "article.html").read_text()


@pytest.mark.parametrize("board", BOARDS)
def test_six_boards(board):
    page = index_page(board, INDEX.replace("BOARD", board))
    assert (
        page.skipped == 1
        and len(page.entries) == 1
        and page.previous == f"/bbs/{board}/index12.html"
    )
    ref = page.entries[0]
    assert ref.marker == "爆"
    sample = HTML.replace("SyntheticA (Demo)", "") if board == "Stock" else HTML
    if board == "C_Chat":
        sample = sample.replace("Tue Dec 31 23:30:00 2024", "")
    parsed = article(ref, sample, b"key")
    assert (
        parsed.published_at.year == 2024
        and parsed.comments[0].published_at.astimezone(TZ).year == 2025
        and parsed.comments[0].published_at.isoformat() == "2024-12-31T16:01:00+00:00"
    )
    assert (
        parsed.edited and parsed.category == "討論" and "> 這是引用" in parsed.content
    )
    assert (
        "Synthetic" not in parsed.model_dump_json()
        and "192.0.2" not in parsed.model_dump_json()
    )
    assert parsed.statistics == {"push": 1, "boo": 1, "arrow": 1, "total": 3}
    assert parsed.comments[-1].author is None and parsed.comments[-1].content == ""
    if board == "Stock":
        assert parsed.author is None
    assert pseudonym(b"key", "threads", "SyntheticB") != parsed.comments[0].author
    with pytest.raises(CollectionError):
        article(ref, HTML.replace("00:03", "31:88"), b"key")


@pytest.mark.parametrize(
    "doc",
    [
        "<form action='/ask/over18'></form>",
        "<input type=password>",
        "<title>Captcha</title>",
        "<div>changed</div>",
    ],
)
def test_refuse(doc):
    with pytest.raises(CollectionError):
        index_page("Stock", doc)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (403, "ACCESS_DENIED"),
        (429, "RATE_LIMITED"),
        (302, "ACCESS_DENIED"),
        (503, "UPSTREAM_ERROR"),
        (0, "NETWORK_ERROR"),
        (404, "NOT_FOUND"),
    ],
)
async def test_status(status, expected, monkeypatch):
    delay = AsyncMock()
    monkeypatch.setattr(asyncio, "sleep", delay)

    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if not status:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(
            status, headers={"Retry-After": "120", "Location": "https://example.org/"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        c = PttCollector(
            Settings(database_password="fake", ptt_enabled=True), client, b"key"
        )
        await c.validate_access("Stock")
        with pytest.raises(CollectionError) as exc:
            await c.fetch_index("Stock", None)
        assert exc.value.code == expected
        if status == 429:
            assert exc.value.retry_at
        assert c.requests == (4 if status in (503, 0) else 2)
        assert delay.await_args_list[0].args[0] > 2


async def test_rules():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, text="User-agent: *\nDisallow: /bbs/")
        )
    ) as client:
        c = PttCollector(
            Settings(database_password="fake", ptt_enabled=True), client, b"k"
        )
        with pytest.raises(CollectionError):
            await c.validate_access("Stock")
        assert c.requests == 1
