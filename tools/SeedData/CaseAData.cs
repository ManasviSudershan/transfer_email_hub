namespace SeedData;

public sealed record Course(string Subject, string Number, string Title, decimal Credits, string Grade)
{
    public string Code => $"{Subject} {Number}";
}

public sealed record Term(string Name, string Dates, IReadOnlyList<Course> Courses);

public sealed record Student(string FullName, string StudentId, string DateOfBirth, string Program);

public static class Grades
{
    private static readonly Dictionary<string, decimal> Points = new()
    {
        ["A"] = 4.0m, ["A-"] = 3.7m, ["B+"] = 3.3m, ["B"] = 3.0m, ["B-"] = 2.7m,
        ["C+"] = 2.3m, ["C"] = 2.0m, ["C-"] = 1.7m, ["D"] = 1.0m, ["F"] = 0m,
    };

    public static decimal PointsFor(string grade) => Points[grade];
    public static decimal QualityPoints(Course c) => c.Credits * PointsFor(c.Grade);
    public static decimal Gpa(IEnumerable<Course> courses)
    {
        var list = courses.ToList();
        return Math.Round(list.Sum(QualityPoints) / list.Sum(c => c.Credits), 2, MidpointRounding.AwayFromZero);
    }
}

// Case A (plan section 10): Jordan Lee, Lakeshore CC (semester) + Harbor College (quarter).
public static class CaseAData
{
    public static readonly Student LakeshoreStudent = new("Jordan A. Lee", "LCC0048213", "03/14/2005", "Associate in Science, Computer Science");
    public static readonly Student HarborStudent = new("Lee, Jordan A.", "H-26-114597", "03/14/2005", "Non-degree (visiting student)");

    public static readonly IReadOnlyList<Term> Lakeshore =
    [
        new("Fall Semester 2025", "08/25/2025 - 12/12/2025",
        [
            new("MATH", "151", "Calculus I", 4m, "A-"),
            new("ECON", "201", "Principles of Microeconomics", 4m, "B+"),
            new("PSYC", "101", "General Psychology", 4m, "A"),
        ]),
        new("Spring Semester 2026", "01/20/2026 - 05/08/2026",
        [
            new("CIS", "210", "Data Structures", 4m, "B"),
            new("BIOL", "220", "Cell and Genetic Biology", 4m, "B+"),
        ]),
    ];

    public static readonly IReadOnlyList<Term> Harbor =
    [
        new("Winter Quarter 2026", "01/05/2026 - 03/20/2026",
        [
            new("CS", "12", "Introduction to Programming", 4m, "B+"),
        ]),
    ];
}
