# =====================================================================
# agents.py - four agents and their orchestration
#
# Structure:
#   SequentialAgent "esapi_pipeline"          Sequential Orchestration
#     +- analyst          request -> specification
#     +- api_researcher   specification -> API notes         (Tool Use)
#     +- LoopAgent "refine_loop", max 5       Reflection Pattern
#          +- coder       writes / revises the script
#          +- reviewer    checks against the documentation,
#                         reviews, gives a verdict           (Tool Use)
#          +- verdict_gate  not an LLM: ends the loop when the
#                           verdict is APPROVED
#
# Data moves from agent to agent in the session state: an agent's reply is
# stored under its output_key, and the next agent gets it in its instruction
# at the {name} placeholder.
# =====================================================================

import os
import re
from typing import AsyncGenerator

from dotenv import load_dotenv
from google.adk.agents import BaseAgent, LlmAgent, LoopAgent, SequentialAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions
from google.adk.models.lite_llm import LiteLlm
from google.genai import types

from tools import search_api_docs

# ---------------------------------------------------------------------
# Model. The key is read from the .env file.
# ---------------------------------------------------------------------
load_dotenv()

if not os.environ.get("LEHMUS_API_KEY"):
    raise SystemExit("LEHMUS_API_KEY is missing. Copy .env.example to .env and add the key.")

model = LiteLlm(
    model="openai/" + os.environ.get("LEHMUS_MODEL", "google.gemma-4-31b"),
    api_base=os.environ.get("LEHMUS_API_BASE", "https://bedrock-mantle.eu-central-1.api.aws/openai/v1"),
    api_key=os.environ["LEHMUS_API_KEY"],
)

MAX_ROUNDS = 5   # upper limit of Coder + Reviewer rounds

# ---------------------------------------------------------------------
# Script skeleton and C# rules. These are the same for every script,
# so they are given directly in the Coder's and the Reviewer's instructions
# instead of being left to a search.
# The ScriptContext members are included too: when the skeleton search was
# removed, the Researcher no longer saw them and the Coder invented a member
# context.Plan.
# ADK leaves the curly braces alone, because they do not contain just a
# variable name.
# ---------------------------------------------------------------------
SCRIPT_RULES = """Every script must have exactly this skeleton, with these using lines:

                using System;
                using System.Linq;
                using System.Text;
                using System.Collections.Generic;
                using System.Windows;
                using VMS.TPS.Common.Model.API;
                using VMS.TPS.Common.Model.Types;

                namespace VMS.TPS
                {
                    public class Script
                    {
                        public Script() { }

                        public void Execute(ScriptContext context)
                        {
                            // script code
                        }
                    }
                }

                - The open plan is context.PlanSetup. There is no context.Plan. The other
                entry points are context.Patient, context.Course, context.StructureSet,
                context.PlansInScope and context.PlanSumsInScope.
                - In Eclipse, plans, courses and structures are identified by their Id. The Id
                is what users see on screen, and Name is often empty. Show and compare Id, not Name.
                - MessageBox comes from System.Windows. Never use System.Windows.Forms.
                - Use only C# 5 syntax, because Eclipse compiles single-file scripts with an
                old compiler: no string interpolation with the dollar sign, no null
                conditional operator, no expression-bodied members. Build text with
                string.Format, string.Join or StringBuilder.
                """

# ---------------------------------------------------------------------
# Agent 1: Analyst. No tools. Turns the free-form request into a
# precise specification, which the Reviewer later reviews the script against.
# ---------------------------------------------------------------------
analyst = LlmAgent(
    name="analyst",
    model=model,
    description="Turns a free-form request into a precise script specification.",
    instruction="""
                Role:
                - You are a medical physicist
                - You write specifications for Eclipse Scripting API (ESAPI) which are plug-in scripts used in radiotherapy treatment planning.

                The user describes what they need in plain language. 
                Write a short, precise specification for a read-only ESAPI script. 
                Do not write any code.

                Use exactly these headings:
                    - PURPOSE: one sentence.
                    - INPUTS: what the script reads from the open patient, plan or structure set.
                    - OUTPUT: what the script shows to the user in a message box, with units.
                    - EDGE CASES: what to do when something is missing (no plan open, no dose, empty structure, structure not found).

                    Scripts can only read data and show text. If the request asks for something
                    else (modifying plans, saving files), say so under EDGE CASES and specify the
                    closest read-only alternative.
                """,
    output_key="spec",
)

