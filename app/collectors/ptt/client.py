import asyncio
import re
import time
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

import httpx
from protego import Protego
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.collectors.base import Article, CollectionError, Page, Reference
from app.collectors.ptt.parser import ARTICLE, article, index_page
from app.core.config import Settings

AGENT = "SocialRadar"


class Transient(CollectionError):
    pass


def retry_time(value: str) -> datetime:
    now = datetime.now(UTC)
    try:
        until = (
            now + timedelta(seconds=int(value))
            if value.isdigit()
            else parsedate_to_datetime(value).astimezone(UTC)
        )
        return max(now + timedelta(seconds=3), until)
    except (TypeError, ValueError, OverflowError):
        return now + timedelta(minutes=15)


class PttCollector:
    source_code = "ptt"

    def external_id(self, path: str) -> str:
        return path.removeprefix("/bbs/").removesuffix(".html")

    def reference_path(self, key: str) -> str:
        return "/bbs/" + key + ".html"

    def __init__(self, config: Settings, client: httpx.AsyncClient, secret: bytes):
        self.cfg = config
        self.http = client
        self.secret = secret
        self.requests = 0
        self.rules: Protego | None = None
        self.interval = config.ptt_request_interval_seconds
        self.last: float | None = None
        self.board = ""

    async def validate_access(self, target: str) -> None:
        if not self.cfg.ptt_enabled or not re.fullmatch(r"[A-Za-z0-9_]+", target):
            raise CollectionError("ACCESS_DENIED")
        self.board = target
        if self.rules is None:
            raw = await self.get("/robots.txt")
            if not re.search(r"(?im)^user-agent\s*:", raw):
                raise CollectionError("POLICY_UNAVAILABLE")
            self.rules = Protego.parse(raw)
            self.interval = max(self.interval, self.rules.crawl_delay(AGENT) or 0)
        self.check("/bbs/" + target + "/index.html")

    def check(self, path: str) -> None:
        if path == "/robots.txt":
            return
        if (
            not re.fullmatch(
                rf"/bbs/{re.escape(self.board)}/(?:index\d*\.html|{ARTICLE})?", path
            )
            or not self.rules
            or not self.rules.can_fetch(self.cfg.ptt_base_url + path, AGENT)
        ):
            raise CollectionError("ACCESS_DENIED")

    async def request(self, path: str) -> httpx.Response:
        self.check(path)
        if self.last is not None:
            await asyncio.sleep(max(0, self.last + self.interval - time.monotonic()))
        self.requests += 1
        self.last = time.monotonic()
        self.http.cookies.clear()
        try:
            r = await self.http.get(
                self.cfg.ptt_base_url + path,
                headers={"User-Agent": AGENT + "/0.1"},
                follow_redirects=False,
                timeout=self.cfg.ptt_request_timeout_seconds,
            )
        except httpx.HTTPError as exc:
            raise Transient("NETWORK_ERROR") from exc
        if r.status_code >= 500:
            raise Transient("UPSTREAM_ERROR")
        return r

    async def get(self, path: str) -> str:
        retry = AsyncRetrying(
            retry=retry_if_exception_type(Transient),
            stop=stop_after_attempt(self.cfg.ptt_max_retries + 1),
            wait=wait_exponential(multiplier=3),
            reraise=True,
        )
        r: httpx.Response = await retry(self.request, path)
        if r.status_code in (301, 302):
            target = urljoin(str(r.url), r.headers.get("location", ""))
            if (
                path != f"/bbs/{self.board}/index.html"
                or target != self.cfg.ptt_base_url + f"/bbs/{self.board}/"
            ):
                raise CollectionError("ACCESS_DENIED")
            r = await retry(self.request, f"/bbs/{self.board}/")
        if r.status_code == 429:
            raise CollectionError(
                "RATE_LIMITED", retry_time(r.headers.get("Retry-After", ""))
            )
        if r.status_code == 404 and path != "/robots.txt":
            raise CollectionError("NOT_FOUND")
        if r.status_code != 200:
            raise CollectionError("ACCESS_DENIED")
        try:
            return r.content.decode("utf-8-sig")
        except UnicodeError as exc:
            raise CollectionError("INVALID_ENCODING") from exc

    async def fetch_index(self, target: str, cursor: str | None) -> Page:
        return index_page(target, await self.get(cursor or f"/bbs/{target}/index.html"))

    async def fetch_post(self, reference: Reference) -> str:
        return await self.get(reference.path)

    def normalize(self, ref: Reference, raw_post: str) -> Article:
        return article(ref, raw_post, self.secret)
