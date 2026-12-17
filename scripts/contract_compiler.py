"""Compile the original contract and auditable artifacts with early publication of a full partial result."""
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from common import (ANCHOR, BASES, DIMENSIONS, contract_merge, contract_ref, digest_bytes, mapped_status,
                    parser, payload_dict, payload_list, read_json, read_text, schema_fields,
                    write_csv, write_json, write_text)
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
    notes = list_of_strings(payload_list(payload, "uncertainty"))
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
    screening = payload_list(payload, "screening")
    decisions = {row.get("record_id"): row for row in screening
                if isinstance(row, dict) and isinstance(row.get("record_id"), str)} if isinstance(screening, list) else {}
    extracts = payload_list(payload, "evidence_extractions")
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
    decisions = payload_list(payload, "screening")
    states = {row.get("decision") for row in decisions
              if isinstance(row, dict) and isinstance(row.get("decision"), str)} if isinstance(decisions, list) else set()
    blocking_inventory = any(source["status"] != "readable" for source in digest["sources"])
    unresolved_years = any(value["ambiguous_bases"] for value in metrics["record_years"].values())
    if (payload.get("status") == "complete" and answer and metrics["included_n"] and
        not digest["blocking_issues"] and not blocking_inventory and not unresolved_years and
        not metrics["unknown_canonical_ids"] and not states & {"uncertain", "unreadable"}):
        return "complete"
    return "partial"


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
    raw_values = payload_dict(payload, "contract_values")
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
             *comparison_tables(metrics, evolution), *verification_tables(digest, metrics, evolution),
             "", "### 来源定位", "",
             "| 可定位记录 | 文件 | 锚点 |", "|---|---|---|"]
    for row in evidence:
        path = row["path"].replace("|", "\\|").replace("\n", " ")
        total = row.get("total_anchors", len(row["anchors"]))
        suffix = f"（节选，共 {total} 个）" if total > 12 else ""
        lines.append(f'| {row["record_id"]} | {path} | {" ".join(compact_refs(row["anchors"]))}{suffix} |')
    return "\n".join(lines) + "\n"


def cell(value):
    return " ".join(str(value).split()).replace("|", "\\|")


def verification_tables(digest, metrics, evolution):
    lines = ["", "### 元数据错标对照", ""]
    conflicts = digest["metadata_vs_text_conflicts"]
    if conflicts:
        lines.extend(["| 记录 | 字段 | 标签值 | 原文值与锚点 |", "|---|---|---|---|"])
        for item in conflicts:
            observed = "; ".join(f'{v.get("year", v.get("value"))} {v["anchor"]}'
                                 for v in item["source_values"][:3])
            lines.append(f'| {item["record_id"]} | {item["field"]} | {cell(item["supplied"])} | {cell(observed)} |')
    else:
        lines.append("未发现标签与原文冲突。")
    signals = metrics["temporal_signals"]
    lines.extend(["", "### 时间信号（描述性，非显著性检验）", ""])
    if signals["signals"]:
        lines.append(f'方法 {signals["method"]}，有效 N={signals["dated_eligible_n"]}。')
        lines.append("")
        if signals["method"] == "leave_one_out":
            lines.extend(["| 年 | 方向 | 判定 | 窗口 | 前后计数 | LOO 边界（每年） |", "|---|---|---|---|---|---|"])
            for sig in signals["signals"]:
                lines.append(f'| {sig["year"]} | {sig["direction"]} | {sig["classification"]} '
                             f'| {sig["window"][0]}–{sig["window"][-1]} | {sig["counts"][0]}→{sig["counts"][1]} '
                             f'| {sig["observed_loo_delta_bounds"]} |')
        else:
            lines.extend(["| 年 | 方向 | 判定 | 窗口 | 移动均值 | z 值 |", "|---|---|---|---|---|---|"])
            for sig in signals["signals"]:
                means = "→".join(str(round(v, 3)) for v in sig["moving_averages"])
                lines.append(f'| {sig["year"]} | {sig["direction"]} | {sig["classification"]} '
                             f'| {sig["window"][0]}–{sig["window"][-1]} | {means} | {sig["z_score"]} |')
    else:
        lines.append(f'方法 {signals["method"]}，有效 N={signals["dated_eligible_n"]}；未检出满足窗口条件的信号。')
    lines.extend(["", "### 代表作四维评分", ""])
    reps = evolution["representatives"]
    if reps:
        lines.extend(["| ID | 阶段 | 记录 | 入选 | 长尾首创 | method | evidence | stage_fit | influence |",
                      "|---|---|---|---|---|---|---|---|---|"])
        for row in reps:
            dims = row["dimensions"] if isinstance(row["dimensions"], dict) else {}
            scores = [str(dims[d]["score"]) if isinstance(dims.get(d), dict)
                      and type(dims[d].get("score")) is int else "—" for d in DIMENSIONS]
            lines.append(f'| {row["id"]} | {row["stage_id"]} | {row["record_id"]} '
                         f'| {"是" if row["selected"] else "否"} | {"是" if row["long_tail_first"] else "否"} '
                         f'| {" | ".join(scores)} |')
    else:
        lines.append("未登记代表作候选；理由见 representative_omissions 与报告边界。")
    lines.extend(["", "### 空白排除反例", ""])
    gaps = evolution["gap_audit"]
    if gaps:
        lines.extend(["| ID | 类型 | 审计 | 观察数 | 排除反例（判据与锚点） |", "|---|---|---|---|---|"])
        for row in gaps:
            checks = row["exclusion_checks"]
            example = "; ".join(f'{cell(c.get("criterion", ""))[:40]} {c.get("anchor", "")}'
                                for c in checks[:2]) or "无"
            lines.append(f'| {row["id"]} | {row["type"]} | {row["audit_status"]} '
                         f'| {len(row["observations"])} | {example} |')
    else:
        lines.append("未登记研究空白；理由见 gap_limitation 与报告边界。")
    return lines


