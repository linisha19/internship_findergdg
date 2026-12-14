# TinyFish AI-Powered Internship Finder (`internship-finder-ai`)

An AI-powered internship discovery platform using **TinyFish** (`TinySearch` & `TinyAgent`), **Streamlit**, and **LLM-based resume intelligence** to discover live internships, rank opportunities, analyse skill gaps, verify active openings, and generate personalised learning roadmaps.

---

## Key Features

- **Live Internship Discovery:** Real-time web discovery and browser automation powered by TinyFish (`TinySearch` + `TinyAgent`), without hardcoded internship datasets or simulated results.
- **Three Discovery Modes:**
  - **Mode A — Discover For Me:** Dynamically generates queries from your skills, preferred roles, degree, graduation year, domains, and location.
  - **Mode B — My Target Companies:** Searches and inspects user-specified companies and direct career portal URLs.
  - **Mode C — Hybrid (Default):** Prioritises target companies while discovering relevant external opportunities.
- **AI-Powered Resume Intelligence:** Local PDF, DOCX, and plain-text parsing (`pypdf`, `python-docx`) with SHA-256 hash invalidation and skill-evidence classification (`demonstrated`, `partially_demonstrated`, `listed_without_evidence`, `not_found`).
- **Transparent Matching & Independent Eligibility:** Configurable 0–100 weighted scoring across 8 dimensions (`30/20/15/10/10/5/5/5`) with independent educational/graduation-year eligibility reasoning.
- **Live Verification & ATS Deduplication:** Merges cross-posted listings across Greenhouse, Lever, Workday, SmartRecruiters, job boards, and official career sites, and revisits shortlisted openings to mark `Open`, `Closed`, or `Unverified` (respecting CAPTCHAs and auth walls).
- **Resume Skill Gap Dashboard & Learning Roadmap:** 6 interactive Plotly visualisations, internship-specific technical readiness scores, priority-ranked gaps (`HIGH`, `MEDIUM`, `LOW`), and project-first learning roadmaps.
- **Application Tracker & Exports:** SQLite persistence for profiles, saved internships, and application stages (`Interested` → `Offer Received`), plus CSV, JSON, and Markdown exports.

---

## Architecture

```text
+-----------------------------------------------------------------------+
|                        Streamlit Frontend (ui/)                       |
|  Dashboard | Profile | Find Internships | Monitor | Results | Tracker |
+-----------------------------------+-----------------------------------+
                                    |
                                    v
+-----------------------------------------------------------------------+
|                       Core Intelligence Engine (core/)                |
|  DiscoveryEngine -> QueryGenerator -> TinySearchEngine -> TinyAgent   |
|  ExtractionEngine -> Deduplication -> Verification -> Matching/Rank   |
|  ResumeAnalyser -> SkillExtractor -> GapAnalysis -> LearningRoadmap   |
+-------------------+-------------------------------+-------------------+
                    |                               |
        +-----------v-----------+       +-----------v-----------+
        |   TinyFish REST/SDK   |       |   Configurable LLM    |
        |  TinySearch + Agent   |       | Gemini / OpenAI API   |
        +-----------------------+       +-----------------------+
                                    |
                                    v
+-----------------------------------------------------------------------+
|               SQLite Persistence & Security (database/, utils/)       |
|  SQLite WAL DB | SSRF/URL Validator | Secret Redaction | CSV/JSON     |
+-----------------------------------------------------------------------+
```

---

## Technology Stack

- **Backend:** Python 3.11+
- **Frontend:** Streamlit, Custom CSS, Plotly
- **Live Web Discovery & Browser Automation:** `tinyfish` Python SDK (`TinySearch`, `TinyAgent`, `Fetch`, `Runs`, `Wallet`)
- **AI / LLM Integration:** `google-genai` (Google Gemini default) and `openai` (OpenAI-compatible endpoints)
- **Data Processing & Validation:** `pandas`, `pydantic`, `beautifulsoup4`
- **Document Parsing:** `pypdf`, `python-docx`
- **Database:** SQLite (`database/db.py`, `database/migrations.py`)
- **Testing:** `pytest`, `streamlit.testing.v1.AppTest`

