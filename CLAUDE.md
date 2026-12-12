# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Python-Redlines generates `.docx` redline/tracked-changes documents by comparing two Word files. A pure-Python wrapper drives compiled C# (.NET 10) engine binaries; the Python layer handles platform detection, binary extraction, temp file management, and subprocess execution.

Two comparison engines are available:
- **XmlPowerToolsEngine** — wraps Open-XML-PowerTools WmlComparer (original engine).
  Deprecated as of 1.0.0: instantiating it emits a `DeprecationWarning`. Still published.
- **DocxodusEngine** — wraps Docxodus v17.2.0, a modernized .NET 10.0 fork with better move detection.
  Runs `DocxDiff`, its only algorithm — Docxodus v11.0.0 deleted `WmlComparer`.

## Monorepo structure — three published packages

This repo publishes **three** PyPI packages, each with its own `pyproject.toml` under `packages/`:

| Directory | PyPI name | Contents | Wheel |
|---|---|---|---|
| `packages/core` | `python-redlines` | Pure-Python wrapper (`engines.py`) | `py3-none-any` |
| `packages/ooxmlpowertools` | `python-redlines-ooxmlpowertools` | Open-XML-PowerTools binary | per-platform |
| `packages/docxodus` | `python-redlines-docxodus` | Docxodus binary | per-platform |

Engine binaries are **optional dependencies**. Users install an engine via an extra:
`pip install python-redlines[docxodus]`, `[ooxmlpowertools]`, or `[all]`. The core
package has no binaries; each binary package ships one platform's compiled binary as a
prebuilt wheel, so end users never compile anything.

The repo root is **not** an installable project — its `pyproject.toml` holds only
shared pytest/coverage config.

## GitHub Action

The repo root also publishes a composite GitHub Action (`uses: JSv4/Python-Redlines@<ref>`),
issue #12. `action.yml` wires inputs/artifact-upload; the logic lives in
`action/redline_changed.py` (stdlib-only driver): auto-detects `.docx` files changed
between two commits (PR base/head, push before/after, or explicit `base-ref`/`head-ref`)
or takes an explicit `original`/`modified` pair, runs an engine via pip-installed
python-redlines (PyPI wheels, not the working tree), and optionally renders HTML previews
by invoking the Docxodus `Docx2Html` dotnet tool with `--track-changes` (requires
Docxodus ≥ 7.1.0, satisfied by the current NuGet release, so `auto` renders; it still
skips gracefully when the tool is absent or pinned older). Script unit +
integration tests: `tests/test_action_script.py`; action-level self-test:
`.github/workflows/redline-action-test.yml` (runs the action from the checkout in both
modes and asserts on outputs).

## Commands

```bash
# Initialize the Docxodus submodule (required before building its engine)
git submodule update --init --recursive

# Build engine binaries for one or more platforms (requires .NET 10.0 SDK).
# RIDs: linux-x64 linux-arm64 win-x64 win-arm64 osx-x64 osx-arm64
python build_differ.py linux-x64
python build_differ.py --all

# Install all three packages editable for development
pip install -e packages/core -e packages/ooxmlpowertools -e packages/docxodus pytest hatchling

# Run tests (from repo root)
python -m pytest tests/
python -m pytest tests/test_openxml_differ.py::test_run_redlines_with_real_files

# Build a package wheel
python -m build packages/core
python -m build --wheel packages/docxodus      # needs an archive in _binaries/ first
```

## Architecture

