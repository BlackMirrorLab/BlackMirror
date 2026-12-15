import asyncio
import logging
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
import uvicorn

from database import init_db, count_animes, get_all_animes_basic
from animeav1_scraper import run_full_and_watch_async, parse_args, setup_logging, LOG_FILE

app_state = {"task": None}


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging(LOG_FILE, level=logging.INFO)

    # init_db puede fallar si el DNS/Red aún no está listo (p. ej. arranque en Render);
    # se reintenta con espera para no tumbar el servicio en crash-loop.
    for intento in range(1, 13):
        try:
            await init_db()
            break
        except Exception as e:
            logging.getLogger("animeav1.api").warning(
                "init_db intento %d falló: %r; reintento en 15s", intento, e
            )
            await asyncio.sleep(15)

    # Preparamos los argumentos por defecto (full-and-watch)

    args = parse_args([])

    logging.getLogger("animeav1.api").info("Arrancando el scraper AnimeAV1 en segundo plano...")
    app_state["task"] = asyncio.create_task(run_full_and_watch_async(args))

    yield

    app_state["task"].cancel()
    try:
        await app_state["task"]
    except asyncio.CancelledError:
        pass


app = FastAPI(title="AnimeAV1 API Scraper", lifespan=lifespan)


@app.api_route("/", methods=["GET", "HEAD"])
def home():
    return {"status": "online", "message": "API de AnimeAV1 funcionando con auto-scraping a Turso."}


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
