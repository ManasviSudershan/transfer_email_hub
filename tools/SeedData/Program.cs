using System.Globalization;
using System.Text.Json;
using QuestPDF.Infrastructure;
using SeedData;

CultureInfo.DefaultThreadCurrentCulture = CultureInfo.InvariantCulture;
CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
QuestPDF.Settings.License = LicenseType.Community;

static string FindRoot()
{
    var dir = new DirectoryInfo(AppContext.BaseDirectory);
    while (dir is not null && !File.Exists(Path.Combine(dir.FullName, "TransferAgent.slnx"))) dir = dir.Parent;
    return dir?.FullName ?? throw new InvalidOperationException("Run from inside the repository (TransferAgent.slnx not found).");
}

var outDir = args.Length > 0 ? args[0] : Path.Combine(FindRoot(), "data", "synthetic", "transcripts");
Directory.CreateDirectory(outDir);

LakeshoreTranscript.Generate(Path.Combine(outDir, "Lakeshore_CC_Transcript_Jordan_Lee.pdf"));
HarborTranscript.Generate(Path.Combine(outDir, "Harbor_College_Transcript_Jordan_Lee.pdf"));

// Answer key for the parser test (task 3.2): what a correct parse of Case A looks like.
object Key(string inst, string calendar, IReadOnlyList<Term> terms) => new
{
    institution = inst, calendar,
    terms = terms.Select(t => new { term = t.Name, courses = t.Courses.Select(c => new { code = c.Code, title = c.Title, credits = c.Credits, grade = c.Grade }) }),
};
File.WriteAllText(Path.Combine(outDir, "Case_A_expected.json"),
    JsonSerializer.Serialize(new[]
    {
        Key("Lakeshore Community College", "semester", CaseAData.Lakeshore),
        Key("Harbor College", "quarter", CaseAData.Harbor),
    }, new JsonSerializerOptions { WriteIndented = true }));

// A fictional engineering school for a Computer Science applicant (Satyendra Kumar).
HalvorsenTranscript.Generate(Path.Combine(outDir, "Halvorsen_Institute_Transcript_Satyendra_Kumar.pdf"));

// Student-side syllabi for the Case A courses BU has no decision for (task 1.6), named after the course code as the request asks.
// (BU's own syllabi are not generated here: they are loaded from data/synthetic/syllabi into the bu_syllabi table, task 1.10.)
StudentSyllabi.GenerateAll(Path.Combine(Path.GetDirectoryName(outDir)!, "student_syllabi"));

// Case C: a fictional two-column graduate transcript (monospaced registrar layout) for extraction and parser tests.
MultiColumnTranscript.Generate(Path.Combine(outDir, "Northfield_State_Transcript_Riley_Parker.pdf"));
File.WriteAllText(Path.Combine(outDir, "Case_C_expected.json"),
    JsonSerializer.Serialize(new
    {
        institution = "Northfield State University",
        calendar = "unknown",
        student_name = CaseCData.Student.FullName,
        courses = CaseCData.Terms.SelectMany(t => t.Courses.Select(c => new
        {
            code = c.Code, title = c.Title, credits = c.Attempted, credits_earned = c.Earned, grade = c.Grade, term = t.Name,
        })),
    }, new JsonSerializerOptions { WriteIndented = true }));

// Cases D, E, F: layouts that differ on purpose (UK academic years, German ECTS, flat multi-page list).
OtherFormats.GenerateUk(Path.Combine(outDir, OtherFormats.Uk.FileName));
OtherFormats.GenerateEcts(Path.Combine(outDir, OtherFormats.Ects.FileName));
OtherFormats.GenerateFlat(Path.Combine(outDir, OtherFormats.Flat.FileName));
foreach (var t in new[] { OtherFormats.Uk, OtherFormats.Ects, OtherFormats.Flat })
    File.WriteAllText(Path.Combine(outDir, t.AnswerKey),
        JsonSerializer.Serialize(new
        {
            institution = t.Institution,
            student_name = t.StudentName,
            courses = t.Courses.Select(c => new { code = c.Code, title = c.Title, credits = c.Credits, grade = c.Grade, term = c.Term, result = c.Result }),
        }, new JsonSerializerOptions { WriteIndented = true }));

// Files that are not transcripts, for the content check (task 3.8).
OtherDocuments.Generate(outDir);

Console.WriteLine($"Wrote 6 transcripts + answer keys + 3 non-transcript files to {outDir}");
