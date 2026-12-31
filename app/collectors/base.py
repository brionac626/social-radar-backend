from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel


class CollectionError(Exception):
    def __init__(self, code: str, retry_at: datetime | None = None):
        self.code = code
        self.retry_at = retry_at
        super().__init__(code)


class Reference(BaseModel):
    path: str
    title: str = ""
    date: str = ""
    marker: str = ""
    deleted: bool = False


class Page(BaseModel):
    entries: list[Reference]
    previous: str | None = None
    skipped: int = 0


class Interaction(BaseModel):
    external_id: str
    author: str | None
    interaction_type: Literal["push", "boo", "arrow"]
    content: str
    published_at: datetime


class Article(BaseModel):
    external_id: str
    author: str | None
    title: str | None
    category: str | None
    content: str
    original_url: str
    published_at: datetime
    edited: bool
    comments: list[Interaction]

    @property
    def statistics(self) -> dict[str, int]:
        return {
            k: sum(c.interaction_type == k for c in self.comments)
            for k in ("push", "boo", "arrow")
        } | {"total": len(self.comments)}


class BaseCollector(Protocol):
    requests: int
    source_code: str

    def external_id(self, path: str) -> str: ...
    def reference_path(self, key: str) -> str: ...

    async def validate_access(self, target: str) -> None: ...
    async def fetch_index(self, target: str, cursor: str | None) -> Page: ...
    async def fetch_post(self, reference: Reference) -> str: ...
    def normalize(self, ref: Reference, raw_post: str) -> Article: ...
