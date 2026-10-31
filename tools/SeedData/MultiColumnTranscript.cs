using QuestPDF.Fluent;
using QuestPDF.Helpers;
using QuestPDF.Infrastructure;

namespace SeedData;

public sealed record GradCourse(string Subject, string Number, string Title, decimal Attempted, decimal Earned, string? Grade, string? Topic = null)
{
    public string Code => $"{Subject} {Number}";
}

public sealed record GradTerm(string Name, IReadOnlyList<GradCourse> Courses);

// Case C: a fictional graduate record laid out like many registrar printouts (monospaced, two page columns, each column holding
// small tables of its own). It exists to test text extraction and parsing on that layout: attempted vs earned credits, a
// "Course Topic" line under Special Topics, an in-progress thesis with 0.00 earned, and a row with no grade yet.
public static class CaseCData
{
    public static readonly Student Student = new("Riley M. Parker", "04417823", "n/a", "Computer Science (MS)");

    public static readonly IReadOnlyList<GradTerm> Terms =
    [
        new("2024 Fall",
        [
            new("CSCI", "5110", "Network Systems", 3m, 3m, "B"),
            new("CSCI", "5140", "Cloud Computing", 3m, 3m, "A-"),
            new("CSCI", "7020", "Research Seminar", 3m, 3m, "A"),
        ]),
        new("2025 Spring",
        [
            new("CSCI", "5300", "Special Topics", 3m, 3m, "A", "Applied Machine Learning"),
            new("CSCI", "5210", "Software Security", 3m, 3m, "B+"),
            new("CSCI", "6310", "Distributed Systems", 3m, 3m, "A-"),
        ]),
        new("2025 Fall",
        [
            new("CSCI", "5020", "Algorithms II", 3m, 3m, "B-"),
            new("CSCI", "5410", "Data Mining", 3m, 3m, "B"),
            new("CSCI", "7430", "Master's Thesis - Comp Sci", 3m, 0m, "PR"),
        ]),
        new("2026 Spring",
        [
            new("CSCI", "7430", "Master's Thesis - Comp Sci", 3m, 0m, null),
        ]),
    ];

    public static decimal GradePoints(string? grade) => grade switch
    {
        "A" => 4.0m, "A-" => 3.7m, "B+" => 3.3m, "B" => 3.0m, "B-" => 2.7m, "C+" => 2.3m, "C" => 2.0m, _ => 0m,
    };

    // Only graded courses count toward GPA units and quality points; PR (in progress) and a blank grade do not.
    public static bool Graded(GradCourse c) => c.Earned > 0 && c.Grade is not (null or "PR");
    public static decimal Points(GradCourse c) => Graded(c) ? c.Earned * GradePoints(c.Grade) : 0m;
}

public static class MultiColumnTranscript
{
    private sealed record Totals(decimal Attempted, decimal Earned, decimal GpaUnits, decimal Points)
    {
        public decimal Gpa => GpaUnits == 0 ? 0 : Points / GpaUnits;
        public static Totals Of(IEnumerable<GradCourse> cs) =>
            new(cs.Sum(c => c.Attempted), cs.Sum(c => c.Earned), cs.Where(CaseCData.Graded).Sum(c => c.Earned), cs.Sum(CaseCData.Points));
    }

