"""Run seven release gates. Exit 0 to publish the result or 2 to retain a partial."""
import csv
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from common import (ANCHOR, BASES, contract_ref, csv_cell, digest_bytes, normalized, parser,
                    payload_dict, payload_list, placeholder_paths, read_json, write_json, write_text)
from contract_compiler import (ARTIFACTS, EVIDENCE_COLUMNS, evidence_rows, format_metadata,
                               make_brief, proposed_status, result_object)
from corpus_digest import checkpoint, publish_partial, read_candidate
from evolution_audit import (MATRIX_COLUMNS, checked_claims, calculate as evolution_calculate,
                             present, verified_observation)
from trend_metrics import ANNUAL_COLUMNS, calculate as metric_calculate

HEADINGS = ("研究范围与筛选", "材料事实", "合理推断", "无法确定")
HEADING_ALIASES = {
    "研究范围与筛选": ("Scope and Screening", "Scope & Screening"),
    "材料事实": ("Material Facts", "Evidence Facts", "Facts from Materials"),
    "合理推断": ("Reasoned Inference", "Reasoned Inferences", "Reasonable Inference"),
    "无法确定": ("Cannot Determine", "Undetermined", "Open Uncertainties"),
}
NAMES = ("contract_and_identity", "screening_and_provenance", "year_counts_and_sensitivity",
         "report_claims_and_anchors", "evolution_representatives_and_gaps",
         "artifacts_and_recomputation", "status_and_uncertainty")
SUPPORTED_TYPES = {"null": type(None), "string": str, "array": list, "object": dict, "boolean": bool}
def is_type(value, kind):
    if kind in SUPPORTED_TYPES:
        return isinstance(value, SUPPORTED_TYPES[kind])
    if kind == "integer":
        return type(value) is int
    if kind == "number":
        return type(value) in {int, float}
    return False


def same_json(left, right):
    return json.dumps(left, sort_keys=True, ensure_ascii=False) == json.dumps(right, sort_keys=True, ensure_ascii=False)


