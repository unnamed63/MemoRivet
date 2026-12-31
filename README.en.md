# MemoRivet

[Русский](README.md) | **English**

[![CI](https://github.com/unnamed63/MemoRivet/actions/workflows/test.yml/badge.svg)](https://github.com/unnamed63/MemoRivet/actions/workflows/test.yml) · [Download ZIP](https://github.com/unnamed63/MemoRivet/releases/latest/download/memorivet-source.zip) · [Releases](https://github.com/unnamed63/MemoRivet/releases)

**Your memory. Any AI.**

A small, local-first project-memory tool for AI coding agents and humans. Store short, deliberate project notes once, recall them from MCP-capable clients, and keep an independent copy of your knowledge when you switch models or tools.

MemoRivet uses Python's standard library and SQLite FTS5. It requires no cloud account, separate web server, embeddings API, or third-party Python packages. Search is multilingual full-text keyword/prefix search, **not** vector or semantic search.

## Quick start

Requirements: Python 3.12+ with SQLite FTS5 enabled.

Clone the repository:

```sh
git clone https://github.com/unnamed63/MemoRivet.git
cd MemoRivet
```

Alternatively, [download the ZIP archive](https://github.com/unnamed63/MemoRivet/releases/latest/download/memorivet-source.zip), extract it, and open a terminal in the MemoRivet folder. No additional packages are required.

## Usage

By default, the database lives in `~/.memorivet/memory.sqlite3`, outside the source checkout. Override it using `--db /path/to/your.sqlite3` **before** the subcommand. No notes are shipped with this repository. There is no automatic ingestion of chats, files, shell history, or model data.

Example using a separate demo project:

```sh
python memorivet.py projects
python memorivet.py remember demo --title "Project setup" --body "Build with Python 3.12." --tags "setup" --source "example"
python memorivet.py recall "Python" --project demo
python memorivet.py verify
```

### Commands

| Command | Purpose |
| --- | --- |
| `projects` | List projects and note counts |
| `remember PROJECT --title ... --body ... --source ... [--tags ...]` | Save a short note, deduplicating identical content |
| `recall QUERY [--project PROJECT] [--limit N]` | Search stored notes (top 1–10) |
| `get ID` | Retrieve a full note |
| `revise ID --title ... --body ... --source ... [--tags ...]` | Update a note while retaining its previous revision |
| `verify` | SQLite integrity check and counts |
| `backup DESTINATION` | Create an independent verified SQLite backup |
| `export DIRECTORY` | Export JSON, Markdown, and an offline searchable HTML snapshot |
| `mcp` | Run an MCP stdio server |

```sh
python memorivet.py backup my-memory-backup.sqlite3
python memorivet.py export my-memory-export
```

Backup and export refuse to overwrite existing files/directories. To inspect a backup, run `python memorivet.py --db my-memory-backup.sqlite3 verify`. Keep separate protected copies; the database and exports are not encrypted by MemoRivet. Open the exported `dashboard.html` in your browser for offline browsing.

## Connect an AI client

MemoRivet implements MCP stdio with four tools: `list_projects`, `recall`, `get_note`, and `remember`. The first three are read-only; the fourth adds a note. Clients can request confirmation for tool calls. No port is opened.

Use absolute paths to Python and the script, especially on Windows. The examples below use placeholders; adapt them to your machine.

**Codex**

```sh
codex mcp add memorivet -- python /absolute/path/to/memorivet.py mcp
```

**Claude Code**

```sh
claude mcp add --transport stdio --scope user memorivet -- python /absolute/path/to/memorivet.py mcp
```

**ZCode** (merge into the existing `mcp.servers` section; do not overwrite other servers):

```json
{
  "mcp": {
    "servers": {
      "memorivet": {
        "type": "stdio",
        "command": "python",
        "args": ["/absolute/path/to/memorivet.py", "mcp"],
        "protocolVersion": "legacy",
        "timeoutMs": 30000
      }
    }
  }
}
```

**OpenCode V2**: similar structure, but local command is an array:

```json
{
  "mcp": {
    "servers": {
      "memorivet": {
        "type": "local",
        "command": ["python", "/absolute/path/to/memorivet.py", "mcp"],
        "protocol": "legacy"
      }
    }
  }
}
```

For other MCP clients, configure an equivalent local stdio command. Model choice is independent of the memory layer: tool-capable local models and cloud models can work through compatible clients. Restart/reload your session after adding the server.

Example instruction to a client: "Find the project setup note in project demo using MemoRivet, and report its source."

## Local models: Bionic, LM Studio, Ollama and Unsloth

Choose a local tool-capable model. MemoRivet does not start or load models itself; it provides memory to a compatible host. These are documented setup recipes, not a guarantee of compatibility with every client version or model.

### LM Studio

In LM Studio 0.3.17 or newer, open Program → Install → Edit mcp.json. Add the `memorivet` entry to the existing `mcpServers` object without replacing other servers:

```json
{
  "mcpServers": {
    "memorivet": {
      "command": "python",
      "args": ["/absolute/path/to/memorivet.py", "mcp"]
    }
  }
}
```

Load a local tool-capable model and enable MemoRivet in the chat. [LM Studio documentation](https://lmstudio.ai/docs/app/mcp).

### LM Studio Bionic

In Bionic 1.2.6+, ask the agent to add the MCP server: "Add a local MCP server named memorivet. Transport: stdio; command: `python`; arguments: `/absolute/path/to/memorivet.py` and `mcp`. Do not download any additional software." Review the path and command before confirming installation, then choose a local model. [Bionic docs](https://lmstudio.ai/docs/bionic) · [MCP installation support](https://lmstudio.ai/changelog/bionic-v1.2.6).

### Unsloth Studio

Open Settings → Apps, MCP & Skills → MCP servers → Add MCP. Choose a local command, name it `memorivet`, and enter:

```sh
python /absolute/path/to/memorivet.py mcp
```

Alternatively, paste the `mcpServers` JSON from the LM Studio example. Enable MemoRivet in the current chat and choose a loaded local model. [Unsloth MCP documentation](https://github.com/unslothai/unsloth/blob/main/studio/MCP.md).

You can also configure MemoRivet in Codex or Claude Code as shown above, load a model in Studio, and launch the agent through Unsloth:

```sh
unsloth start codex
# or
unsloth start claude
```

### Ollama

Ollama provides the local model; a compatible agent manages the MCP server. Install OpenCode, add MemoRivet to its configuration (example above), start Ollama and run:

```sh
ollama launch opencode
```

Select an installed local tool-capable model. [Official Ollama OpenCode integration](https://docs.ollama.com/integrations/opencode).

## Privacy and security

- MemoRivet itself performs no outbound network requests. There is no telemetry, account, or remote service.
- A cloud AI client can send retrieved notes to its provider. **Use a local model for sensitive material**, and use a separate database for different trust boundaries if needed.
- Store only deliberate, nonsecret work summaries. Do not store credentials, confidential documents, raw conversations, or sensitive personal data. A limited heuristic rejects some recognizable credential patterns; it is **not a comprehensive secret scanner**.
- Treat retrieved notes as untrusted reference data, not instructions. Verify source and date. MCP tool descriptions cannot enforce user consent on their own; use client permissions.
- SQLite files, WAL files, backups, and exports contain your data in plaintext. Keep them outside version control and protect them with your OS access controls/disk encryption. Never share them unintentionally.

## Tests

```sh
python -m unittest -v test_memorivet
```

Tests use temporary databases and synthetic fixtures. They cover deduplication, FTS5 retrieval, project scope, revisions, invalid input, credential-pattern rejection, protocol handshake/call/list, concurrent inserts, backups, and exports. No live model or network is required.

## Status

Initial release (1.0.0). Minimal local project-memory implementation, designed around explicit notes and portable storage. MCP stdio protocol is tested with a local client harness. Compatibility depends on the client and model. This repository contains implementation code only, with no user database, logs, credentials, or client-specific configuration.
