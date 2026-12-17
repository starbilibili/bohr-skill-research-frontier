"""Replay the synthetic example from the installed package in a fresh temporary directory."""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TABLES = ("元数据错标对照", "时间信号", "代表作四维评分", "空白排除反例")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--keep-out", type=Path, help="Copy the verified output artifacts into this directory")
    args = cli.parse_args()
    demo = Path(tempfile.mkdtemp(prefix="trend-demo-"))
    work, output = demo / "work", demo / "output"
    print(f"Replay directory: {demo}", flush=True)

    def run(script, *extra):
        subprocess.run([sys.executable, "-B", HERE.parent / "scripts" / (script + ".py"),
                        "--work-dir", work, *extra], check=True)

    run("corpus_digest", "--input-dir", HERE / "minimal_case", "--output-dir", output)
    replay = load(HERE / "minimal_case_replay.json")
    (work / "analysis_payload.json").write_text(json.dumps(replay["payload"], ensure_ascii=False), encoding="utf-8")
    (work / "answer.md").write_text(replay["answer"], encoding="utf-8")
    run("trend_metrics")
    run("evolution_audit")
    run("contract_compiler", "--output-dir", output)
    run("consistency_auditor", "--output-dir", output)
    expected = load(HERE / "sample_outputs/expected_result_example.json")
    expected.pop("_example_notice")
    result = load(output / "result.json")
    if result != expected:
        raise SystemExit("Replay differs from the expected synthetic result")
    print("Verified", output / "result.json")
    report = (output / "report.md").read_text(encoding="utf-8")
    brief = (output / "final_reply_brief.md").read_text(encoding="utf-8")
    peaks = result.get("basis_sensitivity", {}).get("peak_years", {})
    included = result.get("synthesis", {}).get("included_n", "n/a")
    tables = sum(heading in report for heading in TABLES)
    print(f"Summary: status={result.get('status')} | included={included} | "
          f"preprint peak {peaks.get('preprint')} vs canonical peak {peaks.get('canonical')} | "
          f"verification tables {tables}/4 | brief {len(brief)} chars (limit 1100)")
    if tables != 4 or len(brief) > 1100:
        raise SystemExit("Report tables or brief budget regressed")
    if args.keep_out:
        args.keep_out.mkdir(parents=True, exist_ok=True)
        shutil.copytree(output, args.keep_out, dirs_exist_ok=True)
        print(f"Kept artifacts: {args.keep_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
