"""Recompute four year bases, publication lag and descriptive temporal signals."""
import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True
from common import (BASES, parser, payload_list, placeholder_paths, quote_in_text, read_json,
                    write_csv, write_json, write_text, year_value)

ANNUAL_COLUMNS = ("basis", "year", "count", "share_of_dated", "change_count", "growth_rate",
                  "record_ids", "anchors")


def screen(digest, payload):
    inventory = {row["record_id"]: row for row in digest["records"]}
    decisions, issues, included, works = {}, [], [], {}
    screening = payload_list(payload, "screening")
    if not isinstance(screening, list):
        return decisions, included, ["screening must be an array"]
    for decision in screening:
        if not isinstance(decision, dict):
            issues.append("Non-object screening entry")
            continue
        rid = decision.get("record_id")
        if not isinstance(rid, str) or rid not in inventory or rid in decisions:
            issues.append(f"Unknown or repeated screening record: {rid}")
            continue
        row = inventory[rid]
        decisions[rid] = decision
        state = decision.get("decision")
        refs = decision.get("anchors", [])
        valid_refs = isinstance(refs, list) and all(ref in row["anchors"] for ref in refs)
        if not isinstance(decision.get("reason"), str) or not decision["reason"].strip():
            issues.append(rid + ": missing screening reason")
        if not valid_refs or (state in {"include", "exclude", "duplicate"} and not refs):
            issues.append(rid + ": missing or foreign screening anchors")
        if state not in {"include", "exclude", "duplicate", "unreadable", "uncertain"}:
            issues.append(rid + ": invalid screening decision")
        if row["status"] == "unreadable" and state not in {"unreadable", "uncertain"}:
            issues.append(rid + ": unreadable material cannot be decided")
        if state == "unreadable" and row["status"] == "readable":
            issues.append(rid + ": source has readable material")
        if state == "include" and valid_refs and refs and row["status"] != "unreadable":
            work = row["work_id"]
            if work in works:
                issues.append(f"{rid}: duplicate included work; first is {works[work]}")
            else:
                works[work] = rid
                included.append(rid)
    for rid in sorted(set(inventory) - set(decisions)):
        issues.append(rid + ": missing screening decision")
    for rid, decision in sorted(decisions.items()):
        if decision.get("decision") == "duplicate":
            target = decision.get("duplicate_of")
            if (not isinstance(target, str) or target not in included or target == rid or
                (inventory[target]["work_id"] != inventory[rid]["work_id"] and
                 (not isinstance(decision.get("duplicate_reason"), str) or
                  not decision["duplicate_reason"].strip()))):
                issues.append(rid + ": duplicate needs included target and identity evidence")
    return decisions, sorted(included), issues