# ---------------------------------------------------------------------
# Agent 2: API Researcher. Uses a tool to look up the classes and
# members the specification needs in Varian's official API reference.
# Purpose: the Coder does not make up methods from its own memory.
# ---------------------------------------------------------------------
api_researcher = LlmAgent(
    name="api_researcher",
    model=model,
    description="Looks up the ESAPI classes and members needed for the specification.",
    instruction="""
                Role: 
                You are an ESAPI documentation researcher.

                Specification:
                {spec}

                Find every class, property and method the script needs by calling the
                search_api_docs tool. It returns Varian's official documentation of a class
                when you give its exact class name, for example "PlanSetup". Start with
                "ScriptContext" and follow the types of its members. If you do not know a
                class name, search with a keyword such as "dose" to get a list of class names.
                You do not need to search for the script skeleton: the programmer already has it.

                Look up EVERY class you are going to mention, including small ones such as
                StructureSet, DoseValue and the enums used as arguments.

                Then write API NOTES for the programmer: a list of the exact members to use,
                with their full C# declarations copied from the documentation. List only
                members that read data. Do not write a script skeleton or using lines. Only
                list members that appear word for word in the documentation. Never invent a
                member and never fill a gap from your own knowledge of ESAPI: if you have not
                seen a class in a tool result, look it up. If the specification needs something
                that the documentation does not contain, write it under the heading NOT AVAILABLE.""",
    tools=[search_api_docs],
    output_key="api_notes",
)

# ---------------------------------------------------------------------
# Agent 3: Coder. Writes the script. On the first round {review?} is
# empty (the question mark means the value may be missing). After that it
# holds the Reviewer's feedback on the previous version.
# ---------------------------------------------------------------------
coder = LlmAgent(
    name="coder",
    model=model,
    description="Writes and revises the C# ESAPI script.",
    instruction="""
                Role:
                You are a C# programmer who writes ESAPI plug-in scripts.

                Specification:
                {spec}

                API notes (the only ESAPI members you may use):
                {api_notes}

                Review of your previous version (empty on the first round):
                {review?}

                Write the complete script as one C# file. If there is a review, fix every
                problem it lists and keep what already works.

                Rules:
                - Use only ESAPI members from the API notes, plus standard C# (System,
                System.Linq, System.Text, System.Collections.Generic).
                - Check for null before using the patient, plan, structure set and dose.
                - The script only reads data. Never call a member that adds, removes, creates,
                sets, calculates or optimizes anything, and never call BeginModifications.
                - Show the result once with MessageBox.Show.

                """ + SCRIPT_RULES + """

                Reply with the C# code only. No explanations and no markdown code fences.""",
    output_key="script",
)

