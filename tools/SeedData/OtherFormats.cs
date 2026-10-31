using QuestPDF.Fluent;
using QuestPDF.Helpers;
using QuestPDF.Infrastructure;

namespace SeedData;

// Printed exactly as the document shows it (credits as text, grades as text), because that is what a parser must return.
public sealed record PrintedCourse(string Code, string Title, string Credits, string Grade, string? Term, string? Result = null);

public sealed record PrintedTranscript(string FileName, string AnswerKey, string Institution, string StudentName, IReadOnlyList<PrintedCourse> Courses);

// Layouts that differ on purpose from Case A (term-grouped tables) and Case C (two monospaced page columns): a UK academic-year
// layout with percentage marks and a resit, a German ECTS layout with a 1.0-is-best scale and decimal commas, and a flat
// multi-page list with the term as a column, a repeating page header and a transfer-credit section.
public static class OtherFormats
{
    // ---------------- Case D: UK ----------------
    public static readonly PrintedTranscript Uk = new(
        "Thornbury_University_Transcript_Amelia_Whitcombe.pdf", "Case_D_expected.json",
        "Thornbury University", "Amelia J. Whitcombe",
        [
            new("CS1010", "Programming Fundamentals", "20", "72", "2023/24", "Pass"),
            new("MA1020", "Discrete Mathematics", "20", "65", "2023/24", "Pass"),
            new("CS1030", "Computer Systems", "20", "58", "2023/24", "Pass"),
            new("PH1040", "Academic and Professional Skills", "10", "81", "2023/24", "Pass"),
            new("CS2010", "Algorithms and Data Structures", "20", "61", "2024/25", "Pass"),
            new("CS2020", "Database Systems", "20", "49", "2024/25", "Pass"),
            new("CS2030", "Software Engineering", "20", "70", "2024/25", "Pass"),
            new("CS2040", "Web Technologies", "20", "38", "2024/25", "Fail"),
            new("CS2040R", "Web Technologies (resit)", "20", "40", "2025/26", "Pass"),
        ]);

    public static void GenerateUk(string path)
    {
        Document.Create(doc => doc.Page(page =>
        {
            Setup(page);
            page.Content().Column(col =>
            {
                col.Spacing(8);
                col.Item().Text("THORNBURY UNIVERSITY").FontSize(18).Bold();
                col.Item().Text("Registry  |  Academic Transcript  |  Programme: BSc (Hons) Computer Science").FontSize(9);
                col.Item().LineHorizontal(1);
                col.Item().Text("Student:  Amelia J. Whitcombe        Student number:  230-418-77        Date of issue:  14/02/2026").FontSize(9);
                col.Item().Text("Date of birth:  09/05/2004        Mode of study:  Full time        Entry:  September 2023").FontSize(9);

                foreach (var year in new[] { "2023/24", "2024/25", "2025/26" })
                {
                    var rows = Uk.Courses.Where(c => c.Term == year).ToList();
                    col.Item().PaddingTop(6).Text($"Academic Year {year}").Bold();
                    col.Item().Table(t =>
                    {
                        t.ColumnsDefinition(c => { c.ConstantColumn(60); c.RelativeColumn(); c.ConstantColumn(50); c.ConstantColumn(50); c.ConstantColumn(50); });
                        foreach (var h in new[] { "Module", "Title", "Credits", "Mark %", "Result" }) t.Cell().BorderBottom(0.5f).PaddingVertical(2).Text(h).Bold().FontSize(8);
                        foreach (var r in rows)
                        {
                            t.Cell().PaddingVertical(2).Text(r.Code);
                            t.Cell().PaddingVertical(2).Text(r.Title);
                            t.Cell().PaddingVertical(2).AlignRight().Text(r.Credits);
                            t.Cell().PaddingVertical(2).AlignRight().Text(r.Grade);
                            t.Cell().PaddingVertical(2).AlignRight().Text(r.Result!);
                        }
                    });
                }
                col.Item().PaddingTop(8).Text("UK credits: 120 credits per year of full-time study. Pass mark 40%. Marks shown are first-attempt marks unless the module is marked as a resit; a resit mark is capped at 40%.").FontSize(8);
                col.Item().Text("Credits passed to date: 180      Progression: eligible to continue      Classification: not yet awarded").FontSize(9);
                col.Item().AlignCenter().Text("-- End of transcript --").FontSize(8);
            });
        })).GeneratePdf(path);
    }

