# PATH Shadow Report

Find executable files hidden behind earlier matches on `PATH`. This read-only
CLI reports the selected path, every executable match and distinct files that
would be shadowed. It never executes the queried commands. Requires Python
3.11+ on macOS or Linux; there are no runtime dependencies. Non-POSIX systems
return exit 2.

## Install and try

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .

d=$(mktemp -d)
mkdir "$d/bin1" "$d/bin2"
printf '%s\n' '#!/bin/sh' 'echo synthetic-demo' > "$d/bin1/demo"
cp "$d/bin1/demo" "$d/bin2/demo"
chmod 755 "$d/bin1/demo" "$d/bin2/demo"
.venv/bin/path-shadow-report --path "$d/bin1:$d/bin2" --format json demo
```

The last command exits **1**: `bin1/demo` is selected and the distinct copy at
`bin2/demo` is shadowed. Neither script is executed. Querying just one directory
exits **0**; querying a missing name exits **1**:

```sh
.venv/bin/path-shadow-report --path "$d/bin1" demo
.venv/bin/path-shadow-report --path "$d/bin1" missing-demo
```

After installation, `python -m path_shadow_report` accepts the same arguments.
Omit `--format json` for text. Exit **0** means every command was found without
distinct shadows; **1** means a missing command or a distinct shadow; **2** means
invalid arguments, unsupported platform, a limit or an I/O error. Stdout contains
only the report.

## Explain a skipped candidate

Use `--explain` to diagnose a command that exists on disk but is skipped during
lookup. For example, continue the synthetic demo above:

```sh
chmod 644 "$d/bin1/demo"
.venv/bin/path-shadow-report --path "$d/bin1:$d/bin2" --explain demo
```

This exits **0**, selects `bin2/demo`, and reports that PATH entry 0 was skipped
because `bin1/demo` is not executable. Directories and other non-regular files
are reported as `not a regular file`. The flag works with text and JSON reports;
it does not change command selection, shadow detection or exit codes.

## Resolution rules

`--path` defaults to the environment's `PATH`; an unset default is an error.
An explicitly empty `--path ''` searches the selected working directory.
`--cwd DIR` defaults to the current directory and is resolved to its canonical
directory. Empty PATH entries mean that directory. Relative entries are joined
to it literally; absolute entries remain unchanged. There is no `~` or `$`
expansion and no normalization of `..`, which can change meaning with symlinks.

Candidates must resolve to regular files and pass `os.access(..., X_OK)`.
Symlinks are followed. Missing files, broken links and paths through non-directory
components are skipped; other I/O failures return 2 without a partial report.
The error diagnostic includes the escaped path and operating-system error code.
The first executable match wins. Aliases and hard links with the same device and
inode are reported as duplicates, not shadows. Distinct copies are shadows even
when their contents are identical.

Supply 1 through 100 unique command basenames, each at most 255 filesystem bytes.
Empty names, `/`, NUL and the names `.` and `..` are invalid; a POSIX backslash is
a literal filename character. PATH is limited to 256 entries and 65,536
filesystem bytes.

## Reports and limits

JSON schema version 1 includes `cwd`, `entry_count`, `entries`, `missing_count`,
`shadowed_count`, `has_issues` and `commands`. Each PATH entry has zero-based
`index`, original `value`, resolved `directory` and a `state` of `directory`,
`missing` or `not_directory`.

Each command has `name`, nullable `selected`, ordered `matches`,
`distinct_matches` and `shadowed`. A match contains `entry_index`, `path` and
nullable `duplicate_of`; the latter refers to the first PATH entry index for
that same physical file. `shadowed` lists one first path for each distinct
alternative file. Reports contain machine-specific paths. Text quotes control
characters safely; JSON uses ASCII-safe escaping.

With `--explain`, each command also has a `rejected` list in PATH order. Each
item contains `entry_index`, `path` and a `reason` of `not_executable` or
`not_regular_file`. Symlinks use their target's type and executable status.
Missing candidates and broken links are omitted. Rejected candidates can appear
before or after the selected match and do not count as shadows. Without the
flag, the `rejected` field is absent, preserving the original schema version 1
output. Filesystem errors still abort the report instead of being classified
as rejected candidates.

This checks filesystem candidates, not aliases, functions, builtins, shell hash
caches or `PATHEXT`. It does not inspect contents or guarantee a command will
run successfully. Use a stable local filesystem: there is no snapshot guarantee
or timeout for filesystem calls.

## Development

```sh
python -m pip install .
python -m unittest discover -s tests -v
python scripts/smoke_install.py
python -m pip check
```

The smoke check tests both installed entry points from a temporary directory and
checks fixture bytes and modification times, including explanations for skipped
candidates. CI runs Ubuntu on Python 3.11/3.14 and macOS on Python 3.14.
