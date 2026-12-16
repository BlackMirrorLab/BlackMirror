<div align="right">

[🇺🇸 Read in English](./README.md) | [🇪🇸 Leer en Español](./README.es.md)

</div>

<div align="center">
  <img src="https://via.placeholder.com/150x150/000000/3b82f6?text=BM" alt="Black Mirror Logo" width="120" />
  <h1>Black Mirror OS</h1>
  <p><em>Plataforma de Streaming & IA de Nueva Generación Renderizada en el Edge</em></p>

  <!-- Badges -->
  <img src="https://img.shields.io/badge/React-19-blue?style=for-the-badge&logo=react" alt="React" />
  <img src="https://img.shields.io/badge/TypeScript-Ready-blue?style=for-the-badge&logo=typescript" alt="TypeScript" />
  <img src="https://img.shields.io/badge/Tailwind_CSS-v4-06B6D4?style=for-the-badge&logo=tailwind-css" alt="Tailwind CSS" />
  <img src="https://img.shields.io/badge/Cloudflare-Workers-F38020?style=for-the-badge&logo=cloudflare" alt="Cloudflare" />
  <img src="https://img.shields.io/badge/Turso-Database-4ADE80?style=for-the-badge&logo=sqlite" alt="Turso" />
  <img src="https://img.shields.io/badge/Python-Scraper-3776AB?style=for-the-badge&logo=python" alt="Python" />
</div>

---

## 📖 Resumen

Black Mirror es un prototipo full-stack de catálogo multimedia con una interfaz futurista en modo oscuro. Incluye una API en Cloudflare Workers, almacenamiento Turso, scrapers Python independientes y una interfaz React.

La IA aún no está conectada: el chat informa que falta configurar esa integración. El proyecto usa separación por capas en algunas áreas, pero todavía requiere pruebas, despliegue y revisión operativa antes de considerarse listo para producción.

## ✨ Características Principales

- **UI/UX Futurista**: Una interfaz premium en modo oscuro construida con **Tailwind CSS v4**, con glassmorphism, animaciones dinámicas, detalles en neón y una barra de desplazamiento cinemática personalizada.
- **Arquitectura Universal de Contenido**: Una arquitectura híbrida JSON tipo NoSQL altamente escalable alojada en **Turso Edge Database**. Almacena Películas, Series, Anime y Anime para Adultos en una sola tabla unificada, utilizando payloads JSON para flexibilidad infinita de esquema.
- **Scrapers Python**: AnimeAV1 y Hentaila sincronizan sus catálogos con Turso. Poseidon2HD también tiene un servicio FastAPI que guarda películas (`Pelicula`) y series (`Serie`) directamente en Turso; el JSON local es opcional y está apagado por defecto.
- **API en el Edge**: Una API REST construida con Hono.js y desplegada en Cloudflare Workers. Los listados requieren una sesión firmada, validan los parámetros y limitan cada página a 100 elementos; la interfaz pide 50 por página.
- **Paginación del catálogo**: El frontend usa SWR y carga más resultados bajo demanda, con búsqueda en el servidor en vez de descargar miles de elementos al navegador.
- **Autenticación**: Las contraseñas nuevas se almacenan con PBKDF2-HMAC-SHA-256 y la API emite tokens firmados con vencimiento. Las contraseñas antiguas se convierten al hash al ejecutar la migración de base de datos.
- **Navegación SPA**: La navegación se mantiene en estado de React y precarga el detalle de un título al pasar el cursor sobre su tarjeta.
- **Arquitectura Empresarial**: Estricta separación de responsabilidades que garantiza que la interfaz de usuario no sepa nada sobre cómo se obtienen los datos de la API, y las rutas HTTP no sepan nada sobre las implementaciones de la base de datos.

---

## 🏛️ Resumen de arquitectura

### Backend — Clean Architecture (Cloudflare Workers)

La API del backend evita la clásica trampa del "monolito" al implementar una **Clean Architecture** estricta. Esto garantiza la separación de responsabilidades y prepara el código para el futuro.

```mermaid
graph TD
    A[Capa de Presentación<br/>Rutas Hono] -->|Invoca| B(Capa de Casos de Uso<br/>Reglas de Negocio)
    B -->|Opera sobre| C{Capa de Dominio<br/>Entidades y Errores}
    D[Capa de Infraestructura<br/>Repositorios Turso] -->|Implementa| C
    B -->|Inyectado vía Composition Root| D
```

- **Capa de Dominio**: El núcleo de la aplicación. Contiene las entidades puras `User` y `Content` sin dependencias externas.
- **Capa de Casos de Uso**: Contiene reglas de negocio específicas de la aplicación (`AuthUseCases`, `ContentUseCases`). Orquesta el flujo de datos sin saber *de dónde* provienen los mismos.
- **Capa de Infraestructura**: Implementaciones concretas de nuestras interfaces. Actualmente impulsada por Turso (SQLite en el Edge). Cambiar de base de datos solo requiere intercambiar esta carpeta.
- **Capa de Presentación**: El punto de entrada. Maneja las solicitudes HTTP a través de Hono, autentica tokens y delega la ejecución a los Casos de Uso.
- **Composition Root**: La inyección de dependencias se maneja a nivel de cada solicitud en `index.js`, garantizando un uso seguro de la memoria en el entorno serverless de Cloudflare Workers.

