"""Local Streamlit client for the Release Readiness MCP server."""

import asyncio
import os
import sys
from pathlib import Path

import streamlit as st
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from release_readiness_mcp.models import Assessment, Explanation, Policy, SavedBrief
from release_readiness_mcp.readiness import markdown

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
DEMO = "Demo fixtures"
LIVE = "Live GitHub"
EXAMPLES_BY_NUMBER = {
    1: "All required checks passed",
    2: "Build failed",
    3: "Build still running",
    4: "Build check missing",
    5: "Passing build on an older commit",
}
TITLE = {
    "ready": "Ready",
    "blocked": "Blocked",
    "pending": "Pending",
    "insufficient_evidence": "Insufficient evidence",
}
STYLE = """
<style>
.stApp { --rr-muted: #506477; }
[data-testid="stMainBlockContainer"] { max-width: 1040px; padding-top: 3.25rem; }
[data-testid="stHeading"] h1 { letter-spacing: -0.055em; line-height: 1.08; }
.st-key-pr-controls { background: #eef4fa; border-color: #d2dee9; }
.st-key-brief-panel { margin-top: .25rem; background: #f7f9fc; }
[data-testid="stMetric"] { font-variant-numeric: tabular-nums; }
[data-testid="stMetricLabel"] { color: var(--rr-muted); }
</style>
"""


class DashboardError(ValueError):
    """An MCP tool could not produce a usable result."""


def call_tool(mode, policy_path, output_directory, name, arguments):
    async def invoke():
        args = ["-m", "release_readiness_mcp.server", "--policy", str(policy_path),
                "--output-dir", str(output_directory)]
        env = {}
        if mode == DEMO:
            args.extend(["--fixtures", str(EXAMPLES / "fixture-cases.json")])
        elif os.environ.get("GITHUB_TOKEN"):
            env["GITHUB_TOKEN"] = os.environ["GITHUB_TOKEN"]
        if name == "explain_release_assessment":
            env["OPENAI_API_KEY"] = os.environ["OPENAI_API_KEY"]
            args.extend(["--openai-model", "gpt-5.4-mini"])
        params = StdioServerParameters(command=sys.executable, args=args, env=env, cwd=ROOT)
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                return await client.call_tool(name, arguments)

    try:
        response = asyncio.run(asyncio.wait_for(invoke(), timeout=60))
    except asyncio.TimeoutError:
        raise DashboardError("The MCP request timed out. Try the assessment again.") from None
    except Exception:
        raise DashboardError("Could not communicate with the local MCP server.") from None
    if response.isError:
        message = next((item.text for item in response.content if item.type == "text"), None)
        raise DashboardError(message or "The MCP tool did not complete.")
    if response.structuredContent is None:
        raise DashboardError("The MCP tool returned no structured result.")
    return response.structuredContent