---

## Project Structure

```text
internship-finder-ai/
├── app.py                          # Main Streamlit entry point
├── config.py                       # Environment & st.secrets configuration
├── requirements.txt                # Production Python dependencies
├── pytest.ini                      # Pytest configuration
├── .env.example                    # Placeholder environment template
├── .gitignore                      # Excludes secrets, DBs, logs, caches
├── .streamlit/
│   └── config.toml                 # Streamlit theme and server config
├── core/
│   ├── tinyfish_client.py          # TinyFish SDK client & error handling
│   ├── llm_client.py               # Configurable Gemini / OpenAI-compatible client
│   ├── query_generator.py          # Mode A / B / C query builder
│   ├── tinysearch_engine.py        # TinySearch candidate discovery & filtering
│   ├── tinyagent_engine.py         # TinyAgent career-page & job extraction
│   ├── discovery_engine.py         # 9-stage pipeline orchestrator
│   ├── extraction_engine.py        # Schema extraction & internship classification
│   ├── normalizer.py               # Field, date, stipend & duration normalizer
│   ├── deduplication.py            # Cross-posting & ATS job-ID deduplication
│   ├── verification.py             # Live Open/Closed/Unverified verification
│   ├── eligibility_checker.py      # Independent degree/graduation-year checks
│   ├── matching_engine.py          # Configurable 0-100 scoring engine
│   ├── ranking_engine.py           # Ranking & multi-criteria sorting
│   ├── profile_parser.py           # Profile normalization, comparison & hashing
│   ├── resume_parser.py            # Local PDF/DOCX/text extraction
│   ├── resume_analyser.py          # Resume structure & skill-proof analysis
│   ├── skill_extractor.py          # Canonical skill taxonomy & evidence checks
│   ├── gap_analysis.py             # Single & overall skill gap intelligence
│   ├── internship_readiness.py     # Internship-specific readiness scoring
│   └── learning_roadmap.py         # Project-based learning roadmap generator
├── ui/
│   ├── styles.py                   # SaaS theme CSS & components
│   ├── dashboard.py                # Home Dashboard
│   ├── profile.py                  # Student Profile management & comparison
│   ├── search.py                   # Find Internships (Modes A / B / C)
│   ├── search_monitor.py           # Live 9-stage TinyFish monitor
│   ├── results.py                  # Ranked Internship Results & filters
│   ├── internship_details.py       # Detail inspector & live re-verification
│   ├── resume_intelligence.py      # Resume upload, analysis & confirmation
│   ├── skill_gap_dashboard.py      # Skill Gap Dashboard & 6 Plotly charts
│   ├── learning_roadmap.py         # Learning Roadmap & resume projects
│   ├── saved_internships.py        # Saved internships list
│   ├── application_tracker.py      # Application pipeline tracker
│   ├── exports.py                  # CSV, JSON & Markdown report exports
│   └── settings.py                 # API connection tests, weights & logs
├── database/
│   ├── db.py                       # Transactional SQLite repository
│   ├── models.py                   # Pydantic domain schemas
│   └── migrations.py               # Versioned schema initialization
├── utils/
│   ├── security.py                 # SSRF protection, upload checks, sanitization
│   ├── logger.py                   # Secret-redacting JSON logger
│   ├── validators.py               # Input validation helpers
│   ├── date_utils.py               # ISO 8601 & deadline utilities
│   └── exporters.py                # CSV, JSON & Markdown serializers
└── tests/                          # Unit, integration & Streamlit AppTest suite
```

---

## Local Setup Instructions

1. **Install Python 3.11+** and verify `git` is installed.
2. **Clone the repository:**
   ```bash
   git clone https://github.com/<your-username>/internship-finder-ai.git
   cd internship-finder-ai
   ```
