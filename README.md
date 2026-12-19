# Toolbox

**Many small developer and data tools in one local web page.** Compare data, explore and copy Postgres databases,
edit messy text, keep secrets, run notebooks, talk to servers over SSH, and more. Everything runs on your own
computer with Docker: nothing is sent to anyone.

> **Safety first:** Toolbox has **no login** and is meant for **one person on their own computer**. It listens on
> `127.0.0.1` only. Do not expose it to a network without adding your own authentication. See [SECURITY.md](SECURITY.md).

---

## Quick start

**You need:** [Docker](https://docs.docker.com/get-docker/) with Compose (Docker Desktop on Windows/macOS, Docker Engine + the
Compose plugin on Linux), an internet connection for the first build, and about **12 GB** of free disk space (images ~5 GB, build cache ~4.5 GB, packages ~170 MB).

```bash
git clone https://github.com/khushal576/toolbox.git
cd toolbox
./start.sh          # Linux / macOS
start.bat           # Windows (double-click it, or run it in a terminal)
```

Then open **http://localhost:8000**. The first run takes a while (it downloads and builds everything: about 20 minutes on a home connection);
later runs take seconds.

What the start script does, step by step (it is safe to run again at any time):
1. Checks that Docker is installed and running.
2. Creates **`.env`** the first time only: a new **Vault key** (encrypts your saved secrets) and random passwords for the
   internal database and file store. An existing `.env` is never changed. **Back this file up.** Without it, saved secrets can't be read.
3. Creates the folders the containers use (`toolbox-data/` is where you drop files for Toolbox to read).
4. Downloads the Python packages into `wheelhouse/` (again only when `requirements.txt` changes), so the image build
   works offline afterwards.
5. Builds the images, starts everything and waits until the page answers.

| Command | What it does |
|---|---|
| `./start.sh` / `start.bat` | Set up what's missing, then build and start (also: update after `git pull`) |
| `./start.sh stop` | Stop Toolbox. Your data stays (Docker volumes) |
| `./start.sh status` | Show the containers |
| `./start.sh logs` | Follow the gateway log |
| `./start.sh wheels` | Download the Python packages again |

`start.bat` takes the same words (`start.bat stop`, …).

---

## The tools

Each tool opens in a tab of the workspace. Switch tools on or off under **Settings**. Tools that need a database or a
server use connections saved once in the **Vault**, so you never retype credentials.

