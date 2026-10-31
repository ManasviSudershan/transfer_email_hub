using TransferAgent.Core.Files;
using TransferAgent.Core.Parsing;

namespace TransferAgent.Worker;

// Task 3.8 evaluation with the real model (6 parser calls): the genuine transcripts must pass, and each kind of wrong document must be
// held with a clear message. The roster name is what the admission record says, passed in separately for each case.
public static class ContentEval
{
    public static async Task<bool> RunAsync(IDocumentAnalyzer analyzer, string dir, CancellationToken ct = default)
    {
        var failures = 0;
        void Check(bool ok, string what, string? detail = null)
        {
            Console.WriteLine($"{(ok ? "PASS" : "FAIL")}  {what}{(detail is null ? "" : $"  [{detail}]")}");
            if (!ok) failures++;
        }

        async Task<ContentVerdict> Verdict(string file, string roster)
        {
            var bytes = await File.ReadAllBytesAsync(Path.Combine(dir, file), ct);
            var a = await analyzer.AnalyzeAsync(bytes, file, FileHash.Sha256Hex(bytes), ct);
            return a.Kind == AnalysisKind.Unsupported
                ? ContentCheck.NotReadableYet(file)
                : ContentCheck.Evaluate(file, a.Kind == AnalysisKind.Scanned, a.Transcript, a.Report, roster);
        }

        Console.WriteLine("-- genuine transcripts, in the student's own name, pass untouched");
        var lakeshore = await Verdict("Lakeshore_CC_Transcript_Jordan_Lee.pdf", "Jordan Lee");
        Check(lakeshore.Passed, "Lakeshore transcript for Jordan Lee", $"{lakeshore.Outcome}: {lakeshore.InternalReason}");
        var harbor = await Verdict("Harbor_College_Transcript_Jordan_Lee.pdf", "Jordan Lee");
        Check(harbor.Passed, "Harbor transcript, printed as \"Lee, Jordan A.\", for Jordan Lee", $"{harbor.Outcome}: {harbor.InternalReason}");

        Console.WriteLine("-- someone else's transcript is held for a person");
        var riley = await Verdict("Northfield_State_Transcript_Riley_Parker.pdf", "Jordan Lee");
        Check(riley.Outcome == ContentOutcome.NameMismatch && riley.NeedsPerson && riley.AskStudent && !riley.Retain, "Riley Parker's transcript sent by Jordan Lee", $"{riley.Outcome}");
        Check(riley.StudentMessage.Contains("Riley") && !riley.StudentMessage.Contains("Jordan") && riley.StudentMessage.Contains("If your name has changed"),
            "the student is told whose name is on it, not what the record says, and that a changed name is a valid reason");
        Console.WriteLine($"   the student reads: {riley.StudentMessage}");
        var swapped = await Verdict("Lakeshore_CC_Transcript_Jordan_Lee.pdf", "Priya Nair");
        Check(swapped.Outcome == ContentOutcome.NameMismatch, "Jordan Lee's transcript sent by Priya Nair", $"{swapped.Outcome}");

        Console.WriteLine("-- documents that are not transcripts");
        var syllabus = await Verdict("NSU_CS112_Syllabus.pdf", "Jordan Lee");
        Check(syllabus.Outcome == ContentOutcome.NotATranscript && syllabus.AskStudent && syllabus.StudentMessage.Contains("course syllabus"), "a course syllabus sent as a transcript", $"{syllabus.Outcome}");
        Console.WriteLine($"   the student reads: {syllabus.StudentMessage}");
        var menu = await Verdict("Cafe_Weekly_Menu.pdf", "Jordan Lee");
        Check(menu.Outcome is ContentOutcome.NotATranscript or ContentOutcome.NoCourses && menu.AskStudent, "an unrelated page (a cafe menu)", $"{menu.Outcome}");
        var blank = await Verdict("Blank_Page.pdf", "Jordan Lee");
        Check(blank.Outcome == ContentOutcome.Scanned && blank.NeedsPerson, "a blank page has no text, so a person looks at it", $"{blank.Outcome}");

        Console.WriteLine("-- files the system cannot read yet are kept for a person, never rejected");
        var scan = await Verdict("Lakeshore_CC_Transcript_Jordan_Lee_SCAN.pdf", "Jordan Lee");
        Check(scan.Outcome == ContentOutcome.Scanned && scan.NeedsPerson && !scan.AskStudent && scan.Retain, "a photographed transcript (a PDF that is only a picture)", $"{scan.Outcome}");
        var word = ContentCheck.NotReadableYet("transcript.docx");
        Check(word.NeedsPerson && !word.AskStudent, "a Word file");

        Console.WriteLine(failures == 0 ? "ALL PASS" : $"{failures} FAILED");
        return failures == 0;
    }
}
