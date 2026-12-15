#!/usr/bin/env python3
"""One-title, robots-aware Poseidon smoke test; never resolves players or writes Turso."""
from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin
from urllib.robotparser import RobotFileParser

from main import (
    DEFAULT_CONFIG,
    Backend,
    ContentType,
    Episode,
    HttpClientFactory,
    HttpError,
    MappingService,
    NextDataParser,
    Season,
    Series,
    UrlUtils,
)


class SmokeTestError(RuntimeError):
    def __init__(self, message: str, diagnostic: dict | None = None):
        super().__init__(message)
        self.diagnostic = diagnostic or {}


def _load_robots(http, user_agent: str) -> tuple[RobotFileParser | None, str]:
    robots_url = urljoin(DEFAULT_CONFIG.BASE_URL, '/robots.txt')
    try:
        response = http.get(robots_url)
    except HttpError as error:
        if error.last_status == 404:
            return None, 'robots.txt returned 404; no published disallow rules were found.'
        raise PermissionError(f'Could not check robots.txt (HTTP {error.last_status}).') from error

    policy = RobotFileParser()
    policy.set_url(robots_url)
    policy.parse(response.text.splitlines())
    return policy, 'Loaded robots.txt rules.'


def _page_shape(response, page_props: dict) -> dict:
    from bs4 import BeautifulSoup

    list_shapes = {}
    for key, value in page_props.items():
        if isinstance(value, list):
            list_shapes[key] = {
                'count': len(value),
                'first_item_keys': sorted(value[0].keys()) if value and isinstance(value[0], dict) else [],
            }
    soup = BeautifulSoup(response.text, 'html.parser')
    scripts = [
        {'id': script.get('id'), 'type': script.get('type'), 'src': script.get('src')}
        for script in soup.find_all('script')[:12]
    ]
    return {
        'status_code': response.status_code,
        'final_url': response.url,
        'content_type': response.headers.get('Content-Type'),
        'content_encoding': response.headers.get('Content-Encoding'),
        'bytes': len(response.content),
        'html_title': soup.title.get_text(' ', strip=True) if soup.title else None,
        'has_next_data': '__NEXT_DATA__' in response.text,
        'page_props_keys': sorted(page_props.keys()),
        'page_props_lists': list_shapes,
        'script_tags': scripts,
        'body_text_excerpt': soup.get_text(' ', strip=True)[:400],
    }


def _fetch_series(mapper: MappingService, listing, html: str, http, robots_policy,
                  user_agent: str, episode_limit: int) -> tuple[Series, int, int]:
    meta = mapper.series_meta_from_page(html, listing)
    if not meta:
        raise ValueError('Series detail page did not contain the expected thisSerie data.')

    raw_seasons = [season for season in meta.pop('seasons_raw', []) if isinstance(season, dict)]
    valid_season_numbers = []
    for season in raw_seasons:
        try:
            season['number'] = int(season.get('number'))
            valid_season_numbers.append(season['number'])
        except (TypeError, ValueError):
            season['number'] = None
    next_number = max(valid_season_numbers, default=0) + 1
    for season in raw_seasons:
        if season['number'] is None:
            season['number'] = next_number
            next_number += 1
    raw_seasons.sort(key=MappingService._number_sort_key)

    parsed_seasons = []
    episode_pages_requested = 0
    robots_blocked_episodes = 0
    for season in raw_seasons:
        season_number = season['number']
        raw_episodes = [episode for episode in (season.get('episodes') or []) if isinstance(episode, dict)]
        for index, episode in enumerate(raw_episodes, 1):
            try:
                episode['number'] = int(episode.get('number'))
            except (TypeError, ValueError):
                episode['number'] = index
        raw_episodes.sort(key=MappingService._number_sort_key)

        episodes = []
        for preview in raw_episodes:
            episode_slug = (preview.get('url') or {}).get('slug')
            episode_url = UrlUtils.public_episode_url(episode_slug) if episode_slug else ''
            parsed_episode = None
            if episode_url and episode_pages_requested < episode_limit:
                if robots_policy and not robots_policy.can_fetch(user_agent, episode_url):
                    robots_blocked_episodes += 1
                else:
                    time.sleep(random.uniform(DEFAULT_CONFIG.DELAY_MIN, DEFAULT_CONFIG.DELAY_MAX))
                    episode_pages_requested += 1
                    try:
                        episode_response = http.get(episode_url, timeout=DEFAULT_CONFIG.REQUEST_TIMEOUT)
                    except HttpError:
                        episode_response = None
                    if episode_response:
                        parsed_episode = mapper.episode_from_html(
                            episode_response.text,
                            episode_url,
                            fallback=preview,
                        )
            if parsed_episode is None:
                parsed_episode = mapper.episode_from_preview(episode_url, preview)
            if parsed_episode:
                episodes.append(parsed_episode)

        parsed_seasons.append(Season(
            numero=season_number,
            titulo=f'Temporada {season_number}',
            episodios=tuple(episodes),
        ))

    series = Series(
        titulo=meta['titulo'],
        titulo_original=meta['titulo_original'],
        slug=meta['slug'],
        tmdb_id=meta['tmdb_id'],
        anio=meta['anio'],
        calificacion=meta['calificacion'],
        votos=meta['votos'],
        descripcion=meta['descripcion'],
        poster=meta['poster'],
        backdrop=meta['backdrop'],
        url_origen=meta['url_origen'],
        fecha_emision=meta['fecha_emision'],
        actores=meta['actores'],
        temporadas=tuple(parsed_seasons),
    )
    return series, episode_pages_requested, robots_blocked_episodes


