#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
SCRAPER POSEIDONHD2 — v4 (refactor senior)
=============================================================================

Arquitectura por capas:

  config          ->  Config, enums (ContentType, ProviderType, ...)
  domain          ->  Dataclasses inmutables (Title, Season, Episode, Provider)
  http            ->  AbstractHttpClient + RequestsHttpClient + CurlCffiHttpClient
  parsers         ->  NextDataParser, MappingService (DTO -> dominio)
  services        ->  ListingService, DetailService
  repositories    ->  TitleRepository (JSON opcional) + Turso sink inyectable
  pipeline        ->  ScrapingOrchestrator (inyección de dependencias)
  api             ->  FastAPI service in api.py; this module contains scraper components

Decisiones de diseño:
  - Modelos de dominio como @dataclass(frozen=True): inmutables y hashables.
  - HTTP client estándar y configurable, sin suplantar fingerprints de navegador.
  - Mappers separados de los servicios: SRP.
  - Repositorio como context manager: garantiza flush/close.
  - Config inyectable; defaults razonables.
  - Excepciones específicas para que el caller pueda reaccionar.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import random
import re
import sys
import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import (
    Any, Callable, Dict, Iterable, Iterator, List, Optional, Protocol, Set, Tuple,
)
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser


# =============================================================================
# LOGGING
# =============================================================================

