using Microsoft.Extensions.Options;
using TransferAgent.Core.Files;

namespace TransferAgent.Worker;

public sealed class StorageOptions
{
    // Relative paths are resolved against the Worker project folder, like Workbook:Path.
    public string Root { get; set; } = "../../storage";
}

// Where accepted attachments live. Local disk now (storage/cases/<case-id>/); Azure Blob later behind the same interface.
public interface IFileStore
{
    // Returns the path relative to the storage root, e.g. cases/BU-TC-2026-0001/ab12cd34ef56_transcript.pdf
    Task<string> SaveAsync(string caseId, string sha256, string fileName, byte[] content, CancellationToken ct = default);

    // The bytes of a file saved earlier, by the relative path SaveAsync returned.
    Task<byte[]> ReadAsync(string relativePath, CancellationToken ct = default);
}

public sealed class LocalFileStore(IOptions<StorageOptions> options, IHostEnvironment environment) : IFileStore
{
    private readonly string _root = Path.GetFullPath(Path.Combine(environment.ContentRootPath, options.Value.Root));

    public LocalFileStore(string absoluteRoot) : this(Options.Create(new StorageOptions { Root = absoluteRoot }), new RootOnlyEnvironment()) { }

    public async Task<string> SaveAsync(string caseId, string sha256, string fileName, byte[] content, CancellationToken ct = default)
    {
        // Case IDs come from our own counter, but treat the value as untrusted anyway.
        if (caseId.Any(c => !(char.IsLetterOrDigit(c) || c == '-'))) throw new ArgumentException("Unexpected case ID.", nameof(caseId));

        // The hash prefix makes the name unique within the case; the cleaned original name keeps it recognisable.
        var relative = Path.Combine("cases", caseId, $"{sha256[..12]}_{SafeFileName.Clean(fileName)}");
        var full = Path.GetFullPath(Path.Combine(_root, relative));
        if (!full.StartsWith(_root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Refusing to write outside the storage root.");

        Directory.CreateDirectory(Path.GetDirectoryName(full)!);
        var temp = full + ".part";
        await File.WriteAllBytesAsync(temp, content, ct);
        File.Move(temp, full, overwrite: true);
        return relative.Replace('\\', '/');
    }

    public async Task<byte[]> ReadAsync(string relativePath, CancellationToken ct = default)
    {
        var full = Path.GetFullPath(Path.Combine(_root, relativePath));
        if (!full.StartsWith(_root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Refusing to read outside the storage root.");
        return await File.ReadAllBytesAsync(full, ct);
    }

    // Lets the test build a store on a plain folder without a host.
    private sealed class RootOnlyEnvironment : IHostEnvironment
    {
        public string EnvironmentName { get; set; } = "Test";
        public string ApplicationName { get; set; } = "Test";
        public string ContentRootPath { get; set; } = Directory.GetCurrentDirectory();
        public Microsoft.Extensions.FileProviders.IFileProvider ContentRootFileProvider { get; set; } = null!;
    }
}