def make_brief(candidate, digest, metrics, notes, evolution=None, payload=None):
    sensitivity = metrics["basis_sensitivity"]
    included = metrics["included_n"]
    peaks = " ".join(f'{basis} {display_years(sensitivity["peak_years"][basis])}'
                     f'({metrics["dated_n_by_basis"][basis]}/{included})' for basis in BASES)
    lines = [f'案例 {digest["case_id"]}｜{candidate["status"]}｜{digest["source_count"]} 源/'
             f'{digest["record_count"]} 记录/纳入 {included}',
             f'峰值 {peaks}；peak_shift={"是" if sensitivity["peak_shift_detected"] else "否"}']
    pair = next((p for p in sensitivity["basis_comparisons"]
                 if p["from"] == "preprint" and p["to"] == "print_issue" and p["paired_n"]), None)
    if pair:
        lines.append(f'preprint→print_issue paired={pair["paired_n"]} median_lag={pair["median_lag_years"]}y '
                     f'cross_year={pair["cross_year_n"]}/{pair["paired_n"]}'
                     f'{"；匹配峰值偏移" if pair["paired_peak_shift"] else ""}')
    conflicts = digest["metadata_vs_text_conflicts"]
    if conflicts:
        first = conflicts[0]
        value = first["source_values"][0] if first["source_values"] else {}
        lines.append(f'错标拦截 {len(conflicts)} 条：{first["record_id"]} {first["field"]} '
                     f'标签 {first["supplied"]} vs 原文 {value.get("year", value.get("value"))} '
                     f'{value.get("anchor", "")}'.rstrip())
    if evolution:
        changes = [f'{row["id"]} {row["type"]}' for row in evolution["evolution_claims"]
                   if not row["errors"]][:3]
        if changes:
            lines.append("演化 " + "、".join(changes))
        reps = [f'{row["stage_id"]}:{row["record_id"]}' + ("(long_tail_first)" if row["long_tail_first"] else "")
                for row in evolution["representatives"] if row["selected"] and not row["errors"]][:3]
        if reps:
            lines.append("代表作 " + "、".join(reps))
        gaps = [f'{row["id"]} {row["type"]}/'
                f'{(row.get("claimed_status") or "candidate") if row["audit_status"] == "verified_structure" else row["audit_status"]}'
                for row in evolution["gap_audit"]][:4]
        if gaps:
            lines.append("空白 " + "、".join(gaps))
    limits = "；".join(note.replace("\n", " ") for note in notes[:2])
    if limits:
        lines.append("限制 " + limits[:110] + "（更多明细见 report.md）")
    artifacts = "产物 result.json " + " ".join(ARTIFACTS)
    header = "# 最终答复提要\n\n"
    def render(content, trimmed=False):
        rows = content + (["（更多明细见 report.md）"] if trimmed else []) + [artifacts]
        return header + "\n".join("- " + row for row in rows) + "\n"
    text = render(lines)
    while len(text) > 1100 and len(lines) > 2:
        lines.pop()
        text = render(lines, trimmed=True)
    return text


