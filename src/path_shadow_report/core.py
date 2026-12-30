"""Read-only POSIX executable lookup with physical-file alias detection."""

import errno
import os
from pathlib import Path
import stat

MAX_ENTRIES = 256
MAX_COMMANDS = 100
MAX_COMMAND_BYTES = 255
MAX_PATH_BYTES = 65_536


class PathError(ValueError):
    """Invalid input, unsupported platform, or an incomplete filesystem read."""


def _stat(path: str):
    try:
        return os.stat(path)
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.ENOTDIR):
            return None
        raise PathError("cannot inspect a PATH directory or candidate") from error


def inspect_path(commands: list[str], path_value: str | None = None,
                 cwd: str | os.PathLike | None = None) -> dict:
    """Inspect ordered PATH entries relative to cwd without executing candidates."""
    if os.name != "posix":
        raise PathError("this version supports POSIX systems (macOS and Linux)")
    if not isinstance(commands, list) or not 1 <= len(commands) <= MAX_COMMANDS:
        raise PathError(f"provide from 1 to {MAX_COMMANDS} unique command names")
    seen = set()
    for name in commands:
        if not isinstance(name, str) or not name or name in (".", "..") or "/" in name or "\0" in name:
            raise PathError("commands must be nonempty basenames without slash, NUL, dot or parent names")
        try:
            if len(os.fsencode(name)) > MAX_COMMAND_BYTES:
                raise PathError(f"command names exceed {MAX_COMMAND_BYTES} filesystem bytes")
        except UnicodeEncodeError as error:
            raise PathError("command name cannot be encoded for this filesystem") from error
        if name in seen:
            raise PathError("command names must be unique")
        seen.add(name)
    if path_value is None:
        path_value = os.environ.get("PATH")
    if not isinstance(path_value, str) or "\0" in path_value:
        raise PathError("provide a PATH string; an unset PATH is not an empty PATH")
    try:
        if len(os.fsencode(path_value)) > MAX_PATH_BYTES:
            raise PathError(f"PATH exceeds {MAX_PATH_BYTES} filesystem bytes")
    except UnicodeEncodeError as error:
        raise PathError("PATH cannot be encoded for this filesystem") from error
    values = path_value.split(":")
    if len(values) > MAX_ENTRIES:
        raise PathError(f"PATH exceeds {MAX_ENTRIES} entries")
    try:
        base = Path.cwd() if cwd is None else Path(cwd)
        base = base.resolve(strict=True)
        if not base.is_dir():
            raise PathError("cwd must be an existing directory")
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        if isinstance(error, PathError):
            raise
        raise PathError("cwd must be an existing directory") from error
    base_string = str(base)
    entries = []
    for index, value in enumerate(values):
        directory = value if os.path.isabs(value) else os.path.join(base_string, value)
        if value == "":
            directory = base_string
        metadata = _stat(directory)
        state = "missing" if metadata is None else "directory" if stat.S_ISDIR(metadata.st_mode) else "not_directory"
        entries.append({"index": index, "value": value, "directory": directory, "state": state})
    results = []
    for name in commands:
        matches = []
        identities = {}
        shadowed = []
        for entry in entries:
            if entry["state"] != "directory":
                continue
            candidate = os.path.join(entry["directory"], name)
            metadata = _stat(candidate)
            if metadata is None or not stat.S_ISREG(metadata.st_mode) or not os.access(candidate, os.X_OK):
                continue
            identity = (metadata.st_dev, metadata.st_ino)
            duplicate = identities.get(identity)
            if identity not in identities:
                if identities:
                    shadowed.append(candidate)
                identities[identity] = entry["index"]
            matches.append({"entry_index": entry["index"], "path": candidate, "duplicate_of": duplicate})
        results.append({
            "name": name,
            "selected": matches[0]["path"] if matches else None,
            "matches": matches,
            "distinct_matches": len(identities),
            "shadowed": shadowed,
        })
    missing_count = sum(result["selected"] is None for result in results)
    shadowed_count = sum(result["distinct_matches"] > 1 for result in results)
    return {
        "schema_version": 1,
        "cwd": base_string,
        "entry_count": len(entries),
        "entries": entries,
        "missing_count": missing_count,
        "shadowed_count": shadowed_count,
        "has_issues": bool(missing_count or shadowed_count),
        "commands": results,
    }
