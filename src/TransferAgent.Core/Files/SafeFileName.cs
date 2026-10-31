namespace TransferAgent.Core.Files;

// Turns a name chosen by a stranger into one that is safe to use on our disk: no folders, no traversal, no device names.
public static class SafeFileName
{
    private const int MaxLength = 100;

    private static readonly HashSet<string> ReservedWindowsNames = new(StringComparer.OrdinalIgnoreCase)
    {
        "CON", "PRN", "AUX", "NUL",
        "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
        "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
    };

    public static string Clean(string? name)
    {
        // Keep only the last path segment, whichever slash style was used.
        var leaf = (name ?? "").Replace('\\', '/').Split('/').LastOrDefault() ?? "";

        var chars = leaf.Select(c => char.IsControl(c) || c is '<' or '>' or ':' or '"' or '|' or '?' or '*' or '‮' or '‎' or '‏' ? '_' : c).ToArray();
        var cleaned = new string(chars).Trim().Trim('.', ' ');
        if (cleaned.Length == 0) return "file";

        var ext = Path.GetExtension(cleaned);
        var stem = Path.GetFileNameWithoutExtension(cleaned);
        if (ReservedWindowsNames.Contains(stem)) stem = "_" + stem;

        if (stem.Length + ext.Length > MaxLength) stem = stem[..Math.Max(1, MaxLength - ext.Length)];
        return stem + ext;
    }
}
