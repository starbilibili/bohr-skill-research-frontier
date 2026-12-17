"""Shared, dependency-free I/O, parsers, anchors and output-contract helpers."""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

BASES = ("canonical", "preprint", "online_first", "print_issue")
DIMENSIONS = ("method", "evidence", "stage_fit", "influence")
GAP_TYPES = ("recurring_question", "method_failure", "unresolved_conflict", "coverage_boundary")
ANCHOR = re.compile(r"\[S\d{2,}:P\d{2,}\]")
FORMATS = {".txt", ".md", ".pdf", ".json", ".jsonl", ".csv", ".tsv", ".bib", ".ris",
           ".xml", ".html", ".htm", ".yaml", ".yml"}
YEAR = r"(?:18\d{2}|19\d{2}|20\d{2}|2100)"
YEAR_LABELS = {
    "preprint": r"preprint(?:[ _-](?:year|date))?|arxiv[ _-]year|预印本(?:年|日期)?",
    "online_first": r"online[ _-]first(?:[ _-](?:year|date))?|online[ _-](?:year|date)|在线发表(?:年|日期)?|网络首发",
    "print_issue": r"print[ _-]issue(?:[ _-](?:year|date))?|issue[ _-](?:year|date)|print[ _-](?:year|date)|见刊(?:年|日期)?|卷期年",
    "canonical": r"(?:publication[ _-])?(?:year|date)|出版年|发表年|年份",
}
FIELDS = {
    "title": r"title|标题|题名",
    "domain": r"domain|field|research[ _-]field|领域",
    "category": r"category|classification|类别|分类",
    "doi": r"doi",
}
RECORD_KEYS = {"records", "papers", "publications", "literature", "references", "documents",
               "sources", "materials", "citations", "bibliography", "items", "entries", "works",
               "studies", "articles", "files", "attachments", "corpus", "seed_papers", "candidate_papers",
               "source_records", "inline_records", "material_files", "literature_records", "source_materials"}
CONTRACT_KEYS = {"output_contract", "output_schema", "result_schema"}
BODY_KEYS = {"text", "full_text", "content", "abstract", "excerpt", "body", "paragraphs", "evidence"}


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", str(value)).casefold().split())


PLACEHOLDER = re.compile(r"(?i)\bTODO\b|\bTBD\b|placeholder|待填")


