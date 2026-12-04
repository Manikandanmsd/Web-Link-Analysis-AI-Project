# AI Website Link Analysis & Multi-Platform Prospect Discovery API

A unified, production-structured **FastAPI** backend with an interactive **Live Demo Dashboard** (`http://localhost:4000/`) and **Swagger OpenAPI Docs** (`http://localhost:4000/docs`).

It implements two complementary AI-powered intelligence pipelines:

1. **Website Link Analysis (`POST /link-analysis`)** — Fetches any public website safely (with SSRF protection), extracts clean content with BeautifulSoup, and generates 5 structured business intelligence sections (Competitor Comparison, Top 5 Target Search Queries, SEO Improvements, Top 5 Services, and Target Audience Identification).
2. **Multi-Platform Prospect Discovery (`POST /prospect-discovery`)** — Parses natural-language queries (interest, audience, city/state/country, target type), searches concurrently across supported platforms (**Google, LinkedIn, X, YouTube, Instagram, Facebook, Threads, WhatsApp, and public Email/Phone**), filters by relevance, validates public contact info, and consolidates duplicate profiles into unique prospects.

---

## Key Features

- **Zero-Crash Graceful Execution**: Works out of the box even without paid API keys via a **Smart Fallback Mode** (real website HTML extraction + deterministic analysis + YouTube/public web discovery), and upgrades seamlessly when you add `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `SERPAPI_API_KEY`, `GOOGLE_CSE_API_KEY`, `TAVILY_API_KEY`, or `YOUTUBE_API_KEY` in `.env`.
- **SSRF Security Protection**: Validates URL schemes, blocks `localhost`, private/loopback/link-local IPs (`127.0.0.1`, `10.x`, `192.168.x`, `169.254.x`), resolves DNS before connecting, and re-validates every HTTP redirect hop.
- **Cross-Platform Entity Resolution**: Consolidates profiles belonging to the same person/organization using shared emails, phone numbers, social handles, and normalized full names while avoiding false merges across different cities.
- **In-Memory TTL Caching**: Caches website extractions, LLM analyses, NL query intents, and search results to reduce latency and API cost.
- **Interactive Demo Console**: Built-in UI at `http://localhost:4000/` designed for live walkthroughs.

---

## Project Structure

```text
Website Link Analysis/
├── app/
│   ├── main.py                      # FastAPI app, /, /health, /link-analysis, /prospect-discovery
│   ├── config.py                    # Environment settings (.env)
│   ├── schemas/
│   │   ├── link_analysis.py         # Pydantic models for /link-analysis
│   │   └── prospect.py              # Pydantic models for /prospect-discovery
│   ├── services/
│   │   ├── cache_service.py         # Thread-safe TTL cache
│   │   ├── llm_service.py           # Unified Gemini / OpenAI / Anthropic / fallback client
│   │   ├── website_extractor.py     # SSRF-safe HTTPX fetcher + BeautifulSoup extractor
│   │   ├── link_analysis_service.py # 5-section Link Analysis orchestrator
│   │   ├── query_service.py         # Natural-language query understanding
│   │   ├── search_service.py        # SerpAPI / Google CSE / Tavily / Public Web gateway
│   │   ├── profile_extractor.py     # Name, location, email, phone & WhatsApp extraction
│   │   ├── relevance_service.py     # Interest, location & authenticity scoring
│   │   ├── deduplication_service.py # Cross-platform profile consolidation
│   │   └── prospect_service.py      # Concurrent multi-platform discovery pipeline
│   ├── platforms/
│   │   ├── base.py                  # BasePlatform & reusable SiteSearchPlatform
│   │   ├── google.py
│   │   ├── linkedin.py
│   │   ├── x_platform.py
│   │   ├── youtube.py
│   │   ├── instagram.py
│   │   ├── facebook.py
│   │   ├── threads.py
│   │   └── whatsapp.py
│   ├── utils/
│   │   ├── validators.py            # URL, SSRF, email, phone & profile URL validation
│   │   └── normalizers.py           # Name, handle, location & URL normalization
│   └── static/
│       └── index.html               # Interactive Interview Demo UI
├── tests/
│   ├── test_link_analysis.py
│   └── test_prospect_discovery.py
├── .env.example
├── requirements.txt
└── README.md
```

