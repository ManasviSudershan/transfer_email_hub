using TransferAgent.Core.Files;
using TransferAgent.Core.Routing;

namespace TransferAgent.Core.Tests;

public class FileHashTests
{
    [Fact]
    public void Sha256_of_abc_matches_the_published_test_vector() =>
        Assert.Equal("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", FileHash.Sha256Hex("abc"u8.ToArray()));

    [Fact]
    public void Sha256_of_nothing_matches_the_published_test_vector() =>
        Assert.Equal("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", FileHash.Sha256Hex([]));

    [Fact]
    public void Different_bytes_give_different_hashes() =>
        Assert.NotEqual(FileHash.Sha256Hex([1, 2, 3]), FileHash.Sha256Hex([1, 2, 4]));
}

public class SafeFileNameTests
{
    [Theory]
    [InlineData("transcript.pdf", "transcript.pdf")]
    [InlineData("Jordan A. Lee transcript v2.pdf", "Jordan A. Lee transcript v2.pdf")]
    [InlineData("Résumé évaluation.pdf", "Résumé évaluation.pdf")]
    public void Ordinary_names_are_kept(string name, string expected) => Assert.Equal(expected, SafeFileName.Clean(name));

    [Theory]
    [InlineData("..\\..\\evil.pdf", "evil.pdf")]
    [InlineData("../../etc/passwd", "passwd")]
    [InlineData("C:\\Windows\\system32\\drivers\\x.pdf", "x.pdf")]
    [InlineData("/abs/path/file.pdf", "file.pdf")]
    [InlineData("folder/sub/../file.pdf", "file.pdf")]
    public void Folders_and_traversal_are_removed(string name, string expected) => Assert.Equal(expected, SafeFileName.Clean(name));

    [Theory]
    [InlineData("a<b>c.pdf", "a_b_c.pdf")]
    [InlineData("what?.pdf", "what_.pdf")]
    [InlineData("x*y|z.pdf", "x_y_z.pdf")]
    [InlineData("tab\there.pdf", "tab_here.pdf")]
    [InlineData("null\0byte.pdf", "null_byte.pdf")]
    [InlineData("invoice\u202Efdp.exe", "invoice_fdp.exe")]
    public void Characters_that_are_invalid_or_deceptive_are_replaced(string name, string expected) => Assert.Equal(expected, SafeFileName.Clean(name));

    [Theory]
    [InlineData("CON.pdf", "_CON.pdf")]
    [InlineData("nul.txt", "_nul.txt")]
    [InlineData("COM1", "_COM1")]
    [InlineData("lpt9.pdf", "_lpt9.pdf")]
    public void Windows_device_names_are_defused(string name, string expected) => Assert.Equal(expected, SafeFileName.Clean(name));

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("   ")]
    [InlineData("...")]
    [InlineData("..")]
    [InlineData("/")]
    public void Empty_or_dots_only_names_get_a_placeholder(string? name) => Assert.Equal("file", SafeFileName.Clean(name));

    [Fact]
    public void Leading_dots_and_trailing_dots_and_spaces_are_trimmed() =>
        Assert.Equal("hidden.pdf", SafeFileName.Clean("...hidden.pdf. . "));

    [Fact]
    public void Long_names_are_shortened_but_keep_the_extension()
    {
        var clean = SafeFileName.Clean(new string('a', 400) + ".pdf");
        Assert.Equal(100, clean.Length);
        Assert.EndsWith(".pdf", clean);
    }

    [Theory]
    [InlineData("anything.pdf")]
    [InlineData("..\\..\\x.pdf")]
    [InlineData("a/b\\c<d>.pdf")]
    public void The_result_never_contains_a_path_separator_or_traversal(string name)
    {
        var clean = SafeFileName.Clean(name);
        Assert.DoesNotContain('/', clean);
        Assert.DoesNotContain('\\', clean);
        Assert.DoesNotContain("..", clean);
    }
}

public class AttachmentAssessTests
{
    [Fact]
    public void A_normal_pdf_is_accepted() =>
        Assert.True(AttachmentPolicy.Assess("t.pdf", "application/pdf", 1000).Accepted);

    [Theory]
    [InlineData("t.pdf.exe", "application/pdf", 1000, AttachmentStatus.Unsafe)]
    [InlineData("macro.docm", "application/msword", 1000, AttachmentStatus.Unsafe)]
    [InlineData("t.pdf", "application/pdf", 0, AttachmentStatus.Empty)]
    [InlineData("big.pdf", "application/pdf", 16L * 1024 * 1024, AttachmentStatus.TooLarge)]
    [InlineData("notes.txt", "text/plain", 100, AttachmentStatus.Unsupported)]
    [InlineData("scans.zip", "application/zip", 100, AttachmentStatus.Unsupported)]
    public void Each_problem_gets_its_own_verdict(string name, string type, long size, AttachmentStatus expected)
    {
        var verdict = AttachmentPolicy.Assess(name, type, size);
        Assert.Equal(expected, verdict.Status);
        Assert.False(verdict.Accepted);
        Assert.False(string.IsNullOrWhiteSpace(verdict.Reason));
    }

    [Fact]
    public void Unsafe_wins_over_other_problems() =>
        Assert.Equal(AttachmentStatus.Unsafe, AttachmentPolicy.Assess("run.exe", "application/octet-stream", 0).Status);
}
