# =====================================================================
# tools.py - the agents' tool
#
#   search_api_docs  [W3]  The API Researcher and the Reviewer look up ESAPI
#                          classes in Varian's official online API reference.
#
# The documentation is fetched from Varians site when it is needed. It is
# not copied into this repository, because the site states no licence that
# would allow redistribution.
#
# ADK turns the function into a tool automatically: the model sees the
# function name, the parameters and the docstring.
#
# Quick check without the agents:   python tools.py PlanSetup
# =====================================================================

import os
import re
import sys
import urllib.request
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path

from google.adk.tools import ToolContext

ROOT = Path(__file__).parent      # project folder; main.py writes its output under it

# Varian's Eclipse Scripting API Online Help, version 17.0.
DOCS_BASE = os.environ.get("ESAPI_DOCS_BASE", "https://docs.developer.varian.com/api/17.0/")
NAMESPACES = ["VMS.TPS.Common.Model.API", "VMS.TPS.Common.Model.Types"]
MAX_CHARS = 20000          # upper limit for the text of one class
MAX_CLASSES = 2            # classes returned by one tool call


@lru_cache(maxsize=None)
def _fetch(page: str) -> str:
    """Downloads one page of the API reference. Cached for the rest of the run."""
    request = urllib.request.Request(DOCS_BASE + page, headers={"User-Agent": "esapi-script-agents"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", errors="replace")


@lru_cache(maxsize=None)
def _index() -> dict:
    """All type names of the API, read from the two namespace pages.
    Returns {lower-case name: (name, namespace)}, e.g. "plansetup"."""
    index = {}
    for namespace in NAMESPACES:
        html = _fetch(namespace + ".html")
        for name in re.findall(r'href="' + re.escape(namespace) + r'\.([\w.]+)\.html"', html):
            index[name.lower()] = (name, namespace)
    return index


class _PageText(HTMLParser):
    """Turns a class page into compact text: member names, summaries and C#
    declarations. Skips navigation and the parts that only repeat a type."""
    BLOCK = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "pre", "tr", "li", "table", "br"}
    HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
    SKIP_SECTIONS = {"property value", "field value", "inherited members", "inheritance", "implements"}
    # Whole parts of a page that a script never needs.
    SKIP_PARTS = {"constructors", "operators", "explicit interface implementations"}
    SKIP_LINES = {"declaration", "syntax", "improve this doc", "view source", "back to top", "in this article",
                  "type | description", "type | name | description", "name | description"}

    def __init__(self):
        super().__init__()
        self.parts = []
        self.started = False       # text is collected from the first <h1> on
        self.ignore = 0            # inside <script>, <style> or <nav>
        self.skip_section = False  # inside a section listed in SKIP_SECTIONS
        self.skip_part = False     # inside a part listed in SKIP_PARTS (until the next <h3>)
        self.heading = None        # text of the heading being read
        self.heading_tag = None
        self.cell = 0              # inside a table cell: keep the row on one line

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "nav", "footer"):
            self.ignore += 1
        if tag == "h1":
            self.started = True
        if tag in self.HEADINGS:
            self.skip_section = False
            if tag in ("h1", "h2", "h3"):
                self.skip_part = False
            self.heading, self.heading_tag = "", tag
        if tag in ("td", "th"):
            self.cell += 1
            self.parts.append(" | ")
        elif tag in self.BLOCK and not self.cell:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer"):
            self.ignore = max(0, self.ignore - 1)
        if tag in self.HEADINGS and self.heading is not None:
            label = self.heading.strip().lower()
            if label in self.SKIP_PARTS and self.heading_tag == "h3":
                self.skip_part = True
            elif label in self.SKIP_SECTIONS:
                self.skip_section = True
            elif label and label not in self.SKIP_LINES and not self.skip_part:
                self.parts.append(self.heading.strip())
            self.heading = None
        if tag in ("td", "th"):
            self.cell = max(0, self.cell - 1)
        elif tag in self.BLOCK and not self.cell:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.started or self.ignore:
            return
        if self.heading is not None:
            self.heading += data
        elif not self.skip_section and not self.skip_part:
            # Line breaks come only from block tags, not from the page source.
            self.parts.append(re.sub(r"\s+", " ", data))

    def text(self) -> str:
        lines = []
        for line in "".join(self.parts).splitlines():
            line = re.sub(r"\s+", " ", line).strip(" |")
            if line and line.lower() not in self.SKIP_LINES and not line.startswith("Assembly:"):
                lines.append(line)
        return "\n".join(lines)