---

## Quick Start (Local Setup)

### 1. Create and Activate Virtual Environment (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

*(On macOS/Linux: `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt`)*

### 2. Configure Environment Variables (Optional)

```powershell
Copy-Item .env.example .env
```

Open `.env` and add any API keys you have:
- **Recommended LLM**: `GEMINI_API_KEY` (or `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`). If left blank, the app runs cleanly in deterministic local analysis mode.
- **Recommended Search API**: `SERPAPI_API_KEY` or `GOOGLE_CSE_API_KEY` + `GOOGLE_CSE_CX` or `YOUTUBE_API_KEY` for reliable, unthrottled multi-platform prospect discovery.

### 3. Start the FastAPI Server

```powershell
uvicorn app.main:app --host 0.0.0.0 --port 4000
```

Open in your browser:
- **Interactive Demo Dashboard**: http://localhost:4000/
- **Swagger API Docs**: http://localhost:4000/docs
- **Health Check**: http://localhost:4000/health

---

## Live Interview Demonstration Guide

Follow this 5-minute walkthrough when showcasing the project to interviewers:

1. **Show Project Health & Architecture (`http://localhost:4000/health` & `http://localhost:4000/`)**
   - Point out the top status bar showing the active LLM provider, active search backends, and clean modular architecture (`app/services`, `app/platforms`, `app/schemas`, `app/utils`).
2. **Demonstrate Website Link Analysis (`Tab 1` on `http://localhost:4000/`)**
   - Click **Analyze Website** on `https://example.com` or `https://fastapi.tiangolo.com`.
   - Show the **5 structured sections** returned from real fetched HTML: Brand Summary, Competitor Comparison, Top 5 Target Search Queries (across Google, Facebook, Instagram, LinkedIn, X), SEO Improvements, Top 5 Services, and Target Audience.
   - Click **Toggle Raw JSON** to show strict Pydantic-validated JSON output.
   - **Security Highlight**: Enter `http://127.0.0.1:4000/health` to demonstrate **SSRF Protection** blocking internal network access with a clean `400` JSON error.
   - **Caching Highlight**: Re-submit the same URL and point out `Cached: Yes` and sub-5ms response time.
3. **Demonstrate Multi-Platform Prospect Discovery (`Tab 2` on `http://localhost:4000/`)**
   - Click one of the 5 built-in preset queries (e.g., `"Football lovers in Washington DC in USA"` or `"Startup founders in London UK"`).
   - Walk through the pipeline shown on screen:
     - **NL Query Understanding**: extracted `interest`, `audience`, `city/state/country`, and `target_type`.
     - **Platform Telemetry**: independent status for Google, LinkedIn, X, YouTube, Instagram, Facebook, Threads, and WhatsApp (failures/rate limits on one platform never break the others).
     - **Consolidated Prospect Cards**: unique prospects with merged `social_link` badges and validated public emails/WhatsApp links.
4. **Show Interactive API Docs (`http://localhost:4000/docs`)**
   - Demonstrate live request/response schemas and execute a `POST` request directly from Swagger UI.
5. **Run Automated Tests**
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```

---

## Sample API Requests & Responses

### 1. Website Link Analysis

```powershell
Invoke-RestMethod -Method Post -Uri "http://localhost:4000/link-analysis" `
  -ContentType "application/json" `
  -Body '{"url": "https://example.com"}'
```

### 2. Multi-Platform Prospect Discovery

```powershell
Invoke-RestMethod -Method Post -Uri "http://localhost:4000/prospect-discovery" `
  -ContentType "application/json" `
  -Body '{"query": "Football lovers in Washington DC in USA"}'
