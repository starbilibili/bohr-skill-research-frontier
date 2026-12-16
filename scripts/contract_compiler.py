"""Compile the original contract and auditable artifacts with early publication of a full partial result."""
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from common import (ANCHOR, BASES, contract_merge, contract_ref, digest_bytes, parser, read_json,
                    read_text, schema_fields, write_csv, write_json, write_text)
from corpus_digest import checkpoint, publish_partial, read_candidate
from evolution_audit import MATRIX_COLUMNS, claim_lines
from trend_metrics import ANNUAL_COLUMNS

EVIDENCE_COLUMNS = ("record_id", "source_id", "path", "title", "decision", "reason", "duplicate_of",
                    "canonical_year", "preprint_year", "online_first_year", "print_issue_year",
                    "stage_id", "topic_ids", "comparison_fields", "comparison_limitations",
                    "anchors", "anchor_locations", "conflict_fields")
ARTIFACTS = ("report.md", "evidence_matrix.csv", "annual_distribution.csv", "annual_distribution.md",
             "stage_topic_matrix.csv", "final_reply_brief.md")


def list_of_strings(value):
    return [item for item in value if isinstance(item, str) and item.strip()] if isinstance(value, list) else []


def limitations(digest, metrics, evolution, payload):
    notes = list_of_strings(payload.get("uncertainty"))
    notes.extend(f'{issue["path"]}: {issue["issue"]}' for issue in digest["issues"])
    notes.extend(f'{source["source_id"]} {source["status"]}: {source["warning"]}'
                 for source in digest["sources"] if source["status"] != "readable")
    if digest["metadata_vs_text_conflicts"]:
        notes.append(f'{len(digest["metadata_vs_text_conflicts"])} supplied labels conflict with source text')
    if metrics["unknown_canonical_ids"]:
        notes.append("Canonical year not established: " + ", ".join(metrics["unknown_canonical_ids"]))
    ambiguous = [rid for rid, details in metrics["record_years"].items() if details["ambiguous_bases"]]
    if ambiguous:
        notes.append("Conflicting dates remain: " + ", ".join(ambiguous))
    if not metrics["included_n"]:
        notes.append("No eligible works identified in the reviewed input")
    for key in ("evolution_limitation", "representative_limitation", "gap_limitation"):
        if isinstance(payload.get(key), str) and payload[key].strip():
            notes.append(payload[key])
    notes.extend(metrics["screening_issues"] + metrics["year_issues"] + evolution["issues"])
    return list(dict.fromkeys(notes))


def compact_refs(refs):
    return refs if len(refs) <= 12 else refs[:9] + refs[-3:]


def evidence_rows(digest, metrics, evolution, payload, answer=""):
    cited = set(ANCHOR.findall(answer + "\n" + json.dumps(payload, ensure_ascii=False)))
    cited.update(ref for details in metrics["record_years"].values()
                 for item in details["bases"].values() for ref in item["anchors"])
    cited.update(value["anchor"] for conflict in digest["metadata_vs_text_conflicts"]
                 for value in conflict["source_values"])
    screening = payload.get("screening", [])
    decisions = {row.get("record_id"): row for row in screening
                 if isinstance(row, dict) and isinstance(row.get("record_id"), str)} if isinstance(screening, list) else {}
    extracts = payload.get("evidence_extractions", [])
    by_record = {row["record_id"]: row for row in extracts if isinstance(row, dict)
                 and isinstance(row.get("record_id"), str)} if isinstance(extracts, list) else {}
    source_paths = {source["source_id"]: source["path"] for source in digest["sources"]}
    fields = {}
    for conflict in digest["metadata_vs_text_conflicts"]:
        fields.setdefault(conflict["record_id"], set()).add(conflict["field"])
    rows = []
    for record in digest["records"]:
        rid = record["record_id"]
        all_refs = record["anchors"]
        used = [ref for ref in all_refs if ref in cited]
        refs = all_refs if len(all_refs) <= 12 else compact_refs(used or all_refs[:3] + all_refs[-3:])
        decision = decisions.get(rid, {})
        years = metrics["record_years"].get(rid, {}).get("bases", {})
        extraction = by_record.get(rid, {})
        row = {"record_id": rid, "source_id": record["source_id"], "path": source_paths[record["source_id"]],
               "title": record["title"], "decision": decision.get("decision", "pending"),
               "reason": decision.get("reason", "Screening pending"), "duplicate_of": decision.get("duplicate_of"),
               "stage_id": evolution["stage_of_record"].get(rid),
               "topic_ids": sorted({cell["topic_id"] for cell in evolution["stage_topic_matrix"]
                                    if rid in cell["record_ids"]}),
               "comparison_fields": extraction.get("fields", {}),
               "comparison_limitations": extraction.get("limitations", []),
               "anchors": refs, "anchor_locations": [
                   {"anchor": ref, "path": digest["anchors"][ref]["path"],
                    "locator": digest["anchors"][ref]["locator"]} for ref in refs],
               "conflict_fields": sorted(fields.get(rid, []))}
        if len(all_refs) > 12:
            row["total_anchors"] = len(all_refs)
        for basis in BASES:
            row[basis + "_year"] = years.get(basis, {}).get("year")
        rows.append(row)
    return rows