def year_resolution(digest, rows, included, payload):
    resolved, issues = {}, []
    adjudications = payload_list(payload, "year_resolutions")
    if not isinstance(adjudications, list):
        adjudications = []
        issues.append("year_resolutions must be an array")
    for item in adjudications:
        if not isinstance(item, dict):
            issues.append("Invalid year resolution entry")
            continue
        rid, basis, ref = item.get("record_id"), item.get("basis"), item.get("anchor")
        year = year_value(item.get("year"))
        quote = item.get("quote")
        key = (rid, basis) if isinstance(rid, str) and isinstance(basis, str) else None
        source = digest["anchors"].get(ref, {}) if isinstance(ref, str) else {}
        if (not key or rid not in included or basis not in BASES or not year or key in resolved or
            source.get("record_id") != rid or not isinstance(quote, str) or not quote.strip() or
            not re.search(rf"(?<!\d){year}(?!\d)", quote) or
            not quote_in_text(quote, source.get("text", "")) or
            not isinstance(item.get("reason"), str) or not item["reason"].strip()):
            issues.append(f"Invalid or unsupported year resolution: {rid}/{basis}")
            continue
        if source.get("origin") == "inline_text":
            file_years = {clue["year"] for clue in rows[rid]["year_clues"].get(basis, [])
                          if digest["anchors"][clue["anchor"]]["origin"] in {"file", "reviewed_pdf"}}
            if file_years and year not in file_years:
                issues.append(f"Inline adjudication conflicts with file year: {rid}/{basis}")
                continue
        resolved[key] = {"year": year, "anchors": [ref], "basis": basis, "origin": "source adjudication"}
    dated = {}
    for rid in included:
        assigned = {}
        ambiguous = []
        for basis in BASES:
            clues = rows[rid]["year_clues"].get(basis, [])
            years = {clue["year"] for clue in clues}
            if (rid, basis) in resolved:
                assigned[basis] = resolved[rid, basis]
            elif len(years) == 1:
                assigned[basis] = {"year": next(iter(years)), "anchors": sorted({item["anchor"] for item in clues}),
                                   "basis": basis, "origin": "labelled source"}
            elif len(years) > 1:
                ambiguous.append(basis)
        if "canonical" not in assigned and "canonical" not in ambiguous:
            for basis in ("print_issue", "online_first", "preprint"):
                if basis in assigned:
                    assigned["canonical"] = assigned[basis].copy()
                    break
        dated[rid] = {"bases": assigned, "ambiguous_bases": ambiguous}
    return dated, issues


def annual_rows(basis, dated, start, end):
    per_year = {}
    for rid, details in sorted(dated.items()):
        item = details["bases"].get(basis)
        if item:
            per_year.setdefault(item["year"], []).append((rid, item))
    count = sum(len(items) for items in per_year.values())
    rows, last = [], None
    years = range(start, end + 1) if start is not None else []
    for year in years:
        items = per_year.get(year, [])
        current = len(items)
        rows.append({"basis": basis, "year": year, "count": current,
                     "share_of_dated": round(current / count, 6) if count else None,
                     "change_count": current - last if last is not None else None,
                     "growth_rate": round((current - last) / last, 6) if last else None,
                     "record_ids": [rid for rid, _ in items],
                     "anchors": sorted({ref for _, item in items for ref in item["anchors"]})})
        last = current
    return rows


def temporal_signals(rows, incomplete):
    eligible = [row for row in rows if row["year"] not in incomplete]
    n = sum(row["count"] for row in eligible)
    method = "leave_one_out" if n < 20 else "moving_average_z_score"
    signals = []
    if method == "leave_one_out":
        for split in range(2, len(eligible) - 1):
            window = eligible[split - 2:split + 2]
            if window[-1]["year"] - window[0]["year"] != 3:
                continue
            before = sum(row["count"] for row in window[:2])
            after = sum(row["count"] for row in window[2:])
            delta = after - before
            if not delta:
                continue
            ids = [rid for row in window for rid in row["record_ids"]]
            weaker = (abs(delta) - 1) / 2
            possible = ([delta - 1] if after else []) + ([delta + 1] if before else [])
            if n > len(ids):
                possible.append(delta)
            stronger = window[2:] if delta > 0 else window[:2]
            stable = (weaker >= 0.5 and max(before, after) >= 3 and
                      all(row["count"] > min(before, after) / 2 for row in stronger))
            signals.append({"year": window[2]["year"], "direction": "rise" if delta > 0 else "fall",
                            "classification": "robust_candidate" if stable else "local_fluctuation",
                            "window": [row["year"] for row in window], "counts": [before, after],
                            "delta_per_year": delta / 2, "observed_loo_delta_bounds": [min(possible) / 2,
                                                                                     max(possible) / 2],
                            "record_ids": ids,
                            "anchors": sorted({ref for row in window for ref in row["anchors"]})})
    else:
        for split in range(3, len(eligible) - 2):
            window = eligible[split - 3:split + 3]
            if window[-1]["year"] - window[0]["year"] != 5:
                continue
            before, after = [[row["count"] for row in half] for half in (window[:3], window[3:])]
            means = [statistics.mean(before), statistics.mean(after)]
            # Unit floor prevents a flat or tiny baseline from yielding infinite scores.
            z_score = (means[1] - means[0]) / max(1, statistics.pstdev(before))
            if not z_score:
                continue
            stronger = after if z_score > 0 else before
            stable = abs(z_score) >= 2 and min(stronger) > 0 and sum(stronger) >= 6
            signals.append({"year": window[3]["year"], "direction": "rise" if z_score > 0 else "fall",
                            "classification": "robust_candidate" if stable else "local_fluctuation",
                            "window": [row["year"] for row in window], "moving_averages": means,
                            "z_score": round(z_score, 6),
                            "record_ids": [rid for row in window for rid in row["record_ids"]],
                            "anchors": sorted({ref for row in window for ref in row["anchors"]})})
    return {"method": method, "dated_eligible_n": n, "signals": signals,
            "incomplete_years": sorted(incomplete), "interpretation": "descriptive; no significance claim"}