def placeholder_paths(value, path="$"):
    """Locate unfilled skeleton text so no placeholder can reach a complete result."""
    if isinstance(value, str):
        if PLACEHOLDER.search(value):
            yield path
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from placeholder_paths(item, pointer(path, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from placeholder_paths(item, pointer(path, index))


def payload_list(payload, key):
    value = payload.get(key)
    return [] if value is None else value


def payload_dict(payload, key):
    value = payload.get(key)
    return {} if value is None else value


def mapped_status(status, spec):
    aliases = {
        "complete": ("complete", "completed", "success", "ok", "done", "passed", "succeeded", "finished", "成功", "完成"),
        "partial": ("partial", "incomplete", "partial_success", "partially_complete", "limited", "部分完成"),
    }
    if not isinstance(spec, dict):
        return status
    allowed = spec.get("enum", [spec.get("const", status)])
    return next((v for name in aliases[status] for v in allowed
                 if isinstance(v, str) and v.casefold() == name), status)


PUNCTUATION = str.maketrans({**dict.fromkeys("‐‑‒–—―−﹣－", "-"),
                             **dict.fromkeys("‘’‚‛", "'"), **dict.fromkeys("“”„‟", '"')})


def quote_in_text(quote, text):
    """Allow typographical variants without erasing numbers, signs or word boundaries."""
    def forms(value):
        folded = normalized(value).translate(PUNCTUATION)
        return (re.sub(r"(?<=\w)-\s+(?=\w)", join, folded) for join in ("", "-"))
    haystacks = tuple(forms(text))
    return any(q and q in passage for q in forms(quote) for passage in haystacks)


def clean_text(value):
    return "".join(char if char in "\t\n\r\f" or not unicodedata.category(char).startswith("C")
                   else "\ufffd" for char in value)


def decode_bytes(data):
    codecs = ("utf-8-sig", "gb18030", "cp1252")
    if data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        codecs = ("utf-32",) + codecs
    elif data.startswith((b"\xff\xfe", b"\xfe\xff")):
        codecs = ("utf-16",) + codecs
    elif b"\x00" in data:
        return clean_text(data.decode("utf-8", errors="replace")), "damaged", "embedded null bytes"
    for codec in codecs:
        try:
            value = data.decode(codec)
        except UnicodeError:
            continue
        if codec == "cp1252":
            return clean_text(value), codec, "low-confidence encoding"
        cleaned = clean_text(value)
        return cleaned, codec, "invalid control characters" if cleaned != value else ""
    return clean_text(data.decode("utf-8", errors="replace")), "utf-8-replacement", "damaged encoding"


def read_text(path):
    return decode_bytes(Path(path).read_bytes())


def read_json(path):
    text, _, _ = read_text(path)
    return json.loads(text, parse_constant=invalid_constant)


def invalid_constant(value):
    raise ValueError("Invalid JSON constant " + value)


def atomic_write(path, writer):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent,
                                     prefix="." + path.name + ".", delete=False) as handle:
        temp = Path(handle.name)
        try:
            writer(handle)
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def write_json(path, value):
    atomic_write(path, lambda handle: handle.write(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"))


def write_text(path, value):
    atomic_write(path, lambda handle: handle.write(value))


def write_csv(path, columns, rows):
    def save(handle):
        writer = csv.DictWriter(handle, columns, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows({key: csv_cell(value) for key, value in row.items()} for row in rows)
    atomic_write(path, save)


def csv_cell(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def digest_bytes(value):
    return hashlib.sha256(value).hexdigest()


def file_hash(path):
    try:
        return digest_bytes(Path(path).read_bytes())
    except OSError:
        return None


def parser(description, include_input=False, include_output=False):
    cli = argparse.ArgumentParser(description=description)
    if include_input:
        cli.add_argument("--input-dir", type=Path, default=Path("/input"))
    cli.add_argument("--work-dir", type=Path, default=Path("/app/work"))
    if include_output:
        cli.add_argument("--output-dir", type=Path, default=Path("/app/output"))
    return cli


def paragraph_parts(text):
    return [part.strip() for part in re.split(r"\n[ \t]*\n+|\f", text.replace("\r\n", "\n"))
            if part.strip()]


def record_rows(value, location="$"):
    """Yield rows from bibliography arrays and nested, explicitly named collections."""
    if isinstance(value, list):
        for index, item in enumerate(value):
            yield from record_rows(item, f"{location}/{index}")
    elif isinstance(value, str):
        is_filename = "\n" not in value and Path(value).suffix.lower() in FORMATS
        yield location, {"path" if is_filename else "text": value}
    elif isinstance(value, dict):
        if any(str(key).lower() in BODY_KEYS | {"title", "doi", "record_id", "year", "path",
                                                "file", "filename", "file_path", "source_path", "file_name", "relative_path", "material_path", "citation"} for key in value):
            yield location, value
        else:
            for key, item in sorted(value.items()):
                if key.lower() in RECORD_KEYS:
                    if isinstance(item, dict) and any(k.lower() in RECORD_KEYS for k in item):
                        yield from record_rows(item, pointer(location, key))
                    elif isinstance(item, dict):
                        for row_key, row in sorted(item.items()):
                            if isinstance(row, dict):
                                yield from record_rows({"record_id": row_key, **row},
                                                       pointer(location, key, row_key))
                    else:
                        yield from record_rows(item, pointer(location, key))


def pointer(location, *parts):
    for part in parts:
        location += "/" + str(part).replace("~", "~0").replace("/", "~1")
    return location


def inline_records(case):
    def visit(node, location):
        if isinstance(node, dict):
            for key, value in sorted(node.items()):
                if key in CONTRACT_KEYS or key == "_example_notice":
                    continue
                child = pointer(location, key)
                if key.lower() in RECORD_KEYS and isinstance(value, (list, dict)):
                    yield from record_rows({key: value}, location)
                elif isinstance(value, (dict, list)):
                    yield from visit(value, child)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                yield from visit(value, pointer(location, index))
    yield from visit(case, "$")


def values_text(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from values_text(item)
    elif isinstance(value, dict):
        for key in sorted(value):
            yield from values_text(value[key])


def row_text(row, inline=False):
    # Inline descriptors are claims until source text corroborates them.
    lines = []
    for key, value in row.items():
        if value is None:
            continue
        if key.lower() in BODY_KEYS:
            lines.extend(values_text(value))
        elif not inline and isinstance(value, (str, int, float)):
            lines.append(f"{key}: {value}")
    return "\n\n".join(lines)


def labelled_values(parts, labels, pattern=None):
    regex = re.compile(r"(?im)^\s*(?:" + labels + r")\s*[:=：]\s*(?:\{|\"|\[)?\s*" +
                       (f"({pattern})(?!\\d)" if pattern else r"([^\n]+)"))
    return [(str(match.group(1)).strip().strip("{}[],\" "), anchor)
            for anchor, text in parts for match in regex.finditer(text)]


def clues(parts):
    years = {}
    for basis, labels in YEAR_LABELS.items():
        matches = labelled_values(parts, labels, YEAR)
        years[basis] = [{"year": int(value), "anchor": anchor}
                        for value, anchor in dict.fromkeys(matches)]
    fields = {}
    for field, labels in FIELDS.items():
        fields[field] = [{"value": value, "anchor": anchor}
                         for value, anchor in dict.fromkeys(labelled_values(parts, labels))]
    patterns = {
        "online_first": r"\b(?:Published(?:\s+online)?|Available\s+online|Epub)\b",
        "print_issue": r"\bVol(?:ume|\.)\s*\d+[^\n()]{0,35}\(",
        "preprint": r"\b(?:arXiv|bioRxiv|medRxiv)\b",
    }
    seen = {key: {(v["year"], v["anchor"]) for v in rows} for key, rows in years.items()}
    dois = {(v["value"], v["anchor"]) for v in fields["doi"]}

    def add_year(basis, year, anchor):
        if (year, anchor) not in seen[basis]:
            seen[basis].add((year, anchor))
            years[basis].append({"year": year, "anchor": anchor})

    for anchor, text in parts[:6]:
        if re.search(r"(?im)^\s*(?:references|bibliography|works\s+cited|参考文献)\b", text):
            break
        for basis, prefix in patterns.items():
            for hit in re.finditer(prefix + rf"[^\n]{{0,65}}?(?<![\d.])({YEAR})(?!\d|\.\d{{4}})", text, re.I):
                add_year(basis, int(hit[1]), anchor)
        for hit in re.finditer(r"\barXiv\s*:\s*(\d{2})(?:0[1-9]|1[0-2])\.\d{4,5}\b", text, re.I):
            add_year("preprint", 2000 + int(hit[1]), anchor)
    for anchor, text in parts:
        for doi in re.findall(r"\b10\.\d{4,9}/[^\s<>]+", text):
            doi = doi.rstrip(".,;:)]}")
            if (doi, anchor) not in dois:
                dois.add((doi, anchor))
                fields["doi"].append({"value": doi, "anchor": anchor})
    return years, fields


def source_id(value):
    match = re.search(r"(?i)(?:^|[^A-Za-z0-9])S(\d{1,})(?:[^A-Za-z0-9]|$)", str(value))
    if match:
        return f"S{int(match.group(1)):02d}"
    return None


class PlainHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = False

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden = True
        if tag in {"p", "h1", "h2", "h3", "tr", "br", "li", "section", "article"}:
            self.parts.append("\n\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def run_optional(command, timeout=30):
    if not shutil.which(command[0]):
        return ""
    try:
        outcome = subprocess.run(command, capture_output=True, timeout=timeout, check=False)
        if outcome.returncode == 0:
            return clean_text(outcome.stdout.decode("utf-8", errors="replace"))
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ""


def pdf_pages(path):
    """Try five optional readers in order. Keep page boundaries and expose skipped pages."""
    if os.environ.get("TREND_STDLIB_ONLY") == "1":
        return [], "unreadable", "PDF extraction disabled in stdlib-only mode; supply reviewed excerpts"

    def pypdf():
        code = ("import sys\ntry:\n from pypdf import PdfReader\nexcept ImportError:\n"
                " from PyPDF2 import PdfReader\n"
                "reader = PdfReader(sys.argv[1])\n"
                "if getattr(reader, 'is_encrypted', False):\n reader.decrypt('')\n"
                "print(chr(12).join((page.extract_text() or '') for page in reader.pages))")
        return run_optional([sys.executable, "-B", "-c", code, str(path)])

    def fitz():
        code = ("import sys\ntry:\n import pymupdf as fitz\nexcept ImportError:\n import fitz\n"
                "doc=fitz.open(sys.argv[1])\n"
                "if getattr(doc, 'needs_pass', False):\n doc.authenticate('')\n"
                "print(chr(12).join(page.get_text() for page in doc))")
        return run_optional([sys.executable, "-B", "-c", code, str(path)])

    attempts = [
        ("pymupdf", fitz),
        ("pdftotext", lambda: run_optional(["pdftotext", "-enc", "UTF-8", str(path), "-"])),
        ("pypdf", pypdf),
        ("mutool", lambda: run_optional(["mutool", "draw", "-F", "txt", "-o", "-", str(path)])),
    ]
    for method, attempt in attempts:
        pages = attempt().split("\f")
        if method in {"pdftotext", "mutool"} and len(pages) > 1 and not pages[-1].strip():
            pages.pop()
        if any(usable_text(page) for page in pages):
            missing = [str(index) for index, page in enumerate(pages, 1) if not usable_text(page)]
            notice = "Blank or unreadable pages: " + ", ".join(missing) if missing else ""
            return pages, method, notice

    if shutil.which("pdftoppm") and shutil.which("tesseract"):
        with tempfile.TemporaryDirectory(prefix="trend-pdf-") as directory:
            prefix = Path(directory) / "page"
            run_optional(["pdftoppm", "-r", "150", "-f", "1", "-l", "3", "-gray",
                          str(path), str(prefix)], timeout=20)
            scans = sorted(Path(directory).glob("page-*.pgm"))
            pages = [run_optional(["tesseract", str(scan), "stdout"], timeout=20) for scan in scans]
            if any(usable_text(page) for page in pages):
                return pages, "bounded-ocr", "OCR examined up to the first three pages; verify against the PDF"
    return [], "unreadable", "No readable text from the five PDF fallback levels"


def usable_text(value):
    return sum(char.isalnum() for char in value) >= 12


def bib_rows(text):
    starts = list(re.finditer(r"(?m)^\s*@([\w-]+)\s*[{(]\s*([^,\s]+)\s*,", text))
    for index, match in enumerate(starts):
        if match[1].lower() in {"string", "preamble", "comment"}:
            continue
        body = text[match.end(): starts[index + 1].start() if index + 1 < len(starts) else len(text)]
        keys = list(re.finditer(r"(?:^|,)\s*([\w-]+)\s*=\s*", body))
        row = {"bib_key": match[2]}
        for offset, key in enumerate(keys):
            end = keys[offset + 1].start() if offset + 1 < len(keys) else len(body)
            value = body[key.end():end].strip().rstrip("},)\n ").lstrip('{"').rstrip('"')
            row[key[1].lower()] = " ".join(value.split())
        yield f"entry {match[2]}", row


def ris_rows(text):
    fieldnames = {"TI": "title", "T1": "title", "PY": "year", "Y1": "year",
                  "AB": "abstract", "DO": "doi", "KW": "keyword"}
    chunks = re.split(r"(?m)^ER\s+-.*$", text)
    for index, chunk in enumerate(chunks, 1):
        row = {}
        for key, value in re.findall(r"(?m)^([A-Z0-9]{2})\s+-\s*(.+)", chunk):
            name = fieldnames.get(key, key)
            row[name] = (row.get(name, "") + " " + value).strip()
        if row:
            yield f"record {index}", row


def parse_material(path, raw):
    """Return (locator, fields, parts), parser name and a recoverable warning."""
    if path.suffix.lower() == ".pdf":
        pages, method, notice = pdf_pages(path)
        blocks = [(f"page {index}, paragraph {number}", part) for index, page in enumerate(pages, 1)
                  if usable_text(page) for number, part in enumerate(paragraph_parts(page), 1)]
        return [("document", {}, blocks)] if blocks else [], method, notice

    value, encoding, notice = decode_bytes(raw)
    ext = path.suffix.lower()
    rows = []
    parser_warning = ""
    try:
        if ext in {".csv", ".tsv"}:
            reader = csv.DictReader(io.StringIO(value), delimiter="\t" if ext == ".tsv" else ",",
                                    strict=True)
            rows = [(f"row ending on line {reader.line_num}", row) for row in reader]
        elif ext == ".json":
            parsed = json.loads(value, parse_constant=invalid_constant)
            rows = list(record_rows(parsed)) or [("$", parsed if isinstance(parsed, dict) else {"text": value})]
        elif ext == ".jsonl":
            bad_lines = []
            for number, line in enumerate(value.splitlines(), 1):
                if line.strip():
                    try:
                        rows.extend(record_rows(json.loads(line, parse_constant=invalid_constant),
                                                f"line {number}"))
                    except ValueError:
                        bad_lines.append(str(number))
            if bad_lines:
                parser_warning = "Invalid JSONL lines: " + ", ".join(bad_lines)
        elif ext == ".bib":
            rows = list(bib_rows(value))
        elif ext == ".ris":
            rows = list(ris_rows(value))
        elif ext in {".yaml", ".yml"}:
            # Safe flat bibliography rows; retain richer YAML as verifiable raw text.
            for index, match in enumerate(re.finditer(r"(?m)^\s*-\s+(?:title|record_id|doi)\s*:", value), 1):
                end = re.search(r"(?m)^\s*-\s+\w+\s*:", value[match.end():])
                row = value[match.start():match.end() + end.start()] if end else value[match.start():]
                rows.append((f"YAML row {index}", {"text": re.sub(r"^\s*-\s+", "", row)}))
        elif ext == ".xml":
            if re.search(r"<!DOCTYPE|<!ENTITY", value, re.I):
                raise ValueError("DTD or entity declarations")
            root = ET.fromstring(value)
            elements = [element for element in root.iter()
                        if element.tag.rsplit("}", 1)[-1].lower() in {"record", "article", "paper", "reference"}]
            if not elements:
                elements = [root]
            rows = [(f"element {index}", {child.tag.rsplit("}", 1)[-1]: " ".join(child.itertext())
                                        for child in element} or {"text": " ".join(element.itertext())})
                    for index, element in enumerate(elements, 1)]
        elif ext in {".html", ".htm"}:
            html = PlainHTML()
            html.feed(value)
            value = "".join(html.parts)
    except (ValueError, csv.Error, ET.ParseError) as exc:
        parser_warning = "Structured parse failed; retained decoded text (" + type(exc).__name__ + ")"

    if not value.strip():
        return [], encoding, notice or "Empty text"
    if not rows:
        if ext in {".csv", ".tsv", ".bib", ".ris", ".jsonl"}:
            parser_warning = parser_warning or "No structured records; retained decoded text"
        rows = [("document", {"text": value})]
    result = []
    for location, row in rows:
        parts = paragraph_parts(row_text(row))
        if parts:
            result.append((location, row, [(f"{location}, paragraph {i}", part)
                                           for i, part in enumerate(parts, 1)]))
    return result, encoding, "; ".join(filter(None, (notice, parser_warning)))


ANNOTATIONS = {"$schema", "$id", "$defs", "definitions", "$comment", "title", "description",
               "default", "examples", "readOnly", "writeOnly", "deprecated", "format"}


IMPLEMENTED = {"nullable", "$ref", "type", "enum", "const", "allOf", "anyOf", "oneOf", "not", "if", "then", "else",
                   "properties", "patternProperties", "required", "additionalProperties", "dependentRequired",
                   "prefixItems", "items", "uniqueItems", "contains", "minContains", "maxContains", "pattern",
                   "minItems", "maxItems", "minProperties", "maxProperties", "minLength", "maxLength", "minimum",
                   "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"}


def schema_advisories(spec, path="$"):
    if not isinstance(spec, dict):
        return
    for key in sorted(set(spec) - IMPLEMENTED - ANNOTATIONS):
        yield f"{path}: unsupported contract keyword {key}; verify manually"
    for key in ("properties", "patternProperties", "$defs", "definitions"):
        for name, sub in spec.get(key, {}).items():
            yield from schema_advisories(sub, pointer(path, key, name))
    for key in ("allOf", "anyOf", "oneOf", "prefixItems"):
        for i, sub in enumerate(spec.get(key, [])):
            yield from schema_advisories(sub, pointer(path, key, i))
    for key in ("items", "contains", "not", "if", "then", "else", "additionalProperties"):
        yield from schema_advisories(spec.get(key), pointer(path, key))


def contract_info(case):
    found = []

    def search(value, path):
        if isinstance(value, dict):
            for key, item in sorted(value.items()):
                location = pointer(path, key)
                if key in CONTRACT_KEYS and isinstance(item, (dict, list, str)):
                    found.append((key, location, item))
                elif isinstance(item, (dict, list)):
                    search(item, location)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                search(item, pointer(path, index))

    search(case, "$")
    if not found:
        return {"path": None, "raw": None, "schema": {}, "fields": {}, "alternatives": []}
    found.sort(key=lambda entry: (entry[0] != "output_contract", entry[1].count("/"), entry[1]))
    _, path, raw = found[0]
    schema = contract_schema(raw)
    return {"path": path, "raw": raw, "text_spec": raw if isinstance(raw, str) else None,
            "schema": schema, "fields": schema_fields(schema, schema),
            "alternatives": [location for _, location, item in found[1:] if item != raw]}


def descriptor(spec):
    types = {"string", "integer", "number", "boolean", "array", "object", "null"}
    if isinstance(spec, str):
        return {"type": spec} if spec in types else {"description": spec}
    if isinstance(spec, list):
        if len(spec) == 1 and isinstance(spec[0], dict):
            return {"type": "array", "items": descriptor(spec[0])}
        return {"type": "array"}
    if isinstance(spec, dict):
        schema_keys = {"type", "properties", "required", "description", "enum", "const", "$ref",
                       "items", "anyOf", "oneOf", "allOf", "default", "additionalProperties"}
        if set(spec) & schema_keys:
            return {key: value for key, value in spec.items() if not (key == "required" and isinstance(value, bool))}
        return contract_schema(spec)
    return {"type": "boolean" if isinstance(spec, bool) else "number" if isinstance(spec, (int, float))
            else "null"}


def contract_schema(raw):
    if isinstance(raw, list):
        fields = {}
        optional = set()
        for item in raw:
            if isinstance(item, str):
                fields[item] = {}
            elif isinstance(item, dict):
                name = next((item[key] for key in ("name", "key", "field") if isinstance(item.get(key), str)), None)
                if name:
                    if item.get("required") is False:
                        optional.add(name)
                    fields[name] = descriptor({key: value for key, value in item.items()
                                               if key not in {"name", "key", "field"}})
        schema = {"type": "object", "properties": fields}
        schema["required"] = sorted(set(fields) - optional)
        return schema
    if not isinstance(raw, dict):
        return {}
    if isinstance(raw.get("properties"), dict) or any(key in raw for key in ("$ref", "allOf", "anyOf", "oneOf")):
        if "required" not in raw and isinstance(raw.get("required_keys"), list):
            return {**raw, "required": raw["required_keys"]}
        return raw
    if isinstance(raw.get("file"), dict) and set(raw) <= {"file", "path", "format", "encoding", "notes", "version"}:
        return contract_schema(raw["file"])
    wrappers = ("schema", "json_schema", "result_json", "result.json", "result_schema", "output_schema",
                "fields", "output_fields", "top_level_fields", "required_fields", "required_keys", "result")
    required = next((raw[key] for key in ("required", "required_keys", "required_fields")
                     if isinstance(raw.get(key), list) and all(isinstance(k, str) for k in raw[key])), None)
    for key in wrappers:
        if isinstance(raw.get(key), (dict, list)):
            schema = contract_schema(raw[key]).copy()
            if "properties" in schema:
                schema["properties"] = schema["properties"].copy()
            break
    else:
        metadata = {"file", "path", "format", "encoding", "version", "filename"}
        keywords = {"type", "required", "additionalProperties", "$schema", "description", "propertyNames",
                    "unevaluatedProperties", "notes", "example", "guidance", "patternProperties", "$defs"}
        schema = {"type": "object", "properties": {key: descriptor(value) for key, value in raw.items()
                                                    if key not in metadata | keywords}}
        schema.update({k: v for k, v in raw.items() if k in keywords})
        if required is None and "required" not in schema:
            schema["required"] = sorted(schema["properties"])
    for defs_key in ("$defs", "definitions"):
        if isinstance(raw.get(defs_key), dict):
            merged = dict(schema.get(defs_key) or {})
            merged.update(raw[defs_key])
            schema[defs_key] = merged
    if required is not None:
        schema["required"] = required
        for key in required:
            schema.setdefault("properties", {}).setdefault(key, {})
    if "additionalProperties" in raw:
        schema["additionalProperties"] = raw["additionalProperties"]
    return schema


def contract_ref(schema, root):
    target = schema.get("$ref")
    if not isinstance(target, str) or not target.startswith("#/"):
        return None
    current = root
    for part in target[2:].split("/"):
        if not isinstance(current, dict):
            return None
        current = current.get(part.replace("~1", "/").replace("~0", "~"))
    return current


def schema_fields(spec, root, depth=0):
    if not isinstance(spec, dict) or depth > 16:
        return {}
    fields = {key: {} for key in spec.get("required", []) if isinstance(key, str)}
    properties = spec.get("properties", {})
    if isinstance(properties, dict):
        fields.update(properties)
    if "$ref" in spec:
        fields.update(schema_fields(contract_ref(spec, root), root, depth + 1))
    for branch in spec.get("allOf", []):
        fields.update(schema_fields(branch, root, depth + 1))
    return fields


def required_fields(spec, root, depth=0):
    if not isinstance(spec, dict) or depth > 16:
        return set()
    keys = set(spec.get("required", []))
    if "$ref" in spec:
        keys.update(required_fields(contract_ref(spec, root), root, depth + 1))
    for branch in spec.get("allOf", []):
        keys.update(required_fields(branch, root, depth + 1))
    return keys


def contract_merge(value, spec, root, depth=0, missing=False):
    if not isinstance(spec, dict) or depth > 20:
        return value
    if "$ref" in spec:
        return contract_merge(value, contract_ref(spec, root), root, depth + 1, missing)
    children = schema_fields(spec, root, depth)
    if missing:
        if spec.get("nullable") is True:
            return None
        if children or spec.get("type") == "object":
            value = {}
        elif spec.get("type") == "array":
            value = []
    if isinstance(value, dict):
        required = required_fields(spec, root)
        merged = {}
        for key, child in children.items():
            if key not in required and key not in value:
                continue
            if key not in required and value[key] is None and isinstance(child, dict):
                kind = child.get("type")
                if kind and not child.get("nullable") and "null" not in kind:
                    continue
            merged[key] = contract_merge(value.get(key), child, root, depth + 1, key not in value)
        if spec.get("additionalProperties") is not False:
            merged.update({key: item for key, item in value.items() if key not in children})
        return merged
    if isinstance(value, list) and isinstance(spec.get("items"), dict):
        return [contract_merge(item, spec["items"], root, depth + 1) for item in value]
    return value


def case_identity(case, case_path):
    for key in ("case_id", "id", "input_id"):
        if isinstance(case.get(key), (str, int)) and not isinstance(case[key], bool) and case[key] != "":
            return case[key]
    for key in ("case", "metadata", "input", "task"):
        if isinstance(case.get(key), dict) and case[key].get("case_id") is not None:
            return case[key]["case_id"]
    return "unidentified-" + (file_hash(case_path) or digest_bytes(b""))[:12]


def year_value(value):
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        match = re.match(r"^(" + YEAR + r")(?!\d)", str(value).strip())
        if match:
            return int(match[1])
    return None
