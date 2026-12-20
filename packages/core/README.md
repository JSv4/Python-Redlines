# python-redlines

Generate tracked-change "redline" `.docx` documents by comparing two Word files.

`python-redlines` is the pure-Python core. The comparison engines themselves are
compiled .NET binaries shipped in separate, optional companion packages — install
the one(s) you need as extras:

```bash
pip install python-redlines[docxodus]          # Docxodus engine
pip install python-redlines[ooxmlpowertools]    # Open-XML-PowerTools engine
pip install python-redlines[all]                # both
```

Binaries are prebuilt for each platform and embedded in the companion package's
wheel — no .NET SDK and no local compilation are needed to install or use it.

## Usage

```python
from python_redlines import DocxodusEngine

engine = DocxodusEngine()
redline_bytes, stdout, stderr = engine.run_redline(
    "Author Name",
    original=open("original.docx", "rb").read(),
    modified=open("modified.docx", "rb").read(),
)
```

`DocxodusEngine` runs DocxDiff. The `engine` selector was removed in 1.0.0 along
with WmlComparer. See the [project README](https://github.com/JSv4/Python-Redlines#comparison-settings-docxodusengine-only)
for supported settings.

From 2.0.0 onward, each extra pins its companion package to the same release
version as the wrapper. For older releases, pin both packages explicitly (for
example, `python-redlines[docxodus]==0.3.0` and
`python-redlines-docxodus==0.3.0`). Existing published metadata is unchanged.

3.2.0 bundles Docxodus v17.3.0 and adds one setting, `preserve_input_revisions`, which
keeps some of the inputs' pending tracked changes under their own authors. Byte-identical
inputs that carry pending tracked changes now have them accepted and warned about like
any other pair, and the engine notes accepted changes on stderr. See
[Upgrading to 3.2.0](https://github.com/JSv4/Python-Redlines#upgrading-to-320).

3.1.1 keeps the 3.0.0 engine. An engine whose binary is already extracted no longer
needs the companion package's platform archive, so an image that extracts the engine
at build time can delete it. Pass the same absolute `target_path` to the engine at build time
and at runtime, because the default cache directory depends on the user. See
[Upgrading to 3.1.1](https://github.com/JSv4/Python-Redlines#upgrading-to-311).

3.1.0 keeps the 3.0.0 engine. It adds `PendingRevisionsWarning`, emitted when an
input document carries pending tracked changes that the comparison will accept, and
an engine now starts from a binary extracted ahead of time onto a read-only
filesystem. See [Upgrading to 3.1.0](https://github.com/JSv4/Python-Redlines#upgrading-to-310).

3.0.0 bundles Docxodus v17.0.0 and adds one setting, `minimum_anchor_word_count`.
Existing call signatures and settings are unchanged from 2.0.0, but comparison markup
and revision counts can differ, and some very deeply nested documents are now refused.
It requires Python 3.11 or newer; 2.0.0 was the last release to support 3.9 and 3.10.
Review representative redlines when upgrading; see the
[3.0.0 migration guide](https://github.com/JSv4/Python-Redlines#upgrading-to-300).

An unsuccessful engine exit raises `EngineExecutionError`, a subclass of
`subprocess.CalledProcessError`. Its message includes the captured stderr and
stdout; `returncode`, `cmd`, `stdout`/`output`, and `stderr` remain available.

If an engine's companion package is not installed, instantiating the engine
raises `EngineNotInstalledError` with the `pip install` command to fix it.

See the [project repository](https://github.com/JSv4/Python-Redlines) for details.