# ---------------------------------------------------------------------
# Agent 4: Reviewer (critic). Uses the search tool to check that the
# ESAPI members used in the script really exist, and compares the script
# with the specification. Ends its feedback with the line VERDICT: APPROVED
# or VERDICT: REVISE. The Reviewer does not see the Researcher's notes: it
# checks the source itself.
# {gate_note?} is empty unless VerdictGate rejected the previous approval.
# ---------------------------------------------------------------------
reviewer = LlmAgent(
    name="reviewer",
    model=model,
    description="Checks the script against the API reference and the specification and gives a verdict.",
    instruction="""
                Role:
                You are a senior medical physicist who reviews ESAPI scripts before clinical use.

                Specification:
                {spec}

                Script to review:
                {script}

                {gate_note?}

                Workflow:
                    - Step 1: ALWAYS start by calling the search_api_docs tool. It returns
                    Varian's official documentation of a class when you give its exact class
                    name. List the ESAPI classes the script uses and look each of them up
                    (one or two class names per call, several calls). Do this for every
                    version of the script, even if you have seen a similar one before. Check
                    that every member exists in the documentation and is used with the right
                    types, arguments and units. A member that is not in the documentation is
                    an error. A member that changes data is an error. Also check the using
                    lines and the syntax against the script rules at the end of these instructions.
                    
                    - Step 2: compare the script with the specification: is every OUTPUT item
                    produced with the right units, and is every EDGE CASE handled?
                    
                    - Step 3: reply with feedback under exactly these headings:
                    API CHECK: each member that is missing from the documentation or used wrongly,
                    or "all members found".
                    
                    - PROBLEMS: each mismatch with the specification, with the line of code, or
                    "none".
                    
                    - NEXT STEPS: concrete changes the programmer must make, or "none".
                    - VERDICT: APPROVED or VERDICT: REVISE

                The last line of your reply must be exactly "VERDICT: APPROVED" (no errors
                and the specification is fulfilled) or "VERDICT: REVISE". An approval without
                a search in step 1 is rejected automatically.

                Be strict about correctness but do not ask for features that are not in the
                specification.

                Script rules that the script must follow:
                """ + SCRIPT_RULES,
    tools=[search_api_docs],
    output_key="review",
)


# ---------------------------------------------------------------------
# VerdictGate: reads the Reviewer's verdict and ends the loop.
# This is not an LLM agent and it makes no decisions of its own. The decision
# is the Reviewer's: the gate only passes it on to the LoopAgent
# (escalate = True) and makes sure the approval was preceded by a
# documentation search.
#
# Why not a tool? In the first real runs the model often wrote the tool name
# as text instead of calling it, so the loop never ended. The text line
# VERDICT: ... does not depend on a tool call succeeding.
# ---------------------------------------------------------------------
class VerdictGate(BaseAgent):
    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        state = ctx.session.state
        # The last VERDICT line decides. If there is none, it is treated as REVISE.
        verdicts = re.findall(r"VERDICT:\W*(APPROVED|REVISE)", state.get("review", ""), re.IGNORECASE)
        approved = bool(verdicts) and verdicts[-1].upper() == "APPROVED"
        searched = state.get("reviewer_searched", False)

        actions = EventActions(state_delta={"reviewer_searched": False, "gate_note": ""})
        if approved and searched:
            text = "Reviewer approved the script. Loop ends."
            actions.escalate = True                      # the LoopAgent stops here
            actions.state_delta["approved"] = True
        elif approved:
            text = "Approval rejected: the reviewer did not look up the API documentation."
            actions.state_delta["gate_note"] = (
                "NOTE: your previous approval was rejected because you did not call "
                "search_api_docs. Call it before you give a verdict.")
            actions.state_delta["review"] = (
                "The reviewer has not finished checking. Reply with your previous "
                "script unchanged.")
        else:
            text = "Reviewer asked for a revision. Next round."

        yield Event(author=self.name, invocation_id=ctx.invocation_id, actions=actions,
                    content=types.Content(role="model", parts=[types.Part(text=text)]))


verdict_gate = VerdictGate(name="verdict_gate", description="Ends the loop when the reviewer has approved.")

# ---------------------------------------------------------------------
# Orchestration.
# refine_loop: the Coder and the Reviewer take turns until the Reviewer gives
# the verdict VERDICT: APPROVED (VerdictGate ends the loop) or MAX_ROUNDS is
# reached.
# root_agent: the whole pipeline in order.
# (ADK 2.x prints a DeprecationWarning for these classes. They still work.)
# ---------------------------------------------------------------------
refine_loop = LoopAgent(
    name="refine_loop",
    description="Coder and Reviewer iterate until the reviewer approves the script.",
    sub_agents=[coder, reviewer, verdict_gate],
    max_iterations=MAX_ROUNDS,
)

root_agent = SequentialAgent(
    name="esapi_pipeline",
    description="Generates an ESAPI script from a plain-language request.",
    sub_agents=[analyst, api_researcher, refine_loop],
)