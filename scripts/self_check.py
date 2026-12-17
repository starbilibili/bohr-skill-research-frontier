"""Offline package, documentation and end-to-end self-check with a core SHA-256 fingerprint."""
import argparse
import hashlib
import json
import os
import py_compile
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
EXAMPLE = ROOT / "examples" / "minimal_case"
REPLAY = ROOT / "examples" / "minimal_case_replay.json"
EXPECTED = ROOT / "examples" / "sample_outputs" / "expected_result_example.json"
REPO_URL = "https://github.com/starbilibili/bohr-skill-research-frontier"
SECRET_PATTERNS = [rb"-----BEGIN [A-Z ]*PRIVATE KEY-----", rb"(?:AKIA|ASIA)[A-Z0-9]{16}\b",
                   rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{35,}|"
                   rb"xox[bpars]-[A-Za-z0-9-]{15,}|sk-(?:proj-)?[A-Za-z0-9_-]{20,}|"
                   rb"AIza[A-Za-z0-9_-]{35})\b",
                   rb"(?i)\b(?:https?|postgres(?:ql)?|mongodb)://[^/\s:@]+:[^/\s@]+@"]
HOST_PATTERNS = [rb"/(?:Users|home)/", rb"(?<![A-Za-z0-9])[A-Za-z]:" + bytes([92, 92])]


class Checks:
    def __init__(self):
        self.failures = []

    def check(self, condition, label, hint):
        if not condition:
            self.failures.append(f"{label} — fix: {hint}")
        return bool(condition)


def make_writable(root):
    for path in [root, *sorted(root.rglob("*"))]:
        if path.is_symlink():
            continue
        for attribute in ("system.posix_acl_default", "system.posix_acl_access"):
            try:
                os.removexattr(path, attribute, follow_symlinks=False)
            except OSError:
                pass
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IRUSR | stat.S_IWUSR | (stat.S_IXUSR if path.is_dir() else 0))


def run_script(name, work, out, extra=(), stdlib=False, source=None):
    command = [sys.executable, "-B", str(SCRIPTS / (name + ".py")), "--work-dir", str(work)]
    if name in {"corpus_digest", "contract_compiler", "consistency_auditor"}:
        command.extend(("--output-dir", str(out)))
    if source is not None:
        command.extend(("--input-dir", str(source)))
    command.extend(extra)
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    if stdlib:
        env["TREND_STDLIB_ONLY"] = "1"
    return subprocess.run(command, capture_output=True, text=True, timeout=180, env=env, check=False)


def check_package(t):
    paths = sorted(ROOT.rglob("*"))
    files = [path for path in paths if path.is_file() and not path.is_symlink()]
    t.check(len(files) <= 50, "file count <= 50", "remove non-deliverable files")
    t.check(all(path.stat().st_size <= 500_000 for path in files), "per-file <= 500 KB", "split or trim large files")
    t.check(sum(path.stat().st_size for path in files) <= 2_000_000, "total <= 2 MB", "trim package size")
    t.check(not any(path.is_symlink() for path in paths), "zero symlinks", "replace symlinks with real files")
    t.check(not any(set(path.relative_to(ROOT).parts) & {"__pycache__", ".DS_Store"} or
                    path.suffix in {".pyc", ".pyo"} for path in paths), "zero cache files", "delete cache artifacts")
    for path in files:
        raw = path.read_bytes()
        label = path.relative_to(ROOT).as_posix()
        try:
            value = raw.decode("utf-8")
        except UnicodeError:
            t.check(False, label + " is UTF-8", "re-save the file as UTF-8 text")
            continue
        t.check(not any((ord(char) < 32 and char not in "\t\n\r") or 127 <= ord(char) <= 159 for char in value),
                label + " has no binary controls", "remove binary or control characters")
        t.check(not any(re.search(pattern, raw) for pattern in SECRET_PATTERNS + HOST_PATTERNS),
                label + " has no secrets or host paths", "remove credentials and machine-specific paths")
        if path.suffix == ".json":
            try:
                json.loads(value)
                valid = True
            except ValueError:
                valid = False
            t.check(valid, label + " parses as JSON", "repair the JSON syntax")
    with tempfile.TemporaryDirectory(prefix="trend-selfcheck-compile-") as tmp:
        for path in sorted(ROOT.rglob("*.py")):
            try:
                py_compile.compile(str(path), cfile=str(Path(tmp) / (path.stem + ".pyc")), doraise=True)
                compiled = True
            except py_compile.PyCompileError:
                compiled = False
            t.check(compiled, path.name + " compiles", "fix the reported syntax error")


