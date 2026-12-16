"""Read anchored passages from corpus_digest.json without loading the whole file into chat."""
import sys

sys.dont_write_bytecode = True
from common import parser, quote_in_text, read_json


def passages(digest, args):
    paths = {s["source_id"]: s["path"] for s in digest["sources"]}
    conflicts = {}
    for conflict in digest["metadata_vs_text_conflicts"]:
        for value in conflict["source_values"]:
            note = f'{conflict["field"]}: supplied {conflict["supplied"]!r}, source {value.get("year", value.get("value"))!r}'
            conflicts.setdefault(value["anchor"], []).append(note)
    for ref, row in digest["anchors"].items():
        sid = row["source_id"]
        if args.record and args.record != row["record_id"]:
            continue
        if args.source and args.source not in (sid, row["path"], paths[sid]):
            continue
        if args.conflicts and ref not in conflicts:
            continue
        if args.search and not quote_in_text(args.search, row["text"]):
            continue
        yield ref, row, conflicts.get(ref, [])


def main():
    cli = parser(__doc__)
    cli.add_argument("--record", help="Record ID, e.g. S01-R01")
    cli.add_argument("--source", help="Source ID or path relative to input")
    cli.add_argument("--search", help="Literal text with PDF typography normalization")
    cli.add_argument("--conflicts", action="store_true", help="Only passages disputing supplied labels")
    cli.add_argument("--offset", type=int, default=0)
    cli.add_argument("--limit", type=int, default=10)
    args = cli.parse_args()
    if args.limit < 1 or args.offset < 0:
        cli.error("Use a positive limit and nonnegative offset")
    digest = read_json(args.work_dir / "corpus_digest.json")
    shown = 0
    for n, (ref, row, notes) in enumerate(passages(digest, args)):
        if n < args.offset:
            continue
        if shown == args.limit:
            print(f"More matches available with --offset {n}")
            break
        print(f'{ref} {row["record_id"]} {row["path"]} — {row["locator"]} ({row["origin"]})')
        for note in notes:
            print("Conflict:", note)
        print(row["text"], end="\n\n")
        shown += 1
    if not shown:
        print("No matching passages in the extracted text at this offset.")


if __name__ == "__main__":
    main()
