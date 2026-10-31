using QuestPDF.Fluent;
using QuestPDF.Helpers;
using QuestPDF.Infrastructure;

namespace SeedData;

// Files that are NOT transcripts, for the content check (task 3.8): a syllabus, an unrelated page and a blank page.
public static class OtherDocuments
{
    public static void Generate(string dir)
    {
        Document.Create(doc => doc.Page(page =>
        {
            page.Size(PageSizes.Letter);
            page.Margin(50);
            page.DefaultTextStyle(x => x.FontSize(10).DisableFontFeature("liga").DisableFontFeature("clig"));
            page.Content().Column(col =>
            {
                col.Spacing(6);
                col.Item().Text("CS 112: Introduction to Computer Science II").FontSize(16).Bold();
                col.Item().Text("Northfield State University  |  Fall semester  |  4 credits  |  Prerequisite: CS 111");
                col.Item().Text("Instructor: (name omitted)    Office hours: Tuesday 2 to 4 pm    Lectures: Monday and Wednesday 10:00");
                col.Item().PaddingTop(8).Text("Learning outcomes").Bold();
                col.Item().Text("Students will implement and analyse fundamental data structures, apply recursion, and reason about the running time of algorithms.");
                col.Item().PaddingTop(8).Text("Weekly schedule").Bold();
                foreach (var week in new[] { "Week 1: Recursion and stacks", "Week 2: Linked lists", "Week 3: Trees and traversal", "Week 4: Hash tables", "Week 5: Midterm review", "Week 6: Graphs and shortest paths" })
                    col.Item().Text(week);
                col.Item().PaddingTop(8).Text("Assessment").Bold();
                col.Item().Text("Four programming assignments (40%), midterm exam (25%), final exam (35%).");
                col.Item().Text("Textbook: Data Structures in Java, 6th edition.");
            });
        })).GeneratePdf(Path.Combine(dir, "NSU_CS112_Syllabus.pdf"));

        Document.Create(doc => doc.Page(page =>
        {
            page.Size(PageSizes.Letter);
            page.Margin(50);
            page.DefaultTextStyle(x => x.FontSize(11).DisableFontFeature("liga").DisableFontFeature("clig"));
            page.Content().Column(col =>
            {
                col.Spacing(6);
                col.Item().Text("Lakeview Cafe: Weekly Lunch Menu").FontSize(16).Bold();
                foreach (var line in new[] { "Monday: tomato soup and a cheese sandwich", "Tuesday: vegetable curry with rice", "Wednesday: chicken salad wrap",
                                             "Thursday: pasta with roasted peppers", "Friday: fish tacos and a side salad", "Open 11:30 to 14:00. Coffee and tea are free with any lunch." })
                    col.Item().Text(line);
            });
        })).GeneratePdf(Path.Combine(dir, "Cafe_Weekly_Menu.pdf"));

        Document.Create(doc => doc.Page(page =>
        {
            page.Size(PageSizes.Letter);
            page.Content().Text("");
        })).GeneratePdf(Path.Combine(dir, "Blank_Page.pdf"));
    }
}