def _build_logger(name: str = "poseidon",
                  level: int = logging.INFO) -> logging.Logger:
    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logger = logging.getLogger(name)
    logger.setLevel(level)
    logger.handlers.clear()
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(sh)
    try:
        fh = logging.FileHandler(f"{name}.log", encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except Exception:
        pass
    return logger


log = _build_logger()


# =============================================================================
# ENUMS
# =============================================================================

class ContentType(str, Enum):
    MOVIE = "pelicula"
    SERIES = "serie"

    @property
    def list_path(self) -> str:
        return {
            ContentType.MOVIE: "/peliculas",
            ContentType.SERIES: "/series",
        }[self]

    def public_url_for(self, slug: str) -> str:
        """slug interno ('movies/123/foo') -> URL pública."""
        if self is ContentType.MOVIE:
            return urljoin(Config.BASE_URL, slug.replace("movies/", "/pelicula/", 1))
        return urljoin(Config.BASE_URL, slug.replace("series/", "/serie/", 1))


class ProviderType(str, Enum):
    VIDEO = "video"
    DOWNLOAD = "download"


class Language(str, Enum):
    LATINO = "latino"
    SPANISH = "spanish"
    ENGLISH = "english"
    UNKNOWN = "unknown"


class Backend(str, Enum):
    REQUESTS = "requests"


# =============================================================================
# EXCEPCIONES DE DOMINIO
# =============================================================================

class ScraperError(Exception):
    """Error base del scraper."""


class HttpError(ScraperError):
    """Fallo al obtener una URL tras agotar los reintentos."""
    def __init__(self, url: str, attempts: int, last_status: Optional[int] = None):
        super().__init__(f"No se pudo obtener {url} tras {attempts} intentos "
                         f"(último status={last_status})")
        self.url = url
        self.attempts = attempts
        self.last_status = last_status


class ParseError(ScraperError):
    """No se pudo parsear el __NEXT_DATA__ de la página."""
    def __init__(self, url: str, reason: str):
        super().__init__(f"ParseError en {url}: {reason}")
        self.url = url
        self.reason = reason


class RepositoryError(ScraperError):
    """Error de I/O al escribir/leer el repositorio."""


# =============================================================================
# CONFIG
# =============================================================================

@dataclass(frozen=True)
class Config:
    BASE_URL: str = "https://www.poseidonhd2.co"
    ITEMS_PER_PAGE: int = 24
    DELAY_MIN: float = 1.0
    DELAY_MAX: float = 2.0
    REQUEST_TIMEOUT: int = 20
    MAX_RETRIES: int = 3
    BACKOFF_FACTOR: float = 0.6
    POOL_SIZE: int = 10
    BACKEND: Backend = Backend.REQUESTS
    # --- Paralelismo y watchdog (mejoras 1 y 3) ---
    RESOLVE_WORKERS: int = 3            # hilos para resolver URLs de player
    HEARTBEAT_SECONDS: float = 30.0     # cadencia del latido en el log
    STALL_WARN_SECONDS: float = 240.0   # sin progreso este tiempo => aviso de cuelgue
    # --- Paralelismo de detalle (mejoras 6 y 7) ---
    DETAIL_WORKERS: int = 2             # peliculas en paralelo
    EPISODE_WORKERS: int = 3            # episodios en paralelo dentro de una serie

    USER_AGENT: str = "BlackMirrorScraper/1.0"
    RESOLVE_PROVIDER_URLS: bool = False

    BASE_HEADERS: Dict[str, str] = field(default_factory=lambda: {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
                  "image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate",
        "Connection": "keep-alive",
    })

    SUSPICIOUS_DOMAINS: frozenset = frozenset({
        "googlesyndication.com", "doubleclick.net", "googleadservices.com",
        "popads.net", "popcash.net", "propellerads.com", "exoclick.com",
        "juicyads.com", "trafficjunky.net", "adsterra.com", "adskeeper.com",
        "popunder.net", "recreatives.com", "ads.exoclick.com",
        "syndication.exoclick.com", "click.adsterra.com",
        "propeller-tracking.com", "hilltopads.com", "ad-maven.com",
        "media.net", "taboola.com", "outbrain.com",
    })

DEFAULT_CONFIG = Config()


# =============================================================================
# RESOLUCIÓN DE URLS REALES DEL player.php?h=...
# =============================================================================
# El sitio entrega URLs del tipo:
#   https://player.poseidonhd2.co/player.php?h=<token>      (videos)
#   https://player.poseidonhd2.co/download.php?h=<token>   (descargas)
# Esas URLs NO son la URL final del iframe. Devuelven HTML con un JS:
#   var url = 'https://streamwish.to/e/<id>';   (player.php)
#   let url = "https://doodstream.com/d/<id>"; (download.php)
# La unica forma de obtener la URL real es hacer GET y parsear el JS.

_PLAYER_URL_PATTERNS = (
    re.compile(r"var\s+url\s*=\s*['\"]([^'\"]+)['\"]", re.IGNORECASE),
    re.compile(r"let\s+url\s*=\s*['\"]([^'\"]+)['\"]", re.IGNORECASE),
    re.compile(r"const\s+url\s*=\s*['\"]([^'\"]+)['\"]", re.IGNORECASE),
    re.compile(r"window\.location\.href\s*=\s*['\"]([^'\"]+)['\"]",
               re.IGNORECASE),
    re.compile(r"window\.location\.replace\s*\(\s*['\"]([^'\"]+)['\"]",
               re.IGNORECASE),
    re.compile(r"location\.href\s*=\s*['\"]([^'\"]+)['\"]", re.IGNORECASE),
)

# Dominios a ignorar en el fallback final (no son la URL del proveedor real)
_PLAYER_NOISE_DOMAINS = (
    "w3.org", "googleapis", "poseidonhd2.co",
    "yandex", "adme", "agl003", "cloudflare",
)


def resolve_player_url(http: "AbstractHttpClient",
                        player_url: str,
                        referer: str = DEFAULT_CONFIG.BASE_URL,
                        timeout: Optional[int] = None,
                        cfg: Config = DEFAULT_CONFIG) -> Optional[str]:
    """Hace GET a player.php / download.php y devuelve la URL real del proveedor.

    La URL real es la que se usara como src del <iframe> del video.
    """
    if not player_url:
        return None
    try:
        resp = http.get(player_url,
                        headers={"Referer": referer} if referer else None,
                        timeout=timeout)
        if not resp or not getattr(resp, "text", None):
            return None
        html = resp.text
        # 1. Probar patrones especificos
        for pat in _PLAYER_URL_PATTERNS:
            m = pat.search(html)
            if m:
                candidate = m.group(1).strip()
                if candidate.startswith("http") and "poseidonhd2.co" not in candidate:
                    return candidate
        # 2. Fallback: cualquier URL externa que no sea del player / analytics.
        #    Tambien se descartan dominios de publicidad conocida (mejora 5):
        #    sin ese filtro el fallback podia devolver un tracker como si
        #    fuera la URL del proveedor.
        for m in re.finditer(r"https?://[^\s'\"<>)\]+", html):
            u = m.group(0).rstrip(".,.;)")
            if any(s in u for s in _PLAYER_NOISE_DOMAINS):
                continue
            if UrlUtils.is_suspicious(u, cfg):
                continue
            return u
        return None
    except Exception as e:
        log.debug("resolve_player_url error en %s: %s", player_url, e)
        return None


def enrich_providers_with_real_urls(http: "AbstractHttpClient",
                                      providers: Tuple["Provider", ...],
                                      referer: str = DEFAULT_CONFIG.BASE_URL,
                                      delay_min: float = 0.4,
                                      delay_max: float = 1.0,
                                      max_workers: int = 8,
                                      cfg: Config = DEFAULT_CONFIG
                                      ) -> Tuple["Provider", ...]:
    """Resuelve EN PARALELO la URL real (streamwish.to/e/...) de cada Provider
    y devuelve una tupla nueva (inmutables) en el MISMO ORDEN que la entrada.

    Cada hilo usa su propia sesion HTTP: los adapters la crean perezosamente
    via threading.local, asi que no hay estado compartido entre hilos.
    La pausa de cortesia se aplica DENTRO de cada worker, despues de su
    peticion; la tasa agregada queda acotada por worker y no global.
    """
    if not providers:
        return providers

    def _resolve_one(idx: int, p: "Provider") -> Tuple[int, "Provider", bool]:
        real = resolve_player_url(http, p.url_player, referer=referer, cfg=cfg)
        # Pausa de cortesia tras la peticion de este worker.
        time.sleep(random.uniform(delay_min, delay_max))
        if real:
            return idx, dataclasses.replace(
                p,
                url_player=real,    # ahora url_player apunta a la URL real resuelta
                dominio=UrlUtils.domain(real),
            ), True
        # Mantener el player.php como fallback si no se pudo resolver
        return idx, p, False

    workers = max(1, min(max_workers, len(providers)))
    with ThreadPoolExecutor(max_workers=workers,
                            thread_name_prefix="resolver") as pool:
        results = list(pool.map(lambda t: _resolve_one(*t),
                                enumerate(providers)))

    results.sort(key=lambda t: t[0])
    n_ok = sum(1 for _, _, ok in results if ok)
    log.info("     URLs reales resueltas: %d/%d", n_ok, len(providers))
    return tuple(p for _, p, _ in results)


# =============================================================================
# UTILIDADES DE DOMINIO
# =============================================================================

class UrlUtils:
    """Funciones puras para manipular URLs y slugs."""

    @staticmethod
    def normalize(url: Optional[str]) -> Optional[str]:
        if not url:
            return None
        url = url.strip()
        if url.startswith("//"):
            url = "https:" + url
        return url

    @staticmethod
    def domain(url: Optional[str]) -> Optional[str]:
        if not url:
            return None
        try:
            netloc = urlparse(url).netloc.lower()
            if netloc.startswith("www."):
                netloc = netloc[4:]
            return netloc
        except Exception:
            return None

    @staticmethod
    def is_suspicious(url: Optional[str], cfg: Config) -> bool:
        dom = UrlUtils.domain(url)
        return bool(dom and any(s in dom for s in cfg.SUSPICIOUS_DOMAINS))

    @staticmethod
    def slug_from_path(path: str) -> Optional[str]:
        if not path:
            return None
        parts = [p for p in path.split("/") if p]
        return parts[-1] if parts else None

    @staticmethod
    def tmdb_id_from_path(path: str) -> Optional[int]:
        if not path:
            return None
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 2 and parts[1].isdigit():
            return int(parts[1])
        return None

    @staticmethod
    def public_episode_url(episode_slug: str, cfg: Config = DEFAULT_CONFIG) -> str:
        if not episode_slug:
            return ""
        s = (episode_slug
              .replace("series/", "/serie/", 1)
              .replace("/seasons/", "/temporada/")
              .replace("/episodes/", "/episodio/"))
        return urljoin(cfg.BASE_URL, s)


# =============================================================================
# MODELOS DE DOMINIO (inmutables)
# =============================================================================

@dataclass(frozen=True)
class Provider:
    nombre: str
    url_player: str           # URL final (streamwish.to/e/...) tras resolve_player_url
    url_player_original: str  # URL cruda del player.php?h=... (no se exporta al JSON)
    idioma: Optional[str]
    calidad: Optional[str]
    dominio: Optional[str]
    tipo: ProviderType

    def to_dict(self) -> Dict[str, Any]:
        """Exporta solo la URL real resuelta. No se incluyen los aliases del
        player.php original (player, iframe_original, url_player_original)
        para mantener el JSON limpio."""
        return {
            "nombre": self.nombre,
            "iframe": self.url_player,
            "idioma": self.idioma,
            "calidad": self.calidad,
            "dominio": self.dominio,
            "tipo": self.tipo.value,
        }


@dataclass(frozen=True)
class CastMember:
    nombre: str
    rol: str  # 'acting' | 'directing'

    def to_dict(self) -> Dict[str, str]:
        return {"nombre": self.nombre, "rol": self.rol}


@dataclass(frozen=True)
class TitleBase:
    titulo: Optional[str]
    titulo_original: Optional[str]
    slug: Optional[str]
    tmdb_id: Optional[int]
    anio: Optional[int]
    calificacion: Optional[float]
    votos: Optional[int]
    descripcion: Optional[str]
    poster: Optional[str]
    backdrop: Optional[str]
    url_origen: str
    fecha_emision: Optional[str]
    actores: Tuple[CastMember, ...]

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["actores"] = [a.to_dict() for a in self.actores]
        return d


@dataclass(frozen=True)
class Episode:
    numero: Optional[int]
    titulo: Optional[str]
    fecha_emision: Optional[str]
    miniatura: Optional[str]
    tmdb_id: Optional[str]
    url_origen: str
    proveedores: Tuple[Provider, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "numero": self.numero,
            "titulo": self.titulo,
            "fecha_emision": self.fecha_emision,
            "miniatura": self.miniatura,
            "tmdb_id": self.tmdb_id,
            "url_origen": self.url_origen,
            "proveedores": [p.to_dict() for p in self.proveedores],
        }


@dataclass(frozen=True)
class Season:
    numero: int
    titulo: str
    episodios: Tuple[Episode, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "numero": self.numero,
            "titulo": self.titulo,
            "episodios": [e.to_dict() for e in self.episodios],
        }


@dataclass(frozen=True)
class Movie(TitleBase):
    runtime: Optional[int] = None
    proveedores: Tuple[Provider, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        d = super().to_dict()
        d["tipo"] = ContentType.MOVIE.value
        d["runtime"] = self.runtime
        d["proveedores"] = [p.to_dict() for p in self.proveedores]
        return d


@dataclass(frozen=True)
class Series(TitleBase):
    temporadas: Tuple[Season, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        d = super().to_dict()
        d["tipo"] = ContentType.SERIES.value
        d["temporadas"] = [t.to_dict() for t in self.temporadas]
        return d


@dataclass(frozen=True)
class ListingItem:
    """Item resumido devuelto por el listado (películas o series)."""
    tmdb_id: int
    slug: str
    url_publica: str
    titulo: Optional[str]
    poster: Optional[str]
    content_type: ContentType


# =============================================================================
# CAPA HTTP — cliente abstracto + implementación estándar
# =============================================================================

class HttpResponse(Protocol):
    status_code: int
    text: str


class AbstractHttpClient(ABC):
    """Contrato del cliente HTTP. Permite sustituir backend en tests."""

    @abstractmethod
    def get(self, url: str,
            headers: Optional[Dict[str, str]] = None,
            timeout: Optional[int] = None) -> Optional[HttpResponse]:
        ...

    def close(self) -> None:  # default no-op
        pass


class _RequestsAdapter(AbstractHttpClient):
    """Implementación basada en requests + connection pooling."""

    def __init__(self, cfg: Config = DEFAULT_CONFIG):
        self.cfg = cfg
        import requests as _r
        from requests.adapters import HTTPAdapter
        from urllib3.util.retry import Retry

        self._requests = _r
        self._HTTPAdapter = HTTPAdapter
        self._Retry = Retry
        # Sesiones thread-local: requests.Session NO es thread-safe
        # (cookies y pool compartidos). Cada hilo del pool crea la suya.
        self._local = threading.local()
        log.info("[HTTP] backend=requests (pool=%d, thread-local sessions)",
                 cfg.POOL_SIZE)

    def _build_session(self):
        retry = self._Retry(total=0)
        adapter = self._HTTPAdapter(
            max_retries=retry,
            pool_connections=self.cfg.POOL_SIZE,
            pool_maxsize=self.cfg.POOL_SIZE,
        )
        s = self._requests.Session()
        s.mount("http://", adapter)
        s.mount("https://", adapter)
        s.headers.update(self.cfg.BASE_HEADERS)
        return s

    def _get_session(self):
        s = getattr(self._local, "session", None)
        if s is None:
            s = self._build_session()
            self._local.session = s
        return s

    @staticmethod
    def _retry_after_seconds(response, attempt: int) -> float:
        retry_after = response.headers.get("Retry-After", "")
        delay = 2 ** (attempt + 1)
        if retry_after:
            try:
                delay = float(retry_after)
            except ValueError:
                try:
                    retry_at = parsedate_to_datetime(retry_after)
                    if retry_at.tzinfo is None:
                        retry_at = retry_at.replace(tzinfo=timezone.utc)
                    delay = (retry_at - datetime.now(timezone.utc)).total_seconds()
                except (TypeError, ValueError, OverflowError):
                    pass
        return max(0.0, delay)

    def get(self, url: str,
            headers: Optional[Dict[str, str]] = None,
            timeout: Optional[int] = None) -> Optional[HttpResponse]:
        parsed_url = urlparse(url)
        allowed_host = urlparse(self.cfg.BASE_URL).hostname
        if parsed_url.scheme != 'https' or parsed_url.hostname != allowed_host:
            raise ValueError('HTTP requests are restricted to the configured Poseidon host.')
        to = timeout or self.cfg.REQUEST_TIMEOUT
        request_headers = {"User-Agent": self.cfg.USER_AGENT}
        if headers:
            request_headers.update(headers)

        last_status = None
        for attempt in range(self.cfg.MAX_RETRIES):
            try:
                response = self._get_session().get(
                    url,
                    timeout=to,
                    headers=request_headers,
                    allow_redirects=False,
                )
                if response.status_code == 200:
                    return response
                last_status = response.status_code
                if response.status_code == 403:
                    break
                if response.status_code in (429, 503):
                    if attempt + 1 < self.cfg.MAX_RETRIES:
                        time.sleep(self._retry_after_seconds(response, attempt))
                elif 500 <= response.status_code < 600:
                    if attempt + 1 < self.cfg.MAX_RETRIES:
                        time.sleep(min(2 ** (attempt + 1), 60))
                else:
                    break
            except Exception as error:
                log.debug("GET %s failed: %s", url, error)
                if attempt + 1 < self.cfg.MAX_RETRIES:
                    time.sleep(min(2 ** attempt, 30))
        raise HttpError(url, self.cfg.MAX_RETRIES, last_status)


class HttpClientFactory:
    """Factory for the standard HTTP client."""

    @staticmethod
    def build(cfg: Config = DEFAULT_CONFIG) -> AbstractHttpClient:
        return _RequestsAdapter(cfg)


# =============================================================================
# PARSER de __NEXT_DATA__
# =============================================================================

_NEXT_RE = re.compile(
    r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)


class NextDataParser:
    """Extrae y deserializa el JSON embebido en __NEXT_DATA__."""

    def __init__(self, cfg: Config = DEFAULT_CONFIG):
        self.cfg = cfg
        try:
            from bs4 import BeautifulSoup  # noqa
            self._bs4_available = True
        except ImportError:
            self._bs4_available = False

    def parse(self, html: str) -> Optional[Dict[str, Any]]:
        if not html:
            return None
        m = _NEXT_RE.search(html)
        raw = m.group(1) if m else None
        if not raw and self._bs4_available:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html, "lxml")
            script = soup.find("script", id="__NEXT_DATA__")
            if script and script.string:
                raw = script.string
        if not raw:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    def page_props(self, next_data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not next_data:
            return {}
        return next_data.get("props", {}).get("pageProps", {}) or {}

    def parse_props(self, html: str) -> Dict[str, Any]:
        return self.page_props(self.parse(html))


# =============================================================================
# MAPPER: DTO del sitio -> modelos de dominio
# =============================================================================

class MappingService:
    """Convierte los dicts del __NEXT_DATA__ en objetos de dominio."""

    def __init__(self, cfg: Config = DEFAULT_CONFIG):
        self.cfg = cfg
        # Un único parser reutilizado; antes se instanciaba en CADA llamada.
        self._parser = NextDataParser(cfg)

    # --- helpers ---
    @staticmethod
    def _year(release_date: Optional[str]) -> Optional[int]:
        if not release_date:
            return None
        m = re.match(r"(\d{4})", release_date)
        return int(m.group(1)) if m else None

    @staticmethod
    def _number_sort_key(item: Dict[str, Any]) -> Tuple[int, int]:
        try:
            return 0, int(item.get('number'))
        except (TypeError, ValueError):
            return 1, 0

    @staticmethod
    def _titles(obj: Optional[Dict[str, Any]]) -> Tuple[Optional[str], Optional[str]]:
        if not obj:
            return None, None
        orig = obj.get("original") or {}
        return obj.get("name"), (orig.get("name") if isinstance(orig, dict) else None)

    @staticmethod
    def _rate(obj: Optional[Dict[str, Any]]) -> Tuple[Optional[float], Optional[int]]:
        if not obj:
            return None, None
        return obj.get("average"), obj.get("votes")

    @staticmethod
    def _images(obj: Optional[Dict[str, Any]]) -> Tuple[Optional[str], Optional[str]]:
        if not obj:
            return None, None
        return obj.get("poster"), obj.get("backdrop")

    @staticmethod
    def _cast(obj: Optional[Dict[str, Any]]) -> Tuple[CastMember, ...]:
        if not obj:
            return ()
        out: List[CastMember] = []
        for rol in ("acting", "directing"):
            for actor in obj.get(rol, []) or []:
                name = actor.get("name")
                if name:
                    out.append(CastMember(nombre=name, rol=rol))
        return tuple(out)

    # --- listing ---
    def listing_items_from_props(self, pp: Dict[str, Any],
                                 content_type: ContentType) -> List[ListingItem]:
        """Extrae ListingItems desde pageProps ya parseadas.
        Permite al caller parsear el HTML UNA sola vez (mejora 4)."""
        out: List[ListingItem] = []
        seen: Set[int] = set()
        listing_keys = ('movies', 'series') if content_type is ContentType.MOVIE else ('series', 'movies')
        raw_items = next(
            (pp.get(key) for key in listing_keys if isinstance(pp.get(key), list) and pp.get(key)),
            [],
        )
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            slug = (item.get("url") or {}).get("slug") or ""
            tmdb_id = UrlUtils.tmdb_id_from_path(slug)
            if not tmdb_id or tmdb_id in seen:
                continue
            seen.add(tmdb_id)
            titulo, _ = self._titles(item.get("titles"))
            poster, _ = self._images(item.get("images"))
            out.append(ListingItem(
                tmdb_id=tmdb_id,
                slug=slug,
                url_publica=content_type.public_url_for(slug),
                titulo=titulo,
                poster=poster,
                content_type=content_type,
            ))
        return out

    def listing_items(self, html: str, content_type: ContentType) -> List[ListingItem]:
        """Compat: parsea el HTML y delega en listing_items_from_props."""
        return self.listing_items_from_props(
            self._parser.parse_props(html), content_type)

    # --- providers ---
    def providers(self, videos_obj: Optional[Dict[str, Any]],
                  downloads_obj: Optional[List[Dict[str, Any]]]
                  ) -> Tuple[Provider, ...]:
        """Construye la tupla de Providers. La URL final (url_player) se
        resuelve despues con enrich_providers_with_real_urls(). Aqui solo
        guardamos el player.php original en url_player_original."""
        out: List[Provider] = []
        for idioma, items in (videos_obj or {}).items():
            if not isinstance(items, list):
                continue
            for item in items:
                url = UrlUtils.normalize(item.get("result"))
                if not url:
                    continue
                out.append(Provider(
                    nombre=item.get("cyberlocker") or "Desconocido",
                    url_player=url,             # provisional, se sobreescribe al resolver
                    url_player_original=url,    # crudo del player.php
                    idioma=idioma,
                    calidad=item.get("quality"),
                    dominio=UrlUtils.domain(url),
                    tipo=ProviderType.VIDEO,
                ))
        for item in (downloads_obj or []):
            url = UrlUtils.normalize(item.get("result"))
            if not url:
                continue
            idioma = (item.get("language") or "").lower() or None
            out.append(Provider(
                nombre=item.get("cyberlocker") or "Desconocido",
                url_player=url,
                url_player_original=url,
                idioma=idioma,
                calidad=item.get("quality"),
                dominio=UrlUtils.domain(url),
                tipo=ProviderType.DOWNLOAD,
            ))
        return tuple(out)

    # --- domain objects ---
    def movie_from_page(self, html: str, listing: ListingItem) -> Optional[Movie]:
        pp = self._parser.parse_props(html)
        tm = pp.get("thisMovie")
        if not tm:
            return None
        titulo, titulo_orig = self._titles(tm.get("titles"))
        poster, backdrop = self._images(tm.get("images"))
        rate, votes = self._rate(tm.get("rate"))
        release = tm.get("releaseDate")
        return Movie(
            titulo=titulo,
            titulo_original=titulo_orig,
            slug=UrlUtils.slug_from_path(
                (tm.get("url") or {}).get("slug") or listing.slug
            ),
            tmdb_id=tm.get("TMDbId") or listing.tmdb_id,
            anio=self._year(release),
            calificacion=rate,
            votos=votes,
            descripcion=tm.get("overview"),
            poster=poster,
            backdrop=backdrop,
            url_origen=listing.url_publica,
            fecha_emision=release,
            actores=self._cast(tm.get("cast")),
            runtime=tm.get("runtime"),
            proveedores=self.providers(tm.get("videos"), tm.get("downloads")),
        )

    def series_meta_from_page(self, html: str,
                              listing: ListingItem) -> Optional[Dict[str, Any]]:
        pp = self._parser.parse_props(html)
        ts = pp.get("thisSerie")
        if not ts:
            return None
        titulo, titulo_orig = self._titles(ts.get("titles"))
        poster, backdrop = self._images(ts.get("images"))
        rate, votes = self._rate(ts.get("rate"))
        release = ts.get("releaseDate")
        return {
            "titulo": titulo,
            "titulo_original": titulo_orig,
            "slug": UrlUtils.slug_from_path(
                (ts.get("url") or {}).get("slug") or listing.slug
            ),
            "tmdb_id": ts.get("TMDbId") or listing.tmdb_id,
            "anio": self._year(release),
            "calificacion": rate,
            "votos": votes,
            "descripcion": ts.get("overview"),
            "poster": poster,
            "backdrop": backdrop,
            "url_origen": listing.url_publica,
            "fecha_emision": release,
            "actores": self._cast(ts.get("cast")),
            "seasons_raw": ts.get("seasons", []) or [],
        }

    def season_from_raw(self, season_raw: Dict[str, Any],
                        episode_fetcher: Callable[[str, Dict[str, Any]],
                                                  Optional[Episode]]
                        ) -> Optional[Season]:
        numero = season_raw.get("number")
        if numero is None:
            return None
        episodios: List[Episode] = []
        raw_episodes = [
            episode for episode in (season_raw.get("episodes", []) or [])
            if isinstance(episode, dict)
        ]
        for ep_raw in sorted(raw_episodes, key=self._number_sort_key):
            ep_slug = (ep_raw.get("url") or {}).get("slug")
            ep_url = UrlUtils.public_episode_url(ep_slug, self.cfg) if ep_slug else ""
            ep = episode_fetcher(ep_url, ep_raw) if ep_url else None
            if ep is None:
                ep = self.episode_from_preview(ep_url, ep_raw)
            if ep:
                episodios.append(ep)
        return Season(
            numero=numero,
            titulo=f"Temporada {numero}",
            episodios=tuple(episodios),
        )

    def episode_from_html(self, html: str,
                          ep_url: str,
                          fallback: Optional[Dict[str, Any]] = None
                          ) -> Optional[Episode]:
        pp = self._parser.parse_props(html)
        ep = pp.get("episode") or fallback or {}
        if not ep:
            return None
        return Episode(
            numero=ep.get("number"),
            titulo=ep.get("title"),
            fecha_emision=ep.get("releaseDate"),
            miniatura=ep.get("image"),
            tmdb_id=str(ep.get("TMDbId")) if ep.get("TMDbId") is not None else None,
            url_origen=ep_url,
            proveedores=self.providers(ep.get("videos"), ep.get("downloads")),
        )

    def episode_from_preview(self, ep_url: str, preview: Dict[str, Any]) -> Optional[Episode]:
        return self.episode_from_html('', ep_url, fallback=preview)


# =============================================================================
# REPOSITORIO JSONL (context manager, append streaming)
# =============================================================================

class TitleRepository(AbstractContextManager["TitleRepository"]):
    """Write each parsed title to Turso, with optional JSONL archival output."""

    def __init__(self, path: str, flush_every: int = 50, *, save_json: bool = True,
                 turso_sink=None, only_new: bool = False):
        self._path = path
        self._flush_every = flush_every
        self._save_json = save_json
        self._turso_sink = turso_sink
        self._only_new = only_new
        self._fh: Optional[Any] = None
        self._count = 0
        self._lock = threading.Lock()
        if not save_json and turso_sink is None:
            raise ValueError("JSON output can be disabled only when a Turso sink is configured")
        if only_new and turso_sink is None:
            raise ValueError("Only-new mode requires a Turso sink")

    def __enter__(self) -> "TitleRepository":
        if not self._save_json:
            return self
        Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self._path, "a", encoding="utf-8", buffering=1)
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                self._count = sum(1 for _ in f)
        except FileNotFoundError:
            self._count = 0
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    @property
    def path(self) -> str:
        """Ruta del fichero JSONL gestionado."""
        return self._path

    @property
    def count(self) -> int:
        return self._count

    def contains_listing(self, listing: ListingItem, content_type: ContentType) -> bool:
        if not self._only_new or self._turso_sink is None:
            return False
        try:
            return self._turso_sink.contains_listing(
                content_type.value,
                listing.tmdb_id,
                listing.slug,
            )
        except Exception as error:
            raise RepositoryError(f'Error checking existing title in Turso: {error}') from error

    def save(self, title: Any) -> None:
        if self._save_json and self._fh is None:
            raise RepositoryError("Repositorio no abierto (usa 'with')")
        try:
            title_data = title.to_dict()
            line = json.dumps(title_data, ensure_ascii=False, separators=(",", ":")) if self._save_json else None
        except (TypeError, ValueError) as e:
            raise RepositoryError(f"No se pudo serializar: {e}") from e
        with self._lock:
            try:
                if self._turso_sink is not None:
                    try:
                        save_method = self._turso_sink.save_new if self._only_new else self._turso_sink.save
                        if save_method(title_data) is None and self._only_new:
                            return
                    except Exception as error:
                        raise RepositoryError(f'Error saving title to Turso: {error}') from error
                if self._save_json:
                    self._fh.write(line)
                    self._fh.write("\n")
                    if (self._count + 1) % self._flush_every == 0:
                        self._fh.flush()
                self._count += 1
            except OSError as e:
                raise RepositoryError(f"Error escribiendo {self._path}: {e}") from e

    def close(self) -> None:
        if self._fh:
            try:
                self._fh.flush()
                self._fh.close()
            finally:
                self._fh = None


# =============================================================================
# CACHÉ DE LISTADOS (mejora 2: reanudar sin re-descargar ~800 páginas de índice)
# =============================================================================

class ListingCache:
    """Caché en disco de los ListingItem de cada tipo de contenido.

    - Formato nuevo: <nombre_salida>.<movie|series>.listing.json
    - Migra automáticamente las cachés legacy del main.py antiguo
      (.cache_movie_urls.json / .cache_serie_urls.json) si existen junto a
      la salida. El formato legacy es información idéntica, así que se
      aprovecha intacta.
    """

    _LEGACY_NAMES = {
        ContentType.MOVIE: ".cache_movie_urls.json",
        ContentType.SERIES: ".cache_serie_urls.json",
    }

    def __init__(self, output_path: str, ttl_seconds: float = 6 * 60 * 60):
        self._out_path = Path(output_path)
        self._dir = self._out_path.parent
        self._stem = self._out_path.stem
        self._ttl_seconds = max(0.0, ttl_seconds)

    def _path(self, ct: ContentType) -> Path:
        return self._dir / f"{self._stem}.{ct.value}.listing.json"

    def load(self, ct: ContentType) -> Optional[List[ListingItem]]:
        """Devuelve los items cacheados o None si no hay caché válida."""
        new_path = self._path(ct)
        raw: Optional[Any] = None
        origin: Optional[Path] = None

        if new_path.exists():
            origin = new_path
            try:
                raw = json.loads(new_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as e:
                log.warning("Caché de listado %s ilegible (%s); se ignora",
                            new_path, e)
        else:
            legacy = self._dir / self._LEGACY_NAMES[ct]
            if legacy.exists():
                try:
                    raw = json.loads(legacy.read_text(encoding="utf-8"))
                    origin = legacy
                    log.info("Caché legacy %s migrada -> %s",
                             legacy.name, new_path.name)
                except (OSError, json.JSONDecodeError) as e:
                    log.warning("Caché legacy %s ilegible (%s)", legacy, e)

        if origin is not None:
            try:
                age_seconds = time.time() - origin.stat().st_mtime
                if self._ttl_seconds == 0 or age_seconds > self._ttl_seconds:
                    log.info("Caché de listado %s vencida (%.0fs); se actualizará", origin, age_seconds)
                    return None
            except OSError as e:
                log.warning("No se pudo comprobar la antigüedad de %s: %s", origin, e)
                return None

        if not isinstance(raw, list) or not raw:
            return None

        items: List[ListingItem] = []
        for row in raw:
            if not isinstance(row, dict):
                continue
            tmdb_id = row.get("tmdb_id")
            slug = row.get("slug")
            url = row.get("url_publica")
            if not tmdb_id or not slug or not url:
                continue
            try:
                normalized_id = int(tmdb_id)
            except (TypeError, ValueError):
                continue
            items.append(ListingItem(
                tmdb_id=normalized_id,
                slug=slug,
                url_publica=url,
                titulo=row.get("titulo"),
                poster=row.get("poster"),
                content_type=ct,
            ))

        if not items:
            return None
        # Persistir en formato nuevo si veníamos de legacy
        try:
            self.save(ct, items)
        except OSError as e:
            log.warning("No se pudo re-guardar la caché migrada: %s", e)
        log.info("[CACHE-%s] %d items cargados desde %s",
                 ct.value.upper(), len(items), origin)
        return items

    def save(self, ct: ContentType, items: List[ListingItem]) -> None:
        path = self._path(ct)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = [
            {"tmdb_id": it.tmdb_id, "slug": it.slug,
             "url_publica": it.url_publica, "titulo": it.titulo,
             "poster": it.poster}
            for it in items
        ]
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(path)  # rename atómico: nunca queda fichero corrupto
        log.info("[CACHE-%s] %d items guardados en %s",
                 ct.value.upper(), len(items), path)


# =============================================================================
# HEARTBEAT / WATCHDOG (mejora 3: detectar proceso colgado, no zombis mudos)
# =============================================================================

class Heartbeat(threading.Thread):
    """Hilo daemon que emite un latido periódico con contadores vivos.

    Si transcurren más de `stall_after` segundos sin actividad (ningún item
    procesado, saltado o página de listado descargada), avisa con ERROR:
    es la señal de que el proceso está colgado y no un zombi silencioso
    (como el que quedó corriendo 10h sin log).
    """

    def __init__(self,
                 interval: float = 30.0,
                 stall_after: float = 240.0,
                 get_written: Optional[Callable[[], int]] = None):
        super().__init__(daemon=True, name="heartbeat")
        self._interval = interval
        self._stall_after = stall_after
        self._get_written = get_written or (lambda: 0)
        self._stop_evt = threading.Event()
        self._activity_lock = threading.Lock()
        self._last_activity = time.monotonic()
        self._counters: Dict[str, int] = {
            "items_ok": 0, "items_skip": 0, "items_err": 0,
            "list_pages": 0,
        }

    def beat(self, bucket: str = "items_ok") -> None:
        """Marca actividad y suma 1 al contador indicado."""
        with self._activity_lock:
            self._last_activity = time.monotonic()
            self._counters[bucket] = self._counters.get(bucket, 0) + 1

    def stop(self) -> None:
        self._stop_evt.set()

    def run(self) -> None:
        while not self._stop_evt.wait(self._interval):
            with self._activity_lock:
                idle = time.monotonic() - self._last_activity
                c = dict(self._counters)
            msg = ("[HEARTBEAT] escritos=%d ok=%d skip=%d err=%d "
                   "list_pages=%d idle=%.0fs")
            args = (self._get_written(), c.get("items_ok", 0),
                    c.get("items_skip", 0), c.get("items_err", 0),
                    c.get("list_pages", 0), idle)
            if idle >= self._stall_after:
                log.error(msg + "  <-- POSIBLE PROCESO COLGADO "
                          "(sin progreso >= %.0fs)", *args, self._stall_after)
            else:
                # INFO (no DEBUG): el latido ES la senal de vida anti-zombi.
                log.info(msg, *args)


# =============================================================================
# REPOSITORIO DE PROGRESO (reanudacion)
# =============================================================================

class ProgressRepository:
    """Persiste un set de URLs ya procesadas para reanudar el scraping.

    Usa un fichero de texto con una URL por linea. Es trivial y robusto:
    si se cae el proceso, el fichero queda con lo procesado hasta el momento.
    """

    def __init__(self, path: str):
        self._path = path
        self._seen: Set[str] = set()
        self._fh: Optional[Any] = None
        self._lock = threading.Lock()
        self._load()

    def _load(self) -> None:
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                self._seen = {line.strip() for line in f if line.strip()}
        except FileNotFoundError:
            self._seen = set()

    def __enter__(self) -> "ProgressRepository":
        # Modo append: solo aniadimos nuevas URLs procesadas
        Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self._path, "a", encoding="utf-8", buffering=1)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    @property
    def count(self) -> int:
        return len(self._seen)

    def already_processed(self, url: str) -> bool:
        with self._lock:
            return url in self._seen

    def mark_processed(self, url: str) -> None:
        with self._lock:
            if url in self._seen:
                return
            if self._fh is None:
                raise RepositoryError("ProgressRepository no abierto (usa 'with')")
            self._fh.write(url + "\n")
            self._fh.flush()
            self._seen.add(url)

    def close(self) -> None:
        if self._fh:
            try:
                self._fh.flush()
                self._fh.close()
            finally:
                self._fh = None


# =============================================================================
# EXPORTACION A JSON ANIDADO (a partir del JSONL)
# =============================================================================

def export_nested_json(jsonl_path: str, json_path: str) -> None:
    """Lee el JSONL (1 titulo por linea) y genera un JSON anidado unificado
    con la misma estructura que pedia el usuario (serie -> temporadas ->
    episodios -> proveedores)."""
    log.info("Exportando JSON anidado a %s ...", json_path)
    titles: List[Dict[str, Any]] = []
    try:
        with open(jsonl_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    titles.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        log.error("No existe %s, no se puede exportar", jsonl_path)
        return

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(titles, f, ensure_ascii=False, indent=2)

    n_peli = sum(1 for t in titles if t.get("tipo") == "pelicula")
    n_serie = sum(1 for t in titles if t.get("tipo") == "serie")
    log.info("JSON guardado: %s (%d titulos: %d peliculas, %d series)",
             json_path, len(titles), n_peli, n_serie)


# =============================================================================
# SERVICIOS DE SCRAPING
# =============================================================================

class _DelayMixin:
    cfg: Config

    def _sleep(self) -> None:
        time.sleep(random.uniform(self.cfg.DELAY_MIN, self.cfg.DELAY_MAX))


def verify_robots_policy(http: AbstractHttpClient, cfg: Config) -> RobotFileParser:
    robots_url = urljoin(cfg.BASE_URL, '/robots.txt')
    try:
        response = http.get(robots_url)
    except HttpError as error:
        if error.last_status == 404:
            policy = RobotFileParser()
            policy.parse([])
            return policy
        raise PermissionError(f'Cannot verify robots.txt (HTTP {error.last_status}).') from error

    policy = RobotFileParser()
    policy.set_url(robots_url)
    policy.parse(response.text.splitlines())
    return policy


class ListingService(_DelayMixin):
    """Recorre las páginas de listado y devuelve ListingItems únicos.

    Si se inyecta un ListingCache, guarda el resultado al final para que las
    siguientes ejecuciones no tengan que re-descargar las ~800 paginas de
    indice (mejora 2).
    """

    def __init__(self, http: AbstractHttpClient,
                 parser: NextDataParser,
                 cfg: Config = DEFAULT_CONFIG,
                 cache: Optional[ListingCache] = None,
                 heartbeat: Optional[Heartbeat] = None,
                 stop_event: Optional[threading.Event] = None,
                 robots_policy: Optional[RobotFileParser] = None,
                 max_pages: Optional[int] = None):
        self.http = http
        self.parser = parser
        self.cfg = cfg
        self._cache = cache
        self._heartbeat = heartbeat
        self._stop_event = stop_event
        self._robots_policy = robots_policy
        self._max_pages = max_pages
        self.failures = 0
        self._mapper = MappingService(cfg)

    def fetch(self, content_type: ContentType,
              progress_cb: Optional[Callable[[int, Optional[int]], None]] = None
              ) -> List[ListingItem]:
        # --- Intentar caché primero (mejora 2) ---
        if self._cache is not None:
            cached = self._cache.load(content_type)
            if cached is not None:
                log.info("[LIST-%s] Usando caché (%d items); "
                         "no se re-descargan los listados",
                         content_type.value.upper(), len(cached))
                return cached

        items: List[ListingItem] = []
        seen: Set[int] = set()
        page = 1
        total_pages: Optional[int] = None

        while not (self._stop_event and self._stop_event.is_set()):
            url = (f"{self.cfg.BASE_URL}{content_type.list_path}"
                   if page == 1
                   else f"{self.cfg.BASE_URL}{content_type.list_path}/page/{page}")
            log.info("[LIST-%s] Pagina %d: %s", content_type.value.upper(), page, url)
            if self._robots_policy and not self._robots_policy.can_fetch(self.cfg.USER_AGENT, url):
                raise PermissionError(f'robots.txt disallows {url}')

            try:
                resp = self.http.get(url)
            except HttpError as e:
                log.error(str(e))
                self.failures += 1
                break
            if not resp:
                self.failures += 1
                break

            pp = self.parser.page_props(self.parser.parse(resp.text))
            if total_pages is None:
                total_pages = pp.get("pages")
                if total_pages:
                    log.info("  Paginas reportadas: %d (~%d items)",
                             total_pages, total_pages * self.cfg.ITEMS_PER_PAGE)

            # Extraer desde el pp ya parseado: evita parsear el HTML 2 veces
            page_items = self._mapper.listing_items_from_props(pp, content_type)
            if page == 1 and not page_items:
                self.failures += 1
                log.error('No se pudieron parsear títulos en la primera página de %s', content_type.value)
                break
            nuevos = sum(1 for li in page_items if li.tmdb_id not in seen)
            for li in page_items:
                if li.tmdb_id not in seen:
                    seen.add(li.tmdb_id)
                    items.append(li)

            log.info("  Pagina %d: %d items, %d nuevos (acum: %d)",
                     page, len(page_items), nuevos, len(items))
            if progress_cb:
                progress_cb(len(items), total_pages)
            if self._heartbeat:
                self._heartbeat.beat("list_pages")

            if total_pages and page >= total_pages:
                break
            if self._max_pages is not None and page >= self._max_pages:
                break
            if nuevos == 0 and not total_pages:
                break

            page += 1
            self._sleep()

        log.info("[LIST-%s] Total unicos: %d",
                 content_type.value.upper(), len(items))

        # Persistir en caché para reanudaciones instantáneas (mejora 2)
        if self._cache is not None and items:
            try:
                self._cache.save(content_type, items)
            except OSError as e:
                log.warning("No se pudo guardar la caché de listado: %s", e)
        return items


class DetailService(_DelayMixin):
    """Procesa páginas de detalle y emite Titles al repositorio."""

    def __init__(self, http: AbstractHttpClient,
                 parser: NextDataParser,
                 mapper: MappingService,
                 repo: TitleRepository,
                 cfg: Config = DEFAULT_CONFIG,
                 heartbeat: Optional[Heartbeat] = None,
                 stop_event: Optional[threading.Event] = None,
                 robots_policy: Optional[RobotFileParser] = None):
        self.http = http
        self.parser = parser
        self.mapper = mapper
        self.repo = repo
        self.cfg = cfg
        self._heartbeat = heartbeat
        self._stop_event = stop_event
        self._robots_policy = robots_policy
        self.failures = 0

    def _is_allowed(self, url: str) -> bool:
        return not self._robots_policy or self._robots_policy.can_fetch(self.cfg.USER_AGENT, url)

    # ----------------- PELICULA -----------------
    def process_movie(self, listing: ListingItem) -> bool:
        if self._stop_event and self._stop_event.is_set():
            return False
        log.info("[PELICULA] %s", listing.url_publica)
        if not self._is_allowed(listing.url_publica):
            log.warning("robots.txt disallows %s", listing.url_publica)
            self.failures += 1
            return False
        try:
            resp = self.http.get(listing.url_publica)
        except HttpError as e:
            log.error(str(e))
            self.failures += 1
            return False
        if not resp:
            self.failures += 1
            return False

        movie = self.mapper.movie_from_page(resp.text, listing)
        if not movie:
            log.error("thisMovie no encontrado en %s", listing.url_publica)
            self.failures += 1
            return False

        # Resolver URLs reales del player.php para cada proveedor
        if self.cfg.RESOLVE_PROVIDER_URLS and movie.proveedores:
            log.info("  -> Resolviendo %d URLs de proveedores...",
                     len(movie.proveedores))
            resolved = enrich_providers_with_real_urls(
                self.http, movie.proveedores,
                referer=listing.url_publica,
                delay_min=min(self.cfg.DELAY_MIN, 1.0),
                delay_max=min(self.cfg.DELAY_MAX, 1.5),
                max_workers=self.cfg.RESOLVE_WORKERS,
                cfg=self.cfg,
            )
            # Como Movie es frozen, usamos dataclasses.replace para crear uno nuevo
            movie = dataclasses.replace(movie, proveedores=resolved)

        self.repo.save(movie)
        if self._heartbeat:
            self._heartbeat.beat("items_ok")
        log.info("  -> %s | %d proveedores extraídos", movie.titulo, len(movie.proveedores))
        return True

    # ----------------- SERIE + EPISODIOS -----------------
    def process_series(self, listing: ListingItem) -> bool:
        failures_before = self.failures
        if self._stop_event and self._stop_event.is_set():
            return False
        log.info("[SERIE] %s", listing.url_publica)
        if not self._is_allowed(listing.url_publica):
            log.warning("robots.txt disallows %s", listing.url_publica)
            self.failures += 1
            return False
        try:
            resp = self.http.get(listing.url_publica)
        except HttpError as e:
            log.error(str(e))
            self.failures += 1
            return False
        if not resp:
            self.failures += 1
            return False

        meta = self.mapper.series_meta_from_page(resp.text, listing)
        if not meta:
            log.error("thisSerie no encontrado en %s", listing.url_publica)
            self.failures += 1
            return False

        seasons_raw: List[Dict[str, Any]] = [
            season for season in meta.pop("seasons_raw", [])
            if isinstance(season, dict)
        ]
        valid_season_numbers = []
        for season in seasons_raw:
            try:
                season['number'] = int(season.get('number'))
                valid_season_numbers.append(season['number'])
            except (TypeError, ValueError):
                season['number'] = None
        next_season_number = max(valid_season_numbers, default=0) + 1
        for season in seasons_raw:
            if season['number'] is None:
                season['number'] = next_season_number
                next_season_number += 1
        seasons_raw.sort(key=MappingService._number_sort_key)
        for season in seasons_raw:
            episodes = [
                dict(episode) for episode in (season.get("episodes") or [])
                if isinstance(episode, dict)
            ]
            for episode_index, episode in enumerate(episodes, 1):
                try:
                    episode['number'] = int(episode.get('number'))
                except (TypeError, ValueError):
                    episode['number'] = episode_index
            season["episodes"] = sorted(episodes, key=MappingService._number_sort_key)
        log.info("  -> %d temporadas", len(seasons_raw))

        if self.cfg.EPISODE_WORKERS > 1 and seasons_raw:
            seasons = self._all_seasons_parallel(seasons_raw)
        else:
            seasons = []
            for season_raw in seasons_raw:
                season = self.mapper.season_from_raw(
                    season_raw,
                    episode_fetcher=self._fetch_episode,
                )
                if season is not None:
                    seasons.append(season)

        series = Series(
            titulo=meta["titulo"],
            titulo_original=meta["titulo_original"],
            slug=meta["slug"],
            tmdb_id=meta["tmdb_id"],
            anio=meta["anio"],
            calificacion=meta["calificacion"],
            votos=meta["votos"],
            descripcion=meta["descripcion"],
            poster=meta["poster"],
            backdrop=meta["backdrop"],
            url_origen=meta["url_origen"],
            fecha_emision=meta["fecha_emision"],
            actores=meta["actores"],
            temporadas=tuple(seasons),
        )
        if self.failures > failures_before:
            log.warning("Serie %s incompleta; se reintentará en el siguiente ciclo.", series.slug)
            return False
        self.repo.save(series)
        if self._heartbeat:
            self._heartbeat.beat("items_ok")
        total_eps = sum(len(s.episodios) for s in seasons)
        log.info("  -> %s | %d episodios", series.titulo, total_eps)
        return True

    # ----------------- EPISODIO -----------------
    def _fetch_episode(self, ep_url: str,
                       ep_preview: Dict[str, Any]) -> Optional[Episode]:
        if self._stop_event and self._stop_event.is_set():
            return self.mapper.episode_from_preview(ep_url, ep_preview)
        if not ep_url:
            return self.mapper.episode_from_preview(ep_url, ep_preview)
        if not self._is_allowed(ep_url):
            return self.mapper.episode_from_preview(ep_url, ep_preview)
        try:
            resp = self.http.get(ep_url)
        except HttpError as e:
            log.warning("Episodio fallido; conservando los metadatos del listado: %s", e)
            self.failures += 1
            return self.mapper.episode_from_preview(ep_url, ep_preview)
        if not resp:
            self.failures += 1
            return self.mapper.episode_from_preview(ep_url, ep_preview)
        ep = self.mapper.episode_from_html(resp.text, ep_url, fallback=ep_preview)
        if ep is None:
            return self.mapper.episode_from_preview(ep_url, ep_preview)

        # Resolver URLs reales del player.php para cada proveedor del episodio
        if self.cfg.RESOLVE_PROVIDER_URLS and ep.proveedores:
            try:
                resolved = enrich_providers_with_real_urls(
                    self.http, ep.proveedores,
                    referer=ep_url,
                    delay_min=min(self.cfg.DELAY_MIN, 1.0),
                    delay_max=min(self.cfg.DELAY_MAX, 1.5),
                    max_workers=self.cfg.RESOLVE_WORKERS,
                    cfg=self.cfg,
                )
                ep = dataclasses.replace(ep, proveedores=resolved)
            except Exception as error:
                log.warning("No se pudieron resolver los proveedores de %s: %s", ep_url, error)

        self._sleep()
        return ep

    # ----------------- MEJORA 7: episodios en paralelo -----------------
    def _all_seasons_parallel(self, seasons_raw: List[Dict[str, Any]]
                              ) -> List[Season]:
        """Procesa TODOS los episodios de TODAS las temporadas en un pool
        paralelo, pero reconstruye las temporadas EN ORDEN.

        Cada episodio individual pasa por _fetch_episode, que ya aplica su
        propio sleep de cortesía (uno por hilo trabajador)."""
        # 1) Aplanar (season_idx, ep_idx) -> (season_raw, ep_raw)
        plan: List[Tuple[int, int, str, Dict[str, Any]]] = []
        for s_idx, season_raw in enumerate(seasons_raw):
            numero = season_raw.get("number")
            if numero is None:
                continue
            for e_idx, ep_raw in enumerate(season_raw.get("episodes", []) or []):
                ep_slug = (ep_raw.get("url") or {}).get("slug")
                ep_url = UrlUtils.public_episode_url(ep_slug, self.cfg) if ep_slug else ""
                plan.append((s_idx, e_idx, ep_url, ep_raw))

        total_eps = sum(len(season.get("episodes", []) or []) for season in seasons_raw)
        log.info("  -> %d episodios a procesar con %d workers",
                 total_eps, self.cfg.EPISODE_WORKERS)
        if not plan:
            return [
                Season(
                    numero=season.get('number'),
                    titulo=f"Temporada {season.get('number')}",
                    episodios=(),
                )
                for season in seasons_raw if season.get('number') is not None
            ]

        # 2) Ejecutar en paralelo guardando resultados por (s_idx, e_idx)
        results: Dict[Tuple[int, int], Optional[Episode]] = {}
        with ThreadPoolExecutor(max_workers=self.cfg.EPISODE_WORKERS,
                                thread_name_prefix="episode") as pool:
            fut_map = {
                pool.submit(self._fetch_episode, ep_url, ep_raw): (s, e)
                for (s, e, ep_url, ep_raw) in plan
            }
            for fut in as_completed(fut_map):
                key = fut_map[fut]
                try:
                    results[key] = fut.result()
                except Exception as e:
                    log.warning("Episodio (s%s,e%s) excepcion: %s",
                                key[0], key[1], e)
                    self.failures += 1
                    results[key] = None

        # 3) Reconstruir temporadas en orden original, episodios ordenados
        seasons: List[Season] = []
        for s_idx, season_raw in enumerate(seasons_raw):
            numero = season_raw.get("number")
            if numero is None:
                continue
            eps: List[Episode] = []
            for e_idx, ep_raw in enumerate(season_raw.get("episodes", []) or []):
                ep = results.get((s_idx, e_idx))
                if ep is None:
                    ep_slug = (ep_raw.get("url") or {}).get("slug")
                    ep_url = UrlUtils.public_episode_url(ep_slug, self.cfg) if ep_slug else ""
                    ep = self.mapper.episode_from_preview(ep_url, ep_raw)
                if ep is not None:
                    eps.append(ep)
            seasons.append(Season(
                numero=numero,
                titulo=f"Temporada {numero}",
                episodios=tuple(eps),
            ))
        n_ok = sum(1 for v in results.values() if v is not None)
        log.info("  -> Episodios resueltos: %d/%d", n_ok, total_eps)
        return seasons


# =============================================================================
# ORQUESTADOR
# =============================================================================

class ScrapingOrchestrator:
    """Coordina el pipeline completo. Punto de entrada programático."""

    def __init__(self,
                 cfg: Config = DEFAULT_CONFIG,
                 http: Optional[AbstractHttpClient] = None,
                 repo: Optional[TitleRepository] = None,
                 progress: Optional[ProgressRepository] = None,
                 listing_cache: Optional[ListingCache] = None,
                 stop_event: Optional[threading.Event] = None,
                 robots_policy: Optional[RobotFileParser] = None,
                 max_pages: Optional[int] = None):
        self.cfg = cfg
        self.http = http or HttpClientFactory.build(cfg)
        self.parser = NextDataParser(cfg)
        self.mapper = MappingService(cfg)
        self.repo = repo
        self.progress = progress  # opcional: si es None, no hay reanudacion
        self.listing_cache = listing_cache
        self.stop_event = stop_event
        self.robots_policy = robots_policy
        self.max_pages = max_pages
        self.failure_count = 0
        # Heartbeat compartido para listing y detail (mejora 3)
        self.heartbeat = Heartbeat(
            interval=cfg.HEARTBEAT_SECONDS,
            stall_after=cfg.STALL_WARN_SECONDS,
            get_written=lambda: self.repo.count if self.repo else 0,
        )

    def run(self, content_types: Iterable[ContentType]) -> None:
        if self.repo is None:
            raise RepositoryError("Debes inyectar un TitleRepository (con 'with')")
        ctypes = list(content_types)
        if not ctypes:
            raise ValueError("content_types no puede estar vacio")

        listing_service = ListingService(self.http, self.parser, self.cfg,
                                         cache=self.listing_cache,
                                         heartbeat=self.heartbeat,
                                         stop_event=self.stop_event,
                                         robots_policy=self.robots_policy,
                                         max_pages=self.max_pages)
        detail_service = DetailService(self.http, self.parser, self.mapper,
                                       self.repo, self.cfg,
                                       heartbeat=self.heartbeat,
                                       stop_event=self.stop_event,
                                       robots_policy=self.robots_policy)

        self.heartbeat.start()
        try:
            for ct in ctypes:
                if self.stop_event and self.stop_event.is_set():
                    break
                listing_failures_before = listing_service.failures
                items = listing_service.fetch(ct)
                self.failure_count += listing_service.failures - listing_failures_before
                if items:
                    new_items = []
                    existing_count = 0
                    for item in items:
                        if self.repo.contains_listing(item, ct):
                            existing_count += 1
                            self.heartbeat.beat('items_skip')
                        else:
                            new_items.append(item)
                    if existing_count:
                        log.info("%s: omitidos %d títulos ya existentes en Turso", ct.value, existing_count)
                    items = new_items
                log.info("==== Detalle de %d %s ====", len(items), ct.value)
                if ct is ContentType.MOVIE and self.cfg.DETAIL_WORKERS > 1:
                    ok, skipped = self._run_movies_parallel(
                        detail_service, items)
                    log.info("%s procesados: %d/%d (saltados por reanudacion: %d)",
                             ct.value, ok, len(items), skipped)
                else:
                    ok, skipped = self._run_one_type(detail_service, ct, items)
                    log.info("%s procesados: %d/%d (saltados por reanudacion: %d)",
                             ct.value, ok, len(items), skipped)
                self.failure_count += detail_service.failures
                detail_service.failures = 0

            log.info("=== FINALIZADO. Registros procesados: %d; errores: %d ===",
                     self.repo.count, self.failure_count)
        finally:
            self.heartbeat.stop()

    # ----------------- mejora 6: detalle paralelo por tipo -----------------

    def _run_movies_parallel(self, detail_service: "DetailService",
                             items: List[ListingItem]) -> Tuple[int, int]:
        """Procesa peliculas en un pool de DETAIL_WORKERS hilos.

        - El skip por reanudacion se evalua ANTES de entrar al pool (los sets
          compartidos de ProgressRepository ya tienen lock interno).
        - El orden de ESCRITURA en el JSONL no es secuencial (cada hilo escribe
          al terminar su pelicula), pero eso no importa para un formato JSONL.
        - El delay de cortesía lo lleva cada worker dentro de process_movie.
        """
        # 1) pre-filtrar lo ya procesado fuera del pool
        pendientes: List[ListingItem] = []
        skipped = 0
        for item in items:
            if self.progress and self.progress.already_processed(item.url_publica):
                skipped += 1
                self.heartbeat.beat("items_skip")
            else:
                pendientes.append(item)

        total = len(pendientes)
        log.info("Pool de peliculas activo: %d workers sobre %d pendientes "
                 "(%d ya hechas)", self.cfg.DETAIL_WORKERS, total, skipped)

        ok = 0

        def _one(it: ListingItem) -> bool:
            try:
                return detail_service.process_movie(it)
            except ScraperError as e:
                log.error("ERROR pelicula %s: %s", it.url_publica, e)
                return False
            except Exception as e:
                log.error("ERROR inesperado en %s: %s", it.url_publica, e)
                return False

        with ThreadPoolExecutor(max_workers=self.cfg.DETAIL_WORKERS,
                                thread_name_prefix="movie") as pool:
            fut_map = {pool.submit(_one, item): item for item in pendientes}
            for n, fut in enumerate(as_completed(fut_map), 1):
                item = fut_map[fut]
                success = False
                try:
                    success = fut.result()
                except Exception as e:
                    log.error("ERROR pool %s: %s", item.url_publica, e)
                if success:
                    ok += 1
                    if self.progress:
                        self.progress.mark_processed(item.url_publica)
                else:
                    detail_service.failures += 1
                    self.heartbeat.beat("items_err")
                if n % 25 == 0 or n == total:
                    log.info("  [paralelo %d/%d] (escritas=%d)",
                             n, total, self.repo.count)
        return ok, skipped

    def _run_one_type(self, detail_service: "DetailService",
                      ct: ContentType,
                      items: List[ListingItem]) -> Tuple[int, int]:
        """Camino secuencial usado para SERIES (cada serie ya paraleliza sus
        episodios) y para peliculas cuando DETAIL_WORKERS==1."""
        ok = 0
        skipped = 0
        for i, item in enumerate(items, 1):
            if self.stop_event and self.stop_event.is_set():
                break
            if self.progress and self.progress.already_processed(item.url_publica):
                log.info("[%d/%d] Saltando (ya procesada): %s",
                         i, len(items), item.url_publica)
                skipped += 1
                self.heartbeat.beat("items_skip")
                continue

            if i % 25 == 0 or i == len(items):
                log.info("  [%d/%d] (escritas=%d)", i, len(items),
                         self.repo.count)
            try:
                fn = (detail_service.process_movie
                      if ct is ContentType.MOVIE
                      else detail_service.process_series)
                ok_before = ok
                if fn(item):
                    ok += 1
                    if self.progress:
                        self.progress.mark_processed(item.url_publica)
                if ok == ok_before:
                    detail_service.failures += 1
                    self.heartbeat.beat("items_err")
            except ScraperError as e:
                detail_service.failures += 1
                self.heartbeat.beat("items_err")
                log.error("ERROR %s en %s: %s", ct.value, item.url_publica, e)
            detail_service._sleep()
        return ok, skipped

    def close(self) -> None:
        self.http.close()


def run_scraper_once(turso_sink, *, save_json: bool = False,
                     json_directory: Optional[Path] = None,
                     stop_event: Optional[threading.Event] = None,
                     max_pages: Optional[int] = None,
                     only_new: bool = True) -> dict:
    """Run one full catalog pass; Turso is the primary persistence target."""
    json_directory = Path(json_directory or Path(__file__).resolve().parent / 'data')
    output_path = json_directory / 'poseidon_titles.jsonl'
    json_path = json_directory / 'poseidon_titles.json'
    cfg = dataclasses.replace(DEFAULT_CONFIG, RESOLVE_PROVIDER_URLS=False)
    http = HttpClientFactory.build(cfg)
    try:
        robots_policy = verify_robots_policy(http, cfg)
    except Exception:
        http.close()
        raise
    repository = TitleRepository(
        str(output_path),
        save_json=save_json,
        turso_sink=turso_sink,
        only_new=only_new,
    )
    allowed_catalog_urls = [
        f'{cfg.BASE_URL}{content_type.list_path}'
        for content_type in (ContentType.MOVIE, ContentType.SERIES)
    ]
    disallowed_urls = [
        url for url in allowed_catalog_urls
        if not robots_policy.can_fetch(cfg.USER_AGENT, url)
    ]
    if disallowed_urls:
        http.close()
        raise PermissionError(f'robots.txt disallows catalog paths: {disallowed_urls}')

    orchestrator = ScrapingOrchestrator(
        cfg=cfg,
        http=http,
        progress=None,
        listing_cache=None,
        stop_event=stop_event,
        robots_policy=robots_policy,
        max_pages=max_pages,
    )
    try:
        with repository:
            orchestrator.repo = repository
            orchestrator.run([ContentType.MOVIE, ContentType.SERIES])
        if save_json and not (stop_event and stop_event.is_set()):
            export_nested_json(str(output_path), str(json_path))
        return {
            'saved': repository.count,
            'json_enabled': save_json,
            'failures': orchestrator.failure_count,
        }
    finally:
        orchestrator.close()
