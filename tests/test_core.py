"""POSIX PATH resolution, physical aliases, and read-only inspection."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from path_shadow_report.core import PathError, inspect_path


@unittest.skipUnless(os.name == "posix", "POSIX only")
class CoreTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.first = self.root / "first"
        self.second = self.root / "second"
        self.first.mkdir()
        self.second.mkdir()

    def executable(self, directory, name="tool", content=b"#!/bin/sh\nexit 0\n"):
        path = directory / name
        path.write_bytes(content)
        path.chmod(0o755)
        return path

    def test_single_executable_report(self):
        executable = self.executable(self.first)
        self.assertEqual(inspect_path(["tool"], str(self.first), self.root), {
            "schema_version": 1, "cwd": str(self.root), "entry_count": 1,
            "entries": [{"index": 0, "value": str(self.first), "directory": str(self.first), "state": "directory"}],
            "missing_count": 0, "shadowed_count": 0, "has_issues": False,
            "commands": [{"name": "tool", "selected": str(executable),
                          "matches": [{"entry_index": 0, "path": str(executable), "duplicate_of": None}],
                          "distinct_matches": 1, "shadowed": []}],
        })

    def test_distinct_files_and_alias_of_shadowed_file(self):
        first = self.executable(self.first)
        second = self.executable(self.second)
        third = self.root / "third"
        third.mkdir()
        os.link(second, third / "tool")
        report = inspect_path(["tool", "missing"], ":".join(map(str, [self.first, self.second, third, self.first])), self.root)
        tool = report["commands"][0]
        self.assertEqual(tool["selected"], str(first))
        self.assertEqual(tool["distinct_matches"], 2)
        self.assertEqual(tool["shadowed"], [str(second)])
        self.assertEqual([match["duplicate_of"] for match in tool["matches"]], [None, None, 1, 0])
        self.assertEqual((report["missing_count"], report["shadowed_count"], report["has_issues"]), (1, 1, True))

    def test_hardlink_symlink_and_repeated_entry_are_aliases(self):
        first = self.executable(self.first)
        os.link(first, self.second / "tool")
        third = self.root / "third"
        third.mkdir()
        (third / "tool").symlink_to(first)
        report = inspect_path(["tool"], ":".join(map(str, [self.first, self.second, third, self.first])), self.root)
        tool = report["commands"][0]
        self.assertFalse(report["has_issues"])
        self.assertEqual(tool["distinct_matches"], 1)
        self.assertEqual(tool["shadowed"], [])
        self.assertEqual([match["duplicate_of"] for match in tool["matches"]], [None, 0, 0, 0])

    def test_relative_and_empty_entries_use_explicit_cwd(self):
        local = self.executable(self.root, "local")
        nested = self.executable(self.first, "nested")
        report = inspect_path(["local", "nested"], ":first::", self.root)
        self.assertEqual([entry["value"] for entry in report["entries"]], ["", "first", "", ""])
        self.assertEqual([entry["directory"] for entry in report["entries"]],
                         [str(self.root), str(self.first), str(self.root), str(self.root)])
        self.assertEqual([command["selected"] for command in report["commands"]], [str(local), str(nested)])

    def test_symlink_parent_components_are_not_lexically_normalized(self):
        physical = self.root / "physical"
        (physical / "nested").mkdir(parents=True)
        (physical / "bin").mkdir()
        self.executable(physical / "bin")
        (self.root / "alias").symlink_to(physical / "nested", target_is_directory=True)
        report = inspect_path(["tool"], "alias/../bin", self.root)
        literal = os.path.join(str(self.root), "alias/../bin")
        self.assertEqual(report["entries"][0]["directory"], literal)
        self.assertEqual(report["commands"][0]["selected"], os.path.join(literal, "tool"))

    def test_nonexecutables_directories_broken_links_and_entry_states(self):
        (self.first / "plain").write_bytes(b"not executable")
        (self.first / "plain").chmod(0o644)
        (self.first / "folder").mkdir()
        (self.first / "broken").symlink_to(self.root / "absent-target")
        file_entry = self.root / "file-entry"
        file_entry.write_bytes(b"x")
        report = inspect_path(["plain", "folder", "broken"],
                              ":".join(map(str, [self.first, self.root / "absent", file_entry])), self.root)
        self.assertEqual([entry["state"] for entry in report["entries"]], ["directory", "missing", "not_directory"])
        self.assertEqual(report["missing_count"], 3)
        self.assertTrue(all(command["selected"] is None and not command["matches"] for command in report["commands"]))

    def test_environment_path_and_unset_path(self):
        executable = self.executable(self.first, "literal\\name")
        with patch.dict(os.environ, {"PATH": str(self.first)}):
            self.assertEqual(inspect_path(["literal\\name"], cwd=self.root)["commands"][0]["selected"], str(executable))
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(PathError):
                inspect_path(["tool"], cwd=self.root)

    def test_invalid_commands_path_and_cwd(self):
        for commands in [[], None, "tool", ("tool",), [1], [True], [""], ["."], [".."],
                         ["a/b"], ["a\0b"], ["tool", "tool"]]:
            with self.subTest(commands=commands):
                with self.assertRaises(PathError):
                    inspect_path(commands, str(self.first), self.root)
        for path in ["bad\0path", 1]:
            with self.subTest(path=path):
                with self.assertRaises(PathError):
                    inspect_path(["tool"], path, self.root)
        for cwd in [self.root / "absent", self.executable(self.first)]:
            with self.subTest(cwd=cwd):
                with self.assertRaises(PathError):
                    inspect_path(["tool"], str(self.first), cwd)

    def test_small_caps_and_filesystem_byte_lengths(self):
        with patch("path_shadow_report.core.MAX_ENTRIES", 2):
            self.assertEqual(inspect_path(["x"], ":", self.root)["entry_count"], 2)
            with self.assertRaises(PathError):
                inspect_path(["x"], "::", self.root)
        with patch("path_shadow_report.core.MAX_COMMANDS", 2):
            inspect_path(["a", "b"], "", self.root)
            with self.assertRaises(PathError):
                inspect_path(["a", "b", "c"], "", self.root)
        with patch("path_shadow_report.core.MAX_COMMAND_BYTES", 2):
            inspect_path(["é"], "", self.root)
            with self.assertRaises(PathError):
                inspect_path(["éé"], "", self.root)
        with patch("path_shadow_report.core.MAX_PATH_BYTES", 2):
            inspect_path(["x"], "é", self.root)
            with self.assertRaises(PathError):
                inspect_path(["x"], "éé", self.root)

    def test_inspection_never_executes_or_changes_files(self):
        sentinel = self.root / "EXECUTED"
        self.executable(self.first, content=f"#!/bin/sh\nprintf x > '{sentinel}'\n".encode())
        before = {str(path): (path.read_bytes(), path.stat().st_mtime_ns)
                  for path in self.root.rglob("*") if path.is_file()}
        inspect_path(["tool", "missing"], str(self.first), self.root)
        self.assertFalse(sentinel.exists())
        after = {str(path): (path.read_bytes(), path.stat().st_mtime_ns)
                 for path in self.root.rglob("*") if path.is_file()}
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
