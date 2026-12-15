import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / 'main.py'
sys.path.insert(0, str(MODULE_PATH.parent))
spec = importlib.util.spec_from_file_location('poseidon_scraper', MODULE_PATH)
poseidon = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = poseidon
spec.loader.exec_module(poseidon)
MAPPING_PATH = Path(__file__).resolve().parents[1] / 'content_mapping.py'
mapping_spec = importlib.util.spec_from_file_location('poseidon_content_mapping', MAPPING_PATH)
content_mapping = importlib.util.module_from_spec(mapping_spec)
sys.modules[mapping_spec.name] = content_mapping
mapping_spec.loader.exec_module(content_mapping)
PERSISTENCE_PATH = Path(__file__).resolve().parents[1] / 'turso_importer.py'
persistence_spec = importlib.util.spec_from_file_location('poseidon_turso_persistence', PERSISTENCE_PATH)
turso_persistence = importlib.util.module_from_spec(persistence_spec)
sys.modules[persistence_spec.name] = turso_persistence
persistence_spec.loader.exec_module(turso_persistence)


class PoseidonScraperTests(unittest.TestCase):
    def test_series_listing_uses_series_page_props(self):
        mapper = poseidon.MappingService()
        items = mapper.listing_items_from_props({
            'movies': [{'url': {'slug': 'movies/111/movie-title'}}],
            'series': [{
                'url': {'slug': 'series/222/show-title'},
                'titles': {'name': 'Example Show'},
                'images': {'poster': 'https://images.example/poster.jpg'},
            }],
        }, poseidon.ContentType.SERIES)

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].tmdb_id, 222)
        self.assertEqual(items[0].titulo, 'Example Show')
        self.assertEqual(items[0].content_type, poseidon.ContentType.SERIES)

    def test_listing_fetch_can_be_limited_to_the_first_page(self):
        class Response:
            status_code = 200

            def __init__(self, text):
                self.text = text

        class FakeHttp:
            def __init__(self):
                self.urls = []

            def get(self, url, **_kwargs):
                self.urls.append(url)
                html = '<script id="__NEXT_DATA__">' + json.dumps({
                    'props': {'pageProps': {
                        'movies': [{
                            'url': {'slug': 'series/321/example'},
                            'titles': {'name': 'First page series'},
                            'images': {'poster': 'https://images.example/series.jpg'},
                        }],
                        'pages': 24,
                    }}
                }) + '</script>'
                return Response(html)

        http = FakeHttp()
        listing = poseidon.ListingService(http, poseidon.NextDataParser(), max_pages=1)
        items = listing.fetch(poseidon.ContentType.SERIES)

        self.assertEqual(len(items), 1)
        self.assertEqual(len(http.urls), 1)
        self.assertTrue(http.urls[0].endswith('/series'))

    def test_listing_cache_expires_and_refreshes_nested_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = str(Path(temp_dir) / 'nested' / 'titles.jsonl')
            item = poseidon.ListingItem(
                tmdb_id=123,
                slug='movies/123/example',
                url_publica='https://example.test/pelicula/123/example',
                titulo='Example',
                poster=None,
                content_type=poseidon.ContentType.MOVIE,
            )
            cache = poseidon.ListingCache(output_path, ttl_seconds=3600)
            cache.save(poseidon.ContentType.MOVIE, [item])
            self.assertEqual(cache.load(poseidon.ContentType.MOVIE)[0].tmdb_id, 123)

            cache_file = cache._path(poseidon.ContentType.MOVIE)
            old_timestamp = time.time() - 7200
            os.utime(cache_file, (old_timestamp, old_timestamp))
            self.assertIsNone(cache.load(poseidon.ContentType.MOVIE))

    def test_default_http_backend_is_standard_requests(self):
        self.assertEqual(poseidon.DEFAULT_CONFIG.BACKEND, poseidon.Backend.REQUESTS)
        self.assertEqual(poseidon.DEFAULT_CONFIG.USER_AGENT, 'BlackMirrorScraper/1.0')

    def test_retry_after_is_respected_for_rate_limited_responses(self):
        class Response:
            headers = {'Retry-After': '12'}

        self.assertEqual(poseidon._RequestsAdapter._retry_after_seconds(Response(), 0), 12.0)

    def test_importer_maps_movies_and_season_order_to_api_content_types(self):
        movie = content_mapping.map_title_record({
            'tipo': 'pelicula',
            'slug': 'movies/42/example-movie',
            'tmdb_id': 42,
            'titulo': 'Example Movie',
            'url_origen': 'https://example.test/pelicula/42/example-movie',
            'proveedores': [{'nombre': 'Provider', 'iframe': 'https://player.example/embed/42', 'tipo': 'video'}],
        })
        series = content_mapping.map_title_record({
            'tipo': 'serie',
            'slug': 'series/77/example-series',
            'tmdb_id': 77,
            'titulo': 'Example Series',
            'temporadas': [
                {'numero': 2, 'episodios': [{'numero': 2}, {'numero': 1}]},
                {'numero': 1, 'episodios': [{'numero': 2}, {'numero': 1}]},
            ],
        })

        self.assertEqual(movie['content_type'], 'Pelicula')
        self.assertEqual(movie['details']['tipo'], 'Pelicula')
        self.assertEqual(movie['total_episodes'], 1)
        self.assertEqual(movie['details']['capitulos'][0]['proveedores'][0]['url'], 'https://player.example/embed/42')
        self.assertEqual(series['content_type'], 'Serie')
        self.assertEqual(series['details']['content_type'], 'series')
        self.assertEqual([season['numero'] for season in series['details']['temporadas']], [1, 2])
        self.assertEqual([chapter['numero'] for chapter in series['details']['temporadas'][0]['capitulos']], [1, 2])
        self.assertEqual(series['total_episodes'], 4)

    def test_reimport_merges_seasons_and_keeps_existing_episode_providers(self):
        existing = {
            'temporadas': [{
                'numero': 1,
                'titulo': 'Temporada 1',
                'capitulos': [{
                    'numero': 1,
                    'titulo': 'First episode',
                    'proveedores': [{'nombre': 'Existing', 'url': 'https://player.example/embed/1'}],
                    'descargas': [],
                }],
            }],
            'capitulos': [],
        }
        incoming = content_mapping.map_title_record({
            'tipo': 'serie',
            'slug': 'series/88/another-series',
            'tmdb_id': 88,
            'titulo': 'Another Series',
            'temporadas': [
                {'numero': 1, 'episodios': [{'numero': 1, 'titulo': 'First episode'}]},
                {'numero': 2, 'episodios': [{'numero': 1, 'titulo': 'New season'}]},
            ],
        })

        merged = content_mapping.merge_series_record(existing, incoming)
        seasons = merged['details']['temporadas']
        self.assertEqual([season['numero'] for season in seasons], [1, 2])
        self.assertEqual(seasons[0]['capitulos'][0]['proveedores'][0]['nombre'], 'Existing')
        self.assertEqual(merged['total_episodes'], 2)

    def test_episode_metadata_is_preserved_when_episode_fetch_fails(self):
        mapper = poseidon.MappingService()
        season = mapper.season_from_raw({
            'number': 1,
            'episodes': [{'number': 2, 'title': 'Second'}, {'number': 1, 'title': 'First'}],
        }, episode_fetcher=lambda _url, _preview: None)

        self.assertEqual([episode.numero for episode in season.episodios], [1, 2])
        self.assertEqual([episode.titulo for episode in season.episodios], ['First', 'Second'])

    def test_turso_persistence_accepts_an_injected_client_without_json_files(self):
        import asyncio

        class MemoryTurso:
            def __init__(self):
                self.rows = {}
                self.writes = []

            async def execute(self, query, args=None):
                if query.lstrip().startswith('SELECT details FROM content'):
                    return type('Result', (), {'rows': []})()
                if query.lstrip().startswith('INSERT INTO content'):
                    self.writes.append(args)
                    self.rows[(args[0], args[1])] = args
                return type('Result', (), {'rows': []})()

        client = MemoryTurso()
        saved = asyncio.run(turso_persistence.save_poseidon_record(client, {
            'tipo': 'pelicula', 'slug': 'movies/101/example', 'tmdb_id': 101,
            'titulo': 'Example',
        }))
        self.assertEqual(saved['content_type'], 'Pelicula')
        self.assertEqual(client.writes[0][1], 'Pelicula')

    def test_turso_save_new_skips_existing_titles_and_does_not_overwrite(self):
        import asyncio

        class FakeTurso:
            def __init__(self):
                self.rows = {('poseidon-movie-1', 'Pelicula'): 'old-title'}
                self.inserts = []

            async def execute(self, query, args=None):
                if query.startswith('SELECT 1 FROM content'):
                    return type('Result', (), {'rows': [[1]] if (args[0], args[1]) in self.rows else []})()
                if query.lstrip().startswith('INSERT INTO content'):
                    self.inserts.append(args)
                    self.rows[(args[0], args[1])] = args[2]
                return type('Result', (), {'rows': []})()

        async def scenario():
            client = FakeTurso()
            repository = turso_persistence.TursoContentRepository(client, asyncio.get_running_loop())
            existing = {
                'tipo': 'pelicula', 'slug': 'movies/1/old', 'tmdb_id': 1,
                'titulo': 'replacement title',
            }
            new = {
                'tipo': 'pelicula', 'slug': 'movies/2/new', 'tmdb_id': 2,
                'titulo': 'new title',
            }
            existing_result = await asyncio.to_thread(repository.save_new, existing)
            new_result = await asyncio.to_thread(repository.save_new, new)
            return client, existing_result, new_result

        client, existing_result, new_result = asyncio.run(scenario())
        self.assertIsNone(existing_result)
        self.assertEqual(client.rows[('poseidon-movie-1', 'Pelicula')], 'old-title')
        self.assertEqual(new_result['title'], 'new title')
        self.assertEqual(len(client.inserts), 1)

    def test_turso_repository_bridges_scraper_threads_to_async_client(self):
        import asyncio

        class AsyncTurso:
            def __init__(self):
                self.calls = []

            async def execute(self, query, args=None):
                self.calls.append((query, args))
                return type('Result', (), {'rows': []})()

        async def scenario():
            client = AsyncTurso()
            repository = turso_persistence.TursoContentRepository(
                client,
                asyncio.get_running_loop(),
            )
            raw = {'tipo': 'pelicula', 'slug': 'movies/123/example', 'tmdb_id': 123}
            record = await asyncio.to_thread(repository.save, raw)
            return client, record

        client, record = asyncio.run(scenario())
        self.assertEqual(record['content_type'], 'Pelicula')
        self.assertEqual(client.calls[0][1][1], 'Pelicula')


if __name__ == '__main__':
    unittest.main()
