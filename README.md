# Codebase Cartographer

## Demo

[![Codebase Cartographer demo](https://img.youtube.com/vi/YDAmGmMLouo/maxresdefault.jpg)](https://youtu.be/YDAmGmMLouo)

A command-line ReAct-style agent that answers natural-language questions about any local code repository. Give it a question and a path; it iteratively explores the repo using a small set of tools and returns a grounded explanation with a fully visible reasoning chain.

## How it works

- **LLM**: Google Gemini (`gemini-2.5-flash` by default, configurable via `GEMINI_MODEL`).
- **Loop**: up to 12 reasoning steps. Each turn the model emits strict JSON — `{thought, tool_name, tool_arguments}` or `{answer}` — and the full message history is replayed on every turn so context is never lost.
- **Throttle**: 10s sleep between calls to stay under the 15 RPM free-tier limit. The first call is not throttled.
- **Robustness**: malformed JSON, unknown tool names, and bad tool arguments are caught and fed back to the model as tool errors, so the agent self-corrects instead of crashing.

## Tools exposed to the model

| Tool | Purpose |
| --- | --- |
| `search_code(regex_query)` | ripgrep across the repo |
| `list_symbols(file_path)` | ctags JSON symbol dump for a file |
| `read_file_segment(file_path, start_line, end_line)` | read a specific line range |

## Setup

Uses [`uv`](https://docs.astral.sh/uv/) for Python dependency management. Install it once with `curl -LsSf https://astral.sh/uv/install.sh | sh`.

Two system binaries are also required — [`ripgrep`](https://github.com/BurntSushi/ripgrep) (`rg`) and [`universal-ctags`](https://github.com/universal-ctags/ctags). If either is missing, `main.py` exits with the exact install command for your OS on first run. For reference:

| OS | Install command |
| --- | --- |
| macOS | `brew install ripgrep universal-ctags` |
| Debian/Ubuntu | `sudo apt install ripgrep universal-ctags` |
| Fedora | `sudo dnf install ripgrep ctags` |
| Windows | `winget install BurntSushi.ripgrep.MSVC` and `choco install universal-ctags` |

Create a `.env` file:

```
GEMINI_API_KEY=your_key_here
# Optional:
# GEMINI_MODEL=gemini-2.5-flash
```

## Usage

```bash
uv run main.py "<your question>" --path /path/to/repo
```

`uv run` resolves dependencies from `pyproject.toml` automatically the first time you run it.

Each step prints the reasoning, the tool call, and a snippet of the result, so you can audit exactly how the agent arrived at its answer.
