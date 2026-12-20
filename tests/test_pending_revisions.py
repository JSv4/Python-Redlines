"""Inputs that already carry pending tracked changes (issue #41).

By default both engines accept every pending change in both documents before comparing them, so
the redline does not carry those changes over as tracked changes by their original
authors. run_redline warns when that is about to happen.
"""
import io
import re
import warnings
import xml.etree.ElementTree as ET
import zipfile

import pytest

from python_redlines import PendingRevisionsWarning
from python_redlines.engines import DocxodusEngine, XmlPowerToolsEngine, _pending_revision_parts

TRANSITIONAL = ("http://schemas.openxmlformats.org/wordprocessingml/2006/main",
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/")
STRICT = ("http://purl.oclc.org/ooxml/wordprocessingml/main",
          "http://purl.oclc.org/ooxml/officeDocument/relationships/")

PRIOR = 'w:author="A. Counsel" w:date="2026-08-14T16:20:00Z"'
INSERTION = f'<w:ins w:id="101" {PRIOR}><w:r><w:t>Maintain insurance.</w:t></w:r></w:ins>'
DELETION = f'<w:del w:id="102" {PRIOR}><w:r><w:delText>EUR 40,000</w:delText></w:r></w:del>'
FORMAT_CHANGE = f'<w:r><w:rPr><w:b/><w:rPrChange w:id="103" {PRIOR}><w:rPr/></w:rPrChange></w:rPr><w:t>Fee</w:t></w:r>'
PLAIN = '<w:r><w:t>Plain text.</w:t></w:r>'

# Story parts a .docx can relate from its main document: (relationship type, part name, root, content type).
STORIES = {
    "header": ("header", "word/header1.xml", "hdr", "header+xml"),
    "footer": ("footer", "word/footer1.xml", "ftr", "footer+xml"),
    "footnotes": ("footnotes", "word/footnotes.xml", "footnotes", "footnotes+xml"),
    "endnotes": ("endnotes", "word/endnotes.xml", "endnotes", "endnotes+xml"),
    "comments": ("comments", "word/comments.xml", "comments", "comments+xml"),
}


def build_docx(body, namespaces=TRANSITIONAL, styles=None, **stories):
    """A minimal .docx: one paragraph per item of *body*, plus any story parts given as
    {story: paragraph runs} and a styles part holding *styles* inside one style."""
    w_ns, rel_ns = namespaces
    root = f'xmlns:w="{w_ns}"'
    paragraphs = "".join(f"<w:p>{runs}</w:p>" for runs in body)
    parts = {"word/document.xml": f"<w:document {root}><w:body>{paragraphs}</w:body></w:document>"}
    overrides = [("/word/document.xml", "document.main+xml")]
    relationships = []

    for story, runs in stories.items():
        rel_type, name, element, content_type = STORIES[story]
        inner = f"<w:p>{runs}</w:p>"
        if story in ("footnotes", "endnotes", "comments"):
            note = {"footnotes": "footnote", "endnotes": "endnote", "comments": "comment"}[story]
            inner = f'<w:{note} w:id="1">{inner}</w:{note}>'
        parts[name] = f"<w:{element} {root}>{inner}</w:{element}>"
        overrides.append((f"/{name}", content_type))
        relationships.append((rel_type, name.split("/", 1)[1]))

    if styles is not None:
        parts["word/styles.xml"] = (f'<w:styles {root}><w:style w:type="paragraph" w:styleId="Normal">'
                                    f"{styles}</w:style></w:styles>")
        overrides.append(("/word/styles.xml", "styles+xml"))
        relationships.append(("styles", "styles.xml"))

    parts["[Content_Types].xml"] = (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        + "".join(f'<Override PartName="{name}" ContentType="application/'
                  f'vnd.openxmlformats-officedocument.wordprocessingml.{kind}"/>' for name, kind in overrides)
        + "</Types>")
    package_rels = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{}</Relationships>'
    parts["_rels/.rels"] = package_rels.format(
        f'<Relationship Id="rId1" Type="{rel_ns}officeDocument" Target="word/document.xml"/>')
    parts["word/_rels/document.xml.rels"] = package_rels.format("".join(
        f'<Relationship Id="rId{i}" Type="{rel_ns}{rel_type}" Target="{target}"/>'
        for i, (rel_type, target) in enumerate(relationships, 1)))

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, xml in parts.items():
            archive.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + xml)
    return output.getvalue()


