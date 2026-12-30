"""Check installed entry points without executing any queried command."""

import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def snapshot(path):
    return path.read_bytes(), path.stat().st_mtime_ns


def main():
    require(os.name == "posix", "This smoke check requires POSIX")
    console = Path(sysconfig.get_path("scripts")) / "path-shadow-report"
    require(console.is_file(), f"Installed command missing: {console}")
    entry_points = (
        ("module", [sys.executable, "-I", "-m", "path_shadow_report"]),
        ("console", [str(console)]),
    )
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    environment.pop("PYTHONHOME", None)
    environment["PYTHONIOENCODING"] = "utf-8"
    checked = 0
    with tempfile.TemporaryDirectory(prefix="path-shadow-report-smoke-") as directory:
        cwd = Path(directory).resolve()
        bins = [cwd / "bin1", cwd / "bin2"]
        fixtures = []
        for bin_directory in bins:
            bin_directory.mkdir()
            fixture = bin_directory / "demo"
            fixture.write_bytes(
                b"#!/usr/bin/env python3\n"
                b"raise RuntimeError('PATH_SHADOW_REPORT_EXECUTED_FIXTURE')\n"
            )
            fixture.chmod(0o755)
            fixtures.append(fixture)
        rejected_bins = [cwd / "nonexecutable", cwd / "directory"]
        for bin_directory in rejected_bins:
            bin_directory.mkdir()
        rejected_file = rejected_bins[0] / "demo"
        rejected_file.write_bytes(b"This file must never be executed.\n")
        rejected_file.chmod(0o644)
        (rejected_bins[1] / "demo").mkdir()
        originals = {path: snapshot(path) for path in fixtures}
        originals[rejected_file] = snapshot(rejected_file)
        for label, command in entry_points:
            for case, directories, name, expected_code, explain in (
                ("shadow", bins, "demo", 1, False),
                ("unique", bins[:1], "demo", 0, False),
                ("invalid", bins[:1], "../outside", 2, False),
                ("explain", rejected_bins + bins[:1], "demo", 0, True),
                ("rejected_missing", rejected_bins, "demo", 1, True),
            ):
                path_value = ":".join(map(str, directories))
                arguments = ["--path", path_value, "--cwd", str(cwd), "--format", "json", name]
                if explain:
                    arguments.append("--explain")
                result = subprocess.run(
                    command + arguments,
                    cwd=cwd,
                    env=environment,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=15,
                    check=False,
                )
                context = f"{label}, {case}"
                require(result.returncode == expected_code,
                        f"{context}: exit {result.returncode}; stderr={result.stderr!r}")
                for fixture, original in originals.items():
                    require(snapshot(fixture) == original, f"{context}: fixture changed")
                if case == "invalid":
                    require(not result.stdout.strip(), f"{context}: unexpected report")
                    require(bool(result.stderr.strip()), f"{context}: missing diagnostic")
                else:
                    require(not result.stderr.strip(), f"{context}: unexpected stderr")
                    report = json.loads(result.stdout)
                    count = 2 if case == "shadow" else 0 if case == "rejected_missing" else 1
                    missing = case == "rejected_missing"
                    issues = case in ("shadow", "rejected_missing")
                    require(report["schema_version"] == 1, f"{context}: wrong schema")
                    require(report["cwd"] == str(cwd), f"{context}: wrong cwd")
                    require(report["entry_count"] == len(directories), f"{context}: wrong entry count")
                    require(report["missing_count"] == int(missing), f"{context}: wrong missing count")
                    require(report["shadowed_count"] == (1 if case == "shadow" else 0),
                            f"{context}: wrong shadow count")
                    require(report["has_issues"] is issues, f"{context}: wrong issue flag")
                    offset = 2 if explain else 0
                    expected_command = {
                        "name": "demo",
                        "selected": None if missing else str(fixtures[0]),
                        "matches": [
                            {"entry_index": index + offset, "path": str(fixtures[index]), "duplicate_of": None}
                            for index in range(count)
                        ],
                        "distinct_matches": count,
                        "shadowed": [str(fixtures[1])] if case == "shadow" else [],
                    }
                    if explain:
                        expected_command["rejected"] = [
                            {"entry_index": index, "path": str(rejected_bins[index] / "demo"), "reason": reason}
                            for index, reason in enumerate(("not_executable", "not_regular_file"))
                        ]
                    require(report["commands"] == [expected_command], f"{context}: unexpected matches")
                checked += 1
    print(f"{checked} installed CLI cases passed outside the checkout.")


if __name__ == "__main__":
    main()