def schema_issues(value, spec, root, path="$", depth=0, require_all=True):
    if spec is True or spec == {} or (value is None and isinstance(spec, dict) and spec.get("nullable") is True):
        return []
    if spec is False:
        return [path + ": field forbidden by contract"]
    if not isinstance(spec, dict) or depth > 30:
        return [path + ": unsupported schema or recursion depth"]
    def dive(item, sub, child=path, all_fields=require_all):
        return schema_issues(item, sub, root, child, depth + 1, all_fields)

    errors = []
    if "$ref" in spec:
        target = contract_ref(spec, root)
        errors.extend(dive(value, target) if target is not None else [path + ": unresolved schema reference"])
    if "type" in spec:
        kinds = spec["type"] if isinstance(spec["type"], list) else [spec["type"]]
        if not any(isinstance(kind, str) and is_type(value, kind) for kind in kinds):
            return errors + [path + f': expected {spec["type"]}']
    if "enum" in spec and not any(same_json(value, item) for item in spec["enum"]):
        errors.append(path + ": not in contract enum")
    if "const" in spec and not same_json(value, spec["const"]):
        errors.append(path + ": does not match contract constant")
    for key in ("allOf", "anyOf", "oneOf"):
        if key in spec:
            branches = [dive(value, child) for child in spec[key]]
            passed = sum(not branch for branch in branches)
            if key == "allOf":
                errors.extend(error for branch in branches for error in branch)
            elif (key == "anyOf" and not passed) or (key == "oneOf" and passed != 1):
                errors.append(path + f": invalid {key} branch match")
    if "not" in spec and not dive(value, spec["not"], all_fields=False):
        errors.append(path + ": matched forbidden contract branch")
    if "if" in spec:
        branch = "else" if dive(value, spec["if"], all_fields=False) else "then"
        if branch in spec:
            errors.extend(dive(value, spec[branch]))
    if isinstance(value, dict):
        properties = spec.get("properties", {})
        patterns = spec.get("patternProperties", {})
        required = set(spec.get("required", []))
        errors.extend(f"{path}/{key}: missing contract field" for key in sorted(required - value.keys()))
        for key, item in value.items():
            matches = [sub for pattern, sub in patterns.items() if re.search(pattern, key)]
            if key in properties:
                matches.append(properties[key])
            if not matches and "additionalProperties" in spec:
                matches.append(spec["additionalProperties"])
            for sub in matches:
                errors.extend(dive(item, sub, f"{path}/{key}"))
        for key, required_keys in spec.get("dependentRequired", {}).items():
            if key in value:
                errors.extend(f"{path}/{item}: required with {key}" for item in required_keys if item not in value)
    if isinstance(value, list):
        prefix = spec.get("prefixItems", [])
        for i, item in enumerate(value):
            child = prefix[i] if i < len(prefix) else spec.get("items", True)
            errors.extend(dive(item, child, f"{path}/{i}"))
        if spec.get("uniqueItems"):
            unique = {json.dumps(item, sort_keys=True, ensure_ascii=False) for item in value}
            if len(unique) != len(value):
                errors.append(path + ": repeated array items")
        if "contains" in spec:
            count = sum(not dive(item, spec["contains"], all_fields=False) for item in value)
            if not spec.get("minContains", 1) <= count <= spec.get("maxContains", len(value)):
                errors.append(path + ": invalid number of matching array items")
    if isinstance(value, str) and "pattern" in spec and not re.search(spec["pattern"], value):
        errors.append(path + ": contract regex mismatch")
    size_keys = (("minItems", "maxItems") if isinstance(value, list) else
                 ("minProperties", "maxProperties") if isinstance(value, dict) else
                 ("minLength", "maxLength") if isinstance(value, str) else ())
    if size_keys:
        min_val, max_val = spec.get(size_keys[0]), spec.get(size_keys[1])
        if ((isinstance(min_val, int) and len(value) < min_val) or
                (isinstance(max_val, int) and len(value) > max_val)):
            errors.append(path + ": contract length out of range")
    if type(value) in {int, float}:
        minimum, maximum = spec.get("minimum"), spec.get("maximum")
        exclusive_min, exclusive_max = spec.get("exclusiveMinimum"), spec.get("exclusiveMaximum")
        if ((isinstance(minimum, (int, float)) and value < minimum) or
                (isinstance(maximum, (int, float)) and value > maximum) or
                (isinstance(exclusive_min, (int, float)) and value <= exclusive_min) or
                (isinstance(exclusive_max, (int, float)) and value >= exclusive_max)):
            errors.append(path + ": contract number out of bounds")
        multiple = spec.get("multipleOf")
        if isinstance(multiple, (int, float)) and multiple > 0:
            ratio = value / multiple
            if abs(ratio - round(ratio)) > 1e-9:
                errors.append(path + ": number violates multipleOf")
    return errors


def check_contract(result, digest):
    errors = []
    if result.get("case_id") != digest["case_id"]:
        errors.append("case_id differs from staged input")
    schema = digest["contract"]["schema"]
    errors.extend(schema_issues(result, schema, schema))
    if not schema:
        fallback = Path(__file__).resolve().parents[1] / "schemas" / "result_fallback.schema.json"
        schema = read_json(fallback)
        errors.extend(schema_issues(result, schema, schema))
    return errors


def check_screening(digest, metrics, payload):
    errors = list(metrics["screening_issues"])
    errors.extend("Unfilled skeleton text at " + path for path in placeholder_paths(payload))
    scope = payload_dict(payload, "scope")
    if (not present(payload.get("research_question")) or not isinstance(scope, dict) or
        not all(present(scope.get(key)) for key in ("where", "when", "limits")) or
        not all(isinstance(scope.get(key), list) and scope[key] and all(present(item) for item in scope[key])
                for key in ("queries", "inclusion", "exclusion"))):
        errors.append("need research question, review scope, executed queries, and inclusion/exclusion rules")
    accounted = [row["record_id"] for row in digest["records"]]
    if len(set(accounted)) != len(accounted):
        errors.append("duplicate record identifiers in inventory")
    for conflict in digest["metadata_vs_text_conflicts"]:
        if not all(value.get("anchor") in digest["anchors"] for value in conflict["source_values"]):
            errors.append("metadata conflict lacks source evidence")
    for item in digest["anchors"].values():
        if item["record_id"] not in accounted or not item["locator"] or not item["path"]:
            errors.append("orphan or unlocatable source anchor")
            break
    seen = set()
    extracts = payload_list(payload, "evidence_extractions")
    if not isinstance(extracts, list):
        errors.append("evidence_extractions must be an array")
        return errors
    for extraction in extracts:
        rid = extraction.get("record_id") if isinstance(extraction, dict) else None
        if not present(rid) or rid not in accounted or rid in seen:
            errors.append("comparison evidence has an unknown or repeated record_id")
            continue
        seen.add(rid)
        fields = extraction.get("fields", {})
        limitations = extraction.get("limitations", [])
        if not isinstance(fields, dict) or not isinstance(limitations, list) or not all(
            present(limit) for limit in limitations
        ):
            errors.append(rid + ": malformed comparison fields or limitations")
            continue
        for name, item in fields.items():
            if (not present(name) or not isinstance(item, dict) or not present(item.get("value")) or
                not verified_observation(item, digest["anchors"], {rid})):
                errors.append(f"{rid}/{name}: comparison field lacks a matching source quote")
    return errors


