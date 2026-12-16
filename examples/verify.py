"""Replay the synthetic example from the installed package in a fresh temporary directory."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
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
    if load(output / "result.json") != expected:
        raise SystemExit("Replay differs from the expected synthetic result")
    print("Verified", output / "result.json")


if __name__ == "__main__":
    main()
