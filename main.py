# =====================================================================
# main.py - runs the agent pipeline for one request
#
# Usage:
#   python main.py "Show the D95 of the PTV and the max dose of each organ"
#   python main.py --name req2 "List all structures with their volumes"
#
# Results go to the folder output/<name>_<time>/ (one folder per run):
#   round_01.cs, round_02.cs ...   every version the Coder wrote
#   Script.cs                      the final script
#   conversation_log.txt           agent messages and tool calls (same as in the terminal)
# =====================================================================

import argparse
import asyncio
import warnings
from datetime import datetime

# ADK 2.x warns about the SequentialAgent and LoopAgent classes. The warning
# is hidden to keep the output readable. This must be done before agents is
# imported.
warnings.filterwarnings("ignore", category=DeprecationWarning)

from google.adk.agents.run_config import RunConfig
from google.adk.runners import InMemoryRunner
from google.genai import types

import tools
from agents import MAX_ROUNDS, root_agent

DEFAULT_REQUEST = "Show the target structures (DICOM type PTV, CTV or GTV) of each opened plan and plan sum, one line per plan."


def describe(event) -> list[str]:
    """Turns one ADK event into log lines."""
    lines = []
    if not event.content or not event.content.parts:
        return lines
    for part in event.content.parts:
        if part.function_call:
            lines.append(f"[{event.author}] TOOL CALL {part.function_call.name}({dict(part.function_call.args or {})})")
        elif part.function_response:
            lines.append(f"[{event.author}] TOOL RESULT {part.function_response.name}: {part.function_response.response}")
        elif part.text and part.text.strip():
            lines.append(f"[{event.author}]\n{part.text.strip()}")
    return lines


async def run(request: str, name: str) -> bool:
    # Each run gets its own folder, e.g. output/req1_1127-123201/, so that
    # earlier runs are kept for comparison.
    out_dir = tools.ROOT / "output" / f"{name}_{datetime.now():%m%d-%H%M%S}"
    out_dir.mkdir(parents=True)

    runner = InMemoryRunner(agent=root_agent, app_name="esapi_agents")
    session = await runner.session_service.create_session(app_name="esapi_agents", user_id="user")
    message = types.Content(role="user", parts=[types.Part(text=request)])

    log = [f"REQUEST: {request}"]
    print(log[0])
    rounds = 0
    # max_llm_calls is a safeguard so that a run cannot go on forever.
    async for event in runner.run_async(
        user_id="user", session_id=session.id, new_message=message,
        run_config=RunConfig(max_llm_calls=20 + 6 * MAX_ROUNDS),
    ):
        for line in describe(event):
            log.append(line)
            print("\n" + line)
        # Save every version the Coder writes: round_01.cs, round_02.cs ...
        text = "".join(p.text or "" for p in event.content.parts) if event.content and event.content.parts else ""
        if event.author == "coder" and text.strip():
            rounds += 1
            (out_dir / f"round_{rounds:02d}.cs").write_text(tools.clean_script(text), encoding="utf-8")

    # Final state: the latest script and whether the Reviewer approved it.
    session = await runner.session_service.get_session(
        app_name="esapi_agents", user_id="user", session_id=session.id)
    state = session.state
    approved = bool(state.get("approved"))
    summary = (f"RESULT: {'approved' if approved else 'NOT approved'} "
               f"after {rounds} round(s)")
    log.append(summary)

    if state.get("script"):
        (out_dir / "Script.cs").write_text(tools.clean_script(state["script"]), encoding="utf-8")
    (out_dir / "conversation_log.txt").write_text("\n\n".join(log) + "\n", encoding="utf-8")

    print(f"\n{summary}\nFiles: {out_dir}")
    return approved


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate an ESAPI script with a multi-agent system.")
    parser.add_argument("request", nargs="?", default=DEFAULT_REQUEST,
                        help="what the script should do, in plain language")
    parser.add_argument("--name", default="run", help="output folder name under output/")
    args = parser.parse_args()

    asyncio.run(run(args.request, args.name))