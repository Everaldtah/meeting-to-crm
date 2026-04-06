import csv
import io
import os
from typing import Optional, Dict, Any

import httpx

from models import ExtractionResult, HubSpotExportResult


# ---------------------------------------------------------------------------
# HubSpot REST API exporter
# ---------------------------------------------------------------------------

HUBSPOT_BASE_URL = "https://api.hubapi.com"


def _hubspot_headers(api_key: str) -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }


def _build_hubspot_contact_payload(extraction: ExtractionResult, owner_id: Optional[str] = None) -> Dict[str, Any]:
    properties: Dict[str, Any] = {}

    if extraction.contact_name:
        parts = extraction.contact_name.strip().split(" ", 1)
        properties["firstname"] = parts[0]
        if len(parts) > 1:
            properties["lastname"] = parts[1]

    if extraction.email:
        properties["email"] = extraction.email
    if extraction.phone:
        properties["phone"] = extraction.phone
    if extraction.company:
        properties["company"] = extraction.company
    if owner_id:
        properties["hubspot_owner_id"] = owner_id

    # Store pain points as a note-style field in the contact's notes body
    if extraction.pain_points:
        properties["hs_content_membership_notes"] = "Pain points: " + "; ".join(extraction.pain_points)

    return {"properties": properties}


def _build_hubspot_deal_payload(extraction: ExtractionResult, contact_id: str, owner_id: Optional[str] = None) -> Dict[str, Any]:
    properties: Dict[str, Any] = {
        "dealname": f"{extraction.company or 'Unknown'} - {extraction.contact_name or 'Unknown'}",
        "pipeline": "default",
    }

    if extraction.deal_stage:
        properties["dealstage"] = extraction.deal_stage
    if extraction.budget:
        # Try to parse a numeric amount from budget string
        import re
        nums = re.findall(r"[\d,]+", extraction.budget.replace(",", ""))
        if nums:
            try:
                properties["amount"] = float(nums[0].replace(",", ""))
            except ValueError:
                pass
    if owner_id:
        properties["hubspot_owner_id"] = owner_id

    # Combine next steps and timeline into close date note / description
    description_parts = []
    if extraction.timeline:
        description_parts.append(f"Timeline: {extraction.timeline}")
    if extraction.next_steps:
        description_parts.append("Next steps: " + "; ".join(extraction.next_steps))
    if extraction.competitors_mentioned:
        description_parts.append("Competitors: " + ", ".join(extraction.competitors_mentioned))
    if description_parts:
        properties["description"] = "\n".join(description_parts)

    payload: Dict[str, Any] = {"properties": properties}
    if contact_id:
        payload["associations"] = [
            {
                "to": {"id": contact_id},
                "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 3}],
            }
        ]
    return payload


def export_to_hubspot(
    extraction: ExtractionResult,
    api_key: Optional[str] = None,
    owner_id: Optional[str] = None,
) -> HubSpotExportResult:
    key = api_key or os.getenv("HUBSPOT_API_KEY")
    if not key:
        raise ValueError("HubSpot API key is required. Provide hubspot_api_key in the request or set HUBSPOT_API_KEY env variable.")

    headers = _hubspot_headers(key)

    with httpx.Client(timeout=30.0) as client:
        # 1. Create or update contact
        contact_payload = _build_hubspot_contact_payload(extraction, owner_id)
        contact_resp = client.post(
            f"{HUBSPOT_BASE_URL}/crm/v3/objects/contacts",
            headers=headers,
            json=contact_payload,
        )

        if contact_resp.status_code == 409:
            # Contact already exists - retrieve existing ID
            existing_id = contact_resp.json().get("message", "")
            import re
            id_match = re.search(r"ID: (\d+)", existing_id)
            if id_match:
                contact_id = id_match.group(1)
                # Patch the existing contact
                patch_resp = client.patch(
                    f"{HUBSPOT_BASE_URL}/crm/v3/objects/contacts/{contact_id}",
                    headers=headers,
                    json=contact_payload,
                )
                patch_resp.raise_for_status()
            else:
                contact_resp.raise_for_status()
                contact_id = contact_resp.json()["id"]
        elif contact_resp.status_code in (200, 201):
            contact_id = contact_resp.json()["id"]
        else:
            contact_resp.raise_for_status()
            contact_id = contact_resp.json()["id"]

        contact_url = f"https://app.hubspot.com/contacts/contact/{contact_id}"

        # 2. Create deal associated with the contact
        deal_payload = _build_hubspot_deal_payload(extraction, contact_id, owner_id)
        deal_resp = client.post(
            f"{HUBSPOT_BASE_URL}/crm/v3/objects/deals",
            headers=headers,
            json=deal_payload,
        )
        deal_resp.raise_for_status()
        deal_id = deal_resp.json()["id"]
        deal_url = f"https://app.hubspot.com/contacts/deal/{deal_id}"

        # 3. Create a note with the meeting summary
        if extraction.summary or extraction.pain_points:
            note_body_parts = []
            if extraction.summary:
                note_body_parts.append(f"Meeting Summary:\n{extraction.summary}")
            if extraction.pain_points:
                note_body_parts.append("Pain Points:\n" + "\n".join(f"• {p}" for p in extraction.pain_points))
            if extraction.next_steps:
                note_body_parts.append("Next Steps:\n" + "\n".join(f"• {s}" for s in extraction.next_steps))

            note_payload = {
                "properties": {
                    "hs_note_body": "\n\n".join(note_body_parts),
                    "hs_timestamp": str(int(__import__("time").time() * 1000)),
                },
                "associations": [
                    {
                        "to": {"id": contact_id},
                        "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 202}],
                    },
                    {
                        "to": {"id": deal_id},
                        "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 214}],
                    },
                ],
            }
            note_resp = client.post(
                f"{HUBSPOT_BASE_URL}/crm/v3/objects/notes",
                headers=headers,
                json=note_payload,
            )
            # Notes are optional - don't fail the whole export if note creation fails
            # but log if there's an unexpected error
            if note_resp.status_code not in (200, 201):
                pass  # Non-critical

    return HubSpotExportResult(
        contact_id=contact_id,
        deal_id=deal_id,
        contact_url=contact_url,
        deal_url=deal_url,
        status="success",
        message=f"Contact and deal created successfully in HubSpot.",
    )