def sensitivity(rows, dated):
    peaks, yearly = {}, {}
    for basis in BASES:
        data = [row for row in rows if row["basis"] == basis]
        maximum = max((row["count"] for row in data), default=0)
        peaks[basis] = [row["year"] for row in data if maximum and row["count"] == maximum]
        yearly[basis] = {row["year"]: row["count"] for row in data}
    pairs = []
    for left, right in (("preprint", "online_first"), ("online_first", "print_issue"),
                        ("preprint", "print_issue"), ("canonical", "online_first"),
                        ("canonical", "print_issue")):
        lags = []
        for rid, item in sorted(dated.items()):
            bases = item["bases"]
            if left in bases and right in bases:
                a, b = bases[left], bases[right]
                lags.append({"record_id": rid, "years": [a["year"], b["year"]],
                             "lag_years": b["year"] - a["year"],
                             "anchors": sorted(set(a["anchors"] + b["anchors"]))})
        left_counts, right_counts = Counter(), Counter()
        for lag in lags:
            left_counts[lag["years"][0]] += 1
            right_counts[lag["years"][1]] += 1
        paired_peaks = [sorted(year for year, count in counts.items() if count == max(counts.values()))
                        for counts in (left_counts, right_counts)]
        cross_year = sum(lag["lag_years"] != 0 for lag in lags)
        pairs.append({"from": left, "to": right, "paired_n": len(lags),
                      "cross_year_n": cross_year,
                      "cross_year_fraction": round(cross_year / len(lags), 6) if lags else None,
                      "negative_lag_n": sum(lag["lag_years"] < 0 for lag in lags),
                      "median_lag_years": statistics.median([lag["lag_years"] for lag in lags]) if lags else None,
                      "paired_peak_years": paired_peaks,
                      "paired_peak_shift": bool(lags and paired_peaks[0] != paired_peaks[1]),
                      "records": lags})
    changed = [basis for basis in BASES[1:] if peaks[basis] and peaks["canonical"] and
               peaks[basis] != peaks["canonical"]]
    return {"peak_years": peaks, "peak_shift_detected": bool(changed), "shifted_bases": changed,
            "paired_peak_shift_detected": any(pair["paired_peak_shift"] for pair in pairs),
            "basis_comparisons": pairs,
            "count_deltas_vs_canonical": {basis: {str(year): count - yearly["canonical"][year]
                                                 for year, count in yearly[basis].items()
                                                 if count != yearly["canonical"][year]}
                                          for basis in BASES[1:]}}


