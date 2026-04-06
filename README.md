# meeting-to-crm

Turn unstructured sales call transcripts and meeting notes into clean, structured CRM data — in seconds.

---

## The Problem

Sales reps spend 20–30 minutes after every call manually updating their CRM: typing contact details, summarizing pain points, logging next steps, setting deal stages. This is low-value data entry that often gets skipped, leaving CRMs full of stale or incomplete records.

## What meeting-to-crm Does

Paste or upload any meeting transcript (or rough notes), point it at your CRM of choice, and get back a structured JSON object ready to drop into Salesforce, HubSpot, or Pipedrive — or export as a CSV.

The AI extracts:

- **Contact info** — name, email, phone
- **Company** — prospect's organization
- **Pain points** — specific problems mentioned, verbatim or paraphrased
- **Next steps** — agreed action items with owners and deadlines
- **Deal stage** — mapped to the correct stage labels for your CRM
- **Budget signals** — exact figures or ranges mentioned
- **Timeline / urgency** — when they need to buy
- **Competitors mentioned** — FourKites, Salesforce, whoever came up
- **Sentiment** — positive / neutral / negative
- **Executive summary** — 2–3 sentence recap

---

## Features

- FastAPI backend with automatic OpenAPI docs at `/docs`
- OpenAI GPT-4o extraction with a detailed system prompt tuned for sales calls
- SQLite persistence — every extraction is saved and retrievable
- Native HubSpot REST API export (creates Contact + Deal + Note)
- Salesforce-formatted payload ready for `/services/data/vXX.0/sobjects/`
- Pipedrive-formatted payload ready for `/v1/persons` and `/v1/deals`
- CSV export for spreadsheet lovers
- Deal stage names automatically mapped to each CRM's vocabulary
- Close date estimation from natural-language timeline strings

---

## Tech Stack

| Layer | Technology |
|---|---|
| API framework | FastAPI 0.111+ |
| AI extraction | OpenAI GPT-4o (`response_format: json_object`) |
| HTTP client | httpx (async-capable) |
| Database | SQLite (zero-config, file-based) |
| Validation | Pydantic v2 |
| Environment | python-dotenv |
| Server | Uvicorn |

---

## Installation

```bash
# 1. Clone the repo
git clone https://github.com/yourname/meeting-to-crm.git
cd meeting-to-crm

# 2. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment variables
cp .env.example .env
# Edit .env and add your OPENAI_API_KEY (and optionally HUBSPOT_API_KEY)

# 5. Start the server
uvicorn main:app --reload --port 8000
```

The API will be available at `http://localhost:8000`.
Interactive docs: `http://localhost:8000/docs`

---

## Usage

### Extract CRM fields from a transcript

```bash
curl -s -X POST http://localhost:8000/extract \
  -H "Content-Type: application/json" \
  -d '{
    "transcript": "Sales Discovery Call — Meridian Logistics Solutions\n\nSarah Chen: Thanks for making time today, Derek...\n\nDerek Holt: Yeah, we are using a patchwork of three different tools and it is killing us. Budget is around $15,000 a month. We need this done before June peak season.\n\nSarah: What are the main pain points?\n\nDerek: Manual driver location updates, no real-time visibility, missed an SLA with Volta Apparel and lost a $380k contract. Also evaluating FourKites but their pricing is too high at $28k/month.\n\nSarah: Next steps — I will send you the integration spec today and schedule a technical call with your CTO Priya next Thursday.\n\nDerek: Sounds good. My email is derek.holt@meridianlogistics.com and phone is 617-882-4401.",
    "crm_type": "hubspot",
    "openai_key": "sk-your-key-here"
  }' | python -m json.tool
```

**Example response:**

```json
{
  "id": 1,
  "contact_name": "Derek Holt",
  "company": "Meridian Logistics Solutions",
  "email": "derek.holt@meridianlogistics.com",
  "phone": "617-882-4401",
  "pain_points": [
    "Using a patchwork of three different tracking tools that don't work well together",
    "Manual driver location updates with no real-time visibility",
    "Missed SLA with Volta Apparel resulting in loss of a $380,000 contract renewal"
  ],
  "next_steps": [
    "Sarah to send integration spec sheet today",
    "Schedule technical call with CTO Priya next Thursday"
  ],
  "deal_stage": "qualifiedtobuy",
  "budget": "$15,000 a month (up to $22k with strong ROI case)",
  "timeline": "Must be operational before June peak season",
  "competitors_mentioned": [
    "FourKites"
  ],
  "sentiment": "positive",
  "summary": "Discovery call with Derek Holt, VP of Operations at Meridian Logistics Solutions. Derek is actively evaluating real-time carrier tracking solutions due to operational failures and a lost contract. Budget is $10k-$18k/month with flexibility; primary competitor is FourKites at $28k/month — too expensive. Decision requires CTO and CEO sign-off.",
  "crm_type": "hubspot",
  "created_at": "2026-04-06T14:23:11.042Z"
}
```