### Frontend — Domain-Driven Design (DDD)

El frontend de React aplica un patrón **Domain-Driven Design** ligero y escalable, resolviendo el clásico problema de "estado espagueti" común en aplicaciones React:

```mermaid
graph TD
    A[Capa de Presentación<br/>Vistas y Componentes] -->|consume| B(Capa de Casos de Uso<br/>Hooks Personalizados)
    B -->|invoca| C[Capa de Infraestructura<br/>Servicios API]
    B -->|lee/escribe| D{Core / Dominio<br/>Modelos e Interfaces}
    C -->|implementa| D
    C -->|HTTP| E[API Cloudflare Workers]
```

- **Core / Domain**: Modelos e interfaces puras de TypeScript. Agnóstico del framework.
- **Core / Use Cases**: Hooks personalizados como `useContent` y `useContentDetail`, usados por las vistas para cargar listas paginadas y detalles mediante los servicios de API.
- **Infrastructure**: Servicios de API que manejan la comunicación HTTP con Cloudflare y endpoints de IA.
- **Presentation**: Componentes y Vistas puramente visuales. Reciben datos de los Casos de Uso y los renderizan — no hacen fetch de datos directamente.

---

## 📦 Esquema de Base de Datos

Este proyecto evita tablas fragmentadas y migraciones complejas utilizando una **Arquitectura Universal de Contenido**. Todo el contenido reside en una única tabla `content` altamente indexada:

| Columna | Tipo | Descripción |
|---------|------|-------------|
| `slug`, `content_type` | `TEXT` | Clave primaria compuesta; el slug es único dentro de cada tipo. |
| `content_type` | `TEXT` | Tipo persistido. Poseidon usa `Pelicula`/`Serie`; la API los presenta como `movie`/`series`. |
| `title` | `TEXT` | Título para mostrar. |
| `poster` | `TEXT` | URL del póster/miniatura. |
| `total_episodes` | `INTEGER` | Cantidad de episodios (por defecto 1 para películas). |
| `details` | `TEXT (JSON)` | Esquema JSON flexible para datos específicos del tipo (ej. servidores, actores, clasificaciones). |

Este enfoque híbrido SQL/NoSQL permite búsquedas globales ultrarrápidas (`SELECT * FROM content WHERE title LIKE ?`) sin costosas operaciones `JOIN`, mientras retiene la flexibilidad del formato JSON para metadatos complejos y profundamente anidados.

---

## 📂 Estructura del Repositorio

```text
BlackMirror/
├── src/                        # Frontend React (Arquitectura DDD)
│   ├── core/                   
│   │   ├── domain/             # Modelos puros en TS (tipos, interfaces)
│   │   └── useCases/           # Hooks personalizados de React con la lógica
│   ├── infrastructure/         # Implementaciones externas (clientes API)
│   ├── presentation/           # Capa de UI (vistas y componentes "tontos")
│   └── App.tsx                 # Enrutador principal
├── server/                     # API en Cloudflare Worker (Hono)
│   └── src/                    # Clean Architecture del Backend
│       ├── domain/             # Entidades principales y errores
│       ├── use_cases/          # Lógica de negocio
│       ├── infrastructure/     # Cliente DB Turso y repositorios
│       ├── presentation/       # Rutas HTTP (Hono)
│       └── index.js            # Composition Root (Inyección de Dependencias)
└── Scraping/                   # Scrapers en Python
    ├── Hentaila/               # Scraper de Anime Adulto (hentaila.com)
    │   ├── api.py              # Orquestador FastAPI y tarea en segundo plano
    │   ├── database.py         # Conexión directa a la BD de Turso
    │   └── hentaila_scraper.py # Lógica de web scraping (BeautifulSoup4)
    ├── Animeav1/               # Scraper de Anime regular (animeav1.com)
    │   ├── api.py              # Orquestador FastAPI y tarea en segundo plano
    │   ├── database.py         # Conexión directa a la BD de Turso
    │   └── animeav1_scraper.py # Scraper asíncrono (httpx + tenacity + SvelteKit)
    └── POSEIDONHD2/            # API FastAPI de películas y series Poseidon2HD
        ├── api.py              # API y ciclo de scraping en segundo plano
        ├── main.py             # Parser y pipeline de contenido
        ├── content_mapping.py  # Mapeo de películas/series y temporadas
        └── turso_importer.py   # Persistencia directa en Turso
```

---

## 🚀 Configuración de Desarrollo Local

**Requisitos previos:** Node.js (v18+) y Python 3.9+

### 1. API en el Edge (Cloudflare Worker)
```bash
cd server
npm install
```
Creá `server/.dev.vars` con tus credenciales y secretos locales:
```env
TURSO_DATABASE_URL=libsql://tu-url-db.turso.io
TURSO_AUTH_TOKEN=tu-token
AUTH_SECRET=un-secreto-aleatorio-de-al-menos-32-bytes
```
Inicializá o migrá el esquema antes de iniciar la API:
```bash
npm run db:setup
npm run dev
# La API correrá en http://localhost:8787
```
No publiques estos valores. En producción, configura `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN` y `AUTH_SECRET` como secretos de Cloudflare. Configurá `ALLOWED_ORIGINS` con el origen exacto del frontend.

