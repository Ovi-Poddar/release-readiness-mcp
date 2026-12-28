"""Run the Release Readiness MCP server over stdio."""

import argparse
import os
import re
from pathlib import Path
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import StringConstraints

from .explanation import explain
from .models import Assessment, Explanation, Policy, PullNumber, SavedBrief
from .readiness import assess, save_brief
from .sources import EvidenceError, EvidenceSource, FixtureSource, GitHubSource

AssessmentId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
PullReference = PullNumber | Annotated[str, StringConstraints(max_length=240)]
PR_LINK = re.compile(r"https://github\.com/([^/]+/[^/]+)/pull/([1-9][0-9]{0,9})/?", re.IGNORECASE)


def create_server(policy: Policy, source: EvidenceSource, output_directory: Path,
                  openai_model: str | None = None, openai_key: str | None = None) -> FastMCP:
    mcp = FastMCP("Release Readiness MCP")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def get_release_policy() -> Policy:
        """Show the configured GitHub repository and its required CI checks."""
        return policy

    def evaluate(pull_request: int | str) -> Assessment:
        if isinstance(pull_request, str):
            link = PR_LINK.fullmatch(pull_request)
            if not link or link[1].casefold() != policy.repository.casefold():
                raise ToolError("Provide a pull request number or GitHub pull request URL for the configured repository.")
            pull_request = int(link[2])
        try:
            return assess(policy, source, pull_request)
        except EvidenceError as error:
            raise ToolError(str(error)) from None

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=source.mode == "github"))
    def assess_pull_request(pull_request: PullReference) -> Assessment:
        """Assess the latest commit by pull request number or GitHub URL."""
        return evaluate(pull_request)

    def recheck(pull_request: int | str, assessment_id: str) -> Assessment:
        result = evaluate(pull_request)
        if result.assessment_id != assessment_id:
            raise ToolError("The release evidence changed. Get a fresh assessment before proceeding.")
        return result

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                          idempotentHint=True, openWorldHint=source.mode == "github"))
    def save_release_brief(pull_request: PullReference, assessment_id: AssessmentId) -> SavedBrief:
        """Save Markdown to the configured local folder using a reviewed assessment ID."""
        result = recheck(pull_request, assessment_id)
        try:
            return save_brief(result, output_directory)
        except OSError:
            raise ToolError("The brief could not be written to the configured output folder.") from None

    if openai_model and openai_key:
        @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        def explain_release_assessment(pull_request: PullReference, assessment_id: AssessmentId) -> Explanation:
            """Send check names and outcomes to OpenAI for a short explanation of the fixed decision."""
            result = recheck(pull_request, assessment_id)
            try:
                return explain(result, openai_key, openai_model)
            except EvidenceError as error:
                raise ToolError(str(error)) from None

    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", required=True, type=Path, help="Path to the release policy JSON")
    parser.add_argument("--fixtures", type=Path, help="Use synthetic evidence from this JSON file")
    parser.add_argument("--output-dir", type=Path, default=Path("briefs"), help="Folder for saved Markdown briefs")
    parser.add_argument("--openai-model", help="Enable the OpenAI explanation tool")
    args = parser.parse_args()
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if args.openai_model and not key:
        parser.error("Set OPENAI_API_KEY to enable the explanation tool.")
    try:
        policy = Policy.model_validate_json(args.policy.read_text(encoding="utf-8"))
        source = FixtureSource(args.fixtures) if args.fixtures else GitHubSource(
            policy.repository, os.environ.get("GITHUB_TOKEN") or None
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))
    create_server(policy, source, args.output_dir.resolve(), args.openai_model, key).run(transport="stdio")


if __name__ == "__main__":
    main()
