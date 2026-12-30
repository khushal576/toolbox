"""
core/file_source.py

Turns a file path into a DuckDB-readable source expression. Extracted out
of duck-lab/engine.py (which had this logic three times, once per format)
and orchestrator/connectors/file.py (which had its own copy) — both now
call build_read_expr() instead of re-deriving the extension-to-DuckDB-
function mapping and the quoting.
"""

from __future__ import annotations


def _quote_literal(s: str) -> str:
    # DuckDB DDL/table functions take the path as a SQL string literal —
    # can't use a prepared-statement parameter here ("Binder Error:
    # Unexpected prepared parameter" on a CREATE VIEW/plain SELECT taking
    # a function call argument), so it's inlined, escaped the same way
    # DuckDB's own string-literal syntax escapes a single quote.
    return "'" + s.replace("'", "''") + "'"


def detect_format(path_or_filename: str) -> str:
    """Return "csv" | "json" | "parquet" from a file's extension.
    Raises ValueError for an unsupported extension. Does not handle xml —
    that's a separate parse-then-register operation, not a lazy DuckDB
    read (see duck-lab/engine.py's load_xml)."""
    ext = path_or_filename.rsplit(".", 1)[-1].lower() if "." in path_or_filename else ""
    if ext in ("csv", "tsv"):
        return "csv"
    if ext == "json":
        return "json"
    if ext == "parquet":
        return "parquet"
    raise ValueError(f"Unsupported file type '.{ext}' — use .csv, .json, or .parquet")


_READERS = {
    "csv": "read_csv_auto",
    "json": "read_json_auto",
    "parquet": "read_parquet",
}


# ---- one big JSON object -----------------------------------------------------------------------------------------
# DuckDB refuses a single JSON object over 16 MB (`maximum_object_size`), e.g. a DataDiff export {"records": [...]}.
# It also sizes its read buffers from that number (2x per thread), so a high value for EVERY file makes ordinary big
# files (arrays of rows, JSON lines) run out of memory. Hence: raised only for a file that IS one big object.

DUCKDB_JSON_OBJECT_BYTES = 16 * 1024 * 1024    # DuckDB's own default
MAX_JSON_OBJECT_BYTES = 100 * 1024 * 1024      # the largest single object Toolbox loads
BIG_JSON_MEMORY = "2GB"                        # parsing one 100 MB object needs ~1 GB


def _json_object_bytes(path: str) -> int:
    """Size of the file's one JSON object if it is over DuckDB's default (capped at MAX_JSON_OBJECT_BYTES), else 0."""
    import gzip
    import json
    import os

    packed = path.lower().endswith(".gz")
    try:
        size = os.path.getsize(path)
        if not packed and size <= DUCKDB_JSON_OBJECT_BYTES:
            return 0
        with (gzip.open if packed else open)(path, "rb") as f:
            first = f.readline(DUCKDB_JSON_OBJECT_BYTES + 1)
            start = first.strip(b"\xef\xbb\xbf \t\r\n")
            if start and not start.startswith(b"{"):
                return 0                        # an array of rows: each row is its own small object
            if start and len(first) <= DUCKDB_JSON_OBJECT_BYTES:
                try:
                    json.loads(first.decode("utf-8-sig"))
                    return 0                    # JSON lines: one small object per line
                except ValueError:
                    pass                        # a pretty-printed object: goes on over many lines
            if packed:
                size = len(first)
                while size <= MAX_JSON_OBJECT_BYTES and (chunk := f.read(1 << 20)):
                    size += len(chunk)
    except (OSError, EOFError):
        return 0                                # DuckDB reports the unreadable file itself
    return min(size + 1, MAX_JSON_OBJECT_BYTES) if size > DUCKDB_JSON_OBJECT_BYTES else 0


def big_json_object(paths: list[str]) -> int:
    """`maximum_object_size` these local JSON files need, 0 = DuckDB's default is enough. Globs are fine; s3:// and
    links are not looked at."""
    import glob
    import os

    files: list[str] = []
    for p in map(str, paths):
        if "://" not in p:
            files += glob.glob(p, recursive=True) if any(c in p for c in "*?[") and not os.path.exists(p) else [p]
    return max((_json_object_bytes(f) for f in files), default=0)