def check_trends(digest, metrics, payload):
    errors = list(metrics["year_issues"])
    if metrics != metric_calculate(digest, payload):
        errors.append("trend metrics differ from full recomputation")
    for basis in BASES:
        rows = [row for row in metrics["annual_distribution"] if row["basis"] == basis]
        if sum(row["count"] for row in rows) != metrics["dated_n_by_basis"][basis]:
            errors.append(basis + ": annual count total does not reconcile")
        if metrics["dated_n_by_basis"][basis] + metrics["missing_n_by_basis"][basis] != metrics["included_n"]:
            errors.append(basis + ": dated + missing does not match included")
    return errors


def check_report(answer, digest, payload, metrics, evolution):
    index = digest["anchors"]
    errors = []
    for heading in HEADINGS:
        alternatives = "|".join(re.escape(name) for name in (heading,) + HEADING_ALIASES[heading])
        if not re.search(r"^#{1,6}[ \t]+(?:(?:\d+(?:\.\d+)*|[一二三四五六七八九十]+)[.、)．][ \t]*|\([一二三四五六七八九十]+\)[ \t]*)?(?:" + alternatives + r")[ \t]*$",
                         answer, re.M | re.I):
            errors.append("report missing section " + heading)
    invalid = sorted({ref for ref in ANCHOR.findall(answer) if ref not in index})
    if invalid:
        errors.append("report references nonexistent anchors: " + ", ".join(invalid))
    for cid, text, refs in checked_claims(payload, metrics, evolution, index, errors):
        marker = "<!-- claim:" + cid + " -->"
        matched = [line for line in answer.splitlines() if marker in line]
        actual = set(ANCHOR.findall(matched[0])) if len(matched) == 1 else set()
        if (len(matched) != 1 or normalized(text) not in normalized(matched[0]) or
            any(not present(ref) for ref in refs) or not set(refs) <= actual):
            errors.append(cid + ": verified synthesis claim or its anchors are absent from answer.md")
    return errors


def check_evolution(digest, metrics, evolution, payload):
    errors = list(evolution["issues"])
    if evolution != evolution_calculate(digest, metrics, payload):
        errors.append("evolution audit differs from full recomputation")
    counts = {}
    for cell in evolution["stage_topic_matrix"]:
        if cell["count"] != len(cell["record_ids"]) or cell["count"] > cell["stage_n"]:
            errors.append("invalid stage-topic denominator")
        counts.setdefault(cell["stage_id"], set()).update(cell["record_ids"])
    for rid, stage in evolution["stage_of_record"].items():
        if rid not in counts.get(stage, set()):
            errors.append(rid + ": absent from stage-topic matrix")
    return errors


def check_csv(path, fields, rows):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        if next(reader, None) != list(fields):
            return False
        expected = [[str(csv_cell(row.get(key))) if row.get(key) is not None else "" for key in fields]
                    for row in rows]
        return list(reader) == expected


def check_aggregate_counts(result, metrics):
    """Reserve corpus-wide metric names in top-level summaries, not subgroup arrays."""
    expected = {name: metrics[name] for name in ("source_count", "record_count", "included_n",
                                                 "dated_n_by_basis", "missing_n_by_basis")}
    wrappers = {"synthesis", "summary", "main_result", "research_product", "metrics", "result", "run_summary"}
    errors = []

    def visit(obj, path):
        for key, value in obj.items():
            if key in expected and not same_json(value, expected[key]):
                errors.append(f"{path}/{key}: aggregate claim disagrees with computed totals")
            if key in wrappers and isinstance(value, dict):
                visit(value, path + "/" + key)

    visit(result, "$")
    return errors


