# Self-Hosted German SME Lead & Impressum Enrichment Pipeline

A lightweight, self-hosted workflow automation stack (`n8n` + `Crawl4AI` + Python + Gemini Flash API + Slack webhooks) that discovers regional German SMEs via OpenStreetMap Overpass, extracts statutory `/impressum` decision-maker data, scores automation gaps into RFC-4180 CSV output, and routes errors and summaries to Slack — engineered to run cleanly inside strict RAM limits on an 8 GB host.

## Problem

Researching German SMEs (such as regional property managers / *Hausverwaltungen*) manually requires opening dozens of websites, locating statutory `/impressum` pages (required under § 5 DDG / TMG), identifying the Managing Director (*Geschäftsführer*), and assessing whether the business still relies on manual PDF/email workflows. Commercial enrichment APIs often miss small German firms or return stale records.

## Architecture

```mermaid
flowchart LR
    A["OpenStreetMap Overpass API"] --> B["Python (scripts/fetch_targets.py)"]
    B --> C["data/targets.csv"]
    C --> D["Docker: n8n (mem_limit: 1g)"]
    D -->|"batchSize=1"| E["Docker: Crawl4AI Headless Chromium (mem_limit: 2g)"]
    E -->|"Homepage + /impressum Markdown"| F["Gemini Flash Structured JSON Scoring"]
    F -->|"RFC-4180 CSV Sanitization"| G["data/enriched_leads.csv"]
    D -->|"Run Summaries & Error Alerts"| H["Slack Webhook"]
    G -->|"Human-in-the-Loop Review"| I["Manual Outreach Gate"]
```

## Engineering Constraints Solved

- **Strict 8 GB Host Memory Budget:** Headless Chromium inside Crawl4AI is capped at `mem_limit: 2g` (`shm_size: 1g`) and `n8n` at `mem_limit: 1g`, leaving safe headroom for the host OS.
- **Zero-OOM Sequential Processing:** Workflows process targets with `batchSize=1` and `continueOnFail` enabled on crawl/LLM nodes so a single unreachable SME website or timeout never halts the batch.
- **RFC-4180 CSV Sanitization:** Multi-line LLM outputs and commas inside extracted German legal names are escaped cleanly before writing to `data/enriched_leads.csv`.
- **Human-in-the-Loop Outreach Gate:** The pipeline stops at structured scoring and Slack alerting — no automated cold emails are sent without manual review.
- **Zero-Blocker Error Monitoring:** A dedicated n8n error workflow (`workflows/02_workflow_error_alert.json`) posts node-level failure alerts to Slack via `SLACK_WEBHOOK_URL`.

## Repository Layout

- `docker-compose.yml` — Self-hosted `n8n` + `crawl4ai` stack with explicit memory caps and shared `./data` volume.
- `scripts/fetch_targets.py` — Reusable OpenStreetMap Overpass discovery script with domain blocklisting, deduplication, and concurrent HTTP liveness verification.
- `workflows/01_sme_lead_enrichment.json` — Sanitized n8n lead crawling, `/impressum` extraction, and Gemini Flash JSON scoring workflow.
- `workflows/02_workflow_error_alert.json` — Sanitized n8n error-trigger Slack alerting workflow.
- `data/targets.sample.csv` — Fictional sample input (`.example` domains) matching the pipeline schema.
- `.env.example` — Environment variable template (never commit real secrets).

## Quick Start

```bash
# 1. Configure environment variables
cp .env.example .env && cp data/targets.sample.csv data/targets.csv

# 2. Start n8n and Crawl4AI with memory caps
docker compose up -d

# 3. Open n8n at http://localhost:5678 and import workflows/01_sme_lead_enrichment.json
```

## Privacy & Security

- No real scraped business data, personal emails, API keys, or webhook URLs are committed to this repository.
- `.gitignore` excludes `.env`, `*.log`, `data/targets.csv`, `data/enriched_*.csv`, and `data/sent_log.csv`.