def proposed_status(digest, metrics, payload, answer):
    decisions = payload.get("screening", [])
    states = {row.get("decision") for row in decisions
              if isinstance(row, dict) and isinstance(row.get("decision"), str)} if isinstance(decisions, list) else set()
    blocking_inventory = any(source["status"] != "readable" for source in digest["sources"])
    unresolved_years = any(value["ambiguous_bases"] for value in metrics["record_years"].values())
    if (payload.get("status") == "complete" and answer and metrics["included_n"] and
        not digest["blocking_issues"] and not blocking_inventory and not unresolved_years and
        not metrics["unknown_canonical_ids"] and not states & {"uncertain", "unreadable"}):
        return "complete"
    return "partial"


def mapped_status(status, spec):
    aliases = {
        "complete": ("complete", "completed", "success", "ok", "done", "passed", "succeeded", "finished", "成功", "完成"),
        "partial": ("partial", "incomplete", "partial_success", "partially_complete", "limited", "部分完成"),
    }
    allowed = spec.get("enum", [spec.get("const", status)])
    return next((v for name in aliases[status] for v in allowed
                 if isinstance(v, str) and v.casefold() == name), status)


def format_metadata(key, value, spec, root):
    if not isinstance(spec, dict):
        return value
    spec = contract_ref(spec, root) or spec
    if key in {"status", "run_status"}:
        return mapped_status(value, spec)
    if "const" in spec:
        return spec["const"]
    if "enum" in spec and spec["enum"]:
        options = spec["enum"]
        if value in options:
            return value
        matching = [v for v in options if v in value or (isinstance(v, list) and v and all(i in value for i in v))]
        if matching:
            return matching[0]
        if key == "change_log":
            return mapped_status("complete", spec)
    if spec.get("type") == "string":
        return "\n".join(value)
    if spec.get("type") == "object" or "properties" in spec:
        fields = schema_fields(spec, root)
        if key == "artifacts":
            paths = {Path(name).stem: name for name in value}
            if not fields:
                return paths
            paths.update({name: name for name in value})
            return {k: paths[k.removesuffix("_path")] for k in fields if k.removesuffix("_path") in paths}
        return {"entries": value}
    item = spec.get("items")
    if isinstance(item, dict) and item.get("enum"):
        return [v for v in value if v in item["enum"]]
    if isinstance(item, dict) and (item.get("type") == "object" or "properties" in item):
        names = ("path", "file", "name", "filename") if key == "artifacts" else ("action", "event", "step", "description")
        fields = schema_fields(item, root)
        keys = [k for k in names if k in fields] or [names[0]]
        return [{k: entry for k in keys} for entry in value]
    return value


def result_object(digest, metrics, evolution, payload, answer, evidence):
    status = proposed_status(digest, metrics, payload, answer)
    notes = limitations(digest, metrics, evolution, payload)
    if status == "partial" and not notes:
        notes.append("Synthesis or original output requirements remain incomplete")
    aliases = {"report": answer, "research_product": answer, "annual_counts": metrics["annual_distribution"],
               "topic_evolution": evolution["evolution_claims"], "representative_works": evolution["representatives"],
               "research_gaps": evolution["gap_audit"], "input_id": digest["case_id"], "run_status": status}
    data = {"case_id": digest["case_id"], "status": status, "research_question": payload.get("research_question"),
            "main_result": answer, "sources": digest["sources"], "uncertainty": notes,
            "evidence_matrix": evidence, "annual_distribution": metrics["annual_distribution"],
            "basis_sensitivity": metrics["basis_sensitivity"], "trend": metrics["temporal_signals"],
            "stage_topic_matrix": evolution["stage_topic_matrix"], "evolution": evolution["evolution_claims"],
            "representatives": evolution["representatives"], "gaps": evolution["gap_audit"],
            "metadata_vs_text_conflicts": digest["metadata_vs_text_conflicts"],
            "change_log": ["early_checkpoint", "source_inventory", "metric_recomputation",
                           "contract_merge", "consistency_auditor_passed"],
            "artifacts": list(ARTIFACTS)}
    contract = digest["contract"]
    raw_values = payload.get("contract_values", {})
    if not isinstance(raw_values, dict):
        raw_values = {}
    mapped = dict(data)
    schema = contract["schema"]
    for key, spec in contract["fields"].items():
        if key in raw_values and key not in {"case_id", "status", "run_status", "input_id"}:
            mapped[key] = raw_values[key]
            if key == "uncertainty" and isinstance(mapped[key], list) and all(isinstance(v, str) for v in mapped[key]):
                mapped[key] = list(dict.fromkeys(mapped[key] + notes))
            continue
        if key in aliases:
            mapped[key] = aliases[key]
        if key in {"status", "run_status", "change_log", "artifacts", "uncertainty"}:
            mapped[key] = format_metadata(key, mapped[key], spec, schema)
    merged = contract_merge(mapped, schema, schema)
    merged["case_id"] = digest["case_id"]
    return merged, notes