def matrix_coverage(matrix, evidence):
    required = {row["record_id"] for row in evidence}
    if isinstance(matrix, dict):
        if required == set(matrix):
            return []
        matrix = next((matrix[key] for key in ("rows", "records", "items", "entries") if key in matrix), [])
    if not isinstance(matrix, list):
        return ["evidence_matrix: need a row for each record"]
    ids = [next((row[k] for k in ("record_id", "id", "rid", "record") if isinstance(row.get(k), str)), None)
           if isinstance(row, dict) else row for row in matrix]
    if len(ids) != len(required) or not all(isinstance(i, str) for i in ids) or set(ids) != required:
        return ["evidence_matrix: cover all record IDs exactly once"]
    return []


def check_artifacts(output, work, candidate, digest, metrics, evolution, payload, payload_path):
    errors = []
    if not isinstance(candidate.get("brief"), str):
        errors.append("missing final reply brief")
    if candidate["digest_hash"] != digest_bytes((work / "corpus_digest.json").read_bytes()):
        errors.append("corpus digest changed after compilation")
    if candidate["payload_hash"] != (digest_bytes(payload_path.read_bytes()) if payload_path.is_file() else None):
        errors.append("payload changed after compilation")
    evidence = evidence_rows(digest, metrics, evolution, payload, candidate["answer"])
    expected, notes = result_object(digest, metrics, evolution, payload, candidate["answer"], evidence)
    if candidate["evidence"] != evidence or candidate["result"] != expected or candidate["notes"] != notes:
        errors.append("compiled result or evidence rows differ from current inputs")
    errors.extend(check_aggregate_counts(candidate["result"], metrics))
    canonical_payload = {"annual_distribution": metrics["annual_distribution"],
                         "basis_sensitivity": metrics["basis_sensitivity"],
                         "stage_topic_matrix": evolution["stage_topic_matrix"],
                         "evidence_matrix": evidence, "metadata_vs_text_conflicts": digest["metadata_vs_text_conflicts"]}
    for key, value in canonical_payload.items():
        mapped = candidate["result"].get(key)
        if key == "evidence_matrix" and key in candidate["result"] and mapped != evidence:
            errors.extend(matrix_coverage(mapped, evidence))
            continue
        if key in candidate["result"] and type(mapped) is type(value) and mapped != value:
            specification = digest["contract"]["fields"].get(key, {})
            # Permit an exact schema projection only if the canonical shape would fail that schema.
            if not schema_issues(value, specification, digest["contract"]["schema"],
                                 require_all=False):
                errors.append(key + ": result differs from canonical computed evidence")
    for name in ARTIFACTS:
        path = output / name
        if not path.is_file() or not path.stat().st_size:
            errors.append(name + ": missing or empty artifact")
        elif name in candidate["artifacts"] and candidate["artifacts"][name] != digest_bytes(path.read_bytes()):
            errors.append(name + ": artifact changed after compilation")
    for name, fields, rows in (("evidence_matrix.csv", EVIDENCE_COLUMNS, evidence),
                               ("annual_distribution.csv", ANNUAL_COLUMNS, metrics["annual_distribution"]),
                               ("stage_topic_matrix.csv", MATRIX_COLUMNS, evolution["stage_topic_matrix"])):
        if (output / name).is_file() and not check_csv(output / name, fields, rows):
            errors.append(name + ": exported rows do not reconcile")
    return errors


def check_status(candidate, digest, metrics, payload):
    status, notes = proposed_status(digest, metrics, payload, candidate["answer"]), candidate["notes"]
    errors = []
    contract = digest["contract"]
    for key in ("status", "run_status"):
        spec = contract["fields"].get(key, {})
        if key in candidate["result"] and candidate["result"][key] != format_metadata(key, status, spec, contract["schema"]):
            errors.append(key + " disagrees with the computed review status")
    if status == "partial" and not notes:
        errors.append("partial results require an explicit limitation")
    if payload.get("status") not in {"complete", "partial"} or not candidate["answer"].strip():
        errors.append("need an explicit status and a bounded answer report")
    if status == "complete" and (not metrics["included_n"] or digest["blocking_issues"] or
                                 any(source["status"] != "readable" for source in digest["sources"])):
        errors.append("complete status overstates available evidence")
    if digest["metadata_vs_text_conflicts"] and not any("metadata" in note.lower() or
                                                       "conflict" in note.lower() for note in notes):
        errors.append("metadata conflicts are not disclosed")
    return errors


