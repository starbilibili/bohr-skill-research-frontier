"""Inventory staged material and publish an honest checkpoint before extraction."""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
from common import (FIELDS, FORMATS, YEAR_LABELS, case_identity, clues, contract_info, contract_merge,
                    digest_bytes, file_hash, inline_records, normalized, paragraph_parts, parse_material, parser,
                    read_json, read_text, row_text, source_id, write_json, write_text, schema_advisories, year_value)

PATH_KEYS = ("path", "file", "filename", "file_path", "source_path", "file_name", "relative_path", "material_path", "attachment")
ID_KEYS = ("record_id", "paper_id", "publication_id", "id")
SOURCE_KEYS = ("source_id", "source", "material_id")
MAX_FILE_BYTES = 32_000_000


def identifier(row, keys):
    return next((str(row[key]).strip() for key in keys if isinstance(row.get(key), (str, int))
                 and not isinstance(row[key], bool) and str(row[key]).strip()), "")


def source_hint(row):
    return source_id(identifier(row, SOURCE_KEYS) or identifier(row, ID_KEYS))


def supplied_fields(row):
    flat = dict(row)
    for key in ("metadata", "labels", "years", "dates"):
        if isinstance(row.get(key), dict):
            flat.update(row[key])
    fields = defaultdict(list)
    for name, value in sorted(flat.items()):
        if not isinstance(value, (str, int, list)) or isinstance(value, bool):
            continue
        for field, labels in {**YEAR_LABELS, **FIELDS}.items():
            if re.fullmatch(labels, name, re.I):
                fields[field].extend(value if isinstance(value, list) else [value])
    return dict(fields)


def read_candidate(work, case_id=None):
    try:
        candidate = read_json(work / "compiled_candidate.json")
    except (OSError, ValueError):
        return None
    result = candidate.get("result") if isinstance(candidate, dict) else None
    if not isinstance(result, dict) or not result or (case_id is not None and result.get("case_id") != case_id):
        return None
    return candidate


def publish_partial(output, result, reasons):
    """Retain the research product even if the final schema cannot describe a failed run."""
    partial = dict(result, status="partial")
    if "run_status" in partial:
        partial["run_status"] = "partial"
    for key in ("uncertainty", "change_log"):
        previous = result.get(key, [])
        if key == "change_log" and isinstance(previous, str):
            previous = previous.splitlines()
        if key == "change_log" and isinstance(previous, dict) and isinstance(previous.get("entries"), list):
            previous = previous["entries"]
        items = previous if isinstance(previous, list) else [previous]
        partial[key] = reasons + [v for v in items if v != "consistency_auditor_passed"]
    write_json(output / "result.json", partial)


def checkpoint(output, case_id, contract, reasons, digest=None):
    result = {"case_id": case_id, "status": "partial", "sources": [],
              "uncertainty": reasons, "change_log": ["early_checkpoint"]}
    if digest:
        result["sources"] = [{"source_id": source["source_id"], "path": source["path"],
                              "status": source["status"]} for source in digest["sources"]]
    result = contract_merge(result, contract["schema"], contract["schema"])
    result.update(case_id=case_id, status="partial", uncertainty=reasons, change_log=["early_checkpoint"])
    write_json(output / "result.json", result)


def inventory(root, controls):
    paths, issues = [], []
    for path in sorted(root.rglob("*"), key=lambda item: item.relative_to(root).as_posix()):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            issues.append({"path": relative, "issue": "symlink skipped"})
        elif path.is_file() and path not in controls:
            if path.suffix.lower() in FORMATS:
                paths.append(path)
            else:
                issues.append({"path": relative, "issue": "unsupported format"})
    return paths, issues


def file_specs(root, paths, linked):
    """Reserve all unambiguous identifiers before allocating new ones."""
    specs = []
    reserved = {source_hint(row) for _, row in linked} - {None}
    used = set()
    for path in paths:
        relative = path.relative_to(root).as_posix()
        stem = source_id(path.stem)
        if not stem:
            matches = {source_hint(row) for _, row in linked
                       if identifier(row, PATH_KEYS).removeprefix("/input/").removeprefix("./") == relative}
            matches.discard(None)
            if len(matches) == 1:
                stem = matches.pop()
        if stem in used:
            stem = None
        if stem:
            used.add(stem)
        specs.append((path, relative, stem))
    return specs, reserved | used


def fresh_source(used):
    index = 1
    while f"S{index:02d}" in used:
        index += 1
    assigned = f"S{index:02d}"
    used.add(assigned)
    return assigned


