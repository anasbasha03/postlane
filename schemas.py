from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class HealthResponse(BaseModel):
    status: str


class CompanyResponse(BaseModel):
    id: int
    name: str
    created_at: datetime


class CategoryResponse(BaseModel):
    id: int
    name: str
    created_at: datetime


class EmailListItemResponse(BaseModel):
    id: int
    sender: str
    subject: str
    category: str | None
    received_at: datetime


class EmailDetailResponse(EmailListItemResponse):
    body: str
    thread_id: int
    email_account_id: int
    gmail_message_id: str


class AttachmentMetadata(BaseModel):
    model_config = ConfigDict(extra='forbid')
    filename: str = Field(max_length=1000)
    mime_type: str = Field(max_length=255)
    size: int = Field(ge=0)
    gmail_attachment_id: str = Field(min_length=1,max_length=1000)


class EmailIngestionRequest(BaseModel):
    """Normalized email data accepted from an external ingestion source."""

    model_config = ConfigDict(extra="forbid")

    email_account_id: int = Field(gt=0)
    gmail_message_id: str = Field(min_length=1)
    gmail_thread_id: str = Field(min_length=1)
    sender: str = Field(min_length=1)
    subject: str
    body: str
    received_at: datetime
    provider_labels: list[str] | None = Field(default=None,max_length=200)
    is_unread: bool | None = None
    recipients: dict[str, list[str]] = Field(default_factory=dict)
    body_html: str | None = Field(default=None,max_length=4000000)
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    attachments: list[AttachmentMetadata] = Field(default_factory=list,max_length=200)

    @field_validator("received_at")
    @classmethod
    def received_at_must_include_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("received_at must include a timezone offset.")
        return value


class EmailIngestionResponse(BaseModel):
    email_id: int
    thread_id: int
    status: Literal["created", "already_exists"]


class InterpretationPersistenceRequest(BaseModel):
    """Validated AI output received from the external classification workflow."""

    model_config = ConfigDict(extra="forbid")

    category_id: int = Field(gt=0)
    extracted_data: dict[str, Any]
    classification_status: Literal["classified", "needs_review"]

    @field_validator('extracted_data')
    @classmethod
    def finite_json(cls, value):
        import json
        json.dumps(value,allow_nan=False)
        return value


class InterpretationResponse(BaseModel):
    interpretation_id: int
    email_id: int
    category_id: int
    extracted_data: dict[str, Any]
    classification_status: Literal["classified", "needs_review"]
    processed_at: datetime


class InterpretationReadResponse(InterpretationResponse):
    category: str
