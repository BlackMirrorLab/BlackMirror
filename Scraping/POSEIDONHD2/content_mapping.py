"""Convert Poseidon scraper records to the application's Turso/API shape."""
from __future__ import annotations

import re
from typing import Any, Optional
from urllib.parse import urlparse

TYPE_MAP = {
    'pelicula': ('movie', 'Pelicula'),
    'movie': ('movie', 'Pelicula'),
    'serie': ('series', 'Serie'),
    'series': ('series', 'Serie'),
}


def _number(value: Any, fallback: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _map_provider(provider: dict[str, Any]) -> Optional[dict[str, Any]]:
    url = provider.get('iframe') or provider.get('url')
    if not isinstance(url, str) or not url.strip():
        return None
    return {
        'nombre': provider.get('nombre') or 'Proveedor',
        'url': url.strip(),
        'dominio': provider.get('dominio') or urlparse(url).netloc,
        'tipo': provider.get('tipo') or 'video',
        'idioma': provider.get('idioma'),
        'calidad': provider.get('calidad'),
    }


def _map_chapter(raw: dict[str, Any], season_number: Optional[int] = None) -> dict[str, Any]:
    providers = [
        mapped for provider in (raw.get('proveedores') or [])
        if isinstance(provider, dict)
        if (mapped := _map_provider(provider)) is not None
    ]
    downloads = [provider for provider in providers if provider.get('tipo') == 'download']
    streams = [provider for provider in providers if provider.get('tipo') != 'download']
    chapter_number = _number(raw.get('numero'), 1)
    chapter = {
        'numero': chapter_number,
        'titulo': raw.get('titulo') or f'Episodio {chapter_number}',
        'url': raw.get('url_origen') or '',
        'fecha_emision': raw.get('fecha_emision'),
        'miniatura': raw.get('miniatura'),
        'tmdb_id': raw.get('tmdb_id'),
        'proveedores': streams,
        'descargas': downloads,
    }
    if season_number is not None:
        chapter['temporada_numero'] = season_number
    return chapter


def storage_identity(raw_type: str, identifier: Any, source_slug: str) -> Optional[tuple[str, str]]:
    mapped_type = TYPE_MAP.get(str(raw_type or '').lower())
    if mapped_type is None:
        return None
    api_type, database_type = mapped_type
    safe_identifier = re.sub(r'[^A-Za-z0-9_-]+', '-', str(identifier or source_slug).strip()).strip('-') or 'title'
    return f'poseidon-{api_type}-{safe_identifier}', database_type


def map_title_record(raw: dict[str, Any]) -> Optional[dict[str, Any]]:
    raw_type = str(raw.get('tipo') or '').lower()
    mapped_type = TYPE_MAP.get(raw_type)
    source_slug = raw.get('slug')
    if mapped_type is None or not isinstance(source_slug, str) or not source_slug.strip():
        return None

    api_type = mapped_type[0]
    storage_identity_result = storage_identity(raw_type, raw.get('tmdb_id'), source_slug)
    if storage_identity_result is None:
        return None
    storage_slug, database_type = storage_identity_result
    title = raw.get('titulo') or raw.get('titulo_original') or source_slug.replace('-', ' ').title()
    poster = raw.get('poster') or ''
    backdrop = raw.get('backdrop') or poster
    description = raw.get('descripcion') or ''
    source_url = raw.get('url_origen') or ''

    seasons: list[dict[str, Any]] = []
    chapters: list[dict[str, Any]] = []
    details_providers: list[dict[str, Any]] = []
    details_downloads: list[dict[str, Any]] = []
    if api_type == 'movie':
        providers = [
            mapped for provider in (raw.get('proveedores') or [])
            if isinstance(provider, dict)
            if (mapped := _map_provider(provider)) is not None
        ]
        details_downloads = [provider for provider in providers if provider.get('tipo') == 'download']
        details_providers = [provider for provider in providers if provider.get('tipo') != 'download']
        chapters = [{
            'numero': 1,
            'titulo': title,
            'url': source_url,
            'proveedores': details_providers,
            'descargas': details_downloads,
        }]
        chapter_count = 1
    else:
        raw_seasons = [season for season in (raw.get('temporadas') or []) if isinstance(season, dict)]
        raw_seasons.sort(key=lambda season: _number(season.get('numero'), 0))
        for raw_season in raw_seasons:
            season_number = _number(raw_season.get('numero'), 0)
            raw_episodes = [
                episode for episode in (raw_season.get('episodios') or [])
                if isinstance(episode, dict)
            ]
            raw_episodes.sort(key=lambda episode: _number(episode.get('numero'), 0))
            season_chapters = [_map_chapter(episode, season_number) for episode in raw_episodes]
            seasons.append({
                'numero': season_number,
                'titulo': raw_season.get('titulo') or f'Temporada {season_number}',
                'capitulos': season_chapters,
            })
            chapters.extend(season_chapters)
        chapter_count = len(chapters)

    details = {
        'slug': storage_slug,
        'slug_origen': source_slug.strip(),
        'url': source_url,
        'url_origen': source_url,
        'titulo': title,
        'portada': poster,
        'backdrop': backdrop,
        'descripcion': description,
        'sinopsis_corta': description,
        'estado': raw.get('estado') or '',
        'tipo': database_type,
        'temporada': f'{len(seasons)} temporadas' if seasons else str(raw.get('anio') or ''),
        'vistas': str(raw.get('votos') or ''),
        'content_type': api_type,
        'categorias': raw.get('categorias') or [],
        'proveedores': details_providers,
        'descargas': details_downloads,
        'capitulos': chapters,
        'temporadas': seasons,
        'anio': raw.get('anio'),
        'calificacion': raw.get('calificacion'),
        'votos': raw.get('votos'),
        'runtime': raw.get('runtime'),
        'actores': raw.get('actores') or [],
    }
    return {
        'slug': storage_slug,
        'content_type': database_type,
        'title': title,
        'poster': poster,
        'total_episodes': chapter_count,
        'details': details,
    }


def merge_series_record(existing_details: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    if incoming.get('content_type') != 'Serie':
        return incoming

    incoming_details = incoming.get('details') or {}
    season_map: dict[int, dict[str, Any]] = {}
    for details in (existing_details, incoming_details):
        for raw_season in details.get('temporadas') or []:
            if not isinstance(raw_season, dict):
                continue
            season_number = _number(raw_season.get('numero'), 0)
            current = season_map.setdefault(season_number, {
                'numero': season_number,
                'titulo': raw_season.get('titulo') or f'Temporada {season_number}',
                'capitulos': {},
            })
            current['titulo'] = raw_season.get('titulo') or current['titulo']
            for raw_chapter in raw_season.get('capitulos') or []:
                if not isinstance(raw_chapter, dict):
                    continue
                chapter_number = _number(raw_chapter.get('numero'), 1)
                previous = current['capitulos'].get(chapter_number, {})
                merged = {**previous, **raw_chapter, 'numero': chapter_number}
                for field in ('url', 'miniatura'):
                    if not merged.get(field) and previous.get(field):
                        merged[field] = previous[field]
                if not raw_chapter.get('titulo') and previous.get('titulo'):
                    merged['titulo'] = previous['titulo']
                for field in ('proveedores', 'descargas'):
                    provider_map = {}
                    for provider in (previous.get(field) or []) + (raw_chapter.get(field) or []):
                        if not isinstance(provider, dict):
                            continue
                        key = (provider.get('url') or '', provider.get('nombre') or '')
                        provider_map[key] = {**provider_map.get(key, {}), **provider}
                    merged[field] = list(provider_map.values())
                current['capitulos'][chapter_number] = merged

    seasons = []
    flattened = []
    for season_number in sorted(season_map):
        season = season_map[season_number]
        chapters = [season['capitulos'][key] for key in sorted(season['capitulos'])]
        seasons.append({
            'numero': season_number,
            'titulo': season['titulo'],
            'capitulos': chapters,
        })
        flattened.extend(chapters)

    details = {
        **existing_details,
        **{key: value for key, value in incoming_details.items() if value not in (None, '', [], {})},
    }
    details.update({
        'temporadas': seasons,
        'capitulos': flattened,
        'temporada': f'{len(seasons)} temporadas',
        'content_type': 'series',
        'tipo': 'Serie',
    })
    return {**incoming, 'details': details, 'total_episodes': len(flattened)}
