<!-- Repo-wide map: ../KNOWLEDGE_MAP.md · Rules: ./CLAUDE.md -->

## Tool: Slide Viewer — mounted at `/tools/slide-viewer/`

| If you need to change... | Go to |
|---|---|
| The page (layout, behaviour) | `ui/index.html` |
| An endpoint, request/response shape | `server.py` |
| How the tool is listed / mounted (title, icon, runtime, order, secrets) | `manifest.yaml` |
| Its image / packages | `../Dockerfile` (`COPY slide-viewer/…`), `../requirements/latex.txt`; LibreOffice and fonts: Dockerfile stage `office` |
| Accepted file types, size / time / slide limits | `server.py` constants at the top |
| What the converters may see (user, environment, macros) | `server.py` `run`, `PROFILE` |
| Its tests | `../tests/unit/test_slide_viewer.py`, `../tests/smoke/test_slide_viewer.py`, the `API_CHECKS` line in `../tests/smoke/test_api.py` |
