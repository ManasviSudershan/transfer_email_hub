using QuestPDF.Fluent;
using QuestPDF.Helpers;
using QuestPDF.Infrastructure;

namespace SeedData;

// Quarter-system college. Deliberately a different layout and vocabulary (Quarter Units, Subj/Crs No.)
// so the parser cannot rely on one template.
public static class HarborTranscript
{
    private const string Maroon = "#6B1F2B";
    private const string Cream = "#FAF5EE";
    private const string Rule = "#C9B8A8";

    public static void Generate(string path)
    {
        var terms = CaseAData.Harbor;
        var all = terms.SelectMany(t => t.Courses).ToList();
        var s = CaseAData.HarborStudent;

        Document.Create(doc => doc.Page(page =>
        {
            page.Size(PageSizes.Letter);
            page.Margin(40);
            page.DefaultTextStyle(x => x.DisableFontFeature("liga").DisableFontFeature("clig").FontFamily("Times New Roman").FontSize(10.5f).FontColor("#222222"));

            page.Header().Column(h =>
            {
                h.Item().AlignCenter().Text("HARBOR COLLEGE").FontSize(22).Bold().FontColor(Maroon).LetterSpacing(0.12f);
                h.Item().AlignCenter().Text("Admissions & Records").FontSize(11).Italic();
                h.Item().AlignCenter().Text("910 Harbor View Road, Port Haven, WA 98000   |   Tel (555) 010-7788   |   Records Fax (555) 010-7789").FontSize(8.5f);
                h.Item().PaddingTop(6).LineHorizontal(2).LineColor(Maroon);
                h.Item().PaddingTop(1).LineHorizontal(0.5f).LineColor(Maroon);
                h.Item().PaddingTop(6).AlignCenter().Text("STUDENT ACADEMIC RECORD - OFFICIAL COPY").FontSize(11).Bold().LetterSpacing(0.06f);
            });

            page.Content().PaddingTop(12).Column(col =>
            {
                col.Spacing(12);

                col.Item().Background(Cream).Border(0.5f).BorderColor(Rule).Padding(10).Column(b =>
                {
                    b.Item().Row(r =>
                    {
                        r.RelativeItem().Text(t => { t.Span("NAME:  ").Bold(); t.Span(s.FullName); });
                        r.RelativeItem().Text(t => { t.Span("STUDENT NO.:  ").Bold(); t.Span(s.StudentId); });
                    });
                    b.Item().PaddingTop(3).Row(r =>
                    {
                        r.RelativeItem().Text(t => { t.Span("BIRTH DATE:  ").Bold(); t.Span("14 Mar 2005"); });
                        r.RelativeItem().Text(t => { t.Span("CLASS:  ").Bold(); t.Span(s.Program); });
                    });
                    b.Item().PaddingTop(3).Row(r =>
                    {
                        r.RelativeItem().Text(t => { t.Span("FIRST ATTENDED:  ").Bold(); t.Span("Winter Quarter 2026"); });
                        r.RelativeItem().Text(t => { t.Span("RECORD PRINTED:  ").Bold(); t.Span("07 Aug 2026"); });
                    });
                });

                foreach (var term in terms)
                {
                    col.Item().Column(tc =>
                    {
                        tc.Item().Row(r =>
                        {
                            r.RelativeItem().Text(term.Name.ToUpperInvariant()).Bold().FontColor(Maroon);
                            r.AutoItem().Text($"Quarter dates: {term.Dates}").FontSize(9).Italic();
                        });
                        tc.Item().PaddingTop(2).Table(t =>
                        {
                            t.ColumnsDefinition(c => { c.ConstantColumn(44); c.ConstantColumn(54); c.RelativeColumn(); c.ConstantColumn(58); c.ConstantColumn(44); c.ConstantColumn(56); });
                            t.Header(h =>
                            {
                                foreach (var (label, right) in new[] { ("SUBJ", false), ("CRS NO.", false), ("COURSE TITLE", false), ("QTR UNITS", true), ("GRADE", true), ("GRD PTS", true) })
                                {
                                    var cell = h.Cell().BorderTop(1).BorderBottom(1).BorderColor(Maroon).PaddingVertical(3);
                                    (right ? cell.AlignRight() : cell).Text(label).FontSize(8.5f).Bold();
                                }
                            });
                            foreach (var c in term.Courses)
                            {
                                IContainer Body(bool right = false) => (right ? t.Cell().AlignRight() : t.Cell()).PaddingVertical(4);
                                Body().Text(c.Subject);
                                Body().Text(c.Number);
                                Body().Text(c.Title);
                                Body(true).Text($"{c.Credits:0.0}");
                                Body(true).Text(c.Grade).Bold();
                                Body(true).Text($"{Grades.QualityPoints(c):0.0}");
                            }
                        });
                        var u = term.Courses.Sum(c => c.Credits);
                        tc.Item().BorderTop(0.5f).BorderColor(Rule).PaddingTop(3).AlignRight().Text(
                            $"Quarter GPA {Grades.Gpa(term.Courses):0.00}    Units attempted {u:0.0}    Units earned {u:0.0}    Grade points {term.Courses.Sum(Grades.QualityPoints):0.0}").FontSize(9.5f);
                    });
                }

                col.Item().Background(Cream).Border(0.5f).BorderColor(Rule).Padding(8).Text(t =>
                {
                    t.Span("CUMULATIVE TOTALS (HARBOR COLLEGE):  ").Bold();
                    t.Span($"Quarter units attempted {all.Sum(c => c.Credits):0.0}  |  Quarter units earned {all.Sum(c => c.Credits):0.0}  |  Cumulative GPA {Grades.Gpa(all):0.00}");
                });

                col.Item().Text("Transfer work recorded: none.   Standing: Satisfactory.   No holds on this record.").FontSize(9.5f);

                col.Item().Row(r =>
                {
                    r.RelativeItem().Column(k =>
                    {
                        k.Item().Text("EXPLANATION OF RECORD").FontSize(9).Bold();
                        k.Item().Text("Harbor College operates on the quarter system (three 11-week quarters plus summer). Credit is expressed in quarter units. Grades: A 4.0, A- 3.7, B+ 3.3, B 3.0, B- 2.7, C+ 2.3, C 2.0, C- 1.7, D 1.0, F 0.0. W = withdrawal, no grade points. Computer Science courses numbered 1-99 are college-level and transferable.").FontSize(8.5f);
                    });
                    r.ConstantItem(150).Column(sg =>
                    {
                        sg.Item().PaddingTop(4).Height(34).Svg("<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 120 40\" width=\"120\" height=\"40\"><path d=\"M4 30 C 12 4, 24 4, 21 24 C 19 38, 34 8, 44 20 S 60 36, 70 16 S 92 26, 114 16\" fill=\"none\" stroke=\"#23324A\" stroke-width=\"1.6\" stroke-linecap=\"round\"/></svg>");
                        sg.Item().BorderTop(0.5f).Text("Registrar, Admissions & Records").FontSize(8.5f);
                        sg.Item().Text("M. Okafor").FontSize(8).FontColor("#55606E");
                    });
                    r.ConstantItem(86).Height(76).Svg(LakeshoreTranscript.Seal("HARBOR", "EST. 1962", Maroon));
                });

                col.Item().AlignCenter().Text("- - - - End of Record - - - -").FontSize(9).Italic();
            });

            page.Footer().Column(f =>
            {
                f.Item().LineHorizontal(0.5f).LineColor(Rule);
                f.Item().PaddingTop(3).Row(r =>
                {
                    r.RelativeItem().Text("Synthetic sample document for software testing. Not an official record.").FontSize(7.5f).FontColor("#7A6F66");
                    r.AutoItem().Text(x => { x.DefaultTextStyle(s2 => s2.FontSize(7.5f).FontColor("#7A6F66")); x.Span("Record 114597-W26   |   Page "); x.CurrentPageNumber(); x.Span(" of "); x.TotalPages(); });
                });
            });
        })).GeneratePdf(path);
    }
}
