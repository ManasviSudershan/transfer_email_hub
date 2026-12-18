import pytest

from transfer_agent.domain.files import file_hash, safe_file_name
from transfer_agent.domain.routing import attachment_policy
from transfer_agent.domain.routing.attachment_policy import AttachmentStatus

MB = 1024 * 1024


def test_sha256_of_abc_matches_the_published_test_vector():
    assert file_hash.sha256_hex(b"abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_sha256_of_nothing_matches_the_published_test_vector():
    assert file_hash.sha256_hex(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_different_bytes_give_different_hashes():
    assert file_hash.sha256_hex(bytes([1, 2, 3])) != file_hash.sha256_hex(bytes([1, 2, 4]))


@pytest.mark.parametrize("name,expected", [
    ("transcript.pdf", "transcript.pdf"),
    ("Jordan A. Lee transcript v2.pdf", "Jordan A. Lee transcript v2.pdf"),
    ("R\u00e9sum\u00e9 \u00e9valuation.pdf", "R\u00e9sum\u00e9 \u00e9valuation.pdf"),
])
def test_ordinary_names_are_kept(name, expected):
    assert safe_file_name.clean(name) == expected


@pytest.mark.parametrize("name,expected", [
    ("..\\..\\evil.pdf", "evil.pdf"),
    ("../../etc/passwd", "passwd"),
    ("C:\\Windows\\system32\\drivers\\x.pdf", "x.pdf"),
    ("/abs/path/file.pdf", "file.pdf"),
    ("folder/sub/../file.pdf", "file.pdf"),
])
def test_folders_and_traversal_are_removed(name, expected):
    assert safe_file_name.clean(name) == expected


@pytest.mark.parametrize("name,expected", [
    ("a<b>c.pdf", "a_b_c.pdf"),
    ("what?.pdf", "what_.pdf"),
    ("x*y|z.pdf", "x_y_z.pdf"),
    ("tab\there.pdf", "tab_here.pdf"),
    ("null\0byte.pdf", "null_byte.pdf"),
    ("invoice\u202efdp.exe", "invoice_fdp.exe"),
])
def test_characters_that_are_invalid_or_deceptive_are_replaced(name, expected):
    assert safe_file_name.clean(name) == expected


@pytest.mark.parametrize("name,expected", [("CON.pdf", "_CON.pdf"), ("nul.txt", "_nul.txt"), ("COM1", "_COM1"), ("lpt9.pdf", "_lpt9.pdf")])
def test_windows_device_names_are_defused(name, expected):
    assert safe_file_name.clean(name) == expected


@pytest.mark.parametrize("name", [None, "", "   ", "...", "..", "/"])
def test_empty_or_dots_only_names_get_a_placeholder(name):
    assert safe_file_name.clean(name) == "file"


def test_leading_dots_and_trailing_dots_and_spaces_are_trimmed():
    assert safe_file_name.clean("...hidden.pdf. . ") == "hidden.pdf"


def test_long_names_are_shortened_but_keep_the_extension():
    clean = safe_file_name.clean("a" * 400 + ".pdf")
    assert len(clean) == 100
    assert clean.endswith(".pdf")


@pytest.mark.parametrize("name", ["anything.pdf", "..\\..\\x.pdf", "a/b\\c<d>.pdf"])
def test_the_result_never_contains_a_path_separator_or_traversal(name):
    clean = safe_file_name.clean(name)
    assert "/" not in clean
    assert "\\" not in clean
    assert ".." not in clean


# ---- AttachmentAssess ----

def test_a_normal_pdf_is_accepted():
    assert attachment_policy.assess("t.pdf", "application/pdf", 1000).accepted


@pytest.mark.parametrize("name,ctype,size,expected", [
    ("t.pdf.exe", "application/pdf", 1000, AttachmentStatus.Unsafe),
    ("macro.docm", "application/msword", 1000, AttachmentStatus.Unsafe),
    ("t.pdf", "application/pdf", 0, AttachmentStatus.Empty),
    ("big.pdf", "application/pdf", 16 * MB, AttachmentStatus.TooLarge),
    ("notes.txt", "text/plain", 100, AttachmentStatus.Unsupported),
    ("scans.zip", "application/zip", 100, AttachmentStatus.Unsupported),
])
def test_each_problem_gets_its_own_verdict(name, ctype, size, expected):
    verdict = attachment_policy.assess(name, ctype, size)
    assert verdict.status == expected
    assert not verdict.accepted
    assert verdict.reason.strip() != ""


def test_unsafe_wins_over_other_problems():
    assert attachment_policy.assess("run.exe", "application/octet-stream", 0).status == AttachmentStatus.Unsafe
