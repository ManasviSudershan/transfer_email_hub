namespace TransferAgent.Mail;

public sealed class MailOptions
{
    public string ImapHost { get; set; } = "imap.gmail.com";
    public int ImapPort { get; set; } = 993;
    public string SmtpHost { get; set; } = "smtp.gmail.com";
    public int SmtpPort { get; set; } = 465;
    public string User { get; set; } = "";
    public string AppPassword { get; set; } = "";
}