def check_documents(t):
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    front = re.match(r"\A---\nname: ([a-z0-9-]{1,64})\ndescription: (.+)\n---\n", skill)
    t.check(bool(front), "frontmatter keeps only name and description", "use the two standard YAML keys only")
    if front:
        t.check("Use when" in front[2] and "Do not use" in front[2] and re.search(r"[\u4e00-\u9fff]", front[2])
                and len(front[2]) <= 1024 and not re.search(r":\s", front[2]),
                "bilingual positive and negative triggers", "add Use when / Do not use and Chinese keywords")
    t.check(145 <= len(skill.splitlines()) <= 190, "SKILL.md within 145-190 lines", "adjust the SOP length")
    t.check(not re.search(r"(?m)^\s*(?:cd|cat)\s", skill), "no bare cd or cat", "use $S/$I/$W/$O and bounded readers")
    submit = (ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    t.check(re.findall(r"(?m)^#{1,6} (.+)$", submit) == ["好任务", "好作品", "好效果"],
            "exact three submission sections", "keep only 好任务 / 好作品 / 好效果 headings")
    t.check(55 <= len(submit.splitlines()) <= 68, "SUBMISSION.md within 55-68 lines", "adjust the pitch length")
    t.check("local_tests" not in submit and "60.6667" not in submit, "no private paths or official scores",
            "remove private test references and attempt scores")
    effect = submit.split("## 好效果", 1)[1].strip().splitlines()[0]
    t.check(effect.startswith("**") and "不代表官方" in effect, "synthetic-only disclaimer first",
            "lead 好效果 with the bold synthetic-validation disclaimer")
    github = ROOT / "GITHUB_URL.txt"
    t.check(github.is_file() and github.read_text(encoding="utf-8") == REPO_URL + "\n",
            "GITHUB_URL.txt single canonical line", "write exactly one repository URL line")


def core_fingerprint(out):
    result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    hasher = hashlib.sha256()
    hasher.update(json.dumps(result, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    for name in ("annual_distribution.csv", "stage_topic_matrix.csv"):
        hasher.update((out / name).read_bytes())
    return hasher.hexdigest()


def run_pipeline(t, base, stdlib, full):
    source, work, out = [base / name for name in ("input", "work", "output")]
    shutil.copytree(EXAMPLE, source, copy_function=shutil.copyfile)
    make_writable(source)
    proc = run_script("corpus_digest", work, out, stdlib=stdlib, source=source,
                      extra=("--emit-skeleton",) if full else ())
    t.check(proc.returncode == 0, "corpus_digest exits 0", proc.stderr[-200:] or "inspect the input directory")
    replay = json.loads(REPLAY.read_text(encoding="utf-8"))
    (work / "analysis_payload.json").write_text(json.dumps(replay["payload"], ensure_ascii=False), encoding="utf-8")
    (work / "answer.md").write_text(replay["answer"], encoding="utf-8")
    if full:
        skeleton = json.loads((work / "analysis_payload_skeleton.json").read_text(encoding="utf-8"))
        digest = json.loads((work / "corpus_digest.json").read_text(encoding="utf-8"))
        ids = {row["record_id"] for row in digest["records"]}
        t.check(len(ids) == 10 and {row["record_id"] for row in skeleton["screening"]} == ids,
                "skeleton covers all 10 records", "regenerate the skeleton from the digest")
        stages = skeleton["_skeleton_guide"]["recommended_stages"]
        t.check(len(stages) == 2 and stages[0]["end_year"] < stages[1]["start_year"],
                "recommended stages non-overlapping", "recheck recommended_stages windows")
        t.check(not re.search(r"TODO|TBD|placeholder|待填",
                              (work / "analysis_payload_skeleton.json").read_text(encoding="utf-8")),
                "skeleton free of copyable placeholders", "keep semantic fields empty")
        proc = run_script("inspect_corpus", work, out, ("--summary", "--max-chars", "3500"), stdlib)
        t.check(proc.returncode == 0 and len(proc.stdout) <= 3500, "summary capped at 3500 chars",
                "use --summary --max-chars 3500")
    for step, extra in (("trend_metrics", ("--json",) if full else ()),
                        ("evolution_audit", ("--json",) if full else ())):
        proc = run_script(step, work, out, extra, stdlib)
        ok = proc.returncode == 0
        if full and ok:
            try:
                json.loads(proc.stdout)
            except ValueError:
                ok = False
        t.check(ok, step + " exits 0" + (" with valid JSON" if full else ""), "read the structured issues and repair")
    proc = run_script("contract_compiler", work, out, ("--answer-file", str(work / "answer.md")), stdlib)
    t.check(proc.returncode == 0, "contract_compiler exits 0", proc.stderr[-200:] or "rerun steps 2-3 first")
    proc = run_script("consistency_auditor", work, out, ("--json",) if full else (), stdlib)
    t.check(proc.returncode == 0, "consistency_auditor publishes 7/7", "read gates in --json output and repair")
    if full:
        audit = json.loads(proc.stdout)
        t.check(audit["passed"] and audit["passed_count"] == 7, "all seven gates pass", "repair the failing gates")
        expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
        expected.pop("_example_notice")
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        t.check(result == expected, "result equals the synthetic expectation", "diff result.json against the example")
        brief = (out / "final_reply_brief.md").read_text(encoding="utf-8")
        t.check(len(brief) <= 1100 and "2017" in brief and "2020" in brief, "brief substantive within 1100 chars",
                "recheck make_brief output")
        scaffold_work, scaffold_out = base / "scaffold_work", base / "scaffold_output"
        proc = run_script("corpus_digest", scaffold_work, scaffold_out, stdlib=stdlib, source=source)
        t.check(proc.returncode == 0, "scaffold scenario digest", "inspect the staged input")
        (scaffold_work / "analysis_payload.json").write_text(
            json.dumps(replay["payload"], ensure_ascii=False), encoding="utf-8")
        for step in ("trend_metrics", "evolution_audit"):
            run_script(step, scaffold_work, scaffold_out, stdlib=stdlib)
        proc = run_script("contract_compiler", scaffold_work, scaffold_out,
                          ("--answer-file", str(scaffold_work / "answer.md"), "--scaffold-answer"), stdlib)
        drafted = (scaffold_work / "answer.md")
        t.check(proc.returncode == 0 and drafted.is_file() and
                all("## " + heading in drafted.read_text(encoding="utf-8")
                    for heading in ("研究范围与筛选", "材料事实", "合理推断", "无法确定")),
                "scaffold-answer drafts four sections", "rerun with --scaffold-answer")
        proc = run_script("consistency_auditor", scaffold_work, scaffold_out, stdlib=stdlib)
        t.check(proc.returncode == 0, "scaffolded answer passes the gates", "complete the drafted sections")
    return core_fingerprint(out)


def check_github(t):
    import urllib.request
    owner_repo = REPO_URL.removeprefix("https://github.com/")
    targets = [(REPO_URL, None),
               (f"https://raw.githubusercontent.com/{owner_repo}/main/SKILL.md", "name: research-trend-evidence")]
    for url, marker in targets:
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "trend-self-check"})
            with urllib.request.urlopen(request, timeout=30) as response:
                status = response.status
                body = response.read(200_000).decode("utf-8", errors="replace")
        except OSError as exc:
            t.check(False, url + " reachable", f"publish the repository first ({exc})")
            continue
        t.check(status == 200 and (marker is None or marker in body), url + " returns HTTP 200",
                "push the package to the public main branch")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--stdlib-only", action="store_true", help="Run the pipeline with TREND_STDLIB_ONLY=1")
    cli.add_argument("--strict-github", action="store_true", help="Also verify the public repository over HTTPS")
    args = cli.parse_args()
    t = Checks()
    check_package(t)
    print(f"[1/4] package red lines: {'ok' if not t.failures else 'FAIL'}")
    before = len(t.failures)
    check_documents(t)
    print(f"[2/4] document contract: {'ok' if len(t.failures) == before else 'FAIL'}")
    before = len(t.failures)
    with tempfile.TemporaryDirectory(prefix="trend-selfcheck-") as tmp:
        fingerprint = run_pipeline(t, Path(tmp), args.stdlib_only, full=True)
        print(f"[3/4] end-to-end pipeline ({'stdlib-only' if args.stdlib_only else 'default'}): "
              f"{'ok' if len(t.failures) == before else 'FAIL'}")
        before = len(t.failures)
        if not args.stdlib_only:
            stdlib = run_pipeline(t, Path(tmp) / "stdlib", True, full=False)
            t.check(stdlib == fingerprint, "stdlib-only fingerprint matches default",
                    "diff the two result.json and CSV outputs")
        print(f"[4/4] core fingerprint parity: {'ok' if len(t.failures) == before else 'FAIL'}")
    print(f"core_sha256: {fingerprint}")
    if args.strict_github:
        before = len(t.failures)
        check_github(t)
        print(f"[extra] strict GitHub verification: {'ok' if len(t.failures) == before else 'FAIL'}")
    if t.failures:
        for failure in t.failures:
            print("FAIL " + failure)
        return 1
    print("self_check: all checks passed" + (" (stdlib-only)" if args.stdlib_only else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