### Data and databases
| | Tool | In short |
|---|---|---|
| 🔍 | **DataDiff Pro** | Deep compare of JSON, XML and CSV (also against each other): nested objects, list keys, "equivalent" rules, filters |
| 🗄️ | **SQL Studio** | Write, format and run Postgres SQL; 125+ templates, psql-style `\d` commands, optional SSH tunnel |
| 🗺️ | **Schema Map** | See a Postgres database's tables and foreign keys as an explorable graph; made for big, undocumented schemas |
| 🦆 | **Duck Lab** | Load CSV / JSON / Parquet / XML files and join them with SQL (DuckDB), with autocomplete and paged results |
| 🐼 | **DataFrame Studio** | Click-driven pandas: load, transform step by step or with Python, export a file or a standalone script |
| 🧮 | **Mini Sheet** | A small spreadsheet: open a table, paste from Excel or load CSV/XLSX, edit with formulas, save back |
| 📓 | **Notebook** | Colab-style Python notebooks with workspaces, file upload, per-workspace packages and downloads |
| 🔄 | **Data Syncer** | Copy or upsert whole tables between databases in resumable chunks; stop and continue any time |
| 🧬 | **Schema Copy** | Copy a Postgres database's full structure (no rows) into a new empty database, with a verification report |
| 💾 | **Data Dumper** | Make downloadable Postgres dumps and restore all or part of one (schemas, tables, single objects) in one transaction |
| 🏋️ | **SQL Practice** | Interview-style SQL questions with a Check button against the reference answer, mock interviews, a revisit queue. Questions come from [learn-sql](https://github.com/khushal576/learn-sql) ([setup](docs/runbook.md)) |

### Text, files and documents
| | Tool | In short |
|---|---|---|
| 📝 | **Text Editor** | Notepad++-style editor for big messy text: regex, multi-cursor, validate/format JSON/XML/SQL/Python, mask sensitive data, convert formats, compare |
| 🔐 | **Encode/Decode** | Base64, URL, Hex, HTML entities, Gzip, AES, RSA, JWT and hashes, all in the browser |
| 📄 | **LaTeX to PDF** | Paste LaTeX (a CV, for example), compile it offline, preview and download the PDF |
| 📽️ | **Slide Viewer** | Open PowerPoint files (.ppt, .pptx, .odp) offline: read the slides, run a full-screen slideshow, download as PDF |
| 📥 | **Drop Rooms** | Private rooms with a key: drop text and files, every device in the room sees them; they auto-delete |

### Network and servers
| | Tool | In short |
|---|---|---|
| 🔐 | **SSH & SFTP** | Live terminal, browse, upload, download and run commands on saved servers; pinned host keys, resumable uploads |
| ⌨️ | **cURL Builder** | Build curl commands from a form for bash, cmd.exe or PowerShell |
| 🌐 | **DNS Lookup** | Live DNS records for a domain (14 types) with plain-language explanations |
| 🧮 | **Subnet Calculator** | IPv4 subnetting with a bit-by-bit view and a worked explanation |

### Secrets, access and everyday work
| | Tool | In short |
|---|---|---|
| 🔒 | **Vault** | Encrypted store for connections and secrets used by every tool; also holds **Vault Data** (your own tables, loaded from files) |
| 🔑 | **Key Store** | Generate strong passwords and keep keys, URLs and connection strings in one searchable place |
| 🤖 | **AI Access** | Control what an AI assistant may do with Toolbox: stop it instantly, allow changes for a limited time with your PIN, see everything it did |
| 📋 | **SharePoint Lists** | Browse and edit SharePoint lists from many sites; every change is reviewed and approved first, and it never deletes |
| 📝 | **Work Notes** | Daily work log: dated bullets, time spent, tags, to-dos that carry over, weekly summaries |

---

## Optional extras
- **Use it from Claude (AI):** a read-only MCP server lets Claude list tables, preview, query and compare through your saved
  connections, without ever seeing a password. There is also an "Ask Claude" panel inside every tool. Setup:
  [docs/runbook.md](docs/runbook.md) → "Connect Claude to Toolbox" and "Set up the AI helper".
- **Your own tools:** drop a static page or a link into `plugins/` (no rebuild), or add a Python tool. See
  [plugins/README.md](plugins/README.md) and [docs/architecture/adding-a-tool.md](docs/architecture/adding-a-tool.md).
- **Company proxy with TLS inspection** (Zscaler and similar): put its root certificate in `certs/` ([certs/README.md](certs/README.md)).
- **Better name masking in the Text Editor:** `scripts/get-ner-model.sh` downloads a small AI name model.

## Day-to-day
- **Update:** `git pull`, then `./start.sh` (or `start.bat`).
- **Backup / restore:** `scripts/backup.sh` and `scripts/restore.sh` (Linux/macOS). The archive includes `.env` with the Vault key,
  so keep it private. Details: [docs/runbook.md](docs/runbook.md).
- **Settings** (port, data folder, memory and scaling, AI limits): `.env`, listed in [docs/runbook.md](docs/runbook.md) →
  "Settings you can change". After a change: `./start.sh`.
- **Remove everything:** `docker compose down -v` deletes the containers **and all saved data** (Vault, notes, files).
  Use `./start.sh stop` if you only want to stop.

## How it is built (for contributors)
One **gateway** container serves the workspace page and forwards each tool to a **runtime** container that matches its
needs (`light`, `data`, `pgtools`, `ssh`, `latex`, `notebook`, a DataDiff pool). Heavy runtimes start on first use and
sleep when idle. State lives in Postgres, Redis and an S3-compatible store (SeaweedFS); long jobs run in a worker pool.
Every tool is a folder with a `manifest.yaml`, found automatically.

Start with [CLAUDE.md](CLAUDE.md) (rules and an index), then [docs/architecture/](docs/architecture/) and the
`CLAUDE.md` / `KNOWLEDGE_MAP.md` inside each tool. Tests: `tests/unit` (no server) and `tests/smoke` (against a running stack).

## License
[Apache License 2.0](LICENSE). Bundled third-party libraries keep their own licenses, see [NOTICE](NOTICE).
Provided **as is**, without warranty.
