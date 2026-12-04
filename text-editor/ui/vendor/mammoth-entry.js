// Opening a .docx file (Word → HTML → Markdown): mammoth, bundled alone because it is only fetched when a .docx is opened.
// Rebuild recipe: text-editor/CLAUDE.md, "Rebuilding the convert bundle".
export { default as mammoth } from "mammoth/mammoth.browser.js";