def best_record(rows, inline_row, has_body):
    identity = identifier(inline_row, ID_KEYS)
    if identity:
        matches = [row for row in rows if identifier(row["fields"], ID_KEYS) == identity]
        if len(matches) == 1:
            return matches[0]
        if has_body:
            body = normalized(row_text(inline_row, inline=True))
            if body:
                matches = [row for row in rows if normalized(row_text(row["fields"], inline=True)) == body]
                return matches[0] if len(matches) == 1 else None
    doi = normalized(inline_row.get("doi", ""))
    title = normalized(inline_row.get("title", ""))
    for field, value in (("doi", doi), ("title", title)):
        if value:
            matches = [row for row in rows if normalized(row["fields"].get(field, "")) == value]
            if len(matches) == 1:
                return matches[0]
    return rows[0] if len(rows) == 1 and not has_body else None


def attach_inline(sources, linked, used):
    by_path = {source["path"]: source for source in sources}
    by_id = {source["source_id"]: source for source in sources}
    for location, row in linked:
        mapping = identifier(row, PATH_KEYS).replace("\\", "/").removeprefix("/input/").removeprefix("./")
        hint = source_hint(row)
        body = row_text(row, inline=True)
        source = by_path.get(mapping)
        if mapping and not source:
            matches = [item for item in sources if item["path"].endswith("/" + mapping)]
            if len(matches) == 1:
                source = matches[0]
        if not mapping and hint:
            source = by_id.get(hint)
        if source is None:
            assigned = hint if hint and hint not in by_id else fresh_source(used)
            source = {"source_id": assigned, "path": "case.json#" + location, "status": "partial",
                      "parser": "inline", "warning": "File reference could not be resolved" if mapping else "",
                      "sha256": "", "rows": []}
            sources.append(source)
            by_id[assigned] = source
            if mapping:
                by_path[mapping] = source
        matched = best_record(source["rows"], row, bool(body))
        claim = {"location": "case.json#" + location, "fields": supplied_fields(row)}
        if matched:
            matched["metadata"].append(claim)
            # Distinct inline text remains visible at its actual location.
            if body and normalized(body) != normalized(row_text(matched["fields"], inline=True)):
                matched["blocks"].extend(inline_blocks(location, body, "inline_text"))
        else:
            source["rows"].append({"location": "case.json#" + location, "fields": row,
                                   "blocks": inline_blocks(location, body, "inline_text"),
                                   "metadata": [claim]})
        if source["parser"] == "inline" and body and not source["warning"]:
            source["status"] = "readable"


def inline_blocks(location, body, origin):
    return [(f"case.json#{location}, paragraph {number}", part, origin)
            for number, part in enumerate(paragraph_parts(body), 1)]


def attach_reviewed_pdf(sources, excerpt_path, issues):
    """Add agent-read PDF excerpts, bound to the original bytes and page numbers."""
    if excerpt_path is None:
        return
    try:
        excerpts = read_json(excerpt_path)
        if not isinstance(excerpts, list):
            raise ValueError("expected an array of reviewed PDF entries")
    except (OSError, ValueError) as exc:
        issues.append({"path": str(excerpt_path), "issue": "Invalid reviewed PDF excerpts: " + str(exc)})
        return
    pdfs = {source["path"]: source for source in sources if Path(source["path"]).suffix.lower() == ".pdf"}
    for entry in excerpts:
        source = pdfs.get(entry.get("path")) if isinstance(entry, dict) and isinstance(entry.get("path"), str) else None
        pages = entry.get("pages") if source else None
        if (not source or not source["sha256"] or source["sha256"] != entry.get("sha256") or
            not isinstance(pages, list) or not pages or any(
                not isinstance(page, dict) or type(page.get("page")) is not int or page["page"] < 1 or
                not isinstance(page.get("text"), str) or not page["text"].strip() for page in pages)):
            issues.append({"path": str(excerpt_path), "issue": "Reviewed excerpt lacks a matching PDF hash, page or text"})
            continue
        if not source["rows"]:
            source["rows"].append({"location": "document", "fields": {}, "blocks": [], "metadata": []})
        blocks = source["rows"][0]["blocks"]
        for page in sorted(pages, key=lambda item: (item["page"], item["text"])):
            for part in paragraph_parts(page["text"]):
                block = (f'page {page["page"]}, reviewed excerpt', part, "reviewed_pdf")
                if block not in blocks:
                    blocks.append(block)
        source["status"] = "partial"
        source["warning"] = "Reviewed PDF excerpts cover selected passages and require independent page verification"