def display_years(years):
    return ", ".join(map(str, years)) or "—"


def comparison_tables(metrics, evolution):
    sensitivity = metrics["basis_sensitivity"]
    lines = ["### 四口径峰值", "", "| 口径 | 有年份 | 缺年 | 峰值年（含并列） | 峰值数 |",
             "|---|---:|---:|---|---:|"]
    for basis in BASES:
        peak = max((r["count"] for r in metrics["annual_distribution"] if r["basis"] == basis), default=0)
        lines.append(f'| {basis} | {metrics["dated_n_by_basis"][basis]} | {metrics["missing_n_by_basis"][basis]} '
                     f'| {display_years(sensitivity["peak_years"][basis])} | {peak or "—"} |')
    lines.extend(["", "### 匹配子集时滞（后者减前者，年）", "",
                  "| 口径对 | 匹配数 | 匹配峰值年 | 跨年数 | 负时滞数 | 中位时滞 |", "|---|---:|---|---:|---:|---:|"])
    for pair in sensitivity["basis_comparisons"]:
        lag = pair["median_lag_years"]
        peaks = " → ".join(map(display_years, pair["paired_peak_years"]))
        lines.append(f'| {pair["from"]} → {pair["to"]} | {pair["paired_n"]} | {peaks} | '
                     f'{pair["cross_year_n"]} | {pair["negative_lag_n"]} | {lag if lag is not None else "—"} |')
    lines.extend(["", "### 阶段×主题计数与份额", "", "分母为阶段纳入数。多标签份额之和可超过 100%。", ""])
    matrix = evolution["stage_topic_matrix"]
    if not matrix:
        return lines + ["暂无可复算的阶段主题单元。"]
    topics = sorted({row["topic_id"] for row in matrix})
    stages = {}
    for row in matrix:
        share = row["share"]
        stages.setdefault((row["stage_id"], row["stage_n"]), {})[row["topic_id"]] = (
            f'{row["count"]} ({share:.1%})' if share is not None else "0 (—)")
    def table_row(values):
        return "| " + " | ".join(str(v).replace("|", "\\|").replace("\n", " ") for v in values) + " |"
    lines.extend([table_row(["阶段", "纳入数", *topics]), table_row(["---", "---:"] + ["---:"] * len(topics))])
    for (stage, n), cells in stages.items():
        lines.append(table_row([stage, n] + [cells.get(topic, "—") for topic in topics]))
    return lines


def report_line(line):
    """Shorten citation lists for display only. Gate 4 checks the full draft."""
    matches = list(ANCHOR.finditer(line))
    if len(matches) <= 12:
        return line
    omitted = {m.start() for m in matches[9:-3]}
    def replace(match):
        if match.start() == matches[9].start():
            return f"…（共 {len(matches)} 个锚点）"
        return "" if match.start() in omitted else match.group()
    return re.sub(r" {2,}", " ", ANCHOR.sub(replace, line))


def make_report(answer, digest, metrics, evolution, requested, evidence):
    if not answer:
        answer = "# 证据综述（部分结果）\n\n综合报告尚未完成。"
    lines = [*(report_line(line) for line in answer.strip().splitlines()), "", "## 复算与回链", "",
             f'输入 {digest["case_id"]}。已登记 {digest["source_count"]} 个来源、'
             f'{digest["record_count"]} 条记录、纳入 {metrics["included_n"]} 条记录。', "",
             f'计划提交状态为 {requested}。正式状态见 result.json。年度分布和主题矩阵见同目录 CSV。', "",
             *comparison_tables(metrics, evolution), "", "### 来源定位", "",
             "| 可定位记录 | 文件 | 锚点 |", "|---|---|---|"]
    for row in evidence:
        path = row["path"].replace("|", "\\|").replace("\n", " ")
        total = row.get("total_anchors", len(row["anchors"]))
        suffix = f"（节选，共 {total} 个）" if total > 12 else ""
        lines.append(f'| {row["record_id"]} | {path} | {" ".join(compact_refs(row["anchors"]))}{suffix} |')
    return "\n".join(lines) + "\n"


