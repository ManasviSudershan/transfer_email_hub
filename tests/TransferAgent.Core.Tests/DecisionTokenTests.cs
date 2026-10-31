using System.Text;
using TransferAgent.Core.Decisions;

namespace TransferAgent.Core.Tests;

public class DecisionTokenTests
{
    private static readonly byte[] Key = Encoding.UTF8.GetBytes("unit-test-secret-key-0123456789");
    private const string Case = "BU-TC-2026-0042";
    private const string Eval = "dr.morgan@bu.edu";

    private static string Token() => DecisionToken.Create(Key, Case, 7, 2, Eval);

    [Fact]
    public void A_token_has_the_agreed_shape_and_verifies()
    {
        var t = Token();
        Assert.Matches(@"^DEC-7\.2\.[0-9a-f]{16}$", t);
        Assert.Equal(TokenCheck.Valid, DecisionToken.Verify(Key, t, Case, Eval));
    }

    [Fact]
    public void The_token_is_stable_and_ignores_letter_case_of_the_case_and_the_address()
    {
        Assert.Equal(Token(), DecisionToken.Create(Key, Case.ToLowerInvariant(), 7, 2, "  DR.Morgan@BU.edu "));
        Assert.Equal(TokenCheck.Valid, DecisionToken.Verify(Key, Token().ToUpperInvariant(), Case, Eval));
    }

    [Fact]
    public void A_different_evaluator_case_or_key_fails()
    {
        var t = Token();
        Assert.Equal(TokenCheck.BadSignature, DecisionToken.Verify(Key, t, Case, "someone.else@bu.edu"));
        Assert.Equal(TokenCheck.BadSignature, DecisionToken.Verify(Key, t, "BU-TC-2026-0043", Eval));
        Assert.Equal(TokenCheck.BadSignature, DecisionToken.Verify(Encoding.UTF8.GetBytes("another-secret-key-0123456789ab"), t, Case, Eval));
    }

    [Fact]
    public void A_changed_packet_number_or_version_or_signature_fails()
    {
        var mac = Token()[^16..];
        Assert.Equal(TokenCheck.BadSignature, DecisionToken.Verify(Key, $"DEC-8.2.{mac}", Case, Eval));
        Assert.Equal(TokenCheck.BadSignature, DecisionToken.Verify(Key, $"DEC-7.3.{mac}", Case, Eval));
        Assert.Equal(TokenCheck.BadSignature, DecisionToken.Verify(Key, $"DEC-7.2.{new string('0', 16)}", Case, Eval));
    }

    [Theory]
    [InlineData("")]
    [InlineData("DEC-")]
    [InlineData("DEC-7.2")]
    [InlineData("DEC-x.2.0123456789abcdef")]
    [InlineData("DEC-0.1.0123456789abcdef")]
    [InlineData("DEC-7.2.0123456789abcde")]
    [InlineData("DEC-7.2.0123456789abcdeg")]
    [InlineData("TOKEN-7.2.0123456789abcdef")]
    [InlineData("DEC-7.2.0123456789abcdef.extra")]
    public void Malformed_tokens_are_reported_as_such(string token) => Assert.Equal(TokenCheck.Malformed, DecisionToken.Verify(Key, token, Case, Eval));

    [Fact]
    public void Parse_returns_the_parts_without_trusting_them()
    {
        var p = DecisionToken.Parse(Token());
        Assert.Equal(7, p!.PacketId);
        Assert.Equal(2, p.Version);
        Assert.Null(DecisionToken.Parse(null));
    }

    [Fact]
    public void The_reply_link_carries_the_subject_and_the_body_encoded()
    {
        var link = MailtoLink.Build("bu.transfer.intake@gmail.com", "[BU-TC-2026-0042][DEC-7.2.abc] Decision needed: A & B", "C1: APPROVE CAS CS 112\r\n");
        Assert.StartsWith("mailto:bu.transfer.intake@gmail.com?subject=", link);
        Assert.Contains("%5BBU-TC-2026-0042%5D%5BDEC-7.2.abc%5D%20Decision%20needed%3A%20A%20%26%20B", link);
        Assert.EndsWith("&body=C1%3A%20APPROVE%20CAS%20CS%20112%0D%0A", link);
    }
}