    // ---------------- Case E: German / ECTS ----------------
    public static readonly PrintedTranscript Ects = new(
        "TH_Rheinfeld_Transcript_Lukas_Brandt.pdf", "Case_E_expected.json",
        "Technische Hochschule Rheinfeld", "Lukas Brandt",
        [
            new("INF-101", "Introduction to Programming", "6", "1,7", "Wintersemester 2023/24"),
            new("INF-102", "Linear Algebra", "6", "2,3", "Wintersemester 2023/24"),
            new("INF-103", "Computer Architecture", "5", "2,0", "Wintersemester 2023/24"),
            new("INF-201", "Data Structures and Algorithms", "6", "1,3", "Sommersemester 2024"),
            new("INF-202", "Databases", "5", "2,7", "Sommersemester 2024"),
            new("INF-203", "Statistics for Computer Scientists", "5", "3,0", "Sommersemester 2024"),
            new("INF-301", "Operating Systems", "6", "2,0", "Wintersemester 2024/25"),
            new("INF-302", "Software Engineering Project", "9", "1,0", "Wintersemester 2024/25"),
        ]);

    public static void GenerateEcts(string path)
    {
        Document.Create(doc => doc.Page(page =>
        {
            Setup(page);
            page.Content().Column(col =>
            {
                col.Spacing(8);
                col.Item().Background("#E8EEF4").Padding(8).Column(h =>
                {
                    h.Item().Text("Technische Hochschule Rheinfeld").FontSize(16).Bold();
                    h.Item().Text("Transcript of Records  /  Notenspiegel").FontSize(10);
                });
                col.Item().Text("Name: Lukas Brandt     Matriculation no.: 4471920     Date of birth: 17.08.2003     Degree programme: B.Sc. Informatik").FontSize(9);
                col.Item().Text("Issued: 03.03.2026     Language of instruction: English").FontSize(9);

                foreach (var term in Ects.Courses.Select(c => c.Term!).Distinct())
                {
                    col.Item().PaddingTop(6).Text(term).Bold();
                    col.Item().Table(t =>
                    {
                        t.ColumnsDefinition(c => { c.ConstantColumn(60); c.RelativeColumn(); c.ConstantColumn(40); c.ConstantColumn(40); c.ConstantColumn(70); });
                        foreach (var h in new[] { "Module no.", "Module", "ECTS", "Grade", "Exam date" }) t.Cell().BorderBottom(0.5f).PaddingVertical(2).Text(h).Bold().FontSize(8);
                        var n = 0;
                        foreach (var r in Ects.Courses.Where(c => c.Term == term))
                        {
                            t.Cell().PaddingVertical(2).Text(r.Code);
                            t.Cell().PaddingVertical(2).Text(r.Title);
                            t.Cell().PaddingVertical(2).AlignRight().Text(r.Credits);
                            t.Cell().PaddingVertical(2).AlignRight().Text(r.Grade);
                            t.Cell().PaddingVertical(2).AlignRight().Text($"{10 + n * 3:00}.0{(term.StartsWith("Winter") ? "2" : "7")}.202{(term.Contains("2024") ? "4" : "4")}");
                            n++;
                        }
                    });
                }
                col.Item().PaddingTop(8).Text("Grading scale: 1,0 (very good) to 4,0 (sufficient); 5,0 = not passed. ECTS credits: 30 per semester.").FontSize(8);
                col.Item().Text("Total ECTS credits earned: 48      Average grade: 1,9").FontSize(9);
            });
        })).GeneratePdf(path);
    }

    // ---------------- Case F: flat multi-page list ----------------
    public static readonly PrintedTranscript Flat = new(
        "Cedar_Valley_Transcript_Marcus_Okoye.pdf", "Case_F_expected.json",
        "Cedar Valley University", "Marcus T. Okoye",
        [
            new("BIO 101", "Principles of Biology I", "4.00", "B+", "FA22"),
            new("CHEM 110", "General Chemistry I", "4.00", "B", "FA22"),
            new("MATH 120", "Calculus I", "4.00", "A-", "FA22"),
            new("ENGL 100", "College Writing", "3.00", "A", "FA22"),
            new("BIO 102", "Principles of Biology II", "4.00", "B", "SP23"),
            new("CHEM 111", "General Chemistry II", "4.00", "C+", "SP23"),
            new("MATH 121", "Calculus II", "4.00", "B-", "SP23"),
            new("PSYC 100", "Introduction to Psychology", "3.00", "A-", "SP23"),
            new("BIO 210", "Genetics", "4.00", "B+", "FA23"),
            new("BIO 215", "Cell Biology", "4.00", "A-", "FA23"),
            new("CHEM 210", "Organic Chemistry I", "4.00", "C", "FA23"),
            new("STAT 200", "Statistics for the Sciences", "3.00", "B", "FA23"),
            new("BIO 220", "Ecology", "4.00", "A", "SP24"),
            new("BIO 230", "Microbiology", "4.00", "B+", "SP24"),
            new("CHEM 211", "Organic Chemistry II", "4.00", "C+", "SP24"),
            new("PHIL 210", "Bioethics", "3.00", "A", "SP24"),
            new("MATH 101", "College Algebra", "3.00", "T", null),
            new("ENGL 101", "English Composition", "3.00", "T", null),
        ]);

