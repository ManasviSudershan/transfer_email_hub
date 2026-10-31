using QuestPDF.Fluent;
using QuestPDF.Helpers;
using QuestPDF.Infrastructure;

namespace SeedData;

// Fictional engineering school (not any real university): Halvorsen Institute of Technology, semester system. Student: Satyendra Kumar, Computer Science.
// Layout differs from the other samples on purpose: maroon side rule, units instead of credits.
public static class HalvorsenTranscript
{
    private const string Maroon = "#6B1D2A";
    private const string Grey = "#5A5A5A";
    private const string Rule = "#C9BFC1";

    public static readonly Student Satyendra = new("Satyendra Kumar", "HIT-2024-30817", "09/02/2004", "B.S. Computer Science and Engineering");

    public static readonly IReadOnlyList<Term> Terms =
    [
        new("Fall 2024", "09/03/2024 - 12/20/2024",
        [
            new("CS", "101", "Introduction to Programming", 4m, "A"),
            new("MATH", "101", "Calculus I", 4m, "A-"),
            new("PHYS", "101", "Mechanics", 4m, "B+"),
            new("ENG", "110", "Technical Writing", 3m, "A"),
        ]),
        new("Spring 2025", "01/21/2025 - 05/09/2025",
        [
            new("CS", "201", "Data Structures and Algorithms", 4m, "A"),
            new("MATH", "102", "Calculus II", 4m, "B+"),
            new("CS", "210", "Discrete Mathematics", 4m, "A-"),
            new("PHYS", "102", "Electricity and Magnetism", 4m, "B"),
        ]),
        new("Fall 2025", "09/02/2025 - 12/19/2025",
        [
            new("CS", "301", "Design and Analysis of Algorithms", 4m, "A-"),
            new("CS", "310", "Computer Organization", 4m, "B+"),
            new("MATH", "201", "Linear Algebra", 3m, "A"),
            new("STAT", "230", "Probability and Statistics", 3m, "B+"),
        ]),
        new("Spring 2026", "01/20/2026 - 05/08/2026",
        [
            new("CS", "320", "Operating Systems", 4m, "B+"),
            new("CS", "330", "Database Systems", 4m, "A"),
            new("CS", "340", "Object-Oriented Software Design", 4m, "A-"),
            new("ECON", "101", "Principles of Economics", 3m, "B"),
        ]),
    ];

