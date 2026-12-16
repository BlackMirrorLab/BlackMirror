import json
import os
from urllib.parse import urlparse

import libsql_client
from dotenv import load_dotenv

load_dotenv()

TURSO_URL = os.getenv('TURSO_DATABASE_URL', 'file:animeav1_local.db').strip()
if TURSO_URL.startswith('libsql://'):
    TURSO_URL = 'https://' + TURSO_URL[len('libsql://'):]
TURSO_TOKEN = os.getenv('TURSO_AUTH_TOKEN', '').strip()


def token_fingerprint() -> dict:
    """Diagnóstico seguro del token en uso: longitud y hash, sin exponer el valor."""
    import hashlib
    return {
        'url': TURSO_URL,
        'token_length': len(TURSO_TOKEN),
        'token_sha256_prefix': hashlib.sha256(TURSO_TOKEN.encode()).hexdigest()[:16] if TURSO_TOKEN else None,
    }



def get_client():
    if 'file:' in TURSO_URL:
        return libsql_client.create_client(TURSO_URL)
    return libsql_client.create_client(TURSO_URL, auth_token=TURSO_TOKEN)


async def init_db():
    async with get_client() as client:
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
            raise RuntimeError('Run `npm run db:setup` in server/ to migrate the content primary key.')
        await client.execute('CREATE INDEX IF NOT EXISTS idx_content_type_title ON content(content_type, title)')


def _provider_to_dict(provider):
    url = provider.url or provider.url_raw or ''
    return {
        'nombre': provider.nombre,
        'url': url,
        'dominio': urlparse(url).netloc or None,
        'metodo_decodificacion': provider.metodo_decodificacion.value,
        'tipo': provider.tipo.value,
        'resoluciones': provider.resoluciones or [],
    }


def _chapter_to_dict(chapter):
    return {
        'numero': chapter.numero,
        'titulo': chapter.titulo or f'Episodio {chapter.numero}',
        'url': chapter.url_origen,
        'proveedores': [_provider_to_dict(provider) for provider in chapter.proveedores],
        'descargas': [_provider_to_dict(provider) for provider in chapter.descargas],
    }


async def save_anime_to_turso(anime_obj):
    slug = anime_obj.id
    title = anime_obj.titulo
    poster = anime_obj.foto_portada or ''
    status = anime_obj.estado.value if hasattr(anime_obj.estado, 'value') else str(anime_obj.estado)
    genres = [genre.nombre for genre in anime_obj.generos if genre.nombre]
    chapters = [
        _chapter_to_dict(chapter)
        for season in anime_obj.temporadas
        for chapter in season.capitulos
    ]
    details = {
        'slug': slug,
        'titulo': title,
        'portada': poster,
        'descripcion': anime_obj.descripcion or '',
        'backdrop': '',
        'estado': status,
        'categorias': genres,
        'capitulos': chapters,
    }

    async with get_client() as client:
        await client.execute(
            '''
            INSERT INTO content (slug, content_type, title, poster, total_episodes, details)
            VALUES (?, 'anime', ?, ?, ?, ?)
            ON CONFLICT(slug, content_type) DO UPDATE SET
                title=excluded.title,
                poster=excluded.poster,
                total_episodes=excluded.total_episodes,
                details=excluded.details
            ''',
            (slug, title, poster, len(chapters), json.dumps(details, ensure_ascii=False))
        )


async def get_anime_details_from_turso(slug):
    async with get_client() as client:
        result = await client.execute(
            "SELECT details FROM content WHERE slug = ? AND content_type = 'anime'",
            (slug,)
        )
        if not result.rows:
            return None
        raw = result.rows[0][0]
        return json.loads(raw) if isinstance(raw, str) else raw


async def upsert_episode_to_turso(slug, chapter):
    async with get_client() as client:
        result = await client.execute(
            "SELECT details FROM content WHERE slug = ? AND content_type = 'anime'",
            (slug,)
        )
        if not result.rows:
            return False

        raw = result.rows[0][0]
        details = json.loads(raw) if isinstance(raw, str) else raw
        chapters = details.get('capitulos') or []
        new_chapter = _chapter_to_dict(chapter)
        replaced = False
        for index, existing in enumerate(chapters):
            if existing.get('numero') == new_chapter['numero']:
                chapters[index] = new_chapter
                replaced = True
                break
        if not replaced:
            chapters.append(new_chapter)
        chapters.sort(key=lambda item: item.get('numero', 0))
        details['capitulos'] = chapters

        await client.execute(
            "UPDATE content SET total_episodes = ?, details = ? WHERE slug = ? AND content_type = 'anime'",
            (len(chapters), json.dumps(details, ensure_ascii=False), slug)
        )
        return True


async def count_animes():
    async with get_client() as client:
        rs = await client.execute("SELECT COUNT(*) FROM content WHERE content_type = 'anime'")
        return rs.rows[0][0]


async def get_all_animes_basic():
    async with get_client() as client:
        rs = await client.execute('''
            SELECT title, slug, poster, total_episodes
            FROM content
            WHERE content_type = 'anime'
        ''')
        return [
            {
                'titulo': row[0],
                'slug': row[1],
                'portada': row[2],
                'capitulos_total': row[3]
            }
            for row in rs.rows
        ]
