from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime
from enum import Enum


class CRMType(str, Enum):
    salesforce = "salesforce"
    hubspot = "hubspot"
    pipedrive = "pipedrive"


class TranscriptRequest(BaseModel):
    transcript: str = Field(..., min_length=10, description="The full meeting transcript or notes text")
    crm_type: CRMType = Field(default=CRMType.hubspot, description="Target CRM platform for field formatting")
    openai_key: Optional[str] = Field(default=None, description="OpenAI API key (overrides env variable if provided)")

    class Config:
        json_schema_extra = {
            "example": {
                "transcript": "Call with John Smith from Acme Corp...",
                "crm_type": "hubspot",
                "openai_key": "sk-..."
            }
        }


class ExtractionResult(BaseModel):
    id: Optional[int] = Field(default=None, description="Database record ID")
    contact_name: Optional[str] = Field(default=None, description="Full name of the primary contact")
    company: Optional[str] = Field(default=None, description="Company or organization name")
    email: Optional[str] = Field(default=None, description="Contact email address")
    phone: Optional[str] = Field(default=None, description="Contact phone number")
    pain_points: List[str] = Field(default_factory=list, description="List of identified pain points or challenges")
    next_steps: List[str] = Field(default_factory=list, description="List of agreed next steps or action items")
    deal_stage: Optional[str] = Field(default=None, description="Estimated CRM deal stage")
    budget: Optional[str] = Field(default=None, description="Budget signals or figures mentioned")
    timeline: Optional[str] = Field(default=None, description="Buying timeline or urgency signals")
    competitors_mentioned: List[str] = Field(default_factory=list, description="Competitors or alternatives mentioned")
    sentiment: Optional[str] = Field(default=None, description="Overall meeting sentiment: positive/neutral/negative")
    summary: Optional[str] = Field(default=None, description="Brief 2-3 sentence meeting summary")
    crm_type: Optional[str] = Field(default=None, description="CRM platform used for formatting")
    raw_transcript: Optional[str] = Field(default=None, description="Original transcript text")
    created_at: Optional[datetime] = Field(default=None, description="Timestamp of extraction")

    class Config:
        json_schema_extra = {
            "example": {
                "contact_name": "John Smith",
                "company": "Acme Corp",
                "email": "john.smith@acmecorp.com",
                "phone": "+1-555-234-5678",
                "pain_points": ["Manual data entry taking 3 hours/day", "No visibility into pipeline"],
                "next_steps": ["Send proposal by Friday", "Schedule demo with CTO"],
                "deal_stage": "Qualification",
                "budget": "$2,000-$5,000/month",
                "timeline": "Q1 2025 target go-live",
                "competitors_mentioned": ["Salesforce", "HubSpot"],
                "sentiment": "positive",
                "summary": "Productive discovery call. John is actively evaluating solutions to reduce manual CRM work."
            }
        }


class ExportRequest(BaseModel):
    extraction_id: int = Field(..., description="ID of the extraction to export")
    hubspot_api_key: Optional[str] = Field(default=None, description="HubSpot private app token")
    owner_id: Optional[str] = Field(default=None, description="HubSpot owner ID to assign the contact/deal")

    class Config:
        json_schema_extra = {
            "example": {
                "extraction_id": 1,
                "hubspot_api_key": "pat-na1-...",
                "owner_id": "12345"
            }
        }


class HubSpotExportResult(BaseModel):
    contact_id: Optional[str] = Field(default=None)
    deal_id: Optional[str] = Field(default=None)
    contact_url: Optional[str] = Field(default=None)
    deal_url: Optional[str] = Field(default=None)
    status: str = Field(default="success")
    message: Optional[str] = Field(default=None)


class ExtractionListItem(BaseModel):
    id: int
    contact_name: Optional[str]
    company: Optional[str]
    deal_stage: Optional[str]
    crm_type: Optional[str]
    created_at: Optional[datetime]
    summary: Optional[str]
