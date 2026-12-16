<div align="right">

[🇺🇸 Read in English](./README.md) | [🇪🇸 Leer en Español](./README.es.md)

</div>

<div align="center">
  <img src="https://via.placeholder.com/150x150/000000/3b82f6?text=BM" alt="Black Mirror Logo" width="120" />
  <h1>Black Mirror OS</h1>
  <p><em>A Next-Generation, Edge-Rendered Streaming & AI Platform</em></p>

  <!-- Badges -->
  <img src="https://img.shields.io/badge/React-19-blue?style=for-the-badge&logo=react" alt="React" />
  <img src="https://img.shields.io/badge/TypeScript-Ready-blue?style=for-the-badge&logo=typescript" alt="TypeScript" />
  <img src="https://img.shields.io/badge/Tailwind_CSS-v4-06B6D4?style=for-the-badge&logo=tailwind-css" alt="Tailwind CSS" />
  <img src="https://img.shields.io/badge/Cloudflare-Workers-F38020?style=for-the-badge&logo=cloudflare" alt="Cloudflare" />
  <img src="https://img.shields.io/badge/Turso-Database-4ADE80?style=for-the-badge&logo=sqlite" alt="Turso" />
  <img src="https://img.shields.io/badge/Python-Scraper-3776AB?style=for-the-badge&logo=python" alt="Python" />
</div>

---

## 📖 Overview

Black Mirror is a multimedia catalog prototype with a futuristic dark interface. It includes a Cloudflare Workers API, Turso storage, independent Python scrapers, and a React frontend.

The AI integration is not connected yet; the chat reports that it is unavailable. Some areas use layered architecture, but the project still needs deployment validation, tests, and operational review before production use.

## ✨ Core Features

- **Futuristic UI/UX**: A premium dark-mode interface built with **Tailwind CSS v4**, featuring glassmorphism, dynamic animations, flowing neon accents, and a custom cinematic scrollbar.
- **Universal Content Architecture**: A highly scalable NoSQL-like JSON architecture hosted on a **Turso Edge Database**. It stores Movies, Series, Anime, and Adult Anime in a single unified table, using JSON payloads for infinite schema flexibility.
- **Python scrapers**: AnimeAV1, Hentaila, and Poseidon2HD can run as FastAPI services that sync catalog content to Turso. Poseidon stores movie and series types separately and can optionally keep JSON output.
- **Edge API**: A REST API built with Hono and deployed on Cloudflare Workers. Content routes require a signed session; list requests are validated and limited to 100 records per page.
- **Catalog pagination**: The frontend uses SWR to load 50 results at a time, with server-side search rather than downloading the full catalog into the browser.
- **Authentication**: New passwords are stored using PBKDF2-HMAC-SHA-256 and the API issues expiring signed tokens. Existing plaintext passwords are migrated to hashes during database setup.
- **SPA navigation**: Navigation state lives in React, and hovering over a catalog card preloads its detail request.
- **Layered components**: Some UI and API responsibilities are separated into views, services, repositories, and use cases; coverage and boundaries are still evolving.

---

## 🏛️ Architecture Overview

### Backend — Clean Architecture (Cloudflare Workers)

The backend API avoids the common "monolith" trap by implementing strict **Clean Architecture**. This guarantees separation of concerns and future-proofs the codebase.

```mermaid
graph TD
    A[Presentation Layer<br/>Hono HTTP Routes] -->|Invokes| B(Use Cases Layer<br/>Business Rules)
    B -->|Operates on| C{Domain Layer<br/>Entities & Custom Errors}
    D[Infrastructure Layer<br/>Turso Repositories] -->|Implements| C
    B -->|Injected via Composition Root| D
```

- **Domain Layer**: The core of the application. Contains pure `User` and `Content` entities with zero external dependencies.
- **Use Cases Layer**: Contains application-specific business rules (`AuthUseCases`, `ContentUseCases`). It orchestrates data flow without knowing *where* the data comes from.
- **Infrastructure Layer**: Concrete implementations of our interfaces. Currently powered by Turso (SQLite on the Edge). Changing databases only requires swapping this folder.
- **Presentation Layer**: The entry point. Handles HTTP requests via Hono, authenticates tokens, and delegates execution to the Use Cases.
- **Composition Root**: Dependency injection is handled at the request level in `index.js`, ensuring safe memory usage in the serverless Cloudflare Workers environment.