```

---

## Supported Platforms & Technical Notes

| Platform | Discovery Mechanism | Notes & Limitations |
|---|---|---|
| **Google** | SerpAPI / Google CSE / Tavily / Public Web | Filters out generic search URLs; retains individual/business profiles & sites |
| **LinkedIn** | Site-scoped authorized search (`linkedin.com/in` & `/company`) | Official LinkedIn People Search API is restricted to approved partners |
| **X (Twitter)** | Site-scoped authorized search (`x.com`) | Direct X v2 user search requires paid API tier |
| **YouTube** | YouTube Data API v3 (`YOUTUBE_API_KEY`) + public channel search | Works without paid search keys via public channel discovery |
| **Instagram** | Site-scoped authorized search (`instagram.com`) | Public web discovery only; no private scraping or login bypass |
| **Facebook** | Site-scoped authorized search (`facebook.com`) | Public pages/profiles only |
| **Threads** | Site-scoped authorized search (`threads.net`) | Public profiles only |
| **WhatsApp & Email** | Public `wa.me` / `api.whatsapp.com` + regex-validated `mailto:` / `tel:` | Extracts only publicly listed contact details; never fabricates contacts |

> **Note on Unauthenticated Public Search**: Public web search engines frequently throttle automated HTTP requests (`HTTP 202/403/429`). Each platform connector reports `rate_limited` cleanly without crashing, and configuring `SERPAPI_API_KEY` or `GOOGLE_CSE_API_KEY` provides dedicated API quota.

---

## LLM Platform Research: Cost, Speed & Accuracy

### A. Provider & Model Comparison

*(Pricing reflects standard published developer API rates; latency figures below are expected ranges for ~2,000 input / ~800 output tokens unless noted as locally measured.)*

| Criteria | Google Gemini (`gemini-2.5-flash`) | OpenAI (`gpt-4o-mini`) | Anthropic (`claude-3-5-haiku-latest`) |
|---|---|---|---|
| **Input Cost** | ~\$0.15 – \$0.30 / 1M tokens | \$0.15 / 1M tokens | \$0.80 / 1M tokens |
| **Output Cost** | ~\$0.60 – \$2.50 / 1M tokens (non-thinking/thinking) | \$0.60 / 1M tokens | \$4.00 / 1M tokens |
| **Expected Latency** | ~1.0 – 2.5s (estimated) | ~1.5 – 3.0s (estimated) | ~1.5 – 3.5s (estimated) |
| **Context Window** | 1,000,000 tokens | 128,000 tokens | 200,000 tokens |
| **Structured JSON** | Native `responseMimeType: application/json` | Native `response_format: json_object` | Prompt-enforced JSON / tool-use |
| **Suitability** | **Best overall** for long HTML + low cost + speed | **Strong fallback** with reliable JSON mode | High quality prose, higher output cost |

### B. Cost Optimization Techniques Implemented

1. **HTML Stripping Before LLM Calls**: `WebsiteExtractor` removes `<script>`, `<style>`, `<svg>`, `<iframe>`, and `<noscript>` tags and extracts only structured signals (title, meta, H1/H2, nav items, and a capped excerpt), cutting input tokens by 80–90%.
2. **Deterministic Validation First**: Email, phone, URL, SSRF, and profile deduplication run via deterministic Python logic instead of LLM calls.
3. **TTL Caching**: Identical URLs, NL query intents, and search queries are served from cache (`CACHE_TTL_SECONDS=1800`) at zero token cost.
4. **Tiered Fallback**: If LLM quota fails or no key is set, the deterministic fallback handles requests cleanly.

### C. Final LLM Recommendation

- **Recommended Primary Model**: **Google Gemini (`gemini-2.5-flash`)**
- **Recommended Fallback Model**: **OpenAI (`gpt-4o-mini`)**
- **Estimated Usage per `/link-analysis` Request**: ~1,800 input tokens + ~750 output tokens (~**\$0.0007 – \$0.002 per request**).
- **Estimated Usage per `/prospect-discovery` Intent Call**: ~120 input tokens + ~80 output tokens (~**\$0.0001 per request**).
- **Why**: 1M context window easily handles verbose landing pages without truncation, native JSON schema enforcement avoids parsing failures, and sub-cent per-request cost scales well in production.
