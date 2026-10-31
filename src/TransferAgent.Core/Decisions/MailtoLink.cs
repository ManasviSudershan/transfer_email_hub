namespace TransferAgent.Core.Decisions;

// A mailto: link that opens a reply with the subject and body already filled in (works in every mail client, no app needed).
public static class MailtoLink
{
    public static string Build(string to, string subject, string body) =>
        $"mailto:{Uri.EscapeDataString(to).Replace("%40", "@")}?subject={Uri.EscapeDataString(subject)}&body={Uri.EscapeDataString(body.Replace("\r\n", "\n").Replace("\n", "\r\n"))}";
}