def allow_big_json(con, paths: list[str], fmt: str) -> None:
    """Call after `SET memory_limit` on a connection with a small limit: raises it when a big JSON object is read."""
    if fmt == "json" and big_json_object(paths):
        con.execute(f"SET memory_limit = '{BIG_JSON_MEMORY}'")


def _json_opts(paths: list[str]) -> str:
    size = big_json_object(paths)
    return f", maximum_object_size={size}" if size else ""


def build_read_expr(path: str) -> str:
    """Return the DuckDB table-function expression to read *path* —
    e.g. read_csv_auto('/data/x.csv'). Raises ValueError for an
    unsupported extension."""
    fmt = detect_format(path)
    return f"{_READERS[fmt]}({_quote_literal(path)}{_json_opts([path]) if fmt == 'json' else ''})"


# ---- many files at once (roadmap L2: loading into Vault Data) ---------------------------------------------------

# extension (after stripping .gz) → format; xml/xlsx are converted first (not lazy DuckDB reads)
_EXT_FORMAT = {"csv": "csv", "tsv": "csv", "txt": "csv", "json": "json", "jsonl": "json", "ndjson": "json",
               "parquet": "parquet", "pq": "parquet", "xml": "xml", "xlsx": "excel", "xlsm": "excel"}
FORMATS = ("csv", "json", "parquet", "xml", "excel")


def detect_any(path: str) -> str:
    """Format of one file: by extension (".csv.gz" counts as csv), else by sniffing its first bytes.
    Returns one of FORMATS; raises ValueError if it can't tell."""
    import gzip

    name = path.lower()
    if name.endswith(".gz"):
        name = name[:-3]
    ext = name.rsplit(".", 1)[-1] if "." in name.rsplit("/", 1)[-1] else ""
    if ext in _EXT_FORMAT:
        return _EXT_FORMAT[ext]
    opener = gzip.open if path.lower().endswith(".gz") else open
    with opener(path, "rb") as f:
        head = f.read(4096)
    if head.startswith(b"PAR1"):
        return "parquet"
    if head.startswith(b"PK\x03\x04"):
        return "excel"
    text = head.lstrip(b"\xef\xbb\xbf \t\r\n")
    if text.startswith((b"{", b"[")):
        return "json"
    if text.startswith(b"<"):
        return "xml"
    if b"," in head or b"\t" in head or b";" in head or b"|" in head:
        return "csv"
    raise ValueError(f"Can't tell what kind of file '{path}' is — give it an extension (.csv, .json, .parquet…)")


def build_multi_read_expr(paths: list[str], fmt: str, *, header: bool | None = None, delimiter: str | None = None,
                          with_filename: bool = False, varchar_columns: list[str] | None = None) -> str:
    """One DuckDB expression reading ALL `paths` (same format) as one table: columns matched by name across files
    (`union_by_name`), compression detected from the name (.gz), optional `filename` column for "which file did
    this row come from". `varchar_columns` (csv only): read these columns as raw text instead of sniffing a type — so
    "00123" stays "00123" and a date can be parsed with an explicit format. csv/json/parquet only (xml/excel are
    converted to Parquet first)."""
    files = "[" + ", ".join(_quote_literal(p) for p in paths) + "]"
    extra = ", filename=true" if with_filename else ""
    if fmt == "csv":
        opts = ""
        if header is not None:
            opts += f", header={'true' if header else 'false'}"
        if delimiter:
            opts += f", delim={_quote_literal(delimiter)}"
        if varchar_columns:
            opts += ", types={" + ", ".join(f"{_quote_literal(c)}: 'VARCHAR'" for c in varchar_columns) + "}"
        return f"read_csv({files}, auto_detect=true, union_by_name=true{opts}{extra})"
    if fmt == "json":
        return f"read_json_auto({files}, union_by_name=true{_json_opts(paths)}{extra})"
    if fmt == "parquet":
        return f"read_parquet({files}, union_by_name=true{extra})"
    raise ValueError(f"{fmt} files are converted before reading")