### Frontend — Domain-Driven Design (DDD)

The React frontend applies a lightweight, scalable **Domain-Driven Design** pattern, resolving the classic "spaghetti state" problem common in React apps:

```mermaid
graph TD
    A[Presentation Layer<br/>Views & Components] -->|consumes| B(Use Cases Layer<br/>Custom Hooks)
    B -->|calls| C[Infrastructure Layer<br/>API Services]
    B -->|reads/writes| D{Core / Domain<br/>Models & Interfaces}
    C -->|implements| D
    C -->|HTTP| E[Cloudflare Workers API]
```

- **Core / Domain**: Pure TypeScript models and interfaces. Framework-agnostic.
- **Core / Use Cases**: Hooks such as `useContent` and `useContentDetail` are used by views to load paginated lists and detail records through API services.
- **Infrastructure**: API services that handle HTTP communication with Cloudflare and AI endpoints.
- **Presentation**: Purely visual Components and Views. They receive data from Use Cases and render it—they do not fetch data directly.

---

## 📦 Database Schema Design

This project avoids fragmented tables and complex migrations by using a **Universal Content Architecture**. All content resides in a single, highly indexed `content` table:

| Column | Type | Description |
|---------|------|-------------|
| `slug`, `content_type` | `TEXT` | Composite primary key; the slug is unique within a content type. |
| `content_type` | `TEXT` | Stored type. Poseidon uses `Pelicula`/`Serie`; the API exposes them as `movie`/`series`. |
| `title` | `TEXT` | Display title. |
| `poster` | `TEXT` | URL to the thumbnail/poster image. |
| `total_episodes` | `INTEGER` | Number of episodes (defaults to 1 for movies). |
| `details` | `TEXT (JSON)` | Flexible JSON schema for type-specific data (e.g., servers, actors, ratings). |

This hybrid SQL/NoSQL approach enables blazing-fast global searches (`SELECT * FROM content WHERE title LIKE ?`) without expensive `JOIN` operations, while retaining the flexibility of JSON for complex, deeply nested metadata.

---

## 📂 Repository Structure

```text
BlackMirror/
├── src/                        # React Frontend (DDD Architecture)
│   ├── core/                   
│   │   ├── domain/             # Pure TS models (types, interfaces)
│   │   └── useCases/           # Custom React hooks containing UI logic
│   ├── infrastructure/         # External implementations (API clients)
│   ├── presentation/           # UI Layer (dumb components and views)
│   └── App.tsx                 # Main router
├── server/                     # Cloudflare Worker API (Hono)
│   └── src/                    # Backend Clean Architecture
│       ├── domain/             # Core entities and errors
│       ├── use_cases/          # Business logic
│       ├── infrastructure/     # Turso DB client and repositories
│       ├── presentation/       # Hono HTTP routes
│       └── index.js            # Composition Root (Dependency Injection)
└── Scraping/                   # Python Scrapers
    ├── Hentaila/               # Adult Anime Scraper (hentaila.com)
    │   ├── api.py              # FastAPI orchestrator and background task
    │   ├── database.py         # Direct Turso DB connection
    │   └── hentaila_scraper.py # Web scraping logic (BeautifulSoup4)
    ├── Animeav1/               # Regular Anime Scraper (animeav1.com)
    │   ├── api.py              # FastAPI orchestrator and background task
    │   ├── database.py         # Direct Turso DB connection
    │   └── animeav1_scraper.py # Async scraper (httpx + tenacity + SvelteKit)
    └── POSEIDONHD2/            # Poseidon2HD movies and series FastAPI
        ├── api.py              # API and background scraping loop
        ├── main.py             # Parser and content pipeline
        ├── content_mapping.py  # Movies, series, seasons, and episode mapping
        └── turso_importer.py   # Direct Turso persistence
```

---

## 🚀 Local Development Setup

**Prerequisites:** Node.js (v18+) and Python 3.9+

### 1. Edge API (Cloudflare Worker)
```bash
cd server
npm install
```
Create `server/.dev.vars` with your local credentials and secret:
```env
TURSO_DATABASE_URL=libsql://your-db-url.turso.io
TURSO_AUTH_TOKEN=your-token
AUTH_SECRET=a-random-secret-at-least-32-bytes-long
```
Initialize or migrate the schema before starting the API:
```bash
npm run db:setup
npm run dev
# API will run at http://localhost:8787
```
Do not publish these values. In production, configure `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN`, and `AUTH_SECRET` as Cloudflare secrets. Set `ALLOWED_ORIGINS` to the exact frontend origin.