### List all saved extractions

```bash
curl http://localhost:8000/extractions
```

### Get a single extraction by ID

```bash
curl http://localhost:8000/extractions/1
```

### Export to HubSpot (creates Contact + Deal + Note)

```bash
curl -s -X POST http://localhost:8000/export/hubspot \
  -H "Content-Type: application/json" \
  -d '{
    "extraction_id": 1,
    "hubspot_api_key": "pat-na1-your-token-here"
  }' | python -m json.tool
```

**Example response:**

```json
{
  "contact_id": "74821093",
  "deal_id": "23910482",
  "contact_url": "https://app.hubspot.com/contacts/contact/74821093",
  "deal_url": "https://app.hubspot.com/contacts/deal/23910482",
  "status": "success",
  "message": "Contact and deal created successfully in HubSpot."
}
```

### Get Salesforce-formatted payload

```bash
curl http://localhost:8000/export/salesforce/1 | python -m json.tool
```

### Get Pipedrive-formatted payload

```bash
curl http://localhost:8000/export/pipedrive/1 | python -m json.tool
```

### Download as CSV

```bash
curl -o extraction_1.csv \
  -X POST http://localhost:8000/export/csv \
  -H "Content-Type: application/json" \
  -d '{"extraction_id": 1}'
```

### Test with the included demo transcript

```bash
TRANSCRIPT=$(cat demo_transcript.txt | python -c "import sys, json; print(json.dumps(sys.stdin.read()))")

curl -s -X POST http://localhost:8000/extract \
  -H "Content-Type: application/json" \
  -d "{\"transcript\": $TRANSCRIPT, \"crm_type\": \"salesforce\", \"openai_key\": \"sk-your-key\"}" \
  | python -m json.tool
```

---

## API Reference

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Service health check |
| POST | `/extract` | Extract CRM fields from transcript |
| GET | `/extractions` | List saved extractions (paginated) |
| GET | `/extractions/{id}` | Get single extraction by ID |
| POST | `/export/hubspot` | Push extraction to HubSpot via API |
| POST | `/export/csv` | Download extraction as CSV |
| GET | `/export/salesforce/{id}` | Get Salesforce-formatted JSON payload |
| GET | `/export/pipedrive/{id}` | Get Pipedrive-formatted JSON payload |

Full interactive docs available at `http://localhost:8000/docs`.

---

## Configuration

| Variable | Required | Description |
|---|---|---|
| `OPENAI_API_KEY` | Yes* | GPT-4o API key. Can also be passed per-request. |
| `HUBSPOT_API_KEY` | No | HubSpot private app token for export. Can also be passed per-request. |
| `DATABASE_URL` | No | Path to SQLite file. Defaults to `meeting_to_crm.db`. |

*Required unless you pass `openai_key` in every `/extract` request.

---

## Pricing (SaaS)

| Plan | Price | Who it's for |
|---|---|---|
| **Solo Rep** | $39 / rep / month | Individual AEs who want to stop spending 30 min on CRM updates after every call |
| **Team** | $149 / month | Up to 10 reps, shared extraction history, team admin dashboard |
| **Enterprise** | Custom | Unlimited reps, SSO, dedicated HubSpot/Salesforce integration, on-prem option |

**ROI:** If a rep saves 25 minutes per call and does 3 calls/day, that's 1.25 hours/day saved — over $600/month in recovered selling time at a $60/hr fully-loaded cost. The Solo plan pays for itself after 1.5 hours of saved CRM entry per month.

---

## Project Structure

```
meeting-to-crm/
├── main.py              # FastAPI app, routes, SQLite persistence
├── extractor.py         # OpenAI GPT-4o extraction logic and system prompt
├── exporters.py         # HubSpot REST API, Salesforce/Pipedrive formatters, CSV
├── models.py            # Pydantic request/response models
├── demo_transcript.txt  # Realistic sample sales call transcript for testing
├── requirements.txt     # Python dependencies
├── .env.example         # Environment variable template
└── README.md            # This file
```

---

## Contributing

Pull requests welcome. Please open an issue first for significant changes.

## License

MIT
