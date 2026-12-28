"""Read-only GitHub REST evidence and bundled fixture support."""

import json
from pathlib import Path
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import BaseModel, TypeAdapter, ValidationError

from .models import CheckRun, Commit, Mode, PullRequest

COMMIT_ID = TypeAdapter(Commit)


class EvidenceError(ValueError):
    """Evidence could not be read safely or consistently."""


class EvidenceSource(Protocol):
    mode: Mode

    def pull(self, number: int) -> PullRequest: ...
    def checks(self, number: int, head: str) -> list[CheckRun]: ...
    def previous(self, pull: PullRequest) -> str | None: ...


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GitHubSource:
    mode = "github"

    def __init__(self, repository: str, token: str | None = None):
        self.repository = repository
        self.headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "release-readiness-mcp",
            "X-GitHub-Api-Version": "2026-03-10",
        }
        if token:
            self.headers["Authorization"] = f"Bearer {token}"
        self.opener = build_opener(NoRedirects())

    def _get(self, path, **params):
        url = f"https://api.github.com/repos/{self.repository}/{path}"
        if params:
            url += "?" + urlencode(params)
        request = Request(url, headers=self.headers, method="GET")
        try:
            with self.opener.open(request, timeout=12) as response:
                data = response.read(2_000_001)
                if len(data) > 2_000_000:
                    raise EvidenceError("GitHub returned a response larger than the evidence limit.")
                return json.loads(data), response.headers.get("Link", "")
        except HTTPError as error:
            if error.code in {403, 429} and (error.headers.get("X-RateLimit-Remaining") == "0"
                                            or error.headers.get("Retry-After")):
                raise EvidenceError("GitHub rate limited this request. Try later or configure a read-only GITHUB_TOKEN.") from None
            raise EvidenceError(f"GitHub evidence request failed with HTTP {error.code}.") from None
        except (URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError):
            raise EvidenceError("GitHub evidence could not be read.") from None

    def pull(self, number: int) -> PullRequest:
        raw, _ = self._get(f"pulls/{number}")
        try:
            if raw["base"]["repo"]["full_name"].casefold() != self.repository.casefold():
                raise EvidenceError("GitHub returned a pull request for a different repository.")
            return PullRequest(number=raw["number"], head=raw["head"]["sha"], state=raw["state"],
                               draft=raw["draft"], commit_count=raw["commits"])
        except (KeyError, AttributeError, TypeError, ValidationError):
            raise EvidenceError("GitHub returned incomplete pull request metadata.") from None

    def checks(self, number: int, head: str) -> list[CheckRun]:
        runs = {}
        seen = set()
        try:
            for page in range(1, 11):
                raw, link = self._get(f"commits/{head}/check-runs", filter="all", per_page=100, page=page)
                for entry in raw["check_runs"]:
                    seen.add(entry["id"])
                    app = (entry["app"] or {}).get("slug")
                    if app:
                        item = CheckRun(id=entry["id"], name=entry["name"], app=app,
                                        head=entry["head_sha"], status=entry["status"],
                                        conclusion=entry["conclusion"])
                        runs[item.id] = item
                if 'rel="next"' not in link:
                    if raw["total_count"] != len(seen):
                        raise EvidenceError("GitHub did not return the complete check-run list.")
                    return list(runs.values())
        except (KeyError, AttributeError, TypeError, ValidationError):
            raise EvidenceError("GitHub returned incomplete check-run evidence.") from None
        raise EvidenceError("The check-run list exceeds the inspection limit.")

    def previous(self, pull: PullRequest) -> str | None:
        if not 2 <= pull.commit_count <= 250:
            return None
        page = (pull.commit_count - 1) // 100 + 1
        try:
            rows, _ = self._get(f"pulls/{pull.number}/commits", per_page=100, page=page)
            if not rows or rows[-1]["sha"] != pull.head:
                return None
            if len(rows) == 1:
                rows, _ = self._get(f"pulls/{pull.number}/commits", per_page=100, page=page - 1)
                return COMMIT_ID.validate_python(rows[-1]["sha"])
            return COMMIT_ID.validate_python(rows[-2]["sha"])
        except (KeyError, IndexError, TypeError, ValidationError):
            raise EvidenceError("GitHub returned incomplete pull request history.") from None


class FixtureCase(BaseModel):
    pull: PullRequest
    previous: Commit | None = None
    checks: list[CheckRun]


class FixtureSource:
    mode = "fixture"

    def __init__(self, path: Path):
        rows = json.loads(path.read_text(encoding="utf-8"))
        cases = [FixtureCase.model_validate(row) for row in rows]
        self.cases = {case.pull.number: case for case in cases}

    def pull(self, number: int) -> PullRequest:
        if number not in self.cases:
            raise EvidenceError(f"No fixture exists for pull request {number}.")
        return self.cases[number].pull

    def checks(self, number: int, head: str) -> list[CheckRun]:
        return [run for run in self.cases[number].checks if run.head == head]

    def previous(self, pull: PullRequest) -> str | None:
        return self.cases[pull.number].previous