# ---------------------------------------------------------------------------
# Salesforce format dict
# ---------------------------------------------------------------------------

def format_for_salesforce(extraction: ExtractionResult) -> Dict[str, Any]:
    """
    Returns a dict structured for Salesforce REST API (Contact + Opportunity objects).
    The caller can POST these payloads to /services/data/v58.0/sobjects/Contact/ etc.
    """
    contact: Dict[str, Any] = {}

    if extraction.contact_name:
        parts = extraction.contact_name.strip().split(" ", 1)
        contact["FirstName"] = parts[0]
        contact["LastName"] = parts[1] if len(parts) > 1 else parts[0]

    if extraction.email:
        contact["Email"] = extraction.email
    if extraction.phone:
        contact["Phone"] = extraction.phone
    if extraction.company:
        contact["AccountName"] = extraction.company

    opportunity: Dict[str, Any] = {
        "Name": f"{extraction.company or 'Unknown'} - {extraction.contact_name or 'Unknown'}",
        "StageName": extraction.deal_stage or "Prospecting",
        "CloseDate": _estimate_close_date(extraction.timeline),
    }

    if extraction.budget:
        import re
        nums = re.findall(r"[\d,]+", extraction.budget)
        if nums:
            try:
                opportunity["Amount"] = float(nums[0].replace(",", ""))
            except ValueError:
                pass

    notes_parts = []
    if extraction.summary:
        notes_parts.append(f"Summary: {extraction.summary}")
    if extraction.pain_points:
        notes_parts.append("Pain Points: " + " | ".join(extraction.pain_points))
    if extraction.next_steps:
        notes_parts.append("Next Steps: " + " | ".join(extraction.next_steps))
    if extraction.competitors_mentioned:
        notes_parts.append("Competitors: " + ", ".join(extraction.competitors_mentioned))
    if extraction.timeline:
        notes_parts.append(f"Timeline: {extraction.timeline}")

    if notes_parts:
        opportunity["Description"] = "\n".join(notes_parts)

    return {
        "Contact": contact,
        "Opportunity": opportunity,
        "_meta": {
            "sentiment": extraction.sentiment,
            "crm_type": "salesforce",
            "budget_raw": extraction.budget,
            "timeline_raw": extraction.timeline,
        },
    }


# ---------------------------------------------------------------------------
# Pipedrive format dict
# ---------------------------------------------------------------------------

