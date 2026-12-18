# ESAPI Script Agents

Final project for AI Engineering (University of Oulu, autumn 2026).

A multi-agent system that turns a plain-language request into a C# plug-in
script for the Eclipse Scripting API (ESAPI), the scripting interface of the
Varian Eclipse radiotherapy treatment planning system.

Built with Google Agent Development Kit (ADK) 2.14.1. The agents use the
Gemma 4 31B model through ADK's LiteLLM integration and an OpenAI-compatible
endpoint.

## How it works

```
user request
    |
    v
esapi_pipeline (SequentialAgent)
    |
    +-- analyst          request -> specification                 state: spec
    +-- api_researcher   search_api_docs -> API notes             state: api_notes
    +-- refine_loop (LoopAgent, max 5 rounds)
          +-- coder      writes or revises the script             state: script
          +-- reviewer   search_api_docs -> feedback + verdict    state: review
          +-- verdict_gate  (no LLM) ends the loop on VERDICT: APPROVED
```

| Agent | Role | Tools |
|---|---|---|
| `analyst` | Turns the request into a specification (purpose, inputs, output, edge cases) | none |
| `api_researcher` | Looks up the ESAPI classes and members the specification needs in Varian's official API reference | `search_api_docs` |
| `coder` | Writes the script, then revises it from the review | none |
| `reviewer` | Checks the script against the official API reference and the specification, gives feedback and a verdict | `search_api_docs` |

`verdict_gate` is a small non-LLM helper agent. It reads the reviewer's verdict
from the session state and tells the `LoopAgent` to stop. It makes no decision
of its own.

Patterns, in the terms of Lecture 4:

- **Sequential Orchestration** is the multi-agent orchestration pattern: each agent builds on the output of the previous one.
- **Reflection Pattern** inside the last step: the reviewer critiques the coder's script and the coder revises it.
- **Tool Use Pattern**: two agents look up classes in Varian's official online API reference with a tool.

Agents pass their results through ADK session state (`output_key` and `{name}`
placeholders in the instructions). There are no direct API calls and no custom
control loop: ADK runs the sequence and the loop.

## Design choices

- **A researcher agent before the coder.** The model's own knowledge of ESAPI is
  unreliable. The researcher grounds the coder in the official documentation.
- **Official documentation, fetched when needed.** `search_api_docs` reads
  Varian's Eclipse Scripting API Online Help (version 17.0) from
  docs.developer.varian.com. A class is looked up by its exact name, and the
  tool returns its members with C# declarations, including inherited members.
  The documentation is not copied into this repository, because the site
  states no licence that allows redistribution. An earlier version used a
  summary written for this project, which was replaced because its content
  could not be traced to a source.
- **The reviewer checks the source itself.** The reviewer does not see the
  researcher's notes. It looks up the members the script uses with the same
  search tool, so a mistake in the notes does not pass through unnoticed.
- **The reviewer decides when to stop, with a text verdict.** Its reply ends
  with `VERDICT: APPROVED` or `VERDICT: REVISE`, and `verdict_gate` ends the
  loop on an approval. The first version used an approval tool, but in real
  runs the model often wrote the tool name as text instead of calling it, so
  the loop never ended. A text verdict does not depend on tool calling.
- **An approval needs a search.** `verdict_gate` rejects an approval if the
  reviewer did not search the reference in that round. In the first real runs
  the reviewer sometimes claimed to have checked the API without searching,
  and every real API error was found only after a search.
- **A limit of 5 rounds** keeps cost and run time bounded.
- **Fixed script rules in the instructions.** The script skeleton, the using
  lines and the C# 5 rule (no string interpolation) are the same for every
  script, so the coder and the reviewer get them directly in their
  instructions. In one real run the researcher skipped the skeleton search
  and invented one with a wrong using line, which reached the final script.
- **No compilation.** The real ESAPI assemblies are proprietary and need an
  Eclipse installation. The system therefore runs with Python only, and quality
  is judged against documentation and open reference scripts.

## Evaluation against an open reference script

The test request matches a human-written script in `reference/`. It comes from
the public Varian code samples (Developer Workshop 2016, MIT license). The agents
never see it. The generated script is compared with the reference: same API
calls, same output, same edge cases.

`evaluate.py` gives a first pass of this comparison with the model as a judge.
It is an evaluation aid outside the agent system, and its result must be
checked by a person.

## Limitations

- Scripts are not compiled or executed. The reviewer's judgement is a model's
  judgement, so an invented member name can pass if the reviewer misses it.
- Scripts are read-only reports shown in a message box. The agents can see the
  whole API, including members that change data, and are instructed not to use
  those. This is an instruction, not a technical barrier.
- The tool needs network access to docs.developer.varian.com. If the site is
  down or its page layout changes, the lookups fail or return less useful text.
- The documentation is for ESAPI 17.0. The human-written scripts used for
  evaluation were written for versions 11 to 15.1.
- Generated scripts must be tested in a non-clinical Eclipse environment before
  any use.

Future work: compiling against the real ESAPI as the reviewer's tool, and
scripts that modify plans (creating beams, optimization, dose calculation).

## Setup

Requirements: Python 3.11 or newer, an API key for the model endpoint and
internet access to docs.developer.varian.com.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env      # then add the API key to .env
```

## Run

```bash
# 0. Optional: see what the agents get from the documentation tool
python tools.py PlanSetup


# 1. Generate a script
python main.py --name req1 "Show the target structures (DICOM type PTV, CTV or GTV) of each opened plan and plan sum, one line per plan."

# 2. Optional: compare with the reference script
#    (use the run folder name that main.py prints at the end)
python evaluate.py req1_1127-123201 reference/1_ShowTargetStructures.cs
```

The test request is the default request in `main.py`.

Every run gets its own folder `output/<name>_<time>/`, so earlier runs are kept:

- `round_01.cs`, `round_02.cs`, ... every version the coder wrote
- `Script.cs` the final script
- `conversation_log.txt` all agent messages and tool calls
- `evaluation.md` the comparison, if `evaluate.py` was run

## Files

| File | Content |
|---|---|
| `agents.py` | Model, the four agents, the verdict gate, orchestration |
| `tools.py` | `search_api_docs`: looks up classes in Varian's online API reference |
| `main.py` | Runs the pipeline for one request and writes the log |
| `evaluate.py` | Compares a generated script with a reference script |
| `reference/` | Open reference scripts for evaluation (MIT, Varian) |

## Model

Default: Gemma 4 31B (`google.gemma-4-31b`) on the replacement endpoint that the
course provided in December 2026
(`https://bedrock-mantle.eu-central-1.api.aws/openai/v1`). The key for it is
sent to course participants and expires in early January 2027.

The first development runs used Gemma4 26B MoE on Lehmus AI, the University of
Oulu AI server. That model stopped responding in December 2026. To use Lehmus
AI or another OpenAI-compatible server, set `LEHMUS_API_BASE` and
`LEHMUS_MODEL` in `.env` (see `.env.example`). Lehmus AI needs the University
network or VPN.