def show_result(result, mode, policy_path, output_directory):
    indicator = {
        "ready": st.success,
        "blocked": st.error,
        "pending": st.info,
        "insufficient_evidence": st.warning,
    }[result.decision]
    with st.container(border=True):
        st.subheader(f"{result.repository} · PR #{result.pull_request}")
        if result.source == "github":
            st.markdown(f"[Open pull request]({result.pull_request_url}) · Commit `{result.head[:12]}`")
        else:
            st.caption(f"Synthetic evidence · Commit {result.head[:12]}")
        indicator(TITLE[result.decision])
        for reason in result.reasons:
            st.write(f"• {reason}")

    st.subheader("Required checks")
    passed, failed, running, unresolved = st.columns(4)
    passed.metric("Passed", sum(check.result == "passed" for check in result.checks))
    failed.metric("Failed", sum(check.result == "failed" for check in result.checks))
    running.metric("Running", sum(check.result == "running" for check in result.checks))
    unresolved.metric("Needs evidence", sum(check.result in {"stale", "missing", "unknown"} for check in result.checks))
    rows = [
        {"Check": check.name, "App": check.app, "Result": check.result.capitalize(),
         "Commit": check.commit[:12] if check.commit else None,
         "Evidence": check.url if result.source == "github" else None}
        for check in result.checks
    ]
    st.dataframe(
        rows, width="stretch", hide_index=True,
        column_order=["Check", "App", "Result", "Commit", "Evidence"] if result.source == "github"
        else ["Check", "App", "Result", "Commit"],
        column_config={"Evidence": st.column_config.LinkColumn(display_text="Open check")},
    )

    request = {"pull_request": result.pull_request, "assessment_id": result.assessment_id}
    with st.container(border=True, key="brief-panel"):
        st.subheader("Release brief")
        brief = markdown(result)
        with st.expander("Preview Markdown"):
            st.code(brief, language="markdown")
        download, save = st.columns(2)
        download.download_button("Download snapshot", brief, file_name=f"release-pr-{result.pull_request}.md",
                                 mime="text/markdown", on_click="ignore", width="stretch")
        if save.button("Recheck and save locally", key="save_brief", width="stretch"):
            try:
                with st.spinner("Rechecking evidence…"):
                    saved = SavedBrief.model_validate(call_tool(mode, policy_path, output_directory,
                                                              "save_release_brief", request))
            except (DashboardError, ValidationError) as error:
                st.error(str(error))
            else:
                st.success(f"Saved locally as {Path(saved.path).name}.")

    if os.environ.get("OPENAI_API_KEY", "").strip():
        with st.expander("OpenAI explanation"):
            st.caption("One API request. The checklist determines the decision.")
            if st.button("Explain assessment", key="explain"):
                try:
                    with st.spinner("Requesting explanation…"):
                        explanation = Explanation.model_validate(call_tool(
                            mode, policy_path, output_directory, "explain_release_assessment", request))
                except (DashboardError, ValidationError) as error:
                    st.error(str(error))
                else:
                    st.session_state["explanation"] = explanation.summary
            if st.session_state.get("explanation"):
                st.text(st.session_state["explanation"])


def reset_assessment():
    st.session_state.pop("assessment", None)
    st.session_state.pop("explanation", None)


def main():
    st.set_page_config(page_title="Release Readiness MCP", page_icon="⎇", layout="wide")
    st.html(STYLE)
    st.title("Release Readiness MCP")
    st.write("Review the required CI checks for a pull request’s latest commit.")
    mode = st.radio("Evidence source", (DEMO, LIVE), horizontal=True, key="evidence_source",
                    on_change=reset_assessment)
    policy_path = EXAMPLES / "demo-policy.json" if mode == DEMO else Path(os.environ.get(
        "RELEASE_READINESS_POLICY", str(EXAMPLES / "github-policy.json"))).resolve()
    output_directory = Path(os.environ.get("RELEASE_READINESS_BRIEFS", str(ROOT / "briefs"))).resolve()
    try:
        policy = Policy.model_validate_json(policy_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st.error("Could not load the release policy. Check the configured policy file.")
        return

    with st.container(border=True, key="pr-controls"):
        st.caption(f"{policy.repository} · {len(policy.required_checks)} required checks")
        with st.form("assess", border=False):
            if mode == DEMO:
                reference = st.selectbox(
                    "Demo pull request", list(EXAMPLES_BY_NUMBER), index=4, key="demo_pr",
                    format_func=lambda number: f"PR {number} · {EXAMPLES_BY_NUMBER[number]}",
                )
            else:
                reference = st.text_input("GitHub pull request URL or number", key="live_pr", max_chars=240,
                                         placeholder=f"https://github.com/{policy.repository}/pull/1").strip()
                if reference.isascii() and reference.isdecimal():
                    reference = int(reference)
            submitted = st.form_submit_button("Assess pull request", type="primary")

    if submitted:
        reset_assessment()
        if not reference:
            st.warning("Enter a pull request URL or number.")
        else:
            try:
                with st.spinner("Reading release evidence…"):
                    assessment = Assessment.model_validate(call_tool(
                        mode, policy_path, output_directory, "assess_pull_request", {"pull_request": reference}))
            except (DashboardError, ValidationError) as error:
                st.error(str(error))
            else:
                st.session_state["assessment"] = assessment
    if assessment := st.session_state.get("assessment"):
        show_result(assessment, mode, policy_path, output_directory)


main()
