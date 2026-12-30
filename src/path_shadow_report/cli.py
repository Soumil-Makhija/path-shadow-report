"""Text and JSON PATH lookup reports."""

import argparse
import json
import sys

from . import __version__
from .core import PathError, inspect_path


def render_text(report: dict) -> str:
    lines = []
    for command in report["commands"]:
        name = json.dumps(command["name"], ensure_ascii=True)
        if command["selected"] is None:
            lines.append(f"missing {name}")
        else:
            selected = json.dumps(command["selected"], ensure_ascii=True)
            lines.append(f"selected {name}: {selected}")
        for path in command["shadowed"]:
            lines.append(f"  shadowed: {json.dumps(path, ensure_ascii=True)}")
        for match in command["matches"]:
            if match["duplicate_of"] is not None:
                path = json.dumps(match["path"], ensure_ascii=True)
                lines.append(f"  same file as PATH entry {match['duplicate_of']}: {path}")
        for rejected in command.get("rejected", []):
            path = json.dumps(rejected["path"], ensure_ascii=True)
            reason = {"not_regular_file": "not a regular file", "not_executable": "not executable"}[rejected["reason"]]
            lines.append(f"  skipped PATH entry {rejected['entry_index']} ({reason}): {path}")
    for entry in report["entries"]:
        if entry["state"] != "directory":
            directory = json.dumps(entry["directory"], ensure_ascii=True)
            lines.append(f"PATH entry {entry['index']} {entry['state']}: {directory}")
    lines.append(f"{report['missing_count']} missing command(s), {report['shadowed_count']} command(s) with shadowed copies.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect POSIX PATH selections and shadowed executable copies without running them.")
    parser.add_argument("commands", nargs="+", help="unique command basenames to inspect")
    parser.add_argument("--path", dest="path_value", help="PATH string (default: environment PATH)")
    parser.add_argument("--cwd", help="directory used for relative and empty PATH entries (default: current directory)")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="report format (default: text)")
    parser.add_argument("--explain", action="store_true", help="include existing candidates skipped as non-executable or not regular files")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)
    try:
        report = inspect_path(args.commands, args.path_value, args.cwd, explain=args.explain)
    except PathError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=True) if args.format == "json" else render_text(report))
    return 1 if report["has_issues"] else 0
