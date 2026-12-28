# Release Readiness MCP

An MCP server for engineers reviewing a GitHub pull request before release. It evaluates a configured CI checklist against the latest commit and saves a Markdown brief that links to the checks used as evidence.

## Run the local demo

From the project directory in PowerShell with Python 3.10 or later:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe scripts/demo.py
```

The demo starts the MCP server over stdio, discovers its tools, checks five sample pull requests, and saves the stale-check example to `briefs/`. The fixtures use a fictional repository. The offline demo needs no credentials, paid services, or network after installation. [Recorded terminal demo](docs/demo.cast)

## Open the dashboard

From the project directory:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dashboard]"
.\.venv\Scripts\python.exe -m streamlit run scripts/dashboard.py
```

Open [the local dashboard](http://127.0.0.1:8501). Start with **Demo fixtures** or switch to **Live GitHub** and enter a pull request URL or number for the configured repository. The result shows the assessed commit, required check outcomes, and links to available GitHub evidence.

**Download snapshot** exports the result shown in the browser. **Recheck and save locally** calls the MCP save tool, which verifies the evidence again before writing the brief. The UI uses the same stdio tools as the terminal demo. Set `RELEASE_READINESS_POLICY` to load a different GitHub policy, or `RELEASE_READINESS_BRIEFS` to choose where the server saves briefs. Setting `OPENAI_API_KEY` for the dashboard enables an optional explanation button.

| Fixture PR | Expected result | Evidence |
|---|---|---|
| 1 | Ready | Both required checks passed on the current commit |
| 2 | Blocked | Build failed on the current commit |
| 3 | Pending | Build is still running |
| 4 | Insufficient evidence | Build is missing |
| 5 | Insufficient evidence | Build passed on the preceding commit only |

## Connect an MCP client

Configure a local stdio server with the absolute path to the project's Python executable and these arguments. Set the working directory to the project root or use absolute paths for the policy and fixtures.

```text
-m release_readiness_mcp.server --policy examples/demo-policy.json --fixtures examples/fixture-cases.json
```

Try: “Assess pull request 5. Explain which evidence is stale, then show me the assessment before saving a brief.”

| Tool | What it does |
|---|---|
| `get_release_policy` | Returns the configured repo and required check names and GitHub Apps |
| `assess_pull_request` | Takes a PR number or GitHub URL and returns the current commit, decision, and per-check evidence |
| `save_release_brief` | Rechecks the assessment ID and saves Markdown in the configured local directory |
| `explain_release_assessment` | Optionally asks OpenAI to explain an existing assessment |

## Use GitHub or OpenAI

```powershell
.\.venv\Scripts\python.exe scripts/demo.py --github --pr https://github.com/Ovi-Poddar/Portfolio/pull/1
.\Start-ReleaseDemo.ps1 -PullRequest 5 -Explain
```

The first command uses the public Portfolio repository policy in `examples/github-policy.json`. The live smoke test reported this PR as blocked because it was closed and the configured deploy check was missing on the assessed commit. To inspect another repository, launch the server with your own policy. The adapter only makes GitHub GET requests. If GitHub throttles anonymous reads, set a read-only `GITHUB_TOKEN` in the process environment. Keep the token out of configuration files and source control.

The second command enables one short GPT-5.4 mini explanation. On Windows it can reuse the encrypted key saved by Dhaka Property RAG. For other clients, pass `--openai-model gpt-5.4-mini` and supply `OPENAI_API_KEY` in the server environment. The request sends check names and outcomes, with response storage disabled. The rules engine computes the decision before the model runs.

## Architecture

```mermaid
flowchart LR
    Client[MCP client] --> Server[Python MCP server]
    Dashboard[Streamlit dashboard] --> Server
    Server --> Policy[Configured release policy]
    Server --> Source[GitHub Checks API or local fixtures]
    Source --> Rules[Deterministic readiness assessment]
    Policy --> Rules
    Rules --> Report[Decision and evidence links]
    Report --> Explain[Optional OpenAI explanation]
    Report --> Save[Recheck assessment ID and save local brief]
```

Each requirement matches a check name **and** GitHub App. Only a successful current check satisfies a requirement. A newer queued attempt supersedes an older passing attempt on the same commit. When a check is missing, the server looks at the immediately preceding PR commit when GitHub provides that history. It confirms the PR did not change during the assessment, and rechecks the evidence before saving. A closed or draft PR is blocked.

The decision describes the configured checklist. The first version covers GitHub Check Runs. Reviews, classic commit statuses, merge queue checks, and deployment approvals are outside its scope. The engineer makes the release decision.

## Test

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The suite covers readiness outcomes, newer reruns, wrong-app evidence, incomplete REST evidence, changed commits, and MCP discovery and tool calls over stdio. With the dashboard extra, it also checks assessment, brief saving, and switching evidence sources in Streamlit. GitHub Actions runs the full offline suite.

References. [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) · [GitHub Check Runs API](https://docs.github.com/en/rest/checks/runs) · [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
