from datetime import datetime

from pydantic import BaseModel, Field


class CursorApiKeyMetadata(BaseModel):
    apiKeyName: str
    createdAt: str
    # Not returned for service account keys.
    userEmail: str | None = None


class CursorAgentLaunchRequestPrompt(BaseModel):
    text: str
    images: list[dict[str, object]] = []


class CursorAgentSource(BaseModel):
    repository: str
    ref: str | None = None


class CursorAgentLaunchRequestWebhook(BaseModel):
    url: str
    secret: str | None = Field(repr=False, default=None)


class CursorAgentLaunchRequestTarget(BaseModel):
    autoCreatePr: bool
    branchName: str
    openAsCursorGithubApp: bool | None = None


class CursorAgentLaunchRequestBody(BaseModel):
    prompt: CursorAgentLaunchRequestPrompt
    source: CursorAgentSource
    model: str | None = None
    target: CursorAgentLaunchRequestTarget | None = None
    webhook: CursorAgentLaunchRequestWebhook | None = None


class CursorAgentResponseTarget(BaseModel):
    url: str
    branchName: str | None = None
    autoCreatePr: bool | None = None


class CursorAgentLaunchResponse(BaseModel):
    id: str
    status: str
    source: CursorAgentSource
    target: CursorAgentResponseTarget
    name: str | None = None
    createdAt: datetime


class CursorModelsResponse(BaseModel):
    models: list[str]
