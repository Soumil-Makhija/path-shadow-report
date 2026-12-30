"""CLI statuses, JSON/text output, and absence of command execution."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(os.name == "posix", "POSIX only")
class CliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.first = self.root / "first"
        self.second = self.root / "second"
        self.first.mkdir()
        self.second.mkdir()
        self.sentinel = self.root / "EXECUTED"
        self.executable(self.first, "tool")

    def executable(self, directory, name):
        path = directory / name
        path.write_bytes(f"#!/bin/sh\nprintf x > '{self.sentinel}'\n".encode())
        path.chmod(0o755)
        return path

    def run_cli(self, *arguments):
        environment = os.environ.copy()
        environment["PATH"] = str(self.first)
        return subprocess.run([sys.executable, "-m", "path_shadow_report", *map(str, arguments)],
                              cwd=self.root, env=environment, capture_output=True,
                              text=True, encoding="utf-8", timeout=10)

    def test_default_environment_json_and_never_execute(self):
        executable = self.first / "tool"
        before = (executable.read_bytes(), executable.stat().st_mtime_ns)
        result = self.run_cli("tool", "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)
        self.assertFalse(report["has_issues"])
        self.assertEqual(report["commands"][0]["selected"], str(executable))
        self.assertNotIn("rejected", report["commands"][0])
        self.assertFalse(self.sentinel.exists())
        self.assertEqual((executable.read_bytes(), executable.stat().st_mtime_ns), before)

    def test_shadowed_and_missing_return_one(self):
        self.executable(self.second, "tool")
        result = self.run_cli("tool", "missing", "--path", f"{self.first}:{self.second}", "--cwd", self.root, "--format", "json")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)
        self.assertEqual((report["missing_count"], report["shadowed_count"]), (1, 1))

    def test_repeated_alias_is_clean_and_text_escapes_controls(self):
        result = self.run_cli("tool", "--path", f"{self.first}:{self.first}", "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["commands"][0]["matches"][1]["duplicate_of"], 0)
        self.executable(self.first, "line\nbreak")
        result = self.run_cli("line\nbreak", "--format", "text")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('"line\\nbreak"', result.stdout)
        self.assertNotIn("line\nbreak", result.stdout)

    def test_explain_json_rejects_earlier_candidates_without_changing_status(self):
        candidate = self.first / "tool"
        candidate.chmod(0o644)
        directory = self.root / "directory"
        directory.mkdir()
        (directory / "tool").mkdir()
        selected = self.executable(self.second, "tool")
        path = f"{self.first}:{directory}:{self.second}"
        before = [(fixture.read_bytes(), fixture.stat().st_mtime_ns) for fixture in [candidate, selected]]
        default = self.run_cli("tool", "--path", path, "--format", "json")
        explained = self.run_cli("tool", "--path", path, "--format", "json", "--explain")
        self.assertEqual((default.returncode, explained.returncode), (0, 0), explained.stderr)
        self.assertEqual(explained.stderr, "")
        report = json.loads(explained.stdout)
        self.assertEqual(report["commands"][0].pop("rejected"), [
            {"entry_index": 0, "path": str(candidate), "reason": "not_executable"},
            {"entry_index": 1, "path": str(directory / "tool"), "reason": "not_regular_file"},
        ])
        self.assertEqual(report, json.loads(default.stdout))
        self.assertEqual(report["commands"][0]["selected"], str(selected))
        self.assertFalse(self.sentinel.exists())
        self.assertEqual(before, [(fixture.read_bytes(), fixture.stat().st_mtime_ns) for fixture in [candidate, selected]])

    def test_explain_text_describes_rejections_for_missing_command_safely(self):
        name = "line\nbreak"
        candidate = self.executable(self.first, name)
        candidate.chmod(0o644)
        (self.second / name).mkdir()
        path = f"{self.first}:{self.second}"
        default = self.run_cli(name, "--path", path)
        result = self.run_cli(name, "--path", path, "--explain")
        self.assertEqual((default.returncode, result.returncode), (1, 1), result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertNotIn("skipped PATH entry", default.stdout)
        self.assertIn('missing "line\\nbreak"', result.stdout)
        self.assertIn(f"skipped PATH entry 0 (not executable): {json.dumps(str(candidate))}", result.stdout)
        self.assertIn(f"skipped PATH entry 1 (not a regular file): {json.dumps(str(self.second / name))}", result.stdout)
        self.assertNotIn(name, result.stdout)
        self.assertFalse(self.sentinel.exists())

    def test_explain_preserves_shadowed_status(self):
        self.executable(self.second, "tool")
        result = self.run_cli("tool", "--path", f"{self.first}:{self.second}", "--format", "json", "--explain")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["shadowed_count"], 1)
        self.assertEqual(report["commands"][0]["rejected"], [])
        self.assertFalse(self.sentinel.exists())

    def test_symlink_loop_returns_two_with_escaped_diagnostic_and_no_report(self):
        name = "loop\nname"
        loop = self.first / name
        loop.symlink_to(name)
        self.executable(self.second, name)
        for options in [[], ["--explain"]]:
            with self.subTest(options=options):
                result = self.run_cli(name, "--path", f"{self.first}:{self.second}", *options)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn(json.dumps(str(loop), ensure_ascii=True), result.stderr)
                self.assertIn("ELOOP", result.stderr)
                self.assertNotIn(name, result.stderr)
                self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertFalse(self.sentinel.exists())

    def test_invalid_input_is_two_without_partial_report(self):
        for arguments in [[], ["../tool"], ["tool", "tool"], ["tool", "--cwd", str(self.root / "missing")]]:
            with self.subTest(arguments=arguments):
                result = self.run_cli(*arguments)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("error", result.stderr.lower())


if __name__ == "__main__":
    unittest.main()
