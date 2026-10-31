namespace TransferAgent.Core.Routing;

public enum AttachmentStatus { Accepted, Unsafe, Unsupported, TooLarge, Empty }

// Reason is plain language, shown to the student and kept in the documents table.
public sealed record AttachmentVerdict(AttachmentStatus Status, string Reason)
{
    public bool Accepted => Status == AttachmentStatus.Accepted;
}

// What we will open (readable) and what we will never open (unsafe). Used by routing rules R2 and R6 and by file storage.
public static class AttachmentPolicy
{
    public const long MaxBytes = 15L * 1024 * 1024;

    private static readonly HashSet<string> Readable = new(StringComparer.OrdinalIgnoreCase)
        { ".pdf", ".docx", ".doc", ".png", ".jpg", ".jpeg", ".tif", ".tiff" };

    // Executables, scripts, shortcuts, disk images and macro-enabled Office files.
    private static readonly HashSet<string> Blocked = new(StringComparer.OrdinalIgnoreCase)
    {
        ".exe", ".dll", ".com", ".scr", ".bat", ".cmd", ".msi", ".msp", ".js", ".jse", ".vbs", ".vbe", ".wsf", ".wsh",
        ".ps1", ".psm1", ".jar", ".lnk", ".hta", ".reg", ".iso", ".img", ".cpl", ".inf", ".sh",
        ".docm", ".dotm", ".xlsm", ".xltm", ".xlam", ".pptm", ".potm", ".ppam", ".sldm",
    };

    private static readonly string[] BlockedContentTypes =
        ["application/x-msdownload", "application/x-dosexec", "application/x-msdos-program", "application/x-sh", "application/java-archive"];

    public static bool IsUnsafe(string fileName, string contentType)
    {
        var name = fileName.Trim().TrimEnd('.', ' ');
        // U+202E (right-to-left override) makes "invoice-fdp.exe" display as "invoice-exe.pdf".
        if (name.Contains('‮')) return true;

        // Every dot-separated part after the first counts, so "transcript.pdf.exe" is caught.
        var parts = name.Split('.').Skip(1);
        if (parts.Any(p => Blocked.Contains("." + p.Trim()))) return true;

        var type = contentType.ToLowerInvariant();
        return BlockedContentTypes.Contains(type) || type.Contains("macroenabled");
    }

    public static bool IsReadableDocument(string fileName, long sizeBytes) =>
        sizeBytes is > 0 && sizeBytes <= MaxBytes && Readable.Contains(Path.GetExtension(fileName.Trim().TrimEnd('.', ' ')));

    // One verdict per attachment, checked in order of seriousness.
    public static AttachmentVerdict Assess(string fileName, string contentType, long sizeBytes)
    {
        if (IsUnsafe(fileName, contentType)) return new(AttachmentStatus.Unsafe, "a program, script or macro-enabled file");
        if (sizeBytes <= 0) return new(AttachmentStatus.Empty, "empty file");
        if (sizeBytes > MaxBytes) return new(AttachmentStatus.TooLarge, "larger than 15 MB");
        if (!Readable.Contains(Path.GetExtension(fileName.Trim().TrimEnd('.', ' ')))) return new(AttachmentStatus.Unsupported, "a file type we cannot read");
        return new(AttachmentStatus.Accepted, "");
    }
}
