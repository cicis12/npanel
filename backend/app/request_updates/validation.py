import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ReviewStatus = Literal["IN_REVIEW", "NEEDS_INFORMATION", "READY_FOR_APPROVAL", "REJECTED"]


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_token: uuid.UUID
    body: str = Field(min_length=1, max_length=5000)


class StatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_token: uuid.UUID
    expected_version: uuid.UUID
    status: ReviewStatus
    body: str = Field(default="", max_length=5000)


class ReadEvents(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_ids: list[uuid.UUID] = Field(min_length=1, max_length=101)


class ApprovalInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_token: uuid.UUID
    decision: Literal["ACCEPT", "REJECT"]
    reason: str = Field(default="", max_length=5000)

    @model_validator(mode="after")
    def reason_required(self):
        if self.decision == "REJECT" and not self.reason:
            raise ValueError("A rejection reason is required")
        if self.decision == "ACCEPT" and self.reason:
            raise ValueError("An acceptance cannot carry a rejection reason")
        return self
