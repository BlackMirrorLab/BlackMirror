"""FastAPI service that scrapes Poseidon and writes titles directly to Turso."""
from __future__ import annotations

import asyncio
import logging
import os
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
import libsql_client
import uvicorn

from main import run_scraper_once
from turso_importer import TursoContentRepository, ensure_poseidon_schema

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / '.env')
logger = logging.getLogger('poseidon.api')


def _read_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {'1', 'true', 'yes', 'on'}


def _read_interval() -> int:
    try:
        return max(0, int(os.getenv('POSEIDON_SCRAPE_INTERVAL_SECONDS', '3600')))
    except ValueError:
        return 3600


async def _run_scrape_loop(app: FastAPI, sink: TursoContentRepository,
                           save_json: bool, json_directory: Path,
                           interval: int, stop_async: asyncio.Event,
                           stop_thread: threading.Event) -> None:
    full_scan_complete = await sink.get_state_async('full_scan_complete') == 'true'
    while not stop_async.is_set():
        cycle_mode = 'full' if not full_scan_complete else 'new-from-first-page'
        app.state.scrape_status = {
            **app.state.scrape_status,
            'state': 'running',
            'cycle_mode': cycle_mode,
            'last_started': datetime.now(timezone.utc).isoformat(),
            'last_error': None,
        }
        try:
            stats = await asyncio.to_thread(
                run_scraper_once,
                sink,
                save_json=save_json,
                json_directory=json_directory,
                stop_event=stop_thread,
                max_pages=None if not full_scan_complete else 1,
                only_new=True,
            )
            if stats['failures']:
                raise RuntimeError(f"Scrape cycle completed with {stats['failures']} errors")
            if not full_scan_complete:
                await sink.set_state_async('full_scan_complete', 'true')
            full_scan_complete = True
            app.state.scrape_status = {
                **app.state.scrape_status,
                'state': 'stopped' if stop_async.is_set() else 'idle',
                'full_scan_complete': full_scan_complete,
                'last_finished': datetime.now(timezone.utc).isoformat(),
                'last_saved': stats['saved'],
                'save_json': save_json,
            }
        except Exception as error:
            logger.exception('Poseidon scrape cycle failed')
            app.state.scrape_status = {
                **app.state.scrape_status,
                'state': 'error',
                'last_finished': datetime.now(timezone.utc).isoformat(),
                'last_error': str(error),
                'full_scan_complete': full_scan_complete,
                'save_json': save_json,
            }

        if stop_async.is_set() or interval == 0:
            break
        try:
            await asyncio.wait_for(stop_async.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    database_url = (os.getenv('TURSO_DATABASE_URL') or '').strip()
    if database_url.startswith('libsql://'):
        database_url = 'https://' + database_url[len('libsql://'):]
    auth_token = (os.getenv('TURSO_AUTH_TOKEN') or '').strip()
    if not database_url or not auth_token:
        raise RuntimeError('Set TURSO_DATABASE_URL and TURSO_AUTH_TOKEN in Scraping/POSEIDONHD2/.env.')

    save_json = _read_bool('POSEIDON_SAVE_JSON', default=False)
    interval = _read_interval()
    json_directory = Path(os.getenv('POSEIDON_JSON_DIRECTORY', str(BASE_DIR / 'data')))
    connection = libsql_client.create_client(database_url, auth_token=auth_token)

    async with connection as database:
        # ensure_poseidon_schema puede fallar si el DNS/Red aún no está listo (Render);
        # se reintenta con espera para no tumbar el servicio en crash-loop.
        for attempt in range(1, 13):
            try:
                await ensure_poseidon_schema(database)
                break
            except Exception as error:
                logger.warning('ensure_poseidon_schema intento %d falló: %r; reintento en 15s', attempt, error)
                await asyncio.sleep(15)

        event_loop = asyncio.get_running_loop()
        sink = TursoContentRepository(database, event_loop)
        app.state.turso_repository = sink
        stop_async = asyncio.Event()
        stop_thread = threading.Event()
        app.state.scrape_status = {
            'state': 'idle',
            'save_json': save_json,
            'interval_seconds': interval,
            'last_started': None,
            'last_finished': None,
            'last_saved': 0,
            'last_error': None,
        }
        task = asyncio.create_task(
            _run_scrape_loop(app, sink, save_json, json_directory, interval, stop_async, stop_thread)
        )
        try:
            yield
        finally:
            stop_async.set()
            stop_thread.set()
            await task


app = FastAPI(title='Poseidon2HD Scraper API', lifespan=lifespan)


@app.api_route('/', methods=['GET', 'HEAD'])
async def health():
    return {'status': 'online', 'service': 'Poseidon2HD', **app.state.scrape_status}


@app.get('/api/status')
async def status():
    return app.state.scrape_status


@app.get('/api/stats')
async def stats():
    counts = await app.state.turso_repository.stats()
    return {
        'peliculas': counts['Pelicula'],
        'series': counts['Serie'],
        'save_json': app.state.scrape_status['save_json'],
    }


if __name__ == '__main__':
    uvicorn.run(app, host='0.0.0.0', port=int(os.getenv('PORT', '8002')))
