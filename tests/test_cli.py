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

    def test_invalid_input_is_two_without_partial_report(self):
        for arguments in [[], ["../tool"], ["tool", "tool"], ["tool", "--cwd", str(self.root / "missing")]]:
            with self.subTest(arguments=arguments):
                result = self.run_cli(*arguments)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("error", result.stderr.lower())


if __name__ == "__main__":
    unittest.main()
