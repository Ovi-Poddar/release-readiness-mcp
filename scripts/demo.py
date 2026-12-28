"""Drive the actual MCP server from a local stdio client."""

import argparse
import asyncio
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


async def run_demo(args) -> None:
    policy = "github-policy.json" if args.github else "demo-policy.json"
    command = ["-m", "release_readiness_mcp.server", "--policy", str(ROOT / "examples" / policy),
               "--output-dir", str(ROOT / "briefs")]
    env = {}
    if args.github:
        if os.environ.get("GITHUB_TOKEN"):
            env["GITHUB_TOKEN"] = os.environ["GITHUB_TOKEN"]
    else:
        command.extend(["--fixtures", str(ROOT / "examples" / "fixture-cases.json")])
    if args.explain:
        env["OPENAI_API_KEY"] = os.environ["OPENAI_API_KEY"]
        command.extend(["--openai-model", args.openai_model])
    params = StdioServerParameters(command=sys.executable, args=command, env=env, cwd=ROOT)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as client:
            await client.initialize()
            print("Discovered tools:", ", ".join(t.name for t in (await client.list_tools()).tools))
            numbers = [args.pr] if args.pr else [1] if args.github else [1, 2, 3, 4, 5]
            for number in numbers:
                response = await client.call_tool("assess_pull_request", {"pull_request": number})
                if response.isError:
                    print(response.content[0].text, file=sys.stderr)
                    raise SystemExit(1)
                result = response.structuredContent
                states = ", ".join(f"{c['name']}: {c['result']}" for c in result["checks"])
                print(f"PR {result['pull_request']}: {result['decision']} ({states})")
            request = {"pull_request": number, "assessment_id": result["assessment_id"]}
            if args.explain:
                explained = await client.call_tool("explain_release_assessment", request)
                if explained.isError:
                    print(explained.content[0].text, file=sys.stderr)
                    raise SystemExit(1)
                print(f"OpenAI explanation: {explained.structuredContent['summary']}")
            saved = await client.call_tool("save_release_brief", request)
            if saved.isError:
                print(saved.content[0].text, file=sys.stderr)
                raise SystemExit(1)
            print("Saved brief:", Path(saved.structuredContent["path"]).relative_to(ROOT).as_posix())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--github", action="store_true", help="Read the public GitHub example")
    parser.add_argument("--pr", help="Assess one pull request by number or GitHub URL")
    parser.add_argument("--explain", action="store_true", help="Request one OpenAI explanation")
    parser.add_argument("--openai-model", default="gpt-5.4-mini")
    args = parser.parse_args()
    if args.pr is not None and args.pr.isascii() and args.pr.isdecimal():
        args.pr = int(args.pr)
        if args.pr < 1:
            parser.error("--pr must be a positive pull request number.")
    if args.explain and not os.environ.get("OPENAI_API_KEY", "").strip():
        parser.error("Set OPENAI_API_KEY to enable the explanation.")
    asyncio.run(run_demo(args))


if __name__ == "__main__":
    main()