def write(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    return path


# --- Finding pending changes ---

def test_clean_document_has_no_pending_revisions():
    assert _pending_revision_parts("tests/fixtures/original.docx") == []


@pytest.mark.parametrize("runs", [INSERTION, DELETION, FORMAT_CHANGE], ids=["insertion", "deletion", "formatting"])
def test_pending_change_in_the_body_is_found(tmp_path, runs):
    path = write(tmp_path, "doc.docx", build_docx([PLAIN, runs]))
    assert _pending_revision_parts(path) == ["word/document.xml"]


def test_pending_changes_in_headers_footers_notes_and_styles_are_found(tmp_path):
    path = write(tmp_path, "doc.docx", build_docx(
        [PLAIN], header=INSERTION, footer=DELETION, footnotes=INSERTION, endnotes=INSERTION,
        styles=f'<w:rPr><w:b/><w:rPrChange w:id="9" {PRIOR}><w:rPr/></w:rPrChange></w:rPr>'))
    assert sorted(_pending_revision_parts(path)) == [
        "word/endnotes.xml", "word/footer1.xml", "word/footnotes.xml", "word/header1.xml", "word/styles.xml"]


def test_pending_change_in_a_strict_document_is_found(tmp_path):
    """Docxodus converts Strict documents to transitional before comparing them."""
    path = write(tmp_path, "strict.docx", build_docx([INSERTION], namespaces=STRICT, header=DELETION))
    assert sorted(_pending_revision_parts(path)) == ["word/document.xml", "word/header1.xml"]


def test_pending_change_inside_a_comment_is_not_reported(tmp_path):
    """Docxodus keeps the comments part's own revisions, so nothing is lost there."""
    path = write(tmp_path, "doc.docx", build_docx([PLAIN], comments=INSERTION))
    assert _pending_revision_parts(path) == []


def rewrite(docx, drop=(), replace=None):
    """A copy of *docx* without the parts in *drop*, with *replace* = {part: bytes} applied."""
    replace = replace or {}
    source = zipfile.ZipFile(io.BytesIO(docx))
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for item in source.infolist():
            if item.filename not in drop:
                archive.writestr(item, replace.get(item.filename, source.read(item.filename)))
    return output.getvalue()


def test_main_document_without_relationships_is_still_checked(tmp_path):
    docx = rewrite(build_docx([INSERTION]), drop={"word/_rels/document.xml.rels"})
    assert _pending_revision_parts(write(tmp_path, "doc.docx", docx)) == ["word/document.xml"]


def test_a_missing_story_part_does_not_hide_the_others(tmp_path):
    """A relationship to a part the package lacks is skipped, not fatal."""
    docx = rewrite(build_docx([INSERTION], header=PLAIN, endnotes=DELETION), drop={"word/header1.xml"})
    assert sorted(_pending_revision_parts(write(tmp_path, "doc.docx", docx))) == [
        "word/document.xml", "word/endnotes.xml"]


@pytest.mark.parametrize("data", [b"not a docx", b""], ids=["text", "empty"])
def test_a_file_that_is_not_a_docx_reports_nothing(tmp_path, data):
    """The engine reports an unreadable input itself; the check must not raise first."""
    assert _pending_revision_parts(write(tmp_path, "doc.docx", data)) == []


@pytest.mark.parametrize("encoding", ["UTF-8", "UTF-16"])
def test_a_part_with_a_dtd_is_skipped(tmp_path, encoding):
    """A .docx may not contain a DTD, and expanding one is how an entity bomb works.
    The check must not depend on the part's encoding."""
    docx = build_docx([INSERTION])
    document = zipfile.ZipFile(io.BytesIO(docx)).read("word/document.xml").decode()
    with_dtd = (document.replace('encoding="UTF-8"', f'encoding="{encoding}"', 1)
                .replace("<w:document", '<!DOCTYPE w:document [<!ENTITY a "aaaa">]><w:document', 1))
    docx = rewrite(docx, replace={"word/document.xml": with_dtd.encode(encoding.lower())})
    assert _pending_revision_parts(write(tmp_path, "doc.docx", docx)) == []


def test_a_utf16_part_is_checked(tmp_path):
    """The control for the case above: UTF-16 without a DTD is read like any other part."""
    docx = build_docx([INSERTION])
    document = zipfile.ZipFile(io.BytesIO(docx)).read("word/document.xml").decode()
    utf16 = document.replace('encoding="UTF-8"', 'encoding="UTF-16"', 1).encode("utf-16")
    docx = rewrite(docx, replace={"word/document.xml": utf16})
    assert _pending_revision_parts(write(tmp_path, "doc.docx", docx)) == ["word/document.xml"]


def test_a_part_in_an_unknown_encoding_does_not_hide_the_others(tmp_path):
    """Expat raises LookupError, not a parse error, for an encoding Python doesn't know."""
    docx = build_docx([INSERTION], header=DELETION)
    header = zipfile.ZipFile(io.BytesIO(docx)).read("word/header1.xml")
    docx = rewrite(docx, replace={"word/header1.xml": header.replace(b'encoding="UTF-8"', b'encoding="x-no-such-codec"', 1)})
    assert _pending_revision_parts(write(tmp_path, "doc.docx", docx)) == ["word/document.xml"]


def test_unreadable_relationships_do_not_hide_the_main_document(tmp_path):
    docx = rewrite(build_docx([INSERTION], header=DELETION),
                   replace={"word/_rels/document.xml.rels": b"<Relationships"})
    assert _pending_revision_parts(write(tmp_path, "doc.docx", docx)) == ["word/document.xml"]


def test_a_corrupt_story_part_does_not_hide_the_others(tmp_path):
    """A part whose stored bytes fail their CRC check is skipped like a missing one."""
    docx = build_docx([INSERTION], header=PLAIN, endnotes=DELETION)
    assert docx.count(b"Plain text.") == 1  # the header's text, stored uncompressed
    docx = docx.replace(b"Plain text.", b"Plain_text.")
    assert sorted(_pending_revision_parts(write(tmp_path, "doc.docx", docx))) == [
        "word/document.xml", "word/endnotes.xml"]


# --- The warning from run_redline ---

def make_engine(engine_class):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return engine_class()


def template_document(term, *pending):
    """One sentence naming *term*, then *pending* paragraphs."""
    paragraphs = [f"<w:r><w:t>Deliver by the {term}.</w:t></w:r>", *pending]
    return template_with_body("".join(f"<w:p>{runs}</w:p>" for runs in paragraphs))


def template_with_body(body):
    """Replace the fixture's body, retaining the styles part WmlComparer needs."""
    w_ns = TRANSITIONAL[0]
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w:document xmlns:w="{w_ns}"><w:body>{body}</w:body></w:document>').encode()
    output = io.BytesIO()
    with zipfile.ZipFile("tests/fixtures/original.docx") as template, zipfile.ZipFile(output, "w") as archive:
        for item in template.infolist():
            archive.writestr(item, document if item.filename == "word/document.xml" else template.read(item.filename))
    return output.getvalue()


def authors(redline):
    """The author of each w:ins / w:del in the redline's main document."""
    with zipfile.ZipFile(io.BytesIO(redline)) as archive:
        xml = archive.read("word/document.xml").decode()
    return re.findall(r'<w:(?:ins|del)\b[^>]*\bw:author="([^"]*)"', xml)


@pytest.fixture
def with_pending():
    return template_document("Effective Date", INSERTION, DELETION)


@pytest.fixture
def edited_with_pending():
    return template_document("Commencement Date", INSERTION, DELETION)


def test_pending_revisions_warning_is_a_public_user_warning():
    assert issubclass(PendingRevisionsWarning, UserWarning)


@pytest.mark.parametrize("engine_class", [DocxodusEngine, XmlPowerToolsEngine])
def test_warns_when_both_documents_have_pending_changes(engine_class, with_pending, edited_with_pending):
    engine = make_engine(engine_class)
    with pytest.warns(PendingRevisionsWarning) as record:
        redline, _, stderr = engine.run_redline("Redline", with_pending, edited_with_pending)

    [warning] = [w for w in record if w.category is PendingRevisionsWarning]
    message = str(warning.message)
    assert message.startswith(
        "Pending tracked changes found in the original document (word/document.xml) "
        "and the modified document (word/document.xml).")
    assert engine_class.__name__ in message
    assert warning.filename == __file__, "the warning should point at the caller's line"
    # What the warning is about: the earlier reviewer's changes did not survive.
    assert "A. Counsel" not in authors(redline)
    assert "Redline" in authors(redline)
    if engine_class is DocxodusEngine:
        # The CLI reports accepted changes once per input (JSv4/Docxodus#1895).
        assert stderr.count("2 pending tracked change") == 2


@pytest.mark.parametrize("side", ["original", "modified"])
def test_warns_naming_only_the_document_with_pending_changes(tmp_path, with_pending, side):
    """Paths work as well as bytes, and only the document that has them is named."""
    clean = template_document("Commencement Date")
    documents = {"original": clean, "modified": clean, side: with_pending}
    original = write(tmp_path, "original.docx", documents["original"])
    modified = write(tmp_path, "modified.docx", documents["modified"])
    with pytest.warns(PendingRevisionsWarning,
                      match=rf"^Pending tracked changes found in the {side} document \(word/document\.xml\)\. "):
        DocxodusEngine().run_redline("Redline", original, modified)


@pytest.mark.parametrize("engine_class", [DocxodusEngine, XmlPowerToolsEngine])
def test_no_warning_without_pending_changes(engine_class):
    engine = make_engine(engine_class)
    with warnings.catch_warnings():
        warnings.simplefilter("error", PendingRevisionsWarning)
        engine.run_redline("Redline", "tests/fixtures/original.docx", "tests/fixtures/modified.docx")


@pytest.mark.parametrize("engine_class", [DocxodusEngine, XmlPowerToolsEngine])
def test_warns_for_identical_inputs_too(engine_class, with_pending):
    """Byte-identical inputs have their pending changes accepted like any other pair.
    Docxodus before v17.2.0 returned them untouched instead (JSv4/Docxodus#1894)."""
    engine = make_engine(engine_class)
    with pytest.warns(PendingRevisionsWarning):
        redline, _, _ = engine.run_redline("Redline", with_pending, with_pending)
    assert authors(redline) == []


@pytest.mark.parametrize("engine_class", [DocxodusEngine, XmlPowerToolsEngine])
def test_only_docxodus_suggests_preserve_input_revisions(engine_class, with_pending, edited_with_pending):
    engine = make_engine(engine_class)
    with pytest.warns(PendingRevisionsWarning) as record:
        engine.run_redline("Redline", with_pending, edited_with_pending)
    [warning] = [w for w in record if w.category is PendingRevisionsWarning]
    assert ("preserve_input_revisions=True" in str(warning.message)) == (engine_class is DocxodusEngine)


# --- Keeping them: DocxodusEngine's preserve_input_revisions (issue #41) ---

def pretty_printed(docx):
    """*docx* with a newline between the elements of its main document, as some tools write it."""
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(docx)) as source, zipfile.ZipFile(output, "w") as archive:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "word/document.xml":
                data = data.replace(b"><", b">\n<")
            archive.writestr(item, data)
    return output.getvalue()