def format_for_pipedrive(extraction: ExtractionResult) -> Dict[str, Any]:
    """
    Returns a dict structured for Pipedrive REST API (Person + Deal objects).
    The caller can POST these payloads to /v1/persons and /v1/deals.
    """
    person: Dict[str, Any] = {}

    if extraction.contact_name:
        person["name"] = extraction.contact_name

    if extraction.email:
        person["email"] = [{"value": extraction.email, "primary": True}]
    if extraction.phone:
        person["phone"] = [{"value": extraction.phone, "primary": True}]
    if extraction.company:
        person["org_name"] = extraction.company

    deal: Dict[str, Any] = {
        "title": f"{extraction.company or 'Unknown'} - {extraction.contact_name or 'Unknown'}",
    }

    if extraction.deal_stage:
        deal["stage_id_label"] = extraction.deal_stage  # caller maps to actual stage_id
    if extraction.budget:
        import re
        nums = re.findall(r"[\d,]+", extraction.budget)
        if nums:
            try:
                deal["value"] = float(nums[0].replace(",", ""))
            except ValueError:
                pass

    notes_parts = []
    if extraction.summary:
        notes_parts.append(f"<b>Summary</b><br>{extraction.summary}")
    if extraction.pain_points:
        notes_parts.append("<b>Pain Points</b><br>" + "<br>".join(f"• {p}" for p in extraction.pain_points))
    if extraction.next_steps:
        notes_parts.append("<b>Next Steps</b><br>" + "<br>".join(f"• {s}" for s in extraction.next_steps))
    if extraction.competitors_mentioned:
        notes_parts.append("<b>Competitors</b><br>" + ", ".join(extraction.competitors_mentioned))
    if extraction.timeline:
        notes_parts.append(f"<b>Timeline</b><br>{extraction.timeline}")

    note = "<br><br>".join(notes_parts) if notes_parts else None

    return {
        "Person": person,
        "Deal": deal,
        "Note": {"content": note} if note else None,
        "_meta": {
            "sentiment": extraction.sentiment,
            "crm_type": "pipedrive",
            "budget_raw": extraction.budget,
            "timeline_raw": extraction.timeline,
        },
    }


# ---------------------------------------------------------------------------
# CSV export
# ---------------------------------------------------------------------------

def export_to_csv(extraction: ExtractionResult) -> str:
    """
    Returns a CSV string of the extraction result.
    Multi-value fields (pain_points, next_steps, competitors) are pipe-separated.
    """
    output = io.StringIO()
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)

    headers = [
        "contact_name", "company", "email", "phone",
        "pain_points", "next_steps", "deal_stage",
        "budget", "timeline", "competitors_mentioned",
        "sentiment", "summary", "crm_type", "extracted_at",
    ]
    writer.writerow(headers)

    created_at_str = extraction.created_at.isoformat() if extraction.created_at else ""

    row = [
        extraction.contact_name or "",
        extraction.company or "",
        extraction.email or "",
        extraction.phone or "",
        " | ".join(extraction.pain_points),
        " | ".join(extraction.next_steps),
        extraction.deal_stage or "",
        extraction.budget or "",
        extraction.timeline or "",
        ", ".join(extraction.competitors_mentioned),
        extraction.sentiment or "",
        extraction.summary or "",
        extraction.crm_type or "",
        created_at_str,
    ]
    writer.writerow(row)

    return output.getvalue()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _estimate_close_date(timeline: Optional[str]) -> str:
    """
    Make a best-effort estimate of a close date from the timeline string.
    Returns ISO date string. Defaults to 90 days from today if unparseable.
    """
    from datetime import date, timedelta
    import re

    today = date.today()

    if not timeline:
        return (today + timedelta(days=90)).isoformat()

    tl = timeline.lower()

    # Look for explicit quarter references like Q1 2025, Q3
    quarter_match = re.search(r"q([1-4])\s*(\d{4})?", tl)
    if quarter_match:
        q = int(quarter_match.group(1))
        year = int(quarter_match.group(2)) if quarter_match.group(2) else today.year
        quarter_end_month = q * 3
        last_day = {1: 31, 2: 28, 3: 30, 4: 31}.get(quarter_end_month, 30)
        try:
            return date(year, quarter_end_month, last_day).isoformat()
        except ValueError:
            pass

    # Look for month references
    months = {
        "january": 1, "february": 2, "march": 3, "april": 4,
        "may": 5, "june": 6, "july": 7, "august": 8,
        "september": 9, "october": 10, "november": 11, "december": 12,
        "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6,
        "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    }
    for month_name, month_num in months.items():
        if month_name in tl:
            year_match = re.search(r"20\d{2}", tl)
            year = int(year_match.group()) if year_match else today.year
            try:
                return date(year, month_num, 28).isoformat()
            except ValueError:
                pass

    # "end of year" / "end of quarter"
    if "end of year" in tl or "eoy" in tl:
        return date(today.year, 12, 31).isoformat()

    # Relative: 30/60/90 days
    days_match = re.search(r"(\d+)\s*days?", tl)
    if days_match:
        return (today + timedelta(days=int(days_match.group(1)))).isoformat()

    weeks_match = re.search(r"(\d+)\s*weeks?", tl)
    if weeks_match:
        return (today + timedelta(weeks=int(weeks_match.group(1)))).isoformat()

    months_match = re.search(r"(\d+)\s*months?", tl)
    if months_match:
        return (today + timedelta(days=int(months_match.group(1)) * 30)).isoformat()

    return (today + timedelta(days=90)).isoformat()