1. **Core Python layer** (`packages/core/src/python_redlines/engines.py`):
   - `BaseEngine` — locates the engine binary in its companion package via
     `importlib.resources`, extracts the platform archive once into a writable
     user cache dir (`platformdirs.user_cache_dir`), and runs it via subprocess.
   - `XmlPowerToolsEngine` / `DocxodusEngine` — subclasses declaring `BINARY_PACKAGE`,
     `BINARY_BASE_NAME`, and `EXTRA_NAME`.
   - `EngineNotInstalledError` — raised on instantiation if the companion binary
     package is missing, with the `pip install` command to fix it.

   Both engines expose `run_redline(author_tag, original, modified, **kwargs)`.
   `DocxodusEngine` overrides `_build_command()` to translate kwargs (e.g. `detect_moves`,
   `case_insensitive`) into CLI flags. It raises `ValueError` for unknown kwargs and for the
   three removed with WmlComparer in Docxodus v11.0.0 — `engine`, `detail_threshold`,
   `simplify_move_markup` — rather than dropping them: the CLI warn-and-ignores two of them,
   so passing them through would report a setting that did nothing, and silently dropping
   `engine="wmlcomparer"` would return DocxDiff output to a caller who asked for something
   else. `XmlPowerToolsEngine` uses the legacy 4-positional-arg format and ignores kwargs.

   `BaseEngine.run_redline` registers **only files it created** for cleanup. Adding a
   caller-supplied path there deletes the user's own document (fixed in 1.0.0), and the
   output scratch file uses `mkstemp`, not `NamedTemporaryFile(delete=False).name`, which
   leaked an unclosed file object (issue #30).

   `BaseEngine.run_redline` emits `PendingRevisionsWarning` (issue #41) when either input
   carries pending tracked changes in the parts both engines accept before comparing: the
   main document and its headers, footers, footnotes, endnotes and styles, found by walking
   relationships rather than guessing part names. Byte-identical inputs warn too: since v17.2.0
   Docxodus accepts their pending changes like any other pair's (JSv4/Docxodus#1894), where
   earlier versions returned them untouched.

   `DocxodusEngine`'s `preserve_input_revisions=True` (`--preserve-input-revisions`) keeps pending
   changes only in blocks the comparison leaves unchanged or inserts, so it still warns, with wording for that
   mode; only byte-identical inputs, which it returns as they came, are exempt. A strict xfail in
   `tests/test_pending_revisions.py` tracks JSv4/Docxodus#1938 (a shared change is dropped when the
   inputs' XML whitespace differs): when it starts passing, remove the xfail and the README's
   known-issue note.

2. **Binary packages** ship one platform archive under
   `src/<pkg>/_binaries/<rid>.tar.gz` (or `.zip` for Windows). The archive is
   gitignored; CI builds it. The hatchling build hook `hatch_build.py` reads which
   RID archive is present and stamps the wheel's platform tag accordingly.

3. **C# sources**:
   - `csproj/Program.cs` — Open-XML-PowerTools CLI tool
   - `docxodus/tools/redline/Program.cs` — Docxodus CLI tool (git submodule)

   `build_differ.py` compiles an engine for a given RID with `dotnet publish` and
   writes a single flat archive into the corresponding binary package's `_binaries/`.

   The two engines target different frameworks — `csproj` is `net8.0`, `docxodus/tools/redline`
   is `net10.0` — so `build_differ.py`'s `ENGINES` list carries a per-engine `tfm`. The .NET 10
   SDK builds both; `global.json` pins it.

## Build & release flow

- A binary-package wheel must contain **exactly one** platform archive. Each
  `build_differ.py <rid>` invocation clears old archives, so build one RID, build
  the wheel, repeat.
- `.github/workflows/ci.yml` — tests on each OS (native RID) + builds all wheels.
- `.github/workflows/python-publish.yml` — on release, builds per-platform engine
  wheels across 3 OS runners, the core sdist+wheel, and publishes all three packages.

## Version management

`packages/core/src/python_redlines/__about__.py` is the single source of truth.
The two binary packages read it via `[tool.hatch.version] path = "../core/..."`,
so all three always share one version. The core's `hatch_build.py` metadata hook
generates exact companion dependency pins from the same version. Bump only that file.

## Testing Notes

Tests live in repo-root `tests/` and must be run from the repo root (fixtures use
relative paths like `tests/fixtures/original.docx`). They require all three packages
installed and the binaries built for the current platform. The XmlPowerToolsEngine
integration test validates exactly 9 revisions on the fixture documents; the
DocxodusEngine one validates 10.

## Stdout Format Differences

- **XmlPowerToolsEngine**: `"Revisions found: 9"`
- **DocxodusEngine**: `"Redline complete: 10 revision(s) found"`

The Docxodus count is measured, not derived — re-measure it after any submodule bump and
re-pin `EXPECTED_REVISIONS` in `tests/test_docxodus_engine.py`. Clear
`~/.cache/python-redlines` first: the extraction cache keys on the installed binary
*package* version, so a rebuilt binary at an unchanged version is otherwise ignored.
