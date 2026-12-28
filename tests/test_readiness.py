"""Test release rules, GitHub evidence normalization, and real MCP stdio calls."""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from release_readiness_mcp.models import Policy
from release_readiness_mcp.readiness import assess
from release_readiness_mcp.sources import EvidenceError, FixtureSource, GitHubSource

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "examples" / "demo-policy.json"
CASES = ROOT / "examples" / "fixture-cases.json"


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.policy = Policy.model_validate_json(POLICY.read_text())
        self.source = FixtureSource(CASES)

    def test_decisions_and_check_states(self):
        cases = {
            1: ("ready", "passed"),
            2: ("blocked", "failed"),
            3: ("pending", "running"),
            4: ("insufficient_evidence", "missing"),
            5: ("insufficient_evidence", "stale"),
            6: ("pending", "running"),
            7: ("blocked", "passed"),
            8: ("insufficient_evidence", "missing"),
            9: ("blocked", "passed"),
        }
        for pr, expected in cases.items():
            with self.subTest(pr=pr):
                result = assess(self.policy, self.source, pr)
                self.assertEqual(expected, (result.decision, result.checks[1].result))
        stale = assess(self.policy, self.source, 5)
        self.assertNotEqual(stale.head, stale.checks[1].commit)

    def test_declines_if_pr_changes_during_assessment(self):
        first = self.source.pull(1)
        edited = first.model_copy(update={"head": "f" * 40})
        with patch.object(self.source, "pull", side_effect=[first, edited]):
            with self.assertRaisesRegex(EvidenceError, "changed during assessment"):
                assess(self.policy, self.source, 1)

    def test_github_read_adapter_uses_exact_head_and_check_app(self):
        source = GitHubSource(self.policy.repository)
        sha = "a" * 40
        pr = {"number": 1, "head": {"sha": sha}, "base": {"repo": {"full_name": self.policy.repository}},
              "state": "open", "draft": False, "commits": 1}
        def check(run_id, name, app):
            return {"id": run_id, "name": name, "app": {"slug": app}, "head_sha": sha,
                    "status": "completed", "conclusion": "success"}
        with patch.object(source, "_get", side_effect=[
            (pr, ""),
            ({"total_count": 3, "check_runs": [check(1, "unit-tests", "github-actions"),
                                              check(2, "build", "github-actions"),
                                              check(3, "build", "other-app")]}, ""),
            (pr, ""),
        ]) as get:
            result = assess(self.policy, source, 1)
        self.assertEqual("ready", result.decision)
        self.assertTrue(result.checks[1].url.endswith("check_run_id=2"))
        self.assertEqual(f"commits/{sha}/check-runs", get.call_args_list[1].args[0])

    def test_incomplete_check_list_cannot_produce_decision(self):
        source = GitHubSource(self.policy.repository)
        for count in (1, 101):
            with patch.object(source, "_get", return_value=({"total_count": count, "check_runs": []}, "")):
                with self.assertRaisesRegex(EvidenceError, "complete check-run list"):
                    source.checks(1, "a" * 40)


class ProtocolTests(unittest.TestCase):
    def test_stdio_discovery_assessment_and_guarded_save(self):
        async def scenario(path):
            params = StdioServerParameters(command=sys.executable, args=[
                "-m", "release_readiness_mcp.server", "--policy", str(POLICY),
                "--fixtures", str(CASES), "--output-dir", str(path),
            ])
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as client:
                    await client.initialize()
                    tools = await client.list_tools()
                    self.assertEqual({"get_release_policy", "assess_pull_request", "save_release_brief"},
                                     {tool.name for tool in tools.tools})
                    report = await client.call_tool("assess_pull_request", {"pull_request": 5})
                    self.assertFalse(report.isError, report)
                    result = report.structuredContent
                    self.assertEqual(result["decision"], "insufficient_evidence")
                    linked = await client.call_tool("assess_pull_request", {
                        "pull_request": "https://github.com/demo-org/payments-api/pull/5",
                    })
                    self.assertFalse(linked.isError, linked)
                    self.assertEqual(result, linked.structuredContent)
                    rejected = await client.call_tool("assess_pull_request", {
                        "pull_request": "https://github.com/another-org/project/pull/5",
                    })
                    self.assertTrue(rejected.isError)
                    wrong = await client.call_tool("save_release_brief",
                                                   {"pull_request": 5, "assessment_id": "a" * 64})
                    self.assertTrue(wrong.isError)
                    self.assertEqual([], list(path.iterdir()))
                    params = {"pull_request": 5, "assessment_id": result["assessment_id"]}
                    first = await client.call_tool("save_release_brief", params)
                    second = await client.call_tool("save_release_brief", params)
                    self.assertFalse(first.isError, first)
                    self.assertEqual(first.structuredContent, second.structuredContent)
                    destination = Path(first.structuredContent["path"])
                    self.assertEqual(path, destination.parent)
                    text = destination.read_text(encoding="utf-8")
                    self.assertIn("stale", text)
                    self.assertIn("synthetic fixture data", text)

        with tempfile.TemporaryDirectory() as temporary:
            asyncio.run(scenario(Path(temporary).resolve()))