    public static void Generate(string path)
    {
        var s = CaseCData.Student;
        var terms = CaseCData.Terms;
        Totals Term(int i) => Totals.Of(terms[i].Courses);
        Totals Cum(int i) => Totals.Of(terms.Take(i + 1).SelectMany(t => t.Courses));

        Document.Create(doc => doc.Page(page =>
        {
            page.Size(PageSizes.Letter.Landscape());
            page.Margin(30);
            page.DefaultTextStyle(x => x.FontFamily("Courier New").FontSize(7.5f));

            page.Content().Column(col =>
            {
                col.Item().AlignCenter().Text("Northfield State University Unofficial Transcript").Bold();
                col.Item().AlignCenter().Text(t => { t.Span("Name:  ").Bold(); t.Span(s.FullName); });
                col.Item().AlignCenter().Text(t => { t.Span("Student ID:  ").Bold(); t.Span(s.StudentId); });
                col.Item().PaddingTop(8).Text("Northfield State University");
                col.Item().PaddingTop(10).LineHorizontal(0.7f);
                col.Item().PaddingTop(6).PaddingLeft(120).Text("03/02/2026");
                col.Item().PaddingLeft(120).PaddingBottom(8).Text("---------- Beginning of Graduate Record ----------").Bold();

                col.Item().Row(row =>
                {
                    // left column: three terms; the third term's totals continue at the top of the right column
                    row.RelativeItem().Column(left =>
                    {
                        left.Spacing(14);
                        left.Item().Element(c => TermBlock(c, terms[0], Term(0), Cum(0)));
                        left.Item().Element(c => TermBlock(c, terms[1], Term(1), Cum(1)));
                        left.Item().Element(c => TermBlock(c, terms[2], null, null));
                    });
                    row.ConstantItem(16);
                    row.RelativeItem().Column(right =>
                    {
                        right.Spacing(14);
                        right.Item().Column(cont =>
                        {
                            cont.Item().PaddingLeft(60).Text("Warning");
                            cont.Item().Element(c => TotalsBlock(c, Term(2), Cum(2)));
                        });
                        right.Item().Element(c => TermBlock(c, terms[3], Term(3), Cum(3)));
                        right.Item().Column(career =>
                        {
                            career.Item().Text("Graduate Career Totals").Bold();
                            career.Item().Element(c => TotalsBlock(c, null, Cum(3)));
                        });
                        right.Item().Text("End of Northfield State University Unofficial Transcript");
                    });
                });
            });
        })).GeneratePdf(path);
    }

    private static void TermBlock(IContainer container, GradTerm term, Totals? termTotals, Totals? cumTotals) =>
        container.Column(c =>
        {
            c.Item().AlignCenter().Text(term.Name).Bold();
            c.Item().PaddingTop(4).Text("Program:   Fenwick College of Sciences");
            c.Item().Text("Plan:      Computer Science (MS) Major");
            c.Item().PaddingTop(6).Table(t =>
            {
                t.ColumnsDefinition(d => { d.ConstantColumn(30); d.ConstantColumn(28); d.RelativeColumn(); d.ConstantColumn(44); d.ConstantColumn(36); d.ConstantColumn(30); d.ConstantColumn(44); });
                foreach (var h in new[] { "Course", "", "Description", "Attempted", "Earned", "Grade", "Points" })
                    t.Cell().Text(h).Underline();
                foreach (var course in term.Courses)
                {
                    t.Cell().Text(course.Subject);
                    t.Cell().Text(course.Number);
                    t.Cell().Text(course.Title);
                    t.Cell().AlignRight().Text($"{course.Attempted:0.00}");
                    t.Cell().AlignRight().Text($"{course.Earned:0.00}");
                    t.Cell().PaddingLeft(4).Text(course.Grade ?? "");
                    t.Cell().AlignRight().Text($"{CaseCData.Points(course):0.000}");
                    if (course.Topic is not null)
                        t.Cell().ColumnSpan(7).PaddingLeft(10).Text($"Course Topic:   {course.Topic}");
                }
            });
            if (termTotals is not null && cumTotals is not null) c.Item().PaddingTop(4).Element(x => TotalsBlock(x, termTotals, cumTotals));
        });

    private static void TotalsBlock(IContainer container, Totals? term, Totals cum) =>
        container.Table(t =>
        {
            t.ColumnsDefinition(d => { d.RelativeColumn(); d.ConstantColumn(44); d.ConstantColumn(36); d.ConstantColumn(30); d.ConstantColumn(44); });
            t.Cell().Text("");
            t.Cell().AlignRight().Text("Attempted").Underline();
            t.Cell().AlignRight().Text("Earned").Underline();
            t.Cell().AlignRight().Column(g => { g.Item().Text("GPA").Underline(); g.Item().Text("Units").Underline(); });
            t.Cell().AlignRight().Text("Points").Underline();
            if (term is not null)
            {
                t.Cell().Text($"Term GPA:   {term.Gpa:0.000} Term Totals:");
                Numbers(t, term);
            }
            t.Cell().Text($"Cum GPA:    {cum.Gpa:0.000} Cum Totals:");
            Numbers(t, cum);
        });

    private static void Numbers(TableDescriptor t, Totals x)
    {
        t.Cell().AlignRight().Text($"{x.Attempted:0.00}");
        t.Cell().AlignRight().Text($"{x.Earned:0.00}");
        t.Cell().AlignRight().Text($"{x.GpaUnits:0.00}");
        t.Cell().AlignRight().Text($"{x.Points:0.000}");
    }
}