def attach_anchors(sources):
    index, records, conflicts = {}, [], []
    for source in sources:
        paragraph = 0
        source_name = source["source_id"]
        rows = source.pop("rows")
        if not rows:
            rows = [{"location": "document", "fields": {}, "blocks": [], "metadata": []}]
        source["record_ids"] = []
        for ordinal, row in enumerate(rows, 1):
            record_id = f"{source_name}-R{ordinal:02d}"
            source["record_ids"].append(record_id)
            refs = []
            for locator, content, origin in row["blocks"]:
                paragraph += 1
                ref = f"[{source_name}:P{paragraph:02d}]"
                file_path = "case.json" if origin == "inline_text" else source["path"]
                index[ref] = {"source_id": source_name, "record_id": record_id, "path": file_path,
                              "locator": locator, "text": content, "origin": origin}
                refs.append(ref)
            source_refs = [ref for ref in refs if index[ref]["origin"] in {"file", "reviewed_pdf"}]
            yr, fields = clues([(ref, index[ref]["text"]) for ref in source_refs or refs])
            # Do not merge papers on a DOI found only in their references.
            explicit = [item for item in fields["doi"] if re.search(
                r"(?im)^\s*doi\s*[:=：]", index[item["anchor"]]["text"])]
            candidates = explicit or [item for item in fields["doi"] if item["anchor"] in refs[:3]]
            identities = {re.sub(r"^https?://(?:dx\.)?doi\.org/|^doi:\s*", "", normalized(item["value"]))
                          for item in candidates}
            doi = identities.pop() if len(identities) == 1 else ""
            work_id = "doi:" + doi if re.fullmatch(r"10\.\d{4,9}/\S+", doi) else record_id
            title = fields["title"][0]["value"] if fields["title"] else None
            records.append({"record_id": record_id, "source_id": source_name, "work_id": work_id,
                            "location": row["location"], "status": source["status"] if refs else "unreadable",
                            "title": title, "anchors": refs, "year_clues": yr,
                            "text_fields": fields, "supplied_metadata": row["metadata"]})
            for metadata in row["metadata"]:
                for field, supplied in sorted(metadata["fields"].items()):
                    observed = yr.get(field, fields.get(field, []))
                    if field == "canonical" and not observed:
                        observed = next((yr[basis] for basis in ("print_issue", "online_first", "preprint")
                                         if yr[basis]), [])
                    for value in supplied:
                        claimed = year_value(value) if field in yr else normalized(value)
                        actual = {item["year"] if field in yr else normalized(item["value"])
                                  for item in observed}
                        if claimed is not None and actual and (claimed not in actual or len(actual) > 1):
                            conflicts.append({"record_id": record_id, "field": field, "supplied": value,
                                              "source_values": observed, "metadata_location": metadata["location"],
                                              "reason": "supplied value conflicts with labelled source evidence"})
    return records, index, conflicts


def summary(digest):
    paths = {s["source_id"]: s["path"] for s in digest["sources"]}
    lines = [f'# {digest["case_id"]}', "",
             f'{len(paths)} sources / {digest["record_count"]} records / {len(digest["anchors"])} anchors',
             "Contract: " + str(digest["contract"]["path"]) + " " + ", ".join(digest["contract"]["fields"]),
             "", "| Record | File | Status | Title / opening | Year clues | Anchors |", "|---|---|---|---|---|---|"]
    for row in digest["records"]:
        refs = row["anchors"]
        opening = digest["anchors"][refs[0]]["text"] if refs else "—"
        years = "; ".join(k + " " + ",".join(map(str, sorted({i["year"] for i in v})[:5]))
                          for k, v in row["year_clues"].items() if v)
        cells = [row["record_id"], paths[row["source_id"]], row["status"], (row["title"] or opening)[:90],
                 years or "—", f"{refs[0]} … {refs[-1]} ({len(refs)})" if refs else "0"]
        lines.append("| " + " | ".join(" ".join(c.split()).replace("|", r"\|") for c in cells) + " |")
    lines.extend(["", "## Metadata conflicts"])
    for item in digest["metadata_vs_text_conflicts"]:
        lines.append(f'- {item["record_id"]} {item["field"]} = {item["supplied"]} vs {item["source_values"][:2]}')
    for key in ("blocking_issues", "advisory_issues"):
        lines.extend(["", "## " + key])
        lines.extend(f'- {i["path"]} — {i["issue"]}' for i in digest[key])
    lines.extend(f'- {s["path"]} — {s["warning"]}' for s in digest["sources"] if s["warning"])
    return "\n".join(lines) + "\n"


