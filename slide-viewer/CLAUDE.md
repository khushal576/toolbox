# Slide Viewer (`slide-viewer/`, package `slide_viewer`) — tool-local notes

<!-- O3-pointer -->
> **Start here:** repo rules `../CLAUDE.md` (hard rules + task→file table) · where things live in this tool: `./KNOWLEDGE_MAP.md` · what was done last / what is left: `../docs/roadmap/ROADMAP.md` Handoff log. Do not change anything outside this tool's folder unless the task says so.

Built 2026-12-19 on the owner's explicit request (Toolbox was otherwise frozen): no program on the Linux machine could open PowerPoint files.

## What it is
Open .ppt / .pptx / .pps / .ppsx / .odp: page through the slides, full-screen slideshow, read or download as PDF. It is a viewer only: no editing, no
animations or videos, and nothing is saved on the server.

## How it works
- `POST convert?name=<file name>` with the raw file as the body → JSON `{pdf, slides[], limited}` (base64). LibreOffice makes the PDF, `pdftoppm` one JPEG per
  slide. One answer carries everything, so no request depends on an earlier one. Errors: `{error}` in plain words.
- The page (`ui/index.html`) keeps the result as blob URLs; a reload forgets the file.

## Rules and gotchas
- Runtime `latex` (on-demand, sleeps when idle), because LibreOffice is big. It comes from the Dockerfile stage `office`, a layer AFTER the TeX one.
- `rt-latex` limits in `docker-compose.yml` must equal the sum of `latex-pdf` + `slide-viewer` in the manifests (a unit test checks).
- **Keep the sandboxing in `run()`:** converters run as `nobody` with an empty environment (the container's own holds the DB URL and the Vault key), macros and
  outside links are off (`PROFILE`). Slide files can come from strangers.
- `soffice` exits 0 even when it fails: success = the PDF exists.
- A password-protected .pptx starts with the old `.ppt` signature; `check_file` explains this to the user.
- Fonts missing from the image are replaced, so text can look slightly different. Calibri → Carlito, Cambria → Caladea.

## Tests
`tests/unit/test_slide_viewer.py` (fakes), `tests/smoke/test_slide_viewer.py` (live).
