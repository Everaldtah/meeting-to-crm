import json
import os
from typing import Optional
from openai import OpenAI

from models import ExtractionResult, CRMType


SYSTEM_PROMPT = """You are an expert CRM data extraction AI. Your job is to analyze sales meeting transcripts or notes and extract structured CRM fields with high accuracy.

Extract the following fields from the transcript:

1. contact_name: Full name of the primary contact/prospect. Look for introductions, signatures, or how people are addressed.
2. company: The prospect's company or organization name. Look for company references, domain names in emails, or explicit mentions.
3. email: Email address of the primary contact. Look for any email addresses shared during the call.
4. phone: Phone number of the primary contact. Look for any phone numbers mentioned.
5. pain_points: A list of specific problems, challenges, or frustrations the prospect mentioned. Be specific - include actual quotes or paraphrases. Each item should be a complete sentence.
6. next_steps: A list of specific action items agreed upon during the meeting. Include who is responsible and any deadlines mentioned.
7. deal_stage: Classify the deal into ONE of these stages based on the conversation:
   - "Prospecting" - Initial outreach, no real engagement yet
   - "Qualification" - Actively exploring if there's a fit, BANT being assessed
   - "Discovery" - Deep dive into needs, pain points being uncovered
   - "Proposal" - Pricing or solution has been presented
   - "Negotiation" - Discussing terms, pricing, legal
   - "Closed Won" - Deal confirmed/signed
   - "Closed Lost" - Deal confirmed lost
8. budget: Any budget figures, ranges, or signals mentioned. Include exact quotes where possible (e.g., "$50k annually", "around $5k/month", "budget approved for Q2").
9. timeline: Purchase timeline, deadlines, or urgency signals (e.g., "need this before end of quarter", "targeting January go-live", "no rush, evaluating for 6 months").
10. competitors_mentioned: List of competitor products, alternatives, or other vendors the prospect mentioned evaluating or currently using.
11. sentiment: Overall meeting sentiment - MUST be exactly one of: "positive", "neutral", or "negative"
12. summary: A concise 2-3 sentence executive summary of the meeting covering: what was discussed, key findings, and the likely next action.

Rules:
- Return ONLY valid JSON, no markdown, no explanations outside the JSON
- If a field cannot be determined from the transcript, use null for strings or [] for lists
- For pain_points and next_steps, extract at least what is clearly stated - do not fabricate
- Be specific with budget and timeline - capture exact language used
- For deal_stage, make your best inference based on the conversation context
- Extract ALL pain points mentioned, even if minor
- Extract ALL next steps mentioned, even informal ones like "I'll send you our case studies"

Return this exact JSON structure:
{
  "contact_name": "string or null",
  "company": "string or null",
  "email": "string or null",
  "phone": "string or null",
  "pain_points": ["string", ...],
  "next_steps": ["string", ...],
  "deal_stage": "string or null",
  "budget": "string or null",
  "timeline": "string or null",
  "competitors_mentioned": ["string", ...],
  "sentiment": "positive|neutral|negative",
  "summary": "string or null"
}"""


SALESFORCE_STAGE_MAP = {
    "Prospecting": "Prospecting",
    "Qualification": "Qualification",
    "Discovery": "Needs Analysis",
    "Proposal": "Value Proposition",
    "Negotiation": "Negotiation/Review",
    "Closed Won": "Closed Won",
    "Closed Lost": "Closed Lost",
}

HUBSPOT_STAGE_MAP = {
    "Prospecting": "appointmentscheduled",
    "Qualification": "qualifiedtobuy",
    "Discovery": "presentationscheduled",
    "Proposal": "decisionmakerboughtin",
    "Negotiation": "contractsent",
    "Closed Won": "closedwon",
    "Closed Lost": "closedlost",
}

PIPEDRIVE_STAGE_MAP = {
    "Prospecting": "Lead In",
    "Qualification": "Contact Made",
    "Discovery": "Demo Scheduled",
    "Proposal": "Proposal Made",
    "Negotiation": "Negotiations Started",
    "Closed Won": "Won",
    "Closed Lost": "Lost",
}


def get_stage_for_crm(stage: Optional[str], crm_type: str) -> Optional[str]:
    if not stage:
        return stage
    if crm_type == CRMType.salesforce:
        return SALESFORCE_STAGE_MAP.get(stage, stage)
    elif crm_type == CRMType.hubspot:
        return HUBSPOT_STAGE_MAP.get(stage, stage)
    elif crm_type == CRMType.pipedrive:
        return PIPEDRIVE_STAGE_MAP.get(stage, stage)
    return stage


def extract_crm_fields(
    transcript: str,
    crm_type: str = "hubspot",
    openai_key: Optional[str] = None,
) -> ExtractionResult:
    api_key = openai_key or os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OpenAI API key is required. Provide it in the request or set OPENAI_API_KEY env variable.")

    client = OpenAI(api_key=api_key)

    user_message = f"""Please extract CRM fields from the following meeting transcript:

---BEGIN TRANSCRIPT---
{transcript}
---END TRANSCRIPT---

Extract all fields as instructed and return valid JSON only."""

    response = client.chat.completions.create(
        model="gpt-4o",
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
        temperature=0.1,
        response_format={"type": "json_object"},
        max_tokens=2000,
    )

    raw_json = response.choices[0].message.content.strip()

    try:
        extracted = json.loads(raw_json)
    except json.JSONDecodeError as e:
        raise ValueError(f"OpenAI returned invalid JSON: {e}. Raw response: {raw_json[:500]}")

    # Normalize deal stage for the target CRM
    raw_stage = extracted.get("deal_stage")
    crm_stage = get_stage_for_crm(raw_stage, crm_type)

    # Ensure list fields are actually lists
    pain_points = extracted.get("pain_points") or []
    next_steps = extracted.get("next_steps") or []
    competitors = extracted.get("competitors_mentioned") or []

    if isinstance(pain_points, str):
        pain_points = [pain_points]
    if isinstance(next_steps, str):
        next_steps = [next_steps]
    if isinstance(competitors, str):
        competitors = [competitors]

    result = ExtractionResult(
        contact_name=extracted.get("contact_name"),
        company=extracted.get("company"),
        email=extracted.get("email"),
        phone=extracted.get("phone"),
        pain_points=pain_points,
        next_steps=next_steps,
        deal_stage=crm_stage,
        budget=extracted.get("budget"),
        timeline=extracted.get("timeline"),
        competitors_mentioned=competitors,
        sentiment=extracted.get("sentiment"),
        summary=extracted.get("summary"),
        crm_type=crm_type,
        raw_transcript=transcript,
    )

    return result