def main():
    cli = parser(__doc__, include_input=True, include_output=True)
    cli.add_argument("--pdf-excerpts", type=Path, help="Optional JSON with manually verified page excerpts")
    args = cli.parse_args()
    root = args.input_dir
    case_path = root / "case.json"
    task_path = root / "task.md"
    issues, advisories = [], []
    try:
        case = read_json(case_path)
        if not isinstance(case, dict):
            raise ValueError("expected a JSON object")
    except (OSError, ValueError) as exc:
        case = {}
        issues.append({"path": "case.json", "issue": "Missing or invalid case object (" + type(exc).__name__ + ")"})
    contract = contract_info(case)
    case_id = case_identity(case, case_path)
    prior = read_candidate(args.work_dir, case_id)

    def save_progress(reasons, digest=None):
        if prior:
            publish_partial(args.output_dir, prior["result"], ["Prior analysis pending revalidation"] + reasons)
        else:
            checkpoint(args.output_dir, case_id, contract, reasons, digest)

    save_progress(["Source inventory pending"])
    paths, other = inventory(root, {case_path, task_path})
    for item in other:
        (advisories if item["issue"] == "unsupported format" else issues).append(item)
    ignored = {item["path"] for item in advisories}
    linked = []
    for location, row in inline_records(case):
        value = identifier(row, PATH_KEYS) or row.get("text")
        if isinstance(value, str) and value.removeprefix("/input/").removeprefix("./") in ignored:
            if set(row) == {"text"} or not row_text(row, inline=True):
                continue
        linked.append((location, row))
    specs, used = file_specs(root, paths, linked)
    sources = []
    for path, relative, hint in specs:
        source = {"source_id": hint or fresh_source(used), "path": relative,
                  "status": "unreadable", "parser": "unreadable", "warning": "",
                  "sha256": "", "rows": []}
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                raise ValueError("File exceeds the 32 MB automatic extraction limit")
            data = path.read_bytes()
            source["sha256"] = digest_bytes(data)
            rows, method, warning = parse_material(path.resolve(), data)
            if rows and warning.startswith("Blank or unreadable pages:"):
                advisories.append({"path": relative, "issue": warning})
                warning = ""
            source.update(parser=method, warning=warning,
                          status=("partial" if warning else "readable") if rows else "unreadable")
            source["rows"] = [
                {"location": location, "fields": fields, "metadata": [],
                 "blocks": [(loc, text, "file") for loc, text in blocks]}
                for location, fields, blocks in rows]
        except (OSError, ValueError) as exc:
            source["warning"] = str(exc)
        sources.append(source)

    attach_reviewed_pdf(sources, args.pdf_excerpts, issues)
    attach_inline(sources, linked, used)
    sources.sort(key=lambda item: int(item["source_id"][1:]))
    records, anchors, conflicts = attach_anchors(sources)
    try:
        task_text, _, task_warning = read_text(task_path)
        if task_warning:
            issues.append({"path": "task.md", "issue": task_warning})
    except OSError:
        task_text = ""
        issues.append({"path": "task.md", "issue": "Missing task instructions"})
    for warning in schema_advisories(contract["schema"]):
        advisories.append({"path": contract["path"], "issue": warning})
    if contract.get("text_spec") is not None:
        advisories.append({"path": contract["path"], "issue": "Plaintext output_contract (text_spec); verify manually"})
    elif not contract["path"]:
        issues.append({"path": "case.json", "issue": "No output_contract found; using fallback result"})
    elif not contract["fields"] and not contract["schema"].get("$ref"):
        issues.append({"path": "case.json", "issue": "Output contract declares no directly mapped fields"})
    if contract["alternatives"]:
        issues.append({"path": "case.json", "issue": "Multiple different output contracts; inspect selected path"})
    digest = {"case_id": case_id, "contract": contract, "task": task_text,
              "input_hash": file_hash(case_path), "task_hash": file_hash(task_path),
              "sources": sources, "records": records, "anchors": anchors, "issues": issues + advisories,
              "blocking_issues": issues, "advisory_issues": advisories,
              "source_count": len(sources), "record_count": len(records),
              "metadata_vs_text_conflicts": conflicts}
    write_json(args.work_dir / "corpus_digest.json", digest)
    write_text(args.work_dir / "corpus_summary.md", summary(digest))
    reasons = ["Screening and synthesis pending"] + [item["issue"] for item in digest["issues"]]
    reasons.extend(f'{item["source_id"]} {item["status"]}: {item["warning"]}'
                   for item in sources if item["status"] != "readable")
    if conflicts:
        reasons.append(f"{len(conflicts)} supplied metadata conflicts require source-based review")
    save_progress(reasons, digest)
    print(f"Checkpoint written; {len(sources)} sources, {len(records)} records, {len(conflicts)} conflicts")


if __name__ == "__main__":
    main()