    public static void GenerateFlat(string path)
    {
        var termNames = new Dictionary<string, string> { ["FA22"] = "Fall 2022", ["SP23"] = "Spring 2023", ["FA23"] = "Fall 2023", ["SP24"] = "Spring 2024" };
        var regular = Flat.Courses.Where(c => c.Term is not null).ToList();

        Document.Create(doc => doc.Page(page =>
        {
            Setup(page);
            // repeats on every page, like a real registrar printout
            page.Header().Column(h =>
            {
                h.Item().Text("CEDAR VALLEY UNIVERSITY  -  OFFICIAL TRANSCRIPT").Bold().FontSize(11);
                h.Item().Text(t =>
                {
                    t.Span("Student: Marcus T. Okoye   ID: 1000-5521-88   Level: Undergraduate   Page ").FontSize(8);
                    t.CurrentPageNumber().FontSize(8);
                    t.Span(" of ").FontSize(8);
                    t.TotalPages().FontSize(8);
                });
                h.Item().PaddingBottom(4).LineHorizontal(0.5f);
            });

            page.Content().Column(col =>
            {
                col.Item().Text("Degree sought: B.S. Biology        Admitted: Fall 2022        Printed: 02-Mar-2026").FontSize(8);
                col.Item().PaddingTop(6).Element(c => FlatTable(c, regular.Take(9).ToList(), termNames));
                col.Item().PageBreak();
                col.Item().Text("(continued)").Italic().FontSize(8);
                col.Item().Element(c => FlatTable(c, regular.Skip(9).ToList(), termNames));
                col.Item().PaddingTop(10).Text("Transfer Credit Accepted").Bold();
                col.Item().Text("Lakeview Community College (articulated 2022)").FontSize(8);
                col.Item().Table(t =>
                {
                    t.ColumnsDefinition(c => { c.ConstantColumn(60); c.ConstantColumn(60); c.RelativeColumn(); c.ConstantColumn(50); c.ConstantColumn(40); });
                    foreach (var r in Flat.Courses.Where(c => c.Term is null))
                    {
                        var parts = r.Code.Split(' ');
                        t.Cell().Text(""); t.Cell().Text(parts[0]); t.Cell().Text($"{parts[1]}  {r.Title}");
                        t.Cell().AlignRight().Text(r.Credits); t.Cell().AlignRight().Text(r.Grade);
                    }
                });
                col.Item().PaddingTop(8).Text("Cumulative: Attempted 60.00  Earned 60.00  GPA 3.12  (transfer credit is not included in GPA)").FontSize(8);
                col.Item().AlignCenter().Text("*** End of record ***").FontSize(8);
            });
        })).GeneratePdf(path);

        void FlatTable(IContainer c, List<PrintedCourse> rows, Dictionary<string, string> names) =>
            c.Table(t =>
            {
                t.ColumnsDefinition(d => { d.ConstantColumn(40); d.ConstantColumn(44); d.ConstantColumn(40); d.RelativeColumn(); d.ConstantColumn(48); d.ConstantColumn(36); });
                foreach (var h in new[] { "Term", "Subj", "Cat#", "Course title", "Credits", "Grade" }) t.Cell().BorderBottom(0.5f).PaddingVertical(2).Text(h).Bold().FontSize(8);
                foreach (var r in rows)
                {
                    var parts = r.Code.Split(' ');
                    t.Cell().PaddingVertical(2).Text(r.Term!);
                    t.Cell().PaddingVertical(2).Text(parts[0]);
                    t.Cell().PaddingVertical(2).Text(parts[1]);
                    t.Cell().PaddingVertical(2).Text(r.Title);
                    t.Cell().PaddingVertical(2).AlignRight().Text(r.Credits);
                    t.Cell().PaddingVertical(2).AlignRight().Text(r.Grade);
                }
            });
    }

    private static void Setup(PageDescriptor page)
    {
        page.Size(PageSizes.A4);
        page.Margin(40);
        page.DefaultTextStyle(x => x.FontSize(9.5f).DisableFontFeature("liga").DisableFontFeature("clig"));
    }
}
