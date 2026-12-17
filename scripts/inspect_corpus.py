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


def passage_block(ref, row, notes):
    lines = [f'{ref} {row["record_id"]} {row["path"]} — {row["locator"]} ({row["origin"]})']
    lines.extend("Conflict: " + note for note in notes)
    lines.append(row["text"])
    return "\n".join(lines) + "\n\n"


def emit(chunks, args, summary_mode, empty_message):
    """Hard-bound stdout to --max-chars, reserving room for the pagination hint."""
    limit = args.limit if args.limit is not None else (60 if summary_mode else 10)
    budget = args.max_chars - 80
    pieces, total, shown, next_index = [], 0, 0, None
    for index, chunk in enumerate(chunks):
        if index < args.offset:
            continue
        if shown >= limit:
            next_index = index
            break
        if total + len(chunk) > budget:
            if shown == 0:
                marker = "[chunk truncated]\n"
                pieces.append(chunk[:budget - len(marker)].rstrip("\n") + "\n" + marker)
                shown = 1
                next_index = index + 1
            else:
                next_index = index
            break
        pieces.append(chunk)
        total += len(chunk)
        shown += 1
    if not pieces:
        print(empty_message)
        return
    body = "".join(pieces)
    if next_index is not None:
        hint = f"More content available with --offset {next_index} --max-chars {args.max_chars}"
        if summary_mode:
            hint += " --summary"
        body = body.rstrip("\n") + "\n" + hint + "\n"
    print(body, end="")


def main():
    cli = parser(__doc__)
    cli.add_argument("--record", help="Record ID, e.g. S01-R01")
    cli.add_argument("--source", help="Source ID or path relative to input")
    cli.add_argument("--search", help="Literal text with PDF typography normalization")
    cli.add_argument("--conflicts", action="store_true", help="Only passages disputing supplied labels")
    cli.add_argument("--summary", action="store_true", help="Page through corpus_summary.md")
    cli.add_argument("--max-chars", type=int, default=3500, help="Hard stdout character budget")
    cli.add_argument("--offset", type=int, default=0)
    cli.add_argument("--limit", type=int, default=None)
    args = cli.parse_args()
    if (args.limit is not None and args.limit < 1) or args.offset < 0 or args.max_chars < 200:
        cli.error("Use a positive limit, nonnegative offset and --max-chars >= 200")
    if args.summary:
        path = args.work_dir / "corpus_summary.md"
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True) if path.is_file() else []
        emit(lines, args, True, "No summary content at this offset.")
        return
    digest = read_json(args.work_dir / "corpus_digest.json")
    chunks = (passage_block(ref, row, notes) for ref, row, notes in passages(digest, args))
    emit(chunks, args, False, "No matching passages in the extracted text at this offset.")


if __name__ == "__main__":
    main()