def run_smoke_test(content_type: ContentType = ContentType.SERIES,
                   episode_limit: int = 0) -> dict:
    cfg = dataclasses.replace(
        DEFAULT_CONFIG,
        BACKEND=Backend.REQUESTS,
        MAX_RETRIES=1,
        DELAY_MIN=1.0,
        DELAY_MAX=2.0,
        DETAIL_WORKERS=1,
        EPISODE_WORKERS=1,
        RESOLVE_WORKERS=1,
    )
    http = HttpClientFactory.build(cfg)
    parser = NextDataParser(cfg)
    mapper = MappingService(cfg)
    catalog_url = f'{cfg.BASE_URL}{content_type.list_path}'

    try:
        robots_policy, robots_result = _load_robots(http, cfg.USER_AGENT)
        if robots_policy and not robots_policy.can_fetch(cfg.USER_AGENT, catalog_url):
            raise PermissionError('robots.txt disallows the requested catalog path.')

        catalog_response = http.get(catalog_url, timeout=cfg.REQUEST_TIMEOUT)
        page_props = parser.page_props(parser.parse(catalog_response.text))
        listings = mapper.listing_items_from_props(page_props, content_type)
        if not listings:
            diagnostic = _page_shape(catalog_response, page_props)
            raise SmokeTestError(
                f'No {content_type.value} titles were parsed from the first catalog page.',
                diagnostic,
            )

        selected = listings[0]
        if robots_policy and not robots_policy.can_fetch(cfg.USER_AGENT, selected.url_publica):
            raise PermissionError('robots.txt disallows the selected detail page.')
        time.sleep(random.uniform(cfg.DELAY_MIN, cfg.DELAY_MAX))
        detail_response = http.get(selected.url_publica, timeout=cfg.REQUEST_TIMEOUT)

        episode_pages_requested = 0
        robots_blocked_episodes = 0
        if content_type is ContentType.SERIES:
            series, episode_pages_requested, robots_blocked_episodes = _fetch_series(
                mapper, selected, detail_response.text, http, robots_policy, cfg.USER_AGENT, episode_limit
            )
            content = series.to_dict()
        else:
            movie = mapper.movie_from_page(detail_response.text, selected)
            if movie is None:
                raise ValueError('Movie detail page did not contain the expected thisMovie data.')
            content = movie.to_dict()

        if content_type is ContentType.SERIES:
            season_numbers = [season['numero'] for season in content.get('temporadas', [])]
            episode_count = sum(len(season.get('episodios', [])) for season in content.get('temporadas', []))
            provider_count = sum(
                len(episode.get('proveedores', []))
                for season in content.get('temporadas', [])
                for episode in season.get('episodios', [])
            )
            if season_numbers != sorted(season_numbers):
                raise ValueError('Parsed seasons are not ordered.')
        else:
            season_numbers = []
            episode_count = 0
            provider_count = len(content.get('proveedores', []))

        return {
            'status': 'ok',
            'tested_at': datetime.now(timezone.utc).isoformat(),
            'content_type': content_type.value,
            'robots': robots_result,
            'catalog_pages_requested': 1,
            'titles_parsed_from_first_page': len(listings),
            'detail_pages_requested': 1,
            'episode_pages_requested': episode_pages_requested,
            'robots_blocked_episode_pages': robots_blocked_episodes,
            'provider_resolution_requests': 0,
            'database_writes': 0,
            'selected': {
                'slug': selected.slug,
                'title': selected.titulo,
                'url': selected.url_publica,
            },
            'parsed_counts': {
                'seasons': len(season_numbers),
                'chapters': episode_count,
                'provider_links': provider_count,
            },
            'content': content,
        }
    finally:
        http.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Fetch one Poseidon title and save parsed JSON; does not write Turso.')
    parser.add_argument('--tipo', choices=['series', 'peliculas'], default='series')
    parser.add_argument('--episode-limit', type=int, default=2,
                        help='Maximum number of episode pages for the single selected title.')
    parser.add_argument(
        '--output',
        type=Path,
        default=Path(__file__).resolve().parent / 'poseidon_smoke.json',
    )
    args = parser.parse_args(argv)
    if args.episode_limit < 0:
        parser.error('--episode-limit cannot be negative')
    content_type = ContentType.SERIES if args.tipo == 'series' else ContentType.MOVIE

    try:
        result = run_smoke_test(content_type, args.episode_limit)
        status = 0
    except Exception as error:
        result = {
            'status': 'failed',
            'tested_at': datetime.now(timezone.utc).isoformat(),
            'content_type': content_type.value,
            'error': str(error),
            'diagnostic': getattr(error, 'diagnostic', {}),
            'database_writes': 0,
            'provider_resolution_requests': 0,
        }
        status = 1
        logging.getLogger('poseidon-smoke').error('Smoke test failed: %s', error)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"{result['status']}: wrote {args.output}")
    if result['status'] == 'ok':
        print(
            f"Parsed {result['parsed_counts']['seasons']} seasons, "
            f"{result['parsed_counts']['chapters']} chapters, "
            f"and {result['parsed_counts']['provider_links']} provider links "
            f"from {result['episode_pages_requested']} episode pages."
        )
    else:
        print(result['error'])
    return status


if __name__ == '__main__':
    raise SystemExit(main())