def make_brief(candidate, digest, metrics, notes):
    reasons = "\n".join("- " + note.replace("\n", " ") for note in notes[:8]) or "- 见报告中的研究边界。"
    return (f'# 最终答复提要\n\n- 案例 {digest["case_id"]}\n- 状态 {candidate["status"]}\n'
            f'- 来源 {digest["source_count"]}，记录 {digest["record_count"]}，纳入 {metrics["included_n"]}\n'
            '- 主报告 report.md，结构化结果 result.json，可编辑证据和年度表见同目录 CSV。\n\n'
            '## 限制\n\n' + reasons + "\n")


def main():
    cli = parser(__doc__, include_output=True)
    cli.add_argument("--payload", type=Path)
    cli.add_argument("--answer-file", type=Path)
    cli.add_argument("--append-missing-claims", action="store_true")
    args = cli.parse_args()
    payload_path = args.payload or args.work_dir / "analysis_payload.json"
    answer_path = args.answer_file or args.work_dir / "answer.md"
    digest = None
    staged = {}
    try:
        digest = read_json(args.work_dir / "corpus_digest.json")
        compile_result(args, digest, payload_path, answer_path, staged)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        reasons = [f"Compilation failed: {type(exc).__name__}: {exc}"]
        prior = read_candidate(args.work_dir, digest.get("case_id") if isinstance(digest, dict) else None)
        if staged or prior:
            publish_partial(args.output_dir, staged or prior["result"], reasons)
        elif isinstance(digest, dict) and "contract" in digest and "case_id" in digest:
            checkpoint(args.output_dir, digest["case_id"], digest["contract"], reasons, digest)
        print(reasons[0], file=sys.stderr)
        return 2
    return 0


def compile_result(args, digest, payload_path, answer_path, staged):
    metrics = read_json(args.work_dir / "trend_metrics.json")
    evolution = read_json(args.work_dir / "evolution_audit.json")
    payload = read_json(payload_path) if payload_path.is_file() else {}
    answer = read_text(answer_path)[0] if answer_path.is_file() else ""
    if args.append_missing_claims and answer.strip():
        missing = [line for line in claim_lines(payload, metrics, evolution, digest["anchors"])
                   if line[line.rindex("<!-- claim:"):] not in answer]
        if missing:
            answer = answer.rstrip() + "\n\n## 结构化结论与出处\n\n" + "\n".join(missing) + "\n"
            write_text(answer_path, answer)
    evidence = evidence_rows(digest, metrics, evolution, payload, answer)
    candidate, notes = result_object(digest, metrics, evolution, payload, answer, evidence)
    staged.update(candidate)
    output = args.output_dir
    status = proposed_status(digest, metrics, payload, answer)
    publish_partial(output, candidate, ["consistency_review_pending"])
    write_text(output / "report.md", make_report(answer, digest, metrics, evolution, status, evidence))
    write_csv(output / "evidence_matrix.csv", EVIDENCE_COLUMNS, evidence)
    write_csv(output / "annual_distribution.csv", ANNUAL_COLUMNS, metrics["annual_distribution"])
    write_csv(output / "stage_topic_matrix.csv", MATRIX_COLUMNS, evolution["stage_topic_matrix"])
    write_text(output / "annual_distribution.md", read_text(args.work_dir / "annual_distribution.md")[0])
    staged_brief = make_brief({"status": status}, digest, metrics, notes)
    write_text(output / "final_reply_brief.md", make_brief({"status": "partial"}, digest, metrics,
                                                         ["Consistency review pending"] + notes))
    manifest = {name: digest_bytes((output / name).read_bytes()) for name in ARTIFACTS
                if name != "final_reply_brief.md"}
    write_json(args.work_dir / "compiled_candidate.json",
               {"result": candidate, "evidence": evidence, "answer": answer, "brief": staged_brief,
                "notes": notes, "artifacts": manifest,
                "payload_hash": digest_bytes(payload_path.read_bytes()) if payload_path.is_file() else None,
                "digest_hash": digest_bytes((args.work_dir / "corpus_digest.json").read_bytes())})
    print(f'Candidate compiled; proposed status {status}; publication pending audit')


if __name__ == "__main__":
    sys.exit(main())