### 2. Scrapers de Contenido (Python)
Hay múltiples scrapers independientes disponibles en el directorio `Scraping/`. Por ejemplo, para correr el scraper de Anime Adulto (Hentaila) o el scraper de Anime regular (AnimeAV1):
```bash
cd Scraping/Hentaila # O cd Scraping/Animeav1
pip install -r requirements.txt
```
Creá un archivo `.env` dentro del directorio específico del scraper. Para Python usa `https://` (si Render aún tiene `libsql://`, el código lo convierte automáticamente):
```env
TURSO_DATABASE_URL=https://tu-url-db.turso.io
TURSO_AUTH_TOKEN=tu-token
```
```bash
python api.py
# El daemon de scraping se ejecutará en segundo plano y expondrá una API de salud en el puerto 8000 (Hentaila) u 8001 (Animeav1)
```

### 3. API scraper Poseidon2HD
Ejecutá `npm run db:setup` desde `server/` antes del primer arranque. Crea `Scraping/POSEIDONHD2/.env`. Para Python usa `https://` (el servicio también convierte `libsql://` automáticamente):
```env
TURSO_DATABASE_URL=https://tu-url-db.turso.io
TURSO_AUTH_TOKEN=tu-token
POSEIDON_SAVE_JSON=false
POSEIDON_SCRAPE_INTERVAL_SECONDS=3600
```
Desde el directorio del scraper:
```bash
cd Scraping/POSEIDONHD2
pip install -r requirements.txt
python api.py
```
La API queda en `http://localhost:8002`; expone `/`, `/api/status` y `/api/stats`. Primero hace un scrape completo; solo lo considera exitoso si no hay errores. Después revisa únicamente la primera página de películas y series cada hora (30 minutos con `POSEIDON_SCRAPE_INTERVAL_SECONDS=1800`) y escribe solo títulos ausentes en Turso. No sobrescribe los existentes. Si el scrape completo falla, reintenta el ciclo completo en el siguiente intervalo. Los ciclos no se solapan.

El JSON local está apagado por defecto. `POSEIDON_SAVE_JSON=true` activa una copia JSONL/JSON además de Turso.

El JSON local está desactivado por defecto; activa `POSEIDON_SAVE_JSON=true` para guardar además `data/poseidon_titles.jsonl` y `data/poseidon_titles.json`.

El smoke test acotado generó `poseidon_smoke.json`; confirmó que `/series` entrega el listado bajo `pageProps.movies`. No se contactan los sitios de reproductores desde la API.

### 4. Frontend (Vite)
Abrí una nueva terminal en la raíz del proyecto:
```bash
npm install
```
Opcionalmente, creá un archivo `.env` para apuntar a tu API en producción:
```env
VITE_API_URL=https://tu-url-worker.workers.dev
```
```bash
npm run dev
# La UI correrá en http://localhost:5173
```

---

## 🌍 Despliegue en Producción

Cada componente vive en la plataforma que le corresponde:

| Componente | Plataforma | Notas |
|---|---|---|
| Frontend React | **Vercel** | Configura `VITE_API_URL` con la URL del Worker |
| API Hono | **Cloudflare Workers** | Plan gratuito suficiente para empezar |
| Scrapers FastAPI | **Render / Railway / Fly.io / VPS** | Requieren proceso persistente |
| Base de datos | **Turso** | Tier gratuito; compartida por todos los componentes |

### API en Cloudflare Workers

```bash
cd server
npx wrangler login
npx wrangler secret put TURSO_DATABASE_URL
npx wrangler secret put TURSO_AUTH_TOKEN
npx wrangler secret put AUTH_SECRET
npx wrangler secret put ALLOWED_ORIGINS   # ej: https://tu-app.vercel.app
npx wrangler deploy
```

Los scrapers **no** funcionan en Workers ni en Vercel Functions: son procesos de larga duración con bucles de actualización cada 30-60 minutos, y las plataformas serverless terminan procesos en segundos. Despliega cada `api.py` como un servicio web independiente en un host que mantenga el proceso vivo (Railway sin dormir es la opción más directa; el plan gratuito de Render duerme tras inactividad e interrumpiría los ciclos).

---

## 🔒 Seguridad y Mejores Prácticas

- **Entorno Zero-Trust**: Todos los archivos `.env` y `.dev.vars` son ignorados globalmente por Git. 
- **Despliegue en el Edge**: El backend de la app es serverless en Cloudflare Workers; los scrapers requieren un host con proceso persistente.
- **Errores de Dominio Personalizados**: El backend evita las excepciones genéricas utilizando estrictas clases de error tipadas (`NotFoundError`, `ValidationError`, `ConflictError`).
- **Scraping Resiliente**: Los scrapers corren bucles en segundo plano con errores registrados y concurrencia limitada, sin contactar hosts de reproductores.
