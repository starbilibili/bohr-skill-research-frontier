"""Verify evolution, representative works and exclusion-evidenced gaps."""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
from common import (BASES, DIMENSIONS, GAP_TYPES, normalized, parser, payload_dict, payload_list,
                    placeholder_paths, read_json, write_csv, write_json, quote_in_text, write_text, year_value)

MATRIX_COLUMNS = ("stage_id", "topic_id", "count", "stage_n", "share", "record_ids", "anchors")
EVOLUTION_TYPES = {"emergence", "merge", "split", "decline", "drift", "polysemy", "continuity"}


def present(value):
    return isinstance(value, str) and bool(value.strip())


def objects(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def identifiers(value):
    return [item for item in value if present(item)] if isinstance(value, list) else []


def index_objects(payload, key, issues):
    entries = payload_list(payload, key)
    result = {}
    if not isinstance(entries, list):
        issues.append(key + ": expected an array")
        return result
    for position, item in enumerate(entries):
        identifier = item.get("id") if isinstance(item, dict) else None
        if not present(identifier) or identifier in result:
            issues.append(f"{key}[{position}]: missing or repeated id {identifier!r}")
        else:
            result[identifier] = item
    return result


def anchor_set(anchors, index, allowed=None):
    refs = identifiers(anchors)
    return bool(refs and len(refs) == len(anchors) and all(
        ref in index and (allowed is None or index[ref]["record_id"] in allowed) for ref in refs))


def verified_observation(entry, index, allowed=None, require_term=False):
    ref, quote = entry.get("anchor"), entry.get("quote")
    if not present(ref) or not anchor_set([ref], index, allowed) or not present(quote):
        return False
    term = entry.get("term")
    return (quote_in_text(quote, index[ref]["text"]) and
            (not require_term or (present(term) and quote_in_text(term, quote))))


def stage_topic(payload, metrics, index, issues):
    stages = index_objects(payload, "stages", issues)
    topics = index_objects(payload, "topics", issues)
    windows, stage_of = [], {}
    included = set(metrics["included_ids"])
    for stage_id, stage in stages.items():
        start, end = year_value(stage.get("start_year")), year_value(stage.get("end_year"))
        if stage_id == "undated" or not start or not end or start > end:
            issues.append(stage_id + ": invalid stage window")
            continue
        if not present(stage.get("label")) or not present(stage.get("reason")):
            issues.append(stage_id + ": missing label or stage rationale")
        windows.append((start, end, stage_id))
    windows.sort()
    for first, second in zip(windows, windows[1:]):
        if first[1] >= second[0]:
            issues.append(f"{first[2]} and {second[2]}: overlapping stages")
    for topic_id, topic in topics.items():
        if topic_id == "unassigned" or not present(topic.get("label")) or not present(topic.get("definition")):
            issues.append(topic_id + ": missing or reserved topic definition")
    for rid in sorted(included):
        canonical = metrics["record_years"][rid]["bases"].get("canonical")
        if not canonical:
            stage_of[rid] = "undated"
            continue
        matches = [stage for start, end, stage in windows if start <= canonical["year"] <= end]
        if len(matches) != 1:
            issues.append(rid + ": dated record belongs to zero or multiple stages")
            stage_of[rid] = "undated"
        else:
            stage_of[rid] = matches[0]

    tags = defaultdict(dict)
    for assignment in objects(payload_list(payload, "topic_assignments")):
        rid, topic = assignment.get("record_id"), assignment.get("topic_id")
        refs = assignment.get("anchors")
        if (not present(rid) or rid not in included or not present(topic) or topic not in topics or
            topic in tags[rid] or not anchor_set(refs, index, {rid}) or not present(assignment.get("reason"))):
            issues.append(f"Invalid, duplicate or unsupported topic assignment: {rid}/{topic}")
            continue
        tags[rid][topic] = sorted(set(refs))
    omit_topics = payload_dict(payload, "topic_omissions")
    for rid in sorted(included):
        if (not tags[rid] and
            not (isinstance(omit_topics, dict) and present(omit_topics.get(rid)))):
            issues.append(rid + ": no topic assignment or reasoned omission")
    matrix = []
    for stage in [item[2] for item in windows] + (["undated"] if "undated" in stage_of.values() else []):
        stage_records = sorted(rid for rid in included if stage_of[rid] == stage)
        stage_topics = sorted(set(topics) | ({"unassigned"} if any(not tags[rid] for rid in stage_records) else set()))
        for topic in stage_topics:
            matched = [rid for rid in stage_records if topic in tags[rid] or
                       (topic == "unassigned" and not tags[rid])]
            anchors = sorted({ref for rid in matched for ref in tags[rid].get(topic, [])})
            matrix.append({"stage_id": stage, "topic_id": topic, "count": len(matched),
                           "stage_n": len(stage_records), "share": round(len(matched) / len(stage_records), 6)
                           if stage_records else None, "record_ids": matched, "anchors": anchors})
    return matrix, stage_of, stages, tags, [item[2] for item in windows]


def check_changes(payload, index, stage_of, stage_order, tags, matrix, included, issues):
    changes = index_objects(payload, "evolution_claims", issues)
    output = []
    rule_path = Path(__file__).resolve().parents[1] / "resources" / "terminology_drift_patterns.json"
    patterns = read_json(rule_path)["types"]
    positions = {stage: i for i, stage in enumerate(stage_order)}
    cells = {(cell["stage_id"], cell["topic_id"]): cell for cell in matrix}
    for cid, claim in changes.items():
        kind = claim.get("type")
        observations = objects(claim.get("observations"))
        errors = []
        if not present(kind) or kind not in EVOLUTION_TYPES or not present(claim.get("claim")):
            errors.append("missing recognized change type or claim")
        if not present(claim.get("mechanism")) or not present(claim.get("boundary")):
            errors.append("state the comparison mechanism and alternative explanation")
        if len(observations) < 2:
            errors.append("observations: need at least two source passages")
        for i, o in enumerate(observations):
            label = f'observations[{i}] {o.get("anchor")}'
            if not verified_observation(o, index, included, require_term=True):
                errors.append(label + ": check included anchor, exact quote and term within quote")
            for field in ("concept", "context"):
                if not present(o.get(field)):
                    errors.append(label + ": missing " + field)
        if present(kind) and kind in patterns and claim.get("comparison_axis") not in patterns[kind]["axes"]:
            errors.append("comparison_axis must be one of " + ", ".join(patterns[kind]["axes"]))
        if not errors:
            rids = [index[o["anchor"]]["record_id"] for o in observations]
            periods = [stage_of[rid] for rid in rids]
            terms = {normalized(o["term"]) for o in observations}
            meanings = {normalized(o["concept"]) for o in observations}
            if len(set(rids)) < 2:
                errors.append("observations refer to the same record")
            if kind != "polysemy" and (any(stage not in positions for stage in periods) or
                                      positions.get(periods[0], 0) >= positions.get(periods[-1], 0)):
                errors.append("provide dated before/after observations in ascending stage order")
            if kind == "drift" and (len(terms) < 2 or len(meanings) != 1):
                errors.append("drift requires different terms with a shared evidenced meaning")
            if kind == "polysemy" and (len(terms) != 1 or len(meanings) < 2 or
                                      len({normalized(o["context"]) for o in observations}) < 2):
                errors.append("polysemy requires the same term with distinct meanings and contexts")
            if kind in {"emergence", "decline", "merge", "split"}:
                before, after = identifiers(claim.get("from_topics")), identifiers(claim.get("to_topics"))
                left, right = periods[0], periods[-1]
                if (not before or not after or any((left, topic) not in cells for topic in before) or
                    any((right, topic) not in cells for topic in after)):
                    errors.append("name matrix topics and periods supporting the change")
                elif kind in {"emergence", "decline"}:
                    topic = before[0]
                    baseline = cells[left, topic]["share"]
                    later = cells.get((right, topic), {}).get("share")
                    if (before != after or len(before) != 1 or baseline is None or later is None or
                        (kind == "emergence" and not (baseline == 0 and later > 0)) or
                        (kind == "decline" and not (baseline > later)) or
                        (kind == "emergence" and topic not in tags[rids[-1]]) or
                        (kind == "decline" and topic not in tags[rids[0]])):
                        errors.append("the matrix and source topics do not support the claimed direction")
                else:
                    cardinality = ((len(set(before)) >= 2 and len(after) == 1) if kind == "merge"
                                   else (len(before) == 1 and len(set(after)) >= 2))
                    linked = all(any(topic in tags[rid] and stage_of[rid] == period for rid in rids)
                                 for period, requested in ((left, before), (right, after)) for topic in requested)
                    if not cardinality or not linked:
                        errors.append("merge/split requires evidenced many-to-one/one-to-many topics")
        output.append({"id": cid, "type": kind, "status": "verified_structure" if not errors else "unsupported",
                       "claim": claim.get("claim"), "observations": observations, "errors": errors})
        issues.extend(f"{cid}: {error}" for error in errors)
    return output


def check_representatives(payload, index, stage_of, included, issues):
    entries = index_objects(payload, "representatives", issues)
    outcomes, represented = [], set()
    long_tail = []
    for cid, candidate in entries.items():
        errors = []
        rid, stage = candidate.get("record_id"), candidate.get("stage_id")
        scores = candidate.get("dimensions", {})
        if not present(rid) or rid not in included or not present(stage) or stage_of.get(rid) != stage:
            errors.append("work must be included in its computed stage")
        if not present(candidate.get("claim")) or not present(candidate.get("selection_reason")):
            errors.append("need an explicit claim and comparison-based selection rationale")
        if not isinstance(scores, dict):
            scores = {}
        for dimension in DIMENSIONS:
            item = scores.get(dimension, {})
            if (not isinstance(item, dict) or type(item.get("score")) is not int or
                not 0 <= item["score"] <= 2 or not present(item.get("reason"))):
                errors.append(dimension + ": require a reason and integer score 0–2")
                continue
            allowed = {rid} if present(rid) and dimension != "influence" else included
            if item["score"] > 0 and not anchor_set(item.get("anchors"), index, allowed):
                errors.append(dimension + ": positive score requires eligible source anchors")
            if dimension == "influence" and item["score"] == 2 and anchor_set(item.get("anchors"), index, included):
                if not any(index[ref]["record_id"] != rid for ref in item["anchors"]):
                    errors.append("strong influence requires independent uptake evidence")
        selected = candidate.get("selected")
        if type(selected) is not bool:
            errors.append("selected must be a boolean")
        is_long_tail = candidate.get("long_tail_first") is True
        if is_long_tail:
            early = candidate.get("priority_evidence", {})
            if (not isinstance(early, dict) or not present(early.get("scope")) or
                not verified_observation(early, index, {rid} if present(rid) else set()) or
                not isinstance(scores.get("method"), dict) or scores["method"].get("score") != 2):
                errors.append("first-in-corpus claim requires scoped priority and strong method evidence")
            if selected is False and not present(candidate.get("nonselection_reason")):
                errors.append("long-tail work cannot disappear without an explicit evidence-based rationale")
        if selected and not errors:
            represented.add(stage)
        if is_long_tail and not errors:
            long_tail.append({"record_id": rid, "selected": selected, "stage_id": stage,
                              "reason": candidate.get("selection_reason") if selected
                              else candidate.get("nonselection_reason")})
        if selected is False and not present(candidate.get("nonselection_reason")):
            errors.append("unselected candidates require a reason")
        refs = sorted({ref for score in scores.values() if isinstance(score, dict)
                       for ref in identifiers(score.get("anchors"))})
        outcomes.append({"id": cid, "record_id": rid, "stage_id": stage, "selected": selected,
                         "long_tail_first": is_long_tail, "claim": candidate.get("claim"), "anchors": refs,
                         "dimensions": scores, "selection_reason": candidate.get("selection_reason"),
                         "nonselection_reason": candidate.get("nonselection_reason"), "errors": errors})
        issues.extend(f"{cid}: {error}" for error in errors)
    omissions = payload_dict(payload, "representative_omissions")
    for stage in sorted(set(stage_of.values()) - represented):
        if not isinstance(omissions, dict) or not present(omissions.get(stage)):
            issues.append(stage + ": no audited representative or reasoned omission")
    return outcomes, long_tail


def check_gaps(payload, digest, included, issues):
    entries = index_objects(payload, "gaps", issues)
    index = digest["anchors"]
    outcomes = []
    for cid, gap in entries.items():
        errors = []
        kind, status = gap.get("type"), gap.get("status")
        evidence = objects(gap.get("observations"))
        excluded = objects(gap.get("exclusion_checks"))
        search = gap.get("search", {})
        if kind not in GAP_TYPES or status not in {"supported", "candidate", "undetermined"}:
            errors.append("invalid gap type or status")
        if not present(gap.get("claim")) or not present(gap.get("scope")) or not present(gap.get("uncertainty")):
            errors.append("need a bounded claim, scope and uncertainty")
        if (not isinstance(search, dict) or not all(present(search.get(key)) for key in ("where", "when", "limits"))
            or not identifiers(search.get("queries")) or not identifiers(search.get("exclusion_rules"))):
            errors.append("log executed scope, queries, dates, exclusion rules and limits")
        known = {record["record_id"] for record in digest["records"]}
        checked = set(identifiers(search.get("checked_record_ids"))) if isinstance(search, dict) else set()
        if not checked <= known:
            errors.append("search references unknown records")
        for key, rows, allowed, fields in (
            ("observations", evidence, included & checked, ("finding", "role")),
            ("exclusion_checks", excluded, checked, ("criterion", "reason")),
        ):
            for i, item in enumerate(rows):
                label = f'{key}[{i}] {item.get("anchor")}'
                if not verified_observation(item, index, allowed):
                    errors.append(label + ": check record eligibility, checked_record_ids, anchor and quote")
                for field in fields:
                    if not present(item.get(field)):
                        errors.append(label + ": missing " + field)
        if status == "supported":
            records = {index[o["anchor"]]["record_id"] for o in evidence
                       if verified_observation(o, index, included & checked)}
            if len(records) < 2:
                errors.append("observations: need two independent included records")
            if not excluded:
                errors.append("exclusion_checks: supply a quoted alternative with criterion and reason")
            if included - checked:
                errors.append("search.checked_record_ids missing " + ", ".join(sorted(included - checked)))
            required = {
                "recurring_question": {"open_question"},
                "method_failure": {"failure", "constraint"},
                "unresolved_conflict": {"supports", "contradicts"},
                "coverage_boundary": {"covered", "out_of_scope"},
            }.get(kind, set())
            roles = {o["role"] for o in evidence if present(o.get("role"))}
            if required - roles:
                errors.append("observations missing role(s): " + ", ".join(sorted(required - roles)))
            if kind in {"unresolved_conflict", "method_failure"} and not present(gap.get("comparison_axis")):
                errors.append("comparison_axis: describe the matched outcome or constraint")
        outcomes.append({"id": cid, "type": kind, "claimed_status": status,
                         "audit_status": "verified_structure" if not errors else "unsupported",
                         "claim": gap.get("claim"), "scope": gap.get("scope"), "search": search,
                         "uncertainty": gap.get("uncertainty"), "observations": evidence,
                         "exclusion_checks": excluded, "errors": errors})
        issues.extend(f"{cid}: {error}" for error in errors)
    return outcomes


def calculate(digest, metrics, payload):
    index = digest["anchors"]
    included = set(metrics["included_ids"])
    issues = []
    issues.extend("Unfilled skeleton text at " + path for path in placeholder_paths(payload))
    matrix, stage_of, stages, tags, order = stage_topic(payload, metrics, index, issues)
    evolution = check_changes(payload, index, stage_of, order, tags, matrix, included, issues)
    representatives, long_tail = check_representatives(payload, index, stage_of, included, issues)
    gaps = check_gaps(payload, digest, included, issues)
    for field, entries in (("evolution", evolution), ("representative", representatives), ("gap", gaps)):
        if not entries and not present(payload.get(field + "_limitation")):
            issues.append(field + ": no entries or explicit limitation")
    return {"issues": issues, "stage_of_record": stage_of, "stages": stages,
            "stage_topic_matrix": matrix, "evolution_claims": evolution, "representatives": representatives,
            "long_tail_audit": long_tail, "gap_audit": gaps}


def trend_claim_refs(claim, metrics):
    kind = claim.get("type")
    if kind == "annual_count":
        rows = [row for row in metrics["annual_distribution"] if row["basis"] == claim.get("basis")
                and row["year"] == claim.get("year") and row["count"] == claim.get("count")]
        return set(rows[0]["anchors"]) if rows else set()
    if kind == "peak_shift":
        sensitivity = metrics["basis_sensitivity"]
        a, b = claim.get("from_basis"), claim.get("to_basis")
        if a not in BASES or b not in BASES or a == b:
            return set()
        peaks = sensitivity["peak_years"]
        if not peaks[a] or not peaks[b] or peaks[a] == peaks[b]:
            return set()
        if peaks[a] != claim.get("from_years") or peaks[b] != claim.get("to_years"):
            return set()
        return {ref for row in metrics["annual_distribution"] if row["basis"] in (a, b) and
                row["year"] in peaks[row["basis"]] for ref in row["anchors"]}
    if kind == "temporal_signal":
        return {ref for signal in metrics["temporal_signals"]["signals"]
                if signal["year"] == claim.get("year") and signal["direction"] == claim.get("direction")
                and signal["classification"] == claim.get("classification") for ref in signal["anchors"]}
    return set()


def checked_claims(payload, metrics, evolution, index, errors):
    expected = []
    for item in objects(payload_list(payload, "trend_claims")):
        previous = len(errors)
        available = trend_claim_refs(item, metrics)
        refs = item.get("anchors")
        if not anchor_set(refs, index) or not set(refs) <= available:
            errors.append(str(item.get("id")) + ": trend claim lacks a matching metric or source anchor")
        elif item.get("type") == "peak_shift":
            for basis, years in ((item["from_basis"], item["from_years"]), (item["to_basis"], item["to_years"])):
                if not any(row["basis"] == basis and row["year"] in years and set(refs) & set(row["anchors"])
                           for row in metrics["annual_distribution"]):
                    errors.append(str(item.get("id")) + ": cite both bases for a peak comparison")
        if len(errors) == previous:
            expected.append((item.get("id"), item.get("claim"), refs if isinstance(refs, list) else []))
    if metrics["dated_n_by_basis"]["canonical"] and not objects(payload_list(payload, "trend_claims")):
        errors.append("dated corpus needs at least one checked timeline claim")
    for entry in evolution["evolution_claims"] + evolution["gap_audit"]:
        if entry["errors"]:
            continue
        refs = [o.get("anchor") for o in entry["observations"] + entry.get("exclusion_checks", [])]
        expected.append((entry["id"], entry["claim"], refs))
    for entry in evolution["representatives"]:
        if entry["selected"] and not entry["errors"]:
            expected.append((entry["id"], entry["claim"], entry["anchors"]))
    seen = set()
    for cid, text, refs in expected:
        if not present(cid) or not re.fullmatch(r"[A-Za-z0-9_-]+", cid) or cid in seen or not present(text):
            errors.append(f"{cid!r}: need unique ASCII claim ID and claim text")
            continue
        seen.add(cid)
        yield cid, text, list(dict.fromkeys(refs))


def claim_lines(payload, metrics, evolution, index):
    errors = []
    for cid, text, refs in checked_claims(payload, metrics, evolution, index, errors):
        yield f'- {" ".join(text.split())} {" ".join(refs)} <!-- claim:{cid} -->'


GAP_ROLES = {"recurring_question": ["open_question"], "method_failure": ["failure", "constraint"],
             "unresolved_conflict": ["supports", "contradicts"],
             "coverage_boundary": ["covered", "out_of_scope"]}


def fix_hint(issue):
    text = issue.lower()
    if "unfilled skeleton" in text:
        return "用真实原文证据替换空字段或占位文本后从第 2 步重跑"
    if "overlapping stages" in text:
        return "调整 start_year/end_year 使阶段窗口严格不重叠"
    if "no topic assignment" in text:
        return "补 topic_assignments，或在 topic_omissions[record_id] 写明归类不能的理由"
    if "no audited representative" in text:
        return "补 representatives，或在 representative_omissions[stage_id] 写明无法选出的理由"
    if "missing role" in text:
        return "按 gaps[].type 补齐 observations[].role，合法组合见 patch_hints.gap_roles"
    if "comparison_axis" in text:
        return "comparison_axis 取 operational_definition/method/object/outcome/scale/mechanism"
    if "checked_record_ids" in text:
        return "search.checked_record_ids 必须覆盖全部纳入记录"
    if "exclusion_checks" in text:
        return "补一条带 criterion 与 reason 的原文排除反例"
    if "quote" in text or "anchor" in text:
        return "核对 anchor 属于对应记录，quote 为锚点原文连续短句"
    return "按 message 定位条目，核对必填字段、枚举与证据后重跑"


def json_report(result):
    issues = result["issues"]
    structured = [{"scope": issue.split(":", 1)[0].strip(), "id": issue.split(":", 1)[0].strip(),
                   "message": issue, "fix_hint": fix_hint(issue)} for issue in issues[:40]]
    return {"issues_n": len(issues), "structured_issues": structured,
            "truncated_issues_n": max(0, len(issues) - 40),
            "stage_topic_cells": len(result["stage_topic_matrix"]),
            "evolution_claims_n": len(result["evolution_claims"]),
            "representatives_n": len(result["representatives"]), "gaps_n": len(result["gap_audit"]),
            "patch_hints": {"evolution_types": sorted(EVOLUTION_TYPES), "gap_types": list(GAP_TYPES),
                            "gap_status": ["supported", "candidate", "undetermined"],
                            "gap_roles": GAP_ROLES, "dimensions": list(DIMENSIONS),
                            "comparison_axes": ["operational_definition", "method", "object",
                                                "outcome", "scale", "mechanism"],
                            "omission_keys": ["topic_omissions", "representative_omissions",
                                              "evolution_limitation", "representative_limitation",
                                              "gap_limitation"]}}


def main():
    cli = parser(__doc__)
    cli.add_argument("--payload", type=Path)
    cli.add_argument("--json", action="store_true", help="Print structured issues and repair hints")
    args = cli.parse_args()
    payload = args.payload or args.work_dir / "analysis_payload.json"
    digest = read_json(args.work_dir / "corpus_digest.json")
    metrics = read_json(args.work_dir / "trend_metrics.json")
    data = read_json(payload) if payload.exists() else {}
    result = calculate(digest, metrics, data)
    snippet = claim_lines(data, metrics, result, digest["anchors"])
    write_text(args.work_dir / "verified_claims_snippet.md", "".join(line + "\n" for line in snippet))
    write_json(args.work_dir / "evolution_audit.json", result)
    write_csv(args.work_dir / "stage_topic_matrix.csv", MATRIX_COLUMNS, result["stage_topic_matrix"])
    if args.json:
        print(json.dumps(json_report(result), ensure_ascii=False))
    else:
        for issue in result["issues"]:
            print(issue, file=sys.stderr)
        print(f'{len(result["stage_topic_matrix"])} stage-topic cells; {len(result["issues"])} audit issues')


if __name__ == "__main__":
    main()
