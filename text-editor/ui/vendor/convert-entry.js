// The Convert window's libraries (loaded only on the first Convert click) — see ../../CLAUDE.md "Rebuilding the convert bundle".
// CSV: papaparse · JSON: lossless-json (big numbers and 1.10 stay exactly as written) · XML: fast-xml-parser · YAML: yaml (eemeli).
// Documents: marked (Markdown → HTML) · turndown + @joplin/turndown-plugin-gfm (HTML → Markdown, tables / strikethrough).
export { default as Papa } from "papaparse";
export { parse as ljParse, stringify as ljStringify, LosslessNumber, isLosslessNumber } from "lossless-json";
export { XMLParser, XMLBuilder, XMLValidator } from "fast-xml-parser";
export { parseAllDocuments as yamlParseAll, stringify as yamlStringify } from "yaml";
export { marked } from "marked";
export { default as TurndownService } from "turndown";
export { gfm as turndownGfm } from "@joplin/turndown-plugin-gfm";