### 2. Content Scrapers (Python)
There are multiple independent scrapers available in the `Scraping/` directory. For example, to run the Adult Anime scraper (Hentaila) or the regular Anime scraper (AnimeAV1):
```bash
cd Scraping/Hentaila # Or cd Scraping/Animeav1
pip install -r requirements.txt
```
Create a `.env` file inside the specific scraper directory. Use `https://` with Python (if Render still has `libsql://`, the code converts it automatically):
```env
TURSO_DATABASE_URL=https://your-db-url.turso.io
TURSO_AUTH_TOKEN=your-token
```
```bash
python api.py
# The background scraping daemon will start and expose a health API on port 8000 (Hentaila) or 8001 (Animeav1)
```

### 3. Poseidon2HD API scraper
Run `npm run db:setup` from `server/` before the first launch. Create `Scraping/POSEIDONHD2/.env`. Use `https://` with Python (the service also converts `libsql://` automatically):
```env
TURSO_DATABASE_URL=https://your-db-url.turso.io
TURSO_AUTH_TOKEN=your-token
POSEIDON_SAVE_JSON=false
POSEIDON_SCRAPE_INTERVAL_SECONDS=3600
```
From the scraper directory:
```bash
cd Scraping/POSEIDONHD2
pip install -r requirements.txt
python api.py
```
The API runs on `http://localhost:8002` and exposes `/`, `/api/status`, and `/api/stats`. It starts with a full scrape and considers it successful only when there are no errors. It then checks only the first catalog page for movies and series each hour (30 minutes with `POSEIDON_SCRAPE_INTERVAL_SECONDS=1800`) and inserts titles missing from Turso; it never overwrites existing titles. A failed full scrape is retried in full on the next interval, and cycles never overlap.

Local JSON output is off by default. Set `POSEIDON_SAVE_JSON=true` to also keep JSONL/JSON copies.

The bounded smoke test produced `poseidon_smoke.json` and confirmed `/series` serves its listing under `pageProps.movies`. The API does not contact player hosts.

### 4. Frontend (Vite)
Open a new terminal at the project root:
```bash
npm install
```
Optionally create a `.env` to point to your production API:
```env
VITE_API_URL=https://your-cloudflare-worker-url.workers.dev
```
```bash
npm run dev
# UI will run at http://localhost:5173
```

---

## 🌍 Production Deployment

Each component runs on the platform that fits it:

| Component | Platform | Notes |
|---|---|---|
| React frontend | **Vercel** | Set `VITE_API_URL` to the Worker URL |
| Hono API | **Cloudflare Workers** | Free tier is enough to start |
| FastAPI scrapers | **Render / Railway / Fly.io / VPS** | Require a persistent process |
| Database | **Turso** | Free tier; shared by all components |

### API on Cloudflare Workers

```bash
cd server
npx wrangler login
npx wrangler secret put TURSO_DATABASE_URL
npx wrangler secret put TURSO_AUTH_TOKEN
npx wrangler secret put AUTH_SECRET
npx wrangler secret put ALLOWED_ORIGINS   # e.g. https://your-app.vercel.app
npx wrangler deploy
```

The scrapers **do not** work on Workers or Vercel Functions: they are long-running processes with 30-60 minute refresh loops, and serverless platforms kill processes after seconds. Deploy each `api.py` as a separate web service on a host that keeps the process alive (Railway with no sleep is the most direct option; Render's free tier sleeps after inactivity, which would interrupt the cycles).

---

## 🔒 Security & Best Practices

- **Zero-Trust Environment Variables**: All `.env` and `.dev.vars` files are globally ignored by Git. 
- **Edge Deployment**: The app's backend is serverless on Cloudflare Workers; the scrapers require a host with a persistent process.
- **Custom Domain Errors**: The backend avoids generic exceptions, utilizing strictly typed error classes (`NotFoundError`, `ValidationError`, `ConflictError`).
- **Resilient Scraping**: The scrapers run background loops with logged errors and limited concurrency, and never contact player hosts.