3. **Create and activate a virtual environment:**
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # macOS/Linux:
   source .venv/bin/activate
   ```
4. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
5. **Configure API keys:**
   ```bash
   cp .env.example .env
   ```
   Edit `.env` with your credentials (see **API Configuration** below).
6. **Database setup:** SQLite schema initialisation and migrations run automatically on startup via `DatabaseManager` (`data/internship_finder.db` locally).
7. **Run locally:**
   ```bash
   streamlit run app.py
   ```
8. **Run automated tests:**
   ```bash
   # Mocked unit & Streamlit UI tests
   python -m pytest -v

   # Optional live TinyFish integration check (requires valid TINYFISH_API_KEY)
   python -m pytest -m integration -v
   ```

---

## API Configuration

- **TinyFish API Key (`TINYFISH_API_KEY`):** Obtain an API key from [agent.tinyfish.ai/api-keys](https://agent.tinyfish.ai/api-keys). Default `TINYFISH_BASE_URL` is `https://agent.tinyfish.ai`.
- **LLM API (`LLM_API_KEY`, `LLM_MODEL`, `LLM_PROVIDER`):**
  - **Google Gemini (Default):** Set `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.8-flash`, and your Gemini API key in `LLM_API_KEY`.
  - **OpenAI-compatible providers:** Set `LLM_PROVIDER=openai`, `LLM_BASE_URL` (e.g. OpenAI, OpenRouter, Groq, or local endpoint), `LLM_MODEL`, and `LLM_API_KEY`.
  - If `LLM_API_KEY` is omitted, the app runs in **deterministic fallback mode** for resume extraction, matching explanations, and learning roadmaps, and indicates this clearly in the UI.

---

## Deployment (Streamlit Community Cloud)

1. Push this repository to GitHub (ensuring `.env`, `data/`, `logs/`, and `.streamlit/secrets.toml` are excluded by `.gitignore`).
2. Visit [share.streamlit.io](https://share.streamlit.io/) and click **Create app** / **New app**.
3. Select your GitHub repository (`internship-finder-ai`), branch (`main`), and main file path (`app.py`).
4. Open **Advanced settings → Secrets** and configure TOML secrets:
   ```toml
   TINYFISH_API_KEY = "your_tinyfish_api_key"
   TINYFISH_BASE_URL = "https://agent.tinyfish.ai"
   LLM_PROVIDER = "gemini"
   LLM_API_KEY = "your_llm_api_key"
   LLM_MODEL = "gemini-3.8-flash"
   ```
5. Click **Deploy** and verify live status on the **Settings & API Status** page.

---

## Screenshots

- **Home Dashboard:** Real-time metrics (discovered internships, verified open roles, saved items, active applications) and resume readiness summary.
- **Find Internships & Live Search Monitor:** Three search modes with 9-stage TinySearch/TinyAgent progress telemetry.
- **Internship Results & Details:** Ranked cards with match score breakdown, eligibility status, source provenance, and live re-verification.
- **Skill Gap & Learning Roadmap:** 6 interactive Plotly visualisations, internship readiness comparison, and project-focused roadmaps.

---

## Limitations

- **API Quota & Credits:** Live discovery (`TinySearch`) and browser automation (`TinyAgent`) require an active TinyFish key with available credits/allowance; AI-tailored explanations require a valid `LLM_API_KEY`.
- **Target Website Restrictions:** Sites gated behind CAPTCHAs, Cloudflare challenges, or login walls (e.g. private LinkedIn feeds) are never bypassed and are marked `Unverified`.
- **Cloud Storage Persistence:** On Streamlit Community Cloud, local SQLite storage is ephemeral across container restarts or redeployments. Export CSV/JSON backups regularly, or connect a managed database (PostgreSQL / Supabase) for permanent multi-user persistence.

---

## Contributing

Contributions are welcome! Please fork the repository, create a feature branch, add tests in `tests/`, ensure `python -m pytest -v` passes without committing secrets or local databases, and open a pull request.