def test_preserve_input_revisions_keeps_the_earlier_reviewers_changes(with_pending, edited_with_pending):
    """Pending changes in paragraphs the comparison leaves alone keep their author. The
    warning still fires, because the setting keeps them only there."""
    with pytest.warns(PendingRevisionsWarning,
                      match=r"With preserve_input_revisions=True, DocxodusEngine keeps them"):
        redline, _, _ = DocxodusEngine().run_redline(
            "Redline", with_pending, edited_with_pending, preserve_input_revisions=True)
    assert sorted(authors(redline)) == ["A. Counsel", "A. Counsel", "Redline", "Redline"]


def test_preserve_input_revisions_still_accepts_changes_in_an_edited_paragraph():
    """Docxodus keeps no pending change inside a paragraph the comparison edits. If an
    upgrade starts keeping them, this fails and the warning's wording should change."""
    original = template_document("Effective Date", INSERTION + "<w:r><w:t> Within 30 days.</w:t></w:r>")
    modified = template_document("Effective Date", INSERTION + "<w:r><w:t> Within 60 days.</w:t></w:r>")
    with pytest.warns(PendingRevisionsWarning):
        redline, _, _ = DocxodusEngine().run_redline("Redline", original, modified, preserve_input_revisions=True)
    assert "A. Counsel" not in authors(redline)
    assert "Redline" in authors(redline)