def calculate(digest, payload):
    decisions, included, issues = screen(digest, payload)
    issues.extend("Unfilled skeleton text at " + path for path in placeholder_paths(payload))
    inventory = {row["record_id"]: row for row in digest["records"]}
    dated, year_issues = year_resolution(digest, inventory, included, payload)
    years = [item["year"] for value in dated.values() for item in value["bases"].values()]
    incomplete_values = payload_list(payload, "incomplete_years")
    incomplete = {year_value(value) for value in incomplete_values} if isinstance(incomplete_values, list) else {None}
    if None in incomplete:
        year_issues.append("Invalid incomplete_years")
        incomplete.discard(None)
    if incomplete and not str(payload.get("incomplete_years_reason", "")).strip():
        year_issues.append("Missing rationale for incomplete_years")
    first, last = (min(years), max(years)) if years else (None, None)
    rows = [row for basis in BASES for row in annual_rows(basis, dated, first, last)]
    by_basis = {basis: sum(basis in date["bases"] for date in dated.values()) for basis in BASES}
    return {"source_count": digest["source_count"], "record_count": digest["record_count"],
            "included_ids": included, "included_n": len(included),
            "screening_counts": dict(sorted(Counter(item.get("decision") for item in decisions.values()
                                                    if isinstance(item.get("decision"), str)).items())),
            "screening_issues": issues, "year_issues": year_issues, "record_years": dated,
            "unknown_canonical_ids": [rid for rid in included if "canonical" not in dated[rid]["bases"]],
            "dated_n_by_basis": by_basis,
            "missing_n_by_basis": {basis: len(included) - n for basis, n in by_basis.items()},
            "annual_distribution": rows, "basis_sensitivity": sensitivity(rows, dated),
            "temporal_signals": temporal_signals([row for row in rows if row["basis"] == "canonical"],
                                                 incomplete)}


def write_metrics(directory, result):
    write_json(directory / "trend_metrics.json", result)
    rows = result["annual_distribution"]
    write_csv(directory / "annual_distribution.csv", ANNUAL_COLUMNS, rows)
    title = "# 年度分布\n\n年份缺失和不完整年度见 trend_metrics.json。占比以本口径有年份的纳入记录为分母。\n"
    lines = [title, "| 口径 | 年份 | 数量 | 占比 | 来源锚点 |", "|---|---:|---:|---:|---|"]
    lines.extend(f'| {row["basis"]} | {row["year"]} | {row["count"]} | '
                 f'{row["share_of_dated"] if row["share_of_dated"] is not None else "—"} | '
                 f'{" ".join(row["anchors"])} |' for row in rows)
    write_text(directory / "annual_distribution.md", "\n".join(lines) + "\n")


def main():
    cli = parser(__doc__)
    cli.add_argument("--payload", type=Path)
    cli.add_argument("--json", action="store_true", help="Print a structured diagnostic summary")
    args = cli.parse_args()
    payload = args.payload or args.work_dir / "analysis_payload.json"
    result = calculate(read_json(args.work_dir / "corpus_digest.json"), read_json(payload) if payload.exists() else {})
    write_metrics(args.work_dir, result)
    if args.json:
        summary = {"included_n": result["included_n"], "dated_n_by_basis": result["dated_n_by_basis"],
                   "peak_years": result["basis_sensitivity"]["peak_years"],
                   "peak_shift_detected": result["basis_sensitivity"]["peak_shift_detected"],
                   "temporal_method": result["temporal_signals"]["method"],
                   "temporal_signals_n": len(result["temporal_signals"]["signals"]),
                   "unknown_canonical_ids": result["unknown_canonical_ids"],
                   "ambiguous_year_records": {rid: details["ambiguous_bases"]
                                              for rid, details in result["record_years"].items()
                                              if details["ambiguous_bases"]},
                   "screening_issues": result["screening_issues"][:20],
                   "year_issues": result["year_issues"][:20],
                   "truncated_issues_n": max(0, len(result["screening_issues"]) - 20)
                                         + max(0, len(result["year_issues"]) - 20)}
        print(json.dumps(summary, ensure_ascii=False))
    else:
        print(f'{result["included_n"]} records included; {result["dated_n_by_basis"]}')


if __name__ == "__main__":
    main()
