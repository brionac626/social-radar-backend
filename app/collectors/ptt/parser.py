import hashlib
import json
import re
import unicodedata
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag

from app.collectors.base import Article, CollectionError, Interaction, Page, Reference
from app.services.pseudonym import pseudonym

TZ = ZoneInfo("Asia/Taipei")
TYPES: dict[str, Literal["push", "boo", "arrow"]] = {
    "推": "push",
    "噓": "boo",
    "→": "arrow",
}
ARTICLE = r"M\.[0-9]+\.A\.[A-Za-z0-9]+\.html"


def clean(value: str) -> str:
    text = unicodedata.normalize("NFC", value.replace("\r", ""))
    text = re.sub(r"\x1b\[[0-9;]*m|[\x00-\x08\x0b-\x1f\x7f]", "", text)
    text = re.sub(
        r"(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)|(?:[a-fA-F0-9]{0,4}:){3,}[a-fA-F0-9]{0,4}",
        "[已遮蔽]",
        text,
    )
    return "\n".join(line.rstrip() for line in text.splitlines()).strip()


def field(node: Tag, selector: str) -> str:
    part = node.select_one(selector)
    return clean(part.get_text()) if part else ""


def document(html: str) -> BeautifulSoup:
    if re.search(r"<html\b", html, re.IGNORECASE) and not re.search(
        r"</html\s*>", html, re.IGNORECASE
    ):
        raise CollectionError("TRUNCATED_DOCUMENT")
    soup = BeautifulSoup(html, "lxml")
    if soup.select_one(
        '.over18-notice, form[action*="over18"], input[type=password], #challenge-form, .g-recaptcha, #cf-challenge-running'
    ) or re.search(
        r"年滿十八歲|我已滿十八歲|請先登入|captcha|just a moment|cf-chl-",
        str(soup.title),
        re.IGNORECASE,
    ):
        raise CollectionError("ACCESS_DENIED")
    return soup


def index_page(board: str, html: str) -> Page:
    soup = document(html)
    container = soup.select_one(".r-list-container")
    if not container or not container.select_one(".r-ent"):
        raise CollectionError("INVALID_INDEX")
    result = Page(entries=[])
    for item in container.select(".r-ent, .r-list-sep"):
        if "r-list-sep" in item.get_attribute_list("class"):
            break
        link = item.select_one(".title a")
        if not link:
            if not item.select_one(".title"):
                raise CollectionError("INVALID_INDEX")
            result.skipped += 1
            continue
        path = str(link.get("href", ""))
        if not re.fullmatch(f"/bbs/{re.escape(board)}/{ARTICLE}", path):
            raise CollectionError("INVALID_LINK")
        title = field(item, ".title")
        result.entries.append(
            Reference(
                path=path,
                title=title,
                date=field(item, ".date"),
                marker=field(item, ".nrec"),
                deleted=item.select_one(".deleted") is not None
                and bool(re.match(r"^\(本文已被刪除|^\(已被刪除", title)),
            )
        )
    result.entries.reverse()
    for a in soup.select(".btn-group-paging a[href]"):
        if "上頁" in a.get_text():
            path = str(a["href"])
            if not re.fullmatch(rf"/bbs/{re.escape(board)}/index\d+\.html", path):
                raise CollectionError("INVALID_LINK")
            result.previous = path
    return result


def time_of(text: str, ref: Reference) -> datetime:
    try:
        if text:
            return datetime.strptime(text, "%a %b %d %H:%M:%S %Y").replace(tzinfo=TZ)
        return datetime.fromtimestamp(int(ref.path.split(".")[1]), TZ)
    except (IndexError, ValueError, OverflowError, OSError) as exc:
        raise CollectionError("INVALID_DATE") from exc


def comment_time(value: str, posted: datetime) -> datetime:
    match = re.search(r"(\d{2})/(\d{2})\s+(\d{2}):(\d{2})\s*$", value)
    if match:
        for year in [posted.year, posted.year + 1]:
            try:
                month, day, hour, minute = map(int, match.groups())
                ts = datetime(year, month, day, hour, minute, tzinfo=TZ)
            except ValueError:
                continue
            if posted.replace(second=0) <= ts <= posted + timedelta(
                days=366
            ) and ts <= datetime.now(TZ) + timedelta(minutes=5):
                return ts.astimezone(UTC)
    raise CollectionError("INVALID_COMMENT_DATE")


def account(secret: bytes, value: str) -> str | None:
    match = re.match(r"^([a-zA-Z0-9_]+)(?:\s|$)", value)
    return pseudonym(secret, "ptt", match[1] if match else "")


def comments(main: Tag, posted: datetime, secret: bytes, key: str) -> list[Interaction]:
    counts: Counter[str] = Counter()
    result = []
    if len(main.select(".push")) != len(main.select(".push-content")):
        raise CollectionError("PARTIAL_COMMENTS")
    for row in main.select(".push"):
        kind = TYPES.get(field(row, ".push-tag"))
        if not kind or not row.select_one(".push-content"):
            raise CollectionError("PARTIAL_COMMENTS")
        text = field(row, ".push-content").removeprefix(":").strip()
        author = account(secret, field(row, ".push-userid"))
        when = comment_time(field(row, ".push-ipdatetime"), posted)
        signature = hashlib.sha256(
            json.dumps([key, author, kind, when.isoformat(), text]).encode()
        ).hexdigest()
        counts[signature] += 1
        result.append(
            Interaction(
                external_id=f"{signature}:{counts[signature]}",
                author=author,
                interaction_type=kind,
                content=text,
                published_at=when,
            )
        )
    return result


def article(ref: Reference, html: str, secret: bytes) -> Article:
    main = document(html).select_one("#main-content")
    if len(re.findall(r"<div\b", html, re.IGNORECASE)) > len(
        re.findall(r"</div\s*>", html, re.IGNORECASE)
    ):
        raise CollectionError("TRUNCATED_DOCUMENT")
    if (
        main is None
        or not main.select_one(".article-metaline")
        or main.select_one(".push-content:has(script), .push-warning")
    ):
        raise CollectionError("INVALID_ARTICLE")
    meta = {
        field(x, ".article-meta-tag"): field(x, ".article-meta-value")
        for x in main.select(".article-metaline")
    }
    if not {"作者", "標題", "時間"}.intersection(meta):
        raise CollectionError("INVALID_ARTICLE")
    posted = time_of(meta.get("時間", ""), ref)
    key = ref.path.removeprefix("/bbs/").removesuffix(".html")
    title = meta.get("標題") or ref.title
    category = re.search(r"\[([^\]]+)\]", title)
    replies = comments(main, posted, secret, key)
    for tag in main.select(
        ".article-metaline,.article-metaline-right,.push,script,style"
    ):
        tag.decompose()
    raw = main.get_text()
    body = re.split(r"(?m)^(?:--\s*$|※ (?:發信站|文章網址|編輯))", raw)[0]
    body = re.sub(r"(?m)^※ 引述.*$", "引用：", body)
    body = re.sub(r"(?m)^:\s?", "> ", body)
    if not clean(body) and not replies:
        raise CollectionError("INVALID_ARTICLE")
    return Article(
        external_id=key,
        title=title or None,
        category=category[1] if category else None,
        author=account(secret, meta.get("作者", "")),
        content=clean(body),
        edited="※ 編輯" in raw,
        original_url="https://www.ptt.cc" + ref.path,
        published_at=posted.astimezone(UTC),
        comments=replies,
    )