def _page_text(html: str) -> str:
    parser = _PageText()
    parser.feed(html)
    return parser.text()[:MAX_CHARS]


def _class_doc(name: str, namespace: str) -> str:
    """Documentation of one class, followed by its base classes, because a
    class page lists inherited members only by name."""
    html = _fetch(f"{namespace}.{name}.html")
    text = _page_text(html)

    # Links to members of other classes point to the base classes.
    bases = []
    for base in re.findall(r'href="[\w.]*?\.(\w+)\.html#', html):
        known = _index().get(base.lower())
        if known and base != name and base != "SerializableObject" and known not in bases:
            bases.append(known)
    for base_name, base_namespace in bases[:3]:
        text += (f"\n\n--- Inherited from {base_name} ---\n"
                 + _page_text(_fetch(f"{base_namespace}.{base_name}.html")))
    return text


# ---------------------------------------------------------------------
# [W3] The tool.
# ---------------------------------------------------------------------
def search_api_docs(query: str, tool_context: ToolContext) -> dict:
    """Look up classes in Varian's official Eclipse Scripting API reference.

    Give one or two exact class names, for example "PlanSetup" or
    "DoseValue Structure". The result is the official documentation of each
    class: its properties and methods with C# declarations and descriptions,
    including the members it inherits.

    If you do not know the exact class name, give a keyword such as "dose" or
    "structure". The result is then a list of class names that contain it.

    Args:
        query: Exact class names, or a keyword to find class names.
    """
    # Remember that the Reviewer has searched during this round.
    # VerdictGate (agents.py) accepts an approval only after a search. [W5]
    if tool_context.agent_name == "reviewer":
        tool_context.state["reviewer_searched"] = True

    try:
        index = _index()
        words = re.findall(r"[\w.]+", query.lower())
        # "doseunit" also matches the nested name "DoseValue.DoseUnit".
        exact = [value for key, value in index.items()
                 if key in words or key.split(".")[-1] in words]

        if not exact:
            candidates = sorted(name for key, (name, _) in index.items()
                                if any(word in key for word in words))
            return {"status": "no class with that exact name",
                    "class_names": candidates or sorted(name for name, _ in index.values())}

        result = {"status": "ok", "source": DOCS_BASE, "classes": []}
        for name, namespace in exact[:MAX_CLASSES]:
            try:
                documentation = _class_doc(name, namespace)
            except Exception as error:          # one missing page does not hide the others
                documentation = f"Could not read this page: {error}"
            result["classes"].append({"name": name, "documentation": documentation})
        if len(exact) > MAX_CLASSES:
            result["look_up_next"] = [name for name, _ in exact[MAX_CLASSES:]]
        return result
    except Exception as error:      # the documentation site could not be reached
        return {"status": "error", "message": f"Could not read the API reference: {error}"}


def clean_script(script: str) -> str:
    """Removes ```csharp ... ``` fences if the model added them. [W6]"""
    match = re.search(r"```(?:csharp|cs|c#)?\s*\n(.*?)```", script, re.DOTALL | re.IGNORECASE)
    return (match.group(1) if match else script).strip() + "\n"


if __name__ == "__main__":
    # Prints what the agents would see for a class, e.g.: python tools.py PlanSetup
    found = _index().get(sys.argv[1].lower()) if len(sys.argv) > 1 else None
    print(_class_doc(*found) if found else sorted(name for name, _ in _index().values()))