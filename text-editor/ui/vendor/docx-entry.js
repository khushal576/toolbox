// Convert → Word (.docx): the docx library, bundled alone because it is only fetched when someone picks DOCX.
// Rebuild recipe: text-editor/CLAUDE.md, "Rebuilding the convert bundle".
export {
  Document, Packer, Paragraph, TextRun, ExternalHyperlink, Table, TableRow, TableCell, WidthType, BorderStyle, ShadingType,
  LevelFormat, AlignmentType, PageOrientation, HeadingLevel,
} from "docx";
