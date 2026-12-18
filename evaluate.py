# =====================================================================
# evaluate.py - compares the agents' script with a human written one
#
# This is NOT part of the agent system. It is a separate evaluation aid that
# is run only after main.py. Only this script sees the reference script.
#
# Usage:
#   python evaluate.py req1_1127-123201 reference/1_ShowTargetStructures.cs
#
# The first argument is the name of the run folder under output/ (main.py
# prints it at the end of a run). The script reads Script.cs from that folder
# and the reference script, asks the model to fill in a checklist and writes
# the result to evaluation.md in the same folder.
# The model's assessment is an aid: check it yourself before using it in the
# report.
# =====================================================================

import argparse
import asyncio
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", category=DeprecationWarning)

from google.adk.agents import LlmAgent
from google.adk.runners import InMemoryRunner
from google.genai import types

from agents import model

ROOT = Path(__file__).parent

# The instruction contains no {curly braces}, because ADK would read them as
# state variables. The scripts are therefore given in the user message, not
# in the instruction.
judge = LlmAgent(
    name="judge",
    model=model,
    instruction="""You compare two ESAPI (Eclipse Scripting API) C# scripts that
                solve the same task. REFERENCE was written by a human expert. GENERATED was
                written by an AI system that never saw the reference.

                Fill in this checklist. Be concrete and quote member names.

                1. API CALLS: which ESAPI members does each script use for each quantity?
                List the differences.
                2. OUTPUT: does GENERATED show the same information with the same units?
                3. EDGE CASES: which checks (no plan, no dose, structure missing) does each
                script have?
                4. ERRORS: anything in GENERATED that is wrong (not just different)?
                5. VERDICT: one of EQUIVALENT, MINOR DIFFERENCES, MAJOR DIFFERENCES, with a
                one-sentence reason.

                A different but valid solution is not an error.""",
)


async def main(name: str, reference: Path) -> None:
    out_dir = ROOT / "output" / name
    generated = (out_dir / "Script.cs").read_text(encoding="utf-8")
    prompt = (f"REFERENCE:\n{reference.read_text(encoding='utf-8', errors='replace')}\n\n"
              f"GENERATED:\n{generated}")

    runner = InMemoryRunner(agent=judge, app_name="evaluation")
    session = await runner.session_service.create_session(app_name="evaluation", user_id="user")
    message = types.Content(role="user", parts=[types.Part(text=prompt)])

    answer = ""
    async for event in runner.run_async(user_id="user", session_id=session.id, new_message=message):
        if event.content and event.content.parts:
            answer = "".join(p.text or "" for p in event.content.parts) or answer

    report = f"# Evaluation: {name}\n\nReference: `{reference}`\n\n{answer.strip()}\n"
    (out_dir / "evaluation.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compare a generated script with a reference script.")
    parser.add_argument("name", help="run folder name under output/, e.g. req1_1127-123201")
    parser.add_argument("reference", type=Path, help="path to the reference script")
    args = parser.parse_args()
    asyncio.run(main(args.name, args.reference))