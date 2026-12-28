"""Validated release configuration and structured tool responses."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Commit = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
PullNumber = Annotated[int, Field(gt=0, strict=True)]
Status = Literal["passed", "failed", "running", "missing", "stale", "unknown"]
Decision = Literal["ready", "blocked", "pending", "insufficient_evidence"]
Mode = Literal["github", "fixture"]


class RequiredCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)

    name: Annotated[str, Field(min_length=1, max_length=180)]
    app: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,99}$")] = "github-actions"


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    repository: Annotated[str, StringConstraints(
        pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$")]
    required_checks: Annotated[tuple[RequiredCheck, ...], Field(min_length=1, max_length=40)]

    @model_validator(mode="after")
    def unique_checks(self):
        if len(set(self.required_checks)) != len(self.required_checks):
            raise ValueError("Required checks must be unique by name and GitHub App.")
        return self


class PullRequest(BaseModel):
    number: PullNumber
    head: Commit
    state: Literal["open", "closed"]
    draft: bool
    commit_count: Annotated[int, Field(ge=1)]


class CheckRun(BaseModel):
    id: Annotated[int, Field(gt=0, strict=True)]
    name: str
    app: str
    head: Commit
    status: str
    conclusion: str | None


class CheckEvidence(BaseModel):
    name: str
    app: str
    result: Status
    commit: Commit | None = None
    conclusion: str | None = None
    url: str | None = None


class Assessment(BaseModel):
    assessment_id: str
    source: Mode
    repository: str
    pull_request: int
    pull_request_url: str
    head: Commit
    decision: Decision
    reasons: list[str]
    checks: list[CheckEvidence]


class SavedBrief(BaseModel):
    assessment_id: str
    path: str


class Explanation(BaseModel):
    assessment_id: str
    decision: Decision
    summary: str