def main():
    cli = parser(__doc__, include_output=True)
    cli.add_argument("--payload", type=Path)
    cli.add_argument("--json", action="store_true", help="Print structured gate diagnostics")
    args = cli.parse_args()
    work, out = args.work_dir, args.output_dir
    payload_path = args.payload or work / "analysis_payload.json"
    digest = metrics = None
    evolution = payload = None
    candidate = read_candidate(work)
    try:
        digest = read_json(work / "corpus_digest.json")
        if not candidate or candidate["result"].get("case_id") != digest["case_id"]:
            candidate = None
            raise ValueError("missing, corrupt or foreign candidate")
        metrics = read_json(work / "trend_metrics.json")
        evolution = read_json(work / "evolution_audit.json")
        payload = read_json(payload_path) if payload_path.is_file() else {}
        checks = [
            lambda: check_contract(candidate["result"], digest),
            lambda: check_screening(digest, metrics, payload),
            lambda: check_trends(digest, metrics, payload),
            lambda: check_report(candidate["answer"], digest, payload, metrics, evolution),
            lambda: check_evolution(digest, metrics, evolution, payload),
            lambda: check_artifacts(out, work, candidate, digest, metrics, evolution, payload, payload_path),
            lambda: check_status(candidate, digest, metrics, payload),
        ]
        gates = []
        for name, check in zip(NAMES, checks):
            try:
                errors = check()
            except (OSError, ValueError, TypeError, KeyError, AttributeError, csv.Error, re.error) as exc:
                errors = [type(exc).__name__ + ": " + str(exc)]
            gates.append({"gate": name, "passed": not errors, "errors": errors})
    except (OSError, ValueError, TypeError, KeyError) as exc:
        gates = [{"gate": name, "passed": False, "errors": ["Missing or invalid input: " + str(exc)]}
                 for name in NAMES]
    passed = all(gate["passed"] for gate in gates)
    write_json(work / "consistency_audit.json", {"passed": passed, "gates": gates})
    if passed:
        write_text(out / "final_reply_brief.md", candidate["brief"])
        write_json(out / "result.json", candidate["result"])
    else:
        notes = [f'Gate {n} {gate["gate"]}: ' + "; ".join(gate["errors"])
                 for n, gate in enumerate(gates, 1) if not gate["passed"]]
        if candidate:
            publish_partial(out, candidate["result"], notes, work=work,
                            contract=digest["contract"] if digest else None)
            if isinstance(candidate.get("notes"), list):
                notes.extend(item for item in candidate["notes"] if isinstance(item, str))
        elif digest:
            checkpoint(out, digest["case_id"], digest["contract"], notes, digest, work=work)
        if isinstance(metrics, dict) and "included_n" in metrics and digest:
            write_text(out / "final_reply_brief.md",
                       make_brief({"status": "partial"}, digest, metrics, notes, evolution, payload))
    if args.json:
        steps = {1: "核对 case.json 契约与身份后从第 1 步重跑",
                 2: "补全 screening/scope/证据引句后从第 2 步重跑",
                 3: "修正 year_resolutions 与年份口径后从第 2 步重跑",
                 4: "修正 answer.md 章节、claim 行与锚点后从第 4 步重跑",
                 5: "修正演化/代表作/空白条目后从第 3 步重跑",
                 6: "重跑第 4 步使产物与当前输入一致",
                 7: "核对状态与限制披露后从第 4 步重跑"}
        failed = [n for n, gate in enumerate(gates, 1) if not gate["passed"]]
        report = {"passed": passed, "passed_count": 7 - len(failed), "total_gates": 7,
                  "status": candidate["result"].get("status") if passed and candidate else "partial",
                  "gates": gates,
                  "next_action": "发布完成；读取 final_reply_brief.md 作最终答复" if passed
                  else steps[failed[0]] + "；失败门禁 " + ", ".join(map(str, failed))}
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(f'{sum(gate["passed"] for gate in gates)}/7 gates passed')
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(main())
