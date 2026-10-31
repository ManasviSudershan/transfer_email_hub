using QuestPDF.Fluent;
using QuestPDF.Helpers;
using QuestPDF.Infrastructure;

namespace SeedData;

// Semester-system community college. Layout: navy letterhead band, boxed student block, per-term tables.
public static class LakeshoreTranscript
{
    private const string Navy = "#1F3A5F";
    private const string Light = "#EEF2F7";
    private const string Rule = "#B8C2CF";

    public static void Generate(string path)
    {
        var terms = CaseAData.Lakeshore;
        var all = terms.SelectMany(t => t.Courses).ToList();
        var s = CaseAData.LakeshoreStudent;

        Document.Create(doc => doc.Page(page =>
        {
            page.Size(PageSizes.Letter);
            page.Margin(36);
            page.DefaultTextStyle(x => x.DisableFontFeature("liga").DisableFontFeature("clig").FontSize(9.5f).FontColor("#1A1A1A"));

            page.Header().Column(h =>
            {
                h.Item().Background(Navy).Padding(14).Row(r =>
                {
                    r.RelativeItem().Column(c =>
                    {
                        c.Item().Text("LAKESHORE COMMUNITY COLLEGE").FontSize(17).Bold().FontColor(Colors.White).LetterSpacing(0.04f);
                        c.Item().Text("Office of the Registrar  |  200 College Drive, Lakeshore, MA 02000  |  (555) 010-4120").FontSize(8.5f).FontColor("#D6DEE9");
                    });
                    r.ConstantItem(150).AlignRight().AlignMiddle().Text("OFFICIAL ACADEMIC TRANSCRIPT").FontSize(9.5f).Bold().FontColor(Colors.White);
                });
                h.Item().PaddingTop(4).Text("Calendar: Semester  |  Credit unit: semester credit hour  |  Letter grades, 4.0 scale").FontSize(8).FontColor("#55606E");
            });

            page.Content().PaddingTop(10).Column(col =>
            {
                col.Spacing(10);

                col.Item().Border(0.75f).BorderColor(Rule).Background(Light).Padding(10).Table(t =>
                {
                    t.ColumnsDefinition(c => { c.ConstantColumn(78); c.RelativeColumn(); c.ConstantColumn(78); c.RelativeColumn(); });
                    void Pair(string a, string b, string c2, string d)
                    {
                        t.Cell().Text(a).FontSize(8).Bold().FontColor("#55606E");
                        t.Cell().Text(b);
                        t.Cell().Text(c2).FontSize(8).Bold().FontColor("#55606E");
                        t.Cell().Text(d);
                    }
                    Pair("STUDENT NAME", s.FullName, "STUDENT ID", s.StudentId);
                    Pair("DATE OF BIRTH", s.DateOfBirth, "PROGRAM", s.Program);
                    Pair("ADMIT TERM", "Fall Semester 2025", "ENROLLMENT", "Part-time, matriculated");
                    Pair("DATE ISSUED", "08/11/2026", "TRANSCRIPT NO.", "LCC-T-2026-061233");
                });

                foreach (var term in terms)
                {
                    col.Item().ShowEntire().Column(tc =>
                    {
                        tc.Item().Background(Navy).PaddingVertical(3).PaddingHorizontal(8).Row(r =>
                        {
                            r.RelativeItem().Text(term.Name.ToUpperInvariant()).Bold().FontColor(Colors.White);
                            r.AutoItem().Text(term.Dates).FontSize(8.5f).FontColor("#D6DEE9");
                        });
                        tc.Item().Table(t =>
                        {
                            t.ColumnsDefinition(c => { c.ConstantColumn(70); c.RelativeColumn(); c.ConstantColumn(52); c.ConstantColumn(44); c.ConstantColumn(56); c.ConstantColumn(60); });
                            t.Header(h =>
                            {
                                foreach (var (label, right) in new[] { ("COURSE", false), ("TITLE", false), ("CREDITS", true), ("GRADE", true), ("GRADE PTS", true), ("QUAL PTS", true) })
                                {
                                    var cell = h.Cell().BorderBottom(0.75f).BorderColor(Navy).PaddingVertical(3);
                                    (right ? cell.AlignRight() : cell).Text(label).FontSize(8).Bold().FontColor(Navy);
                                }
                            });
                            foreach (var c in term.Courses)
                            {
                                IContainer Body(bool right = false) => (right ? t.Cell().AlignRight() : t.Cell()).BorderBottom(0.25f).BorderColor(Rule).PaddingVertical(4);
                                Body().Text(c.Code);
                                Body().Text(c.Title);
                                Body(true).Text($"{c.Credits:0.00}");
                                Body(true).Text(c.Grade).Bold();
                                Body(true).Text($"{Grades.PointsFor(c.Grade):0.0}");
                                Body(true).Text($"{Grades.QualityPoints(c):0.00}");
                            }
                        });
                        var cr = term.Courses.Sum(c => c.Credits);
                        tc.Item().PaddingTop(3).AlignRight().Text(
                            $"Term:  Attempted {cr:0.00}   Earned {cr:0.00}   Quality Points {term.Courses.Sum(Grades.QualityPoints):0.00}   GPA {Grades.Gpa(term.Courses):0.00}")
                            .FontSize(8.5f).Bold();
                    });
                }

                col.Item().Border(0.75f).BorderColor(Navy).Padding(8).Row(r =>
                {
                    r.RelativeItem().Text("CUMULATIVE (LAKESHORE COMMUNITY COLLEGE)").Bold().FontColor(Navy);
                    r.AutoItem().Text($"Attempted {all.Sum(c => c.Credits):0.00}   Earned {all.Sum(c => c.Credits):0.00}   Cumulative GPA {Grades.Gpa(all):0.00}").Bold();
                });

                col.Item().Text("Transfer credit accepted from other institutions: none.   Academic standing: Good standing.").FontSize(8.5f);

                col.Item().ShowEntire().Row(r =>
                {
                    r.RelativeItem().Column(k =>
                    {
                        k.Item().Text("GRADING KEY").FontSize(8).Bold().FontColor(Navy);
                        k.Item().Text("A 4.0   A- 3.7   B+ 3.3   B 3.0   B- 2.7   C+ 2.3   C 2.0   C- 1.7   D 1.0   F 0.0").FontSize(8);
                        k.Item().Text("W Withdrawal   I Incomplete   P Pass   AU Audit. W, I, P and AU carry no grade points.").FontSize(8);
                        k.Item().PaddingTop(6).Text("One semester credit hour represents one hour of classroom instruction per week over a 15-week semester. Course numbers 100-299 are college-level.").FontSize(8).FontColor("#55606E");
                    });
                    r.ConstantItem(150).Column(sg =>
                    {
                        sg.Item().PaddingTop(4).Height(34).Svg("<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 120 40\" width=\"120\" height=\"40\"><path d=\"M4 30 C 12 4, 24 4, 21 24 C 19 38, 34 8, 44 20 S 60 36, 70 16 S 92 26, 114 16\" fill=\"none\" stroke=\"#23324A\" stroke-width=\"1.6\" stroke-linecap=\"round\"/></svg>");
                        sg.Item().BorderTop(0.5f).Text("College Registrar").FontSize(8);
                        sg.Item().Text("Dana R. Whitfield").FontSize(8).FontColor("#55606E");
                    });
                    r.ConstantItem(86).Height(76).Svg(Seal("LAKESHORE", "EST. 1968", Navy));
                });

                col.Item().AlignCenter().Text("*** END OF TRANSCRIPT ***").FontSize(8.5f).Bold().LetterSpacing(0.1f);
            });

            page.Footer().Column(f =>
            {
                f.Item().LineHorizontal(0.5f).LineColor(Rule);
                f.Item().PaddingTop(3).Row(r =>
                {
                    r.RelativeItem().Text("Synthetic sample document for software testing. Not an official record.").FontSize(7).FontColor("#7A8594");
                    r.AutoItem().Text(x => { x.DefaultTextStyle(s2 => s2.FontSize(7).FontColor("#7A8594")); x.Span("Page "); x.CurrentPageNumber(); x.Span(" of "); x.TotalPages(); });
                });
            });
        })).GeneratePdf(path);
    }

    internal static string Seal(string top, string bottom, string color) =>
        "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 100 100\" width=\"100\" height=\"100\">" +
        $"<circle cx=\"50\" cy=\"50\" r=\"46\" fill=\"none\" stroke=\"{color}\" stroke-width=\"2.5\"/>" +
        $"<circle cx=\"50\" cy=\"50\" r=\"40\" fill=\"none\" stroke=\"{color}\" stroke-width=\"0.8\"/>" +
        $"<circle cx=\"50\" cy=\"50\" r=\"22\" fill=\"none\" stroke=\"{color}\" stroke-width=\"1.2\"/>" +
        $"<path d=\"M50 32 L54 44 L67 44 L56 52 L60 64 L50 56 L40 64 L44 52 L33 44 L46 44 Z\" fill=\"{color}\"/>" +
        $"<text x=\"50\" y=\"21\" font-size=\"7\" text-anchor=\"middle\" fill=\"{color}\" font-weight=\"bold\">{top}</text>" +
        $"<text x=\"50\" y=\"84\" font-size=\"6\" text-anchor=\"middle\" fill=\"{color}\" font-weight=\"bold\">{bottom}</text>" +
        "</svg>";
}