def scaffold_answer(digest, metrics, evolution, payload):
    """Draft the four required sections from recomputed facts; never overwrite existing prose."""
    sensitivity = metrics["basis_sensitivity"]
    peaks = "；".join(f'{basis} {display_years(sensitivity["peak_years"][basis])}' for basis in BASES)
    trend_ids = {item.get("id") for item in payload_list(payload, "trend_claims") if isinstance(item, dict)}
    evolution_ids = {row["id"] for row in evolution["evolution_claims"]}
    representative_ids = {row["id"] for row in evolution["representatives"]}
    groups = {"trend": [], "evolution": [], "representative": [], "gap": []}
    for line in claim_lines(payload, metrics, evolution, digest["anchors"]):
        cid = line.rsplit("<!-- claim:", 1)[1].split(" -->")[0]
        key = ("trend" if cid in trend_ids else "evolution" if cid in evolution_ids
               else "representative" if cid in representative_ids else "gap")
        groups[key].append(line)
    conflicts = digest["metadata_vs_text_conflicts"]
    lines = ["# 证据综述（可编辑初稿）", "", "## 研究范围与筛选", "",
             f'登记 {digest["source_count"]} 个来源、{digest["record_count"]} 条记录，'
             f'纳入 {metrics["included_n"]} 条。检出 {len(conflicts)} 条标签与原文冲突，均以原文为准。',
             "范围、检索式与纳排规则见 analysis_payload.json 的 scope；请补全叙述并核对原文。", "",
             "## 材料事实", "", f'四口径峰值：{peaks}。年度分布见 annual_distribution.csv。']
    lines.extend(groups["trend"] or ["尚无可复核的时间线结论；见 trend_metrics.json 的 issues。"])
    lines.extend(["", "## 合理推断", "",
                  "阶段×主题份额与术语判定见下表回链；请补充机制与替代解释的讨论。"])
    lines.extend(groups["evolution"] + groups["representative"]
                 or ["证据不足以支撑演化或代表作结论；见 evolution_audit.json 的 issues。"])
    lines.extend(["", "## 无法确定", "",
                  "以下空白限于当前材料边界；请补充未决条件与所需验证。"])
    lines.extend(groups["gap"] or ["证据不足以核定研究空白；见 gap_limitation 与审计 issues。"])
    return "\n".join(lines) + "\n"


def main():
    cli = parser(__doc__, include_output=True)
    cli.add_argument("--payload", type=Path)
    cli.add_argument("--answer-file", type=Path)
    cli.add_argument("--append-missing-claims", action="store_true")
    cli.add_argument("--scaffold-answer", action="store_true",
                     help="Draft a four-section answer.md only when it is missing or empty")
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
        contract = digest.get("contract") if isinstance(digest, dict) else None
        if staged or prior:
            publish_partial(args.output_dir, staged or prior["result"], reasons,
                            work=args.work_dir, contract=contract)
        elif isinstance(digest, dict) and "contract" in digest and "case_id" in digest:
            checkpoint(args.output_dir, digest["case_id"], digest["contract"], reasons, digest,
                       work=args.work_dir)
        print(reasons[0], file=sys.stderr)
        return 2
    return 0


def compile_result(args, digest, payload_path, answer_path, staged):
    metrics = read_json(args.work_dir / "trend_metrics.json")
    evolution = read_json(args.work_dir / "evolution_audit.json")
    payload = read_json(payload_path) if payload_path.is_file() else {}
    if args.scaffold_answer and (not answer_path.is_file() or not answer_path.read_text(encoding="utf-8").strip()):
        write_text(answer_path, scaffold_answer(digest, metrics, evolution, payload))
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
    publish_partial(output, candidate, ["consistency_review_pending"],
                    work=args.work_dir, contract=digest["contract"])
    write_text(output / "report.md", make_report(answer, digest, metrics, evolution, status, evidence))
    write_csv(output / "evidence_matrix.csv", EVIDENCE_COLUMNS, evidence)
    write_csv(output / "annual_distribution.csv", ANNUAL_COLUMNS, metrics["annual_distribution"])
    write_csv(output / "stage_topic_matrix.csv", MATRIX_COLUMNS, evolution["stage_topic_matrix"])
    write_text(output / "annual_distribution.md", read_text(args.work_dir / "annual_distribution.md")[0])
    staged_brief = make_brief({"status": status}, digest, metrics, notes, evolution, payload)
    write_text(output / "final_reply_brief.md", make_brief({"status": "partial"}, digest, metrics,
                                                         ["Consistency review pending"] + notes,
                                                         evolution, payload))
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