    public static void Generate(string path)
    {
        var all = Terms.SelectMany(t => t.Courses).ToList();
        Document.Create(doc => doc.Page(page =>
        {
            page.Size(PageSizes.Letter);
            page.Margin(40);
            page.DefaultTextStyle(x => x.DisableFontFeature("liga").DisableFontFeature("clig").FontSize(9.5f).FontColor("#1A1A1A"));

            page.Header().Column(h =>
            {
                h.Item().Row(r =>
                {
                    r.ConstantItem(8).Height(46).Background(Maroon);
                    r.RelativeItem().PaddingLeft(10).Column(c =>
                    {
                        c.Item().Text("HALVORSEN INSTITUTE OF TECHNOLOGY").FontSize(16).Bold().FontColor(Maroon);
                        c.Item().Text("Office of the Registrar  |  77 Founders Way, Halvorsen, MA 02999").FontSize(8.5f).FontColor(Grey);
                        c.Item().Text("ACADEMIC RECORD (TRANSCRIPT)  |  Semester calendar  |  Unit = one semester credit hour  |  Letter grades, 4.0 scale").FontSize(8).Bold().FontColor(Grey);
                    });
                });
                h.Item().PaddingTop(6).LineHorizontal(0.75f).LineColor(Maroon);
            });

            page.Content().PaddingTop(10).Column(col =>
            {
                col.Spacing(9);
                col.Item().Table(t =>
                {
                    t.ColumnsDefinition(c => { c.ConstantColumn(80); c.RelativeColumn(); c.ConstantColumn(80); c.RelativeColumn(); });
                    void Pair(string a, string b, string c2, string d)
                    {
                        t.Cell().Text(a).FontSize(8).Bold().FontColor(Grey);
                        t.Cell().Text(b);
                        t.Cell().Text(c2).FontSize(8).Bold().FontColor(Grey);
                        t.Cell().Text(d);
                    }
                    Pair("Name", Satyendra.FullName, "Student ID", Satyendra.StudentId);
                    Pair("Date of birth", Satyendra.DateOfBirth, "Program", Satyendra.Program);
                    Pair("Admitted", "Fall 2024", "Record issued", "05/20/2026");
                    Pair("Status", "Undergraduate, full time", "Document no.", "HIT-TR-26-004417");
                });

                foreach (var term in Terms)
                {
                    col.Item().ShowEntire().Column(tc =>
                    {
                        tc.Item().Background("#F3ECED").PaddingVertical(3).PaddingHorizontal(6).Row(r =>
                        {
                            r.RelativeItem().Text(term.Name).Bold().FontColor(Maroon);
                            r.AutoItem().Text(term.Dates).FontSize(8.5f).FontColor(Grey);
                        });
                        tc.Item().Table(t =>
                        {
                            t.ColumnsDefinition(c => { c.ConstantColumn(66); c.RelativeColumn(); c.ConstantColumn(46); c.ConstantColumn(46); c.ConstantColumn(60); });
                            t.Header(h =>
                            {
                                foreach (var (label, right) in new[] { ("Course", false), ("Title", false), ("Units", true), ("Grade", true), ("Points", true) })
                                {
                                    var cell = h.Cell().BorderBottom(0.5f).BorderColor(Maroon).PaddingVertical(2);
                                    (right ? cell.AlignRight() : cell).Text(label).FontSize(8).Bold().FontColor(Maroon);
                                }
                            });
                            foreach (var c in term.Courses)
                            {
                                IContainer Body(bool right = false) => (right ? t.Cell().AlignRight() : t.Cell()).BorderBottom(0.25f).BorderColor(Rule).PaddingVertical(3);
                                Body().Text(c.Code);
                                Body().Text(c.Title);
                                Body(true).Text($"{c.Credits:0.0}");
                                Body(true).Text(c.Grade).Bold();
                                Body(true).Text($"{Grades.QualityPoints(c):0.00}");
                            }
                        });
                        var cr = term.Courses.Sum(c => c.Credits);
                        tc.Item().PaddingTop(2).AlignRight().Text($"Semester units {cr:0.0}   Semester GPA {Grades.Gpa(term.Courses):0.00}").FontSize(8.5f).Bold();
                    });
                }

                col.Item().BorderTop(1).BorderBottom(1).BorderColor(Maroon).PaddingVertical(6).Row(r =>
                {
                    r.RelativeItem().Text("CUMULATIVE").Bold().FontColor(Maroon);
                    r.AutoItem().Text($"Units attempted {all.Sum(c => c.Credits):0.0}   Units earned {all.Sum(c => c.Credits):0.0}   Cumulative GPA {Grades.Gpa(all):0.00}").Bold();
                });
                col.Item().Text("Transfer or advanced-placement credit: none.   Standing: Good.   Degree: in progress, not yet awarded.").FontSize(8.5f);

                col.Item().ShowEntire().Row(r =>
                {
                    r.RelativeItem().Column(k =>
                    {
                        k.Item().Text("Grading key").FontSize(8).Bold().FontColor(Maroon);
                        k.Item().Text("A 4.0   A- 3.7   B+ 3.3   B 3.0   B- 2.7   C+ 2.3   C 2.0   C- 1.7   D 1.0   F 0.0   (W, I, P carry no points)").FontSize(8);
                        k.Item().PaddingTop(4).Text("One unit equals one hour of instruction per week over a 14-week semester. Courses numbered 100-299 are lower division; 300 and above are upper division.").FontSize(8).FontColor(Grey);
                    });
                    r.ConstantItem(90).Height(80).Svg(LakeshoreTranscript.Seal("HALVORSEN", "EST. 1921", Maroon));
                });
                col.Item().AlignCenter().Text("--- end of record ---").FontSize(8.5f).LetterSpacing(0.1f);
            });

            page.Footer().Row(r =>
            {
                r.RelativeItem().Text("Synthetic sample document for software testing. Fictional institution. Not an official record.").FontSize(7).FontColor("#7A8594");
                r.AutoItem().Text(x => { x.DefaultTextStyle(s2 => s2.FontSize(7).FontColor("#7A8594")); x.Span("Page "); x.CurrentPageNumber(); x.Span(" of "); x.TotalPages(); });
            });
        })).GeneratePdf(path);
    }
}
