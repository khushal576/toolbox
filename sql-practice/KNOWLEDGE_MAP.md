<!-- Repo-wide map: ../KNOWLEDGE_MAP.md · Rules: ./CLAUDE.md -->

## Tool: SQL Practice — mounted at `/tools/sql-practice/`

| If you need to change... | Go to |
|---|---|
| The page (layout, behaviour) | `ui/index.html` |
| An endpoint, request/response shape | `server.py` |
| How the tool is listed / mounted (title, icon, runtime, order, secrets) | `manifest.yaml` |
| How it gets into Toolbox / packages | `../Dockerfile` (COPY lines + `sql_practice/__init__.py`); content mount `/practice` in `../docker-compose.yml` (`rt-data`); packages from `requirements/data.txt` |
| The revisit queue / weak topics (rules, endpoints `/revisits` `/weak-topics`, 🔁 + 📉 UI) | `provision.py` (`revisit_*`, `revisits`, `weak_topics`), `CLAUDE.md` "Revisit queue", `../tests/unit/test_sql_practice_revisit.py` |
| Its smoke tests | `../tests/smoke/test_sql_practice.py` |
| The practice database: role/DB creation, dataset loading, safe query running, question files, validator | `provision.py` |
| A dataset or a question (content, not code) | the `practice/{datasets,questions}/` folder of https://github.com/khushal576/learn-sql (`TOOLBOX_PRACTICE_DIR`) — then `GET /tools/sql-practice/validate` |
| Why learner SQL cannot touch Toolbox's own data | `CLAUDE.md` "Decisions" · `provision.py` header |
| The Vault entry "Practice database (built-in)" | `provision.py` `_ensure_vault_connection` (runs on Set up; scope in `manifest.yaml` `vault:`) |
