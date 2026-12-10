import uuid

from pydantic import BaseModel, ConfigDict, Field


class SignatureSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_token: uuid.UUID
    project_id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=250)
    description: str = Field(min_length=1, max_length=5000)
