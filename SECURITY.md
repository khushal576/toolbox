# Security

Toolbox is built for **one person on their own computer**. Please read this before you run it anywhere else.

## Safe by default
- **No login.** Anyone who can open the page can use every tool, the Vault and the saved connections.
  So the web port is bound to `127.0.0.1` (this computer only). Do **not** set `TOOLBOX_BIND=0.0.0.0`, port-forward it,
  or put it on a server unless you add your own login in front of it (for example a reverse proxy with authentication or a VPN).
- **Secrets are encrypted** in the Vault with `TOOLBOX_VAULT_KEY` from `.env`. `start.sh` / `start.bat` create that key once.
  Back up `.env`: lose the key and the saved secrets cannot be read. Never commit `.env` (it is git-ignored).
- **Postgres** is published on `127.0.0.1:5433` only; Redis and the object store are not published at all.
- **Docker access** of the gateway goes through a filtering proxy that only allows starting/stopping Toolbox's own containers.
- The **Notebook** runtime runs your Python code but gets no database, storage or Vault credentials.
- **Add-on Python plugins** (`plugins/`, `TOOLBOX_EXTRA_PLUGIN_DIRS`) are refused unless you set `TOOLBOX_TRUSTED_PLUGINS=1`:
  they run with full access. Only enable code you wrote or fully trust.
- The **AI integration** (MCP server, "Ask Claude") is read-only by default; changes need a time-limited grant with your PIN (AI Access tool).

## Reporting a vulnerability
Please do not open a public issue. Use GitHub's **"Report a vulnerability"** (Security tab → Advisories) on this repository,
with steps to reproduce. This is a spare-time project, provided **as is** without warranty (see LICENSE), so there is no fixed response time.
