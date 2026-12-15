import asyncio
import logging
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
import uvicorn

from database import init_db, count_animes, get_all_animes_basic, token_fingerprint
from animeav1_scraper import run_full_and_watch_async, parse_args, setup_logging, LOG_FILE

app_state = {"task": None, "db_ready": False}


async def _init_db_with_retry() -> bool:
    # init_db puede fallar si la red aún no está lista (p. ej. arranque en Render);
    # se reintenta sin bloquear el arranque del servidor HTTP.
    for intento in range(1, 13):
        try:
            await init_db()
            return True
        except Exception as e:
            logging.getLogger("animeav1.api").warning(
                "init_db intento %d falló: %r; reintento en 15s", intento, e
            )
            await asyncio.sleep(15)
    return False


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging(LOG_FILE, level=logging.INFO)

    # El puerto debe abrir de inmediato: la inicialización de DB corre en la tarea
    # de fondo, no en el lifespan.
    args = parse_args([])

    async def _start_scraper():
        app_state["db_ready"] = await _init_db_with_retry()
        logging.getLogger("animeav1.api").info("Arrancando el scraper AnimeAV1 en segundo plano...")
        await run_full_and_watch_async(args)

    app_state["task"] = asyncio.create_task(_start_scraper())

    yield

    app_state["task"].cancel()
    try:
        await app_state["task"]
    except asyncio.CancelledError:
        pass


app = FastAPI(title="AnimeAV1 API Scraper", lifespan=lifespan)


@app.api_route("/", methods=["GET", "HEAD"])
def home():
    return {
        "status": "online",
        "message": "API de AnimeAV1 funcionando con auto-scraping a Turso.",
        "db_ready": app_state["db_ready"],
        "turso": token_fingerprint(),
    }


@app.get("/api/animes")
async def get_animes():
    data = await get_all_animes_basic()
    return data


@app.get("/api/stats")
async def get_stats():
    count = await count_animes()
    return {"animes_en_turso": count}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8001")), reload=False)
