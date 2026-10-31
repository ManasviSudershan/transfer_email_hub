using System.Globalization;
using System.Text;

namespace TransferAgent.Agents.Tests;

// Builds a tiny valid PDF (Helvetica text at exact positions) so layout rules can be tested without any real document.
public static class TestPdf
{
    public static byte[] Build((double X, double Y, double Size, string Text)[][] pages, double width = 612, double height = 792)
    {
        var sb = new StringBuilder("%PDF-1.4\n");
        var offsets = new List<int>();
        void Obj(string body) { offsets.Add(sb.Length); sb.Append($"{offsets.Count} 0 obj\n{body}\nendobj\n"); }
        static string Esc(string s) => s.Replace("\\", "\\\\").Replace("(", "\\(").Replace(")", "\\)");

        Obj("<< /Type /Catalog /Pages 2 0 R >>");
        Obj($"<< /Type /Pages /Kids [{string.Join(" ", Enumerable.Range(0, pages.Length).Select(i => $"{4 + 2 * i} 0 R"))}] /Count {pages.Length} >>");
        Obj("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>");
        for (var i = 0; i < pages.Length; i++)
        {
            var content = string.Concat(pages[i].Select(t =>
                string.Create(CultureInfo.InvariantCulture, $"BT /F1 {t.Size} Tf {t.X} {t.Y} Td ({Esc(t.Text)}) Tj ET\n")));
            var box = string.Create(CultureInfo.InvariantCulture, $"[0 0 {width} {height}]");
            Obj($"<< /Type /Page /Parent 2 0 R /MediaBox {box} /Contents {5 + 2 * i} 0 R /Resources << /Font << /F1 3 0 R >> >> >>");
            Obj($"<< /Length {content.Length} >>\nstream\n{content}endstream");
        }

        var xref = sb.Length;
        sb.Append($"xref\n0 {offsets.Count + 1}\n0000000000 65535 f \n");
        foreach (var o in offsets) sb.Append($"{o:D10} 00000 n \n");
        sb.Append($"trailer\n<< /Size {offsets.Count + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF");
        return Encoding.ASCII.GetBytes(sb.ToString());
    }
}