def test_preserve_input_revisions_returns_identical_inputs_unchanged(with_pending):
    """Nothing is accepted, so nothing is warned about (JSv4/Docxodus#1894)."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", PendingRevisionsWarning)
        redline, _, _ = DocxodusEngine().run_redline(
            "Redline", with_pending, with_pending, preserve_input_revisions=True)
    assert redline == with_pending


def test_preserve_input_revisions_ignores_xml_indentation(with_pending, edited_with_pending):
    """Re-saving with python-docx can remove whitespace between elements (JSv4/Docxodus#1938)."""
    with pytest.warns(PendingRevisionsWarning):
        redline, _, _ = DocxodusEngine().run_redline(
            "Redline", pretty_printed(with_pending), edited_with_pending, preserve_input_revisions=True)
    assert sorted(authors(redline)) == ["A. Counsel", "A. Counsel", "Redline", "Redline"]


def test_preserve_input_revisions_keeps_move_ends_after_paragraphs():
    """Word can close each half of a tracked move just outside its paragraph (JSv4/Docxodus#1992)."""
    def moved_paragraph(kind, range_id):
        return (f'<w:p><w:{kind}RangeStart w:id="{range_id}" w:name="clause" {PRIOR}/>'
                f'<w:{kind} w:id="{range_id + 1}" {PRIOR}>{PLAIN}</w:{kind}></w:p>'
                f'<w:{kind}RangeEnd w:id="{range_id}"/>')

    def draft(day):
        return template_with_body(
            f"<w:p><w:r><w:t>Deliver by {day}.</w:t></w:r></w:p>"
            + moved_paragraph("moveFrom", 5)
            + "<w:p><w:r><w:t>Keep this clause in place.</w:t></w:r></w:p>"
            + moved_paragraph("moveTo", 8))

    with pytest.warns(PendingRevisionsWarning):
        redline, _, _ = DocxodusEngine().run_redline(
            "Redline", draft("Monday"), draft("Tuesday"), preserve_input_revisions=True)
    assert authors(redline) == ["Redline", "Redline"]
    w = f"{{{TRANSITIONAL[0]}}}"
    with zipfile.ZipFile(io.BytesIO(redline)) as archive:
        body = ET.fromstring(archive.read("word/document.xml")).find(w + "body")
    move_names = set()
    for kind in ("moveFrom", "moveTo"):
        start, = body.iter(w + kind + "RangeStart")
        end, = body.findall(w + kind + "RangeEnd")
        assert start.attrib[w + "id"] == end.attrib[w + "id"]
        move_names.add(start.attrib[w + "name"])
        end_index = list(body).index(end)
        assert end_index > 0
        paragraph = body[end_index - 1]
        assert paragraph.tag == w + "p" and start in paragraph
        move = paragraph.find(w + kind)
        assert move.attrib[w + "author"] == "A. Counsel"
        assert "".join(move.itertext()) == "Plain text."
    assert len(move_names) == 1
