# Codebase Cartographer — a Gemini agent that answers questions
# about a local repo using ripgrep, ctags, and line-range file reads.
import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import time
from google import genai
from dotenv import load_dotenv


def _require_binary(name: str, install_hints: dict[str, str]) -> None:
    if shutil.which(name):
        return
    system = platform.system()
    hint = install_hints.get(system, install_hints["_default"])
    raise SystemExit(
        f"'{name}' not found on PATH. Install it and retry:\n  {hint}"
    )


_require_binary("rg", {
    "Darwin": "brew install ripgrep",
    "Linux": "sudo apt install ripgrep   # or: sudo dnf install ripgrep",
    "Windows": "winget install BurntSushi.ripgrep.MSVC",
    "_default": "See https://github.com/BurntSushi/ripgrep#installation",
})
_require_binary("ctags", {
    "Darwin": "brew install universal-ctags",
    "Linux": "sudo apt install universal-ctags   # or: sudo dnf install ctags",
    "Windows": "choco install universal-ctags",
    "_default": "See https://github.com/universal-ctags/ctags#installing",
})

# ============================================================
# 1. Configuration & Argument Parsing
# ============================================================
load_dotenv()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
THROTTLE_SECONDS = 10  # Staying within 15 RPM limits

if not GEMINI_API_KEY:
    raise SystemExit("GEMINI_API_KEY is not set. Add it to .env or your environment.")

parser = argparse.ArgumentParser(description="Codebase Cartographer Agent")
parser.add_argument("query", type=str, help="Question about the codebase")
parser.add_argument("--path", type=str, default=".", help="Root path of the repo")
args = parser.parse_args()

REPO_PATH = os.path.abspath(args.path)
client = genai.Client(api_key=GEMINI_API_KEY)

# ============================================================
# 2. Custom Tool Functions (Requirement: 3 Functions)
# ============================================================

def search_code(regex_query: str) -> str:
    """Tool 1: Search the codebase using ripgrep (rg)."""
    try:
        result = subprocess.run(
            ["rg", "-n", "--max-columns", "300", regex_query],
            cwd=REPO_PATH, capture_output=True, text=True, check=False
        )
        return json.dumps({"stdout": result.stdout[:4000], "count": len(result.stdout.splitlines())})
    except Exception as e:
        return json.dumps({"error": f"Search failed: {e}"})

def list_symbols(file_path: str) -> str:
    """Tool 2: Get high-level symbols (classes/functions) via Ctags."""
    try:
        cmd = ["ctags", "--output-format=json", "--fields=+n+k", file_path]
        result = subprocess.run(cmd, cwd=REPO_PATH, capture_output=True, text=True)
        symbols = [json.loads(l) for l in result.stdout.splitlines() if l.strip()]
        return json.dumps(symbols[:50]) # Return first 50 symbols
    except Exception as e:
        return json.dumps({"error": f"Symbol mapping failed: {e}"})

def read_file_segment(file_path: str, start_line: int = 1, end_line: int = 100) -> str:
    """Tool 3: Read a specific chunk of a file to understand logic."""
    try:
        full_path = os.path.join(REPO_PATH, file_path)
        with open(full_path, 'r', encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
            content = "".join(lines[start_line-1:end_line])
            return json.dumps({"content": content, "lines": f"{start_line}-{end_line}"})
    except Exception as e:
        return json.dumps({"error": f"File read failed: {e}"})

tools = {
    "search_code": search_code,
    "list_symbols": list_symbols,
    "read_file_segment": read_file_segment
}

# ============================================================
# 3. Agent System Prompt (Forcing Reasoning Chain)
# ============================================================
system_prompt = f"""You are a Senior Codebase Navigator. Your goal is to help the user understand a repository by searching and reading code.
Your goal is to explain the codebase at {REPO_PATH}.

You must follow this REASONING CHAIN format for every turn:
1. 'thought': Explain why you are choosing a specific action or tool.
2. 'tool_name': The function to call.
3. 'tool_arguments': The input for that function.

When you have the final answer, use the 'answer' key.

Available Tools:
1. search_code(regex_query: str) -> str
   Search the codebase using ripgrep (rg). Returns matching lines and file paths.
   Example: search_code("class AuthManager")

2. list_symbols(file_path: str) -> str
   List functions and classes in a specific file using ctags.
   Example: list_symbols("src/auth/manager.py")

3. read_file_segment(file_path: str, start_line: int = 1, end_line: int = 100) -> str
   Read a specific line range from a file. Use this to examine logic.
   Example: read_file_segment("src/main.py", 1, 50)

Respond ONLY in JSON. Never use Markdown fences.
"""

# ============================================================
# 4. The Recursive Agent Loop (History Requirement)
# ============================================================

def run_agent(user_query: str):
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_query}
    ]

    for i in range(12):
        print(f"\n--- [Step {i+1}] ---")
        
        # Build prompt from ALL past interactions
        prompt = ""
        for msg in messages:
            prefix = "Assistant: " if msg["role"] == "assistant" else "Tool Result: " if msg["role"] == "tool" else "User: "
            prompt += f"{prefix}{msg['content']}\n\n"

        if i > 0:
            time.sleep(THROTTLE_SECONDS)
        response = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
        raw_text = response.text.strip()

        # Clean potential markdown fences
        clean_json = re.sub(r"```json|```", "", raw_text).strip()

        try:
            parsed = json.loads(clean_json)
        except json.JSONDecodeError as e:
            print(f"⚠️ Model returned non-JSON output: {e}")
            messages.append({"role": "assistant", "content": clean_json})
            messages.append({"role": "tool", "content": json.dumps({"error": f"Your previous output was not valid JSON: {e}. Respond with a single JSON object."})})
            continue

        # Requirement: Display Reasoning Chain
        if "thought" in parsed:
            print(f"🧠 REASONING: {parsed['thought']}")

        if "answer" in parsed:
            print(f"\n✅ FINAL ANSWER:\n{parsed['answer']}")
            return

        # Requirement: Show each Tool Call & Result
        tool_name = parsed.get("tool_name")
        tool_args = parsed.get("tool_arguments", {}) or {}
        print(f"🛠️ CALLING TOOL: {tool_name}({tool_args})")

        if tool_name not in tools:
            result = json.dumps({"error": f"Unknown tool '{tool_name}'. Available: {list(tools)}"})
        else:
            try:
                result = tools[tool_name](**tool_args)
            except TypeError as e:
                result = json.dumps({"error": f"Bad arguments for {tool_name}: {e}"})
        print(f"📥 RESULT: {result[:200]}...") # Print snippet for visibility

        # Store for next iteration (FULL HISTORY)
        messages.append({"role": "assistant", "content": clean_json})
        messages.append({"role": "tool", "content": result})

    print("\n⚠️ Max iterations (12) reached without a final answer.")

if __name__ == "__main__":
    run_agent(args.query)