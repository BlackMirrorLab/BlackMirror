"""Turso persistence helpers used by the Poseidon FastAPI service."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Iterable

from content_mapping import map_title_record, merge_series_record, storage_identity

UPSERT_SQL = '''
    INSERT INTO content (slug, content_type, title, poster, total_episodes, details)
    VALUES (?, ?, ?, ?, ?, ?)
    ON CONFLICT(slug, content_type) DO UPDATE SET
        title = excluded.title,
        poster = excluded.poster,
        total_episodes = excluded.total_episodes,
        details = excluded.details
'''

INSERT_ONLY_SQL = '''
    INSERT INTO content (slug, content_type, title, poster, total_episodes, details)
    VALUES (?, ?, ?, ?, ?, ?)
    ON CONFLICT(slug, content_type) DO NOTHING
'''


async def ensure_poseidon_schema(client) -> None:
    await client.execute('''
        CREATE TABLE IF NOT EXISTS content (
            slug TEXT NOT NULL,
            content_type TEXT NOT NULL,
            title TEXT NOT NULL,
            poster TEXT,
            total_episodes INTEGER DEFAULT 1,
            details TEXT NOT NULL,
            PRIMARY KEY (slug, content_type)
        )
    ''')
    schema = await client.execute('PRAGMA table_info(content)')
    primary_keys = {row[1]: int(row[5]) for row in schema.rows}
    if primary_keys.get('slug') != 1 or primary_keys.get('content_type') != 2:
        raise RuntimeError('Run `npm run db:setup` from server/ before starting Poseidon API.')
    legacy = await client.execute(
        "SELECT COUNT(*) FROM content WHERE lower(content_type) IN ('movie', 'series')"
    )
    if int(legacy.rows[0][0]) > 0:
        raise RuntimeError('Run `npm run db:setup` to migrate legacy movie/series type labels.')
    await client.execute('CREATE INDEX IF NOT EXISTS idx_content_type_title ON content(content_type, title)')
    await client.execute('''
        CREATE TABLE IF NOT EXISTS poseidon_sync_state (
            state_key TEXT PRIMARY KEY,
            state_value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    ''')


async def poseidon_title_exists(client, raw_type: str, identifier: Any, source_slug: str) -> bool:
    identity = storage_identity(raw_type, identifier, source_slug)
    if identity is None:
        return False
    slug, content_type = identity
    result = await client.execute(
        'SELECT 1 FROM content WHERE slug = ? AND content_type = ?',
        (slug, content_type),
    )
    return bool(result.rows)


async def save_poseidon_record(client, raw: dict[str, Any]) -> dict[str, Any] | None:
    record = map_title_record(raw)
    if record is None:
        return None

    if record['content_type'] == 'Serie':
        existing = await client.execute(
            'SELECT details FROM content WHERE slug = ? AND content_type = ?',
            (record['slug'], 'Serie'),
        )
        if existing.rows:
            raw_details = existing.rows[0][0]
            existing_details = json.loads(raw_details) if isinstance(raw_details, str) else raw_details
            record = merge_series_record(existing_details, record)

    await client.execute(
        UPSERT_SQL,
        (
            record['slug'],
            record['content_type'],
            record['title'],
            record['poster'],
            record['total_episodes'],
            json.dumps(record['details'], ensure_ascii=False),
        ),
    )
    return record


async def save_poseidon_records(client, titles: Iterable[dict[str, Any]]) -> tuple[int, int]:
    saved = 0
    skipped = 0
    for title in titles:
        if await save_poseidon_record(client, title) is None:
            skipped += 1
        else:
            saved += 1
    return saved, skipped


class TursoContentRepository:
    """Synchronous sink for the scraper's worker threads and async Turso client."""

    def __init__(self, client, event_loop: asyncio.AbstractEventLoop):
        self.client = client
        self.event_loop = event_loop
        self._write_lock = asyncio.Lock()

    def save(self, raw: dict[str, Any]) -> dict[str, Any] | None:
        return self._submit(self._save(raw))

    def save_new(self, raw: dict[str, Any]) -> dict[str, Any] | None:
        return self._submit(self._save_new(raw))

    def contains_listing(self, raw_type: str, identifier: Any, source_slug: str) -> bool:
        return self._submit(self._contains_listing(raw_type, identifier, source_slug))

    async def get_state_async(self, key: str) -> Optional[str]:
        return await self._get_state(key)

    async def set_state_async(self, key: str, value: str) -> None:
        await self._set_state(key, value)

    def _submit(self, coroutine):
        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None
        if running_loop is self.event_loop:
            raise RuntimeError('Call the synchronous Turso repository from a scraper worker thread.')
        future = asyncio.run_coroutine_threadsafe(coroutine, self.event_loop)
        return future.result(timeout=120)

    async def _save(self, raw: dict[str, Any]) -> dict[str, Any] | None:
        async with self._write_lock:
            return await save_poseidon_record(self.client, raw)

    async def _contains_listing(self, raw_type: str, identifier: Any, source_slug: str) -> bool:
        identity = storage_identity(raw_type, identifier, source_slug)
        if identity is None:
            return False
        slug, content_type = identity
        async with self._write_lock:
            result = await self.client.execute(
                'SELECT 1 FROM content WHERE slug = ? AND content_type = ?',
                (slug, content_type),
            )
        return bool(result.rows)

    async def _get_state(self, key: str) -> Optional[str]:
        async with self._write_lock:
            result = await self.client.execute(
                'SELECT state_value FROM poseidon_sync_state WHERE state_key = ?',
                (key,),
            )
        return result.rows[0][0] if result.rows else None

    async def _set_state(self, key: str, value: str) -> None:
        async with self._write_lock:
            await self.client.execute(
                '''
                INSERT INTO poseidon_sync_state (state_key, state_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(state_key) DO UPDATE SET
                    state_value = excluded.state_value,
                    updated_at = excluded.updated_at
                ''',
                (key, value, datetime.now(timezone.utc).isoformat()),
            )

    async def _save_new(self, raw: dict[str, Any]) -> dict[str, Any] | None:
        record = map_title_record(raw)
        if record is None:
            return None
        async with self._write_lock:
            exists = await self.client.execute(
                'SELECT 1 FROM content WHERE slug = ? AND content_type = ?',
                (record['slug'], record['content_type']),
            )
            if exists.rows:
                return None
            await self.client.execute(
                INSERT_ONLY_SQL,
                (
                    record['slug'], record['content_type'], record['title'], record['poster'],
                    record['total_episodes'], json.dumps(record['details'], ensure_ascii=False),
                ),
            )
        return record

    async def stats(self) -> dict[str, int]:
        async with self._write_lock:
            result = await self.client.execute(
                "SELECT content_type, COUNT(*) AS total FROM content "
                "WHERE content_type IN ('Pelicula', 'Serie') GROUP BY content_type"
            )
        counts = {row[0]: int(row[1]) for row in result.rows}
        return {'Pelicula': counts.get('Pelicula', 0), 'Serie': counts.get('Serie', 0)}
