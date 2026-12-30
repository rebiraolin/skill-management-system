"""Shared LLM runtime state: the LLM response cache.

Previously completed LLM calls are keyed by a normalized request payload so
identical repeat requests skip provider calls entirely. The cache defaults
to in-memory operation for local development, but can switch to a
database-backed implementation when the app is deployed on a shared
database; that is what keeps caching consistent across multiple API workers
or replicas.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import Boolean, Column, DateTime, Integer, MetaData, String, Table, Text, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.types import JSON
from sqlalchemy import create_engine

from skill_gap_system.shared.llm.base import LLMResponse

logger = logging.getLogger(__name__)

_metadata = MetaData()


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


llm_cache_entries = Table(
    "llm_cache_entries",
    _metadata,
    Column("request_hash", String, primary_key=True),
    Column("request_json", JSON().with_variant(Text(), "sqlite"), nullable=False),
    Column("response_text", Text, nullable=False),
    Column("response_provider", String, nullable=False),
    Column("response_model", String, nullable=False),
    Column("usage_json", JSON().with_variant(Text(), "sqlite"), nullable=False),
    Column("raw_json", JSON().with_variant(Text(), "sqlite"), nullable=False),
    Column("hit_count", Integer, nullable=False, default=0),
    Column("created_at", DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)),
    Column("updated_at", DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)),
)


@dataclass(frozen=True)
class LLMRequestFingerprint:
    task: str
    messages: list[dict]
    temperature: float | None
    max_tokens: int | None

    def to_payload(self) -> dict:
        return {
            "task": self.task,
            "messages": self.messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }

    def cache_key(self) -> str:
        blob = json.dumps(self.to_payload(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class LLMCacheStore(Protocol):
    def get(self, fingerprint: LLMRequestFingerprint) -> LLMResponse | None: ...
    def put(self, fingerprint: LLMRequestFingerprint, response: LLMResponse) -> None: ...


class InMemoryLLMCacheStore:
    def __init__(self):
        self._cache: dict[str, LLMResponse] = {}
        self._request_json: dict[str, dict] = {}
        self._lock = threading.Lock()

    def get(self, fingerprint: LLMRequestFingerprint) -> LLMResponse | None:
        key = fingerprint.cache_key()
        with self._lock:
            cached = self._cache.get(key)
            if cached is None:
                return None
            return LLMResponse(
                text=cached.text,
                provider=cached.provider,
                model=cached.model,
                usage=dict(cached.usage),
                raw=dict(cached.raw),
            )

    def put(self, fingerprint: LLMRequestFingerprint, response: LLMResponse) -> None:
        key = fingerprint.cache_key()
        with self._lock:
            self._cache[key] = LLMResponse(
                text=response.text,
                provider=response.provider,
                model=response.model,
                usage=dict(response.usage),
                raw=dict(response.raw),
            )
            self._request_json[key] = fingerprint.to_payload()


class DatabaseLLMCacheStore:
    def __init__(self, database_url: str):
        self._engine = create_engine(database_url, pool_pre_ping=True)
        try:
            _metadata.create_all(self._engine)
        except SQLAlchemyError as e:
            raise RuntimeError(f"Unable to initialize LLM cache tables: {e}") from e

    def get(self, fingerprint: LLMRequestFingerprint) -> LLMResponse | None:
        request_hash = fingerprint.cache_key()
        with self._engine.begin() as conn:
            row = conn.execute(
                select(
                    llm_cache_entries.c.response_text,
                    llm_cache_entries.c.response_provider,
                    llm_cache_entries.c.response_model,
                    llm_cache_entries.c.usage_json,
                    llm_cache_entries.c.raw_json,
                    llm_cache_entries.c.hit_count,
                ).where(llm_cache_entries.c.request_hash == request_hash)
            ).mappings().first()
            if row is None:
                return None
            conn.execute(
                llm_cache_entries.update()
                .where(llm_cache_entries.c.request_hash == request_hash)
                .values(hit_count=(int(row["hit_count"] or 0) + 1), updated_at=datetime.now(UTC))
            )
            return LLMResponse(
                text=row["response_text"],
                provider=row["response_provider"],
                model=row["response_model"],
                usage=dict(row["usage_json"] or {}),
                raw=dict(row["raw_json"] or {}),
            )

    def put(self, fingerprint: LLMRequestFingerprint, response: LLMResponse) -> None:
        request_hash = fingerprint.cache_key()
        now = datetime.now(UTC)
        payload = fingerprint.to_payload()
        with self._engine.begin() as conn:
            row = conn.execute(
                select(llm_cache_entries.c.request_hash).where(llm_cache_entries.c.request_hash == request_hash)
            ).first()
            if row is None:
                conn.execute(
                    llm_cache_entries.insert().values(
                        request_hash=request_hash,
                        request_json=payload,
                        response_text=response.text,
                        response_provider=response.provider,
                        response_model=response.model,
                        usage_json=dict(response.usage),
                        raw_json=dict(response.raw),
                        hit_count=0,
                        created_at=now,
                        updated_at=now,
                    )
                )
            else:
                conn.execute(
                    llm_cache_entries.update()
                    .where(llm_cache_entries.c.request_hash == request_hash)
                    .values(
                        request_json=payload,
                        response_text=response.text,
                        response_provider=response.provider,
                        response_model=response.model,
                        usage_json=dict(response.usage),
                        raw_json=dict(response.raw),
                        updated_at=now,
                    )
                )


def _normalize_backend_name(name: str | None) -> str:
    value = (name or "auto").strip().lower()
    if value in {"in-memory", "local", "mem"}:
        return "memory"
    return value


def should_use_database_backend(preference: str | None, database_url: str | None) -> bool:
    pref = _normalize_backend_name(preference)
    if pref == "memory":
        return False
    if pref == "database":
        return True
    if pref != "auto":
        logger.warning("Unknown LLM backend '%s'; falling back to memory", preference)
        return False
    if not database_url:
        return False
    return database_url.startswith(("postgresql", "postgres", "sqlite"))


def build_cache_store(*, backend: str | None = None, database_url: str | None = None) -> LLMCacheStore | None:
    if should_use_database_backend(backend, database_url):
        try:
            return DatabaseLLMCacheStore(database_url=database_url or "")
        except Exception as e:
            logger.warning("Falling back to in-memory LLM cache because database-backed cache could not be initialized: %s", e)
    if _normalize_backend_name(backend) in {"memory", "auto"}:
        return InMemoryLLMCacheStore()
    return None
