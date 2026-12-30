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
        originals = {path: snapshot(path) for path in fixtures}
        for label, command in entry_points:
            for case, path_value, name, expected_code in (
                ("shadow", ":".join(map(str, bins)), "demo", 1),
                ("unique", str(bins[0]), "demo", 0),
                ("invalid", str(bins[0]), "../outside", 2),
            ):
                result = subprocess.run(
                    command + ["--path", path_value, "--cwd", str(cwd), "--format", "json", name],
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
                    count = 2 if case == "shadow" else 1
                    require(report["schema_version"] == 1, f"{context}: wrong schema")
                    require(report["cwd"] == str(cwd), f"{context}: wrong cwd")
                    require(report["entry_count"] == count, f"{context}: wrong entry count")
                    require(report["missing_count"] == 0, f"{context}: unexpected missing command")
                    require(report["shadowed_count"] == (1 if case == "shadow" else 0),
                            f"{context}: wrong shadow count")
                    require(report["has_issues"] is (case == "shadow"), f"{context}: wrong issue flag")
                    expected_command = {
                        "name": "demo",
                        "selected": str(fixtures[0]),
                        "matches": [
                            {"entry_index": index, "path": str(fixtures[index]), "duplicate_of": None}
                            for index in range(count)
                        ],
                        "distinct_matches": count,
                        "shadowed": [str(fixtures[1])] if case == "shadow" else [],
                    }
                    require(report["commands"] == [expected_command], f"{context}: unexpected matches")
                checked += 1
    print(f"{checked} installed CLI cases passed outside the checkout.")


if __name__ == "__main__":
    main()
