using TransferAgent.Core.Parsing;

namespace TransferAgent.Core.Tests;

public class ParseValidatorTests
{
    // Text as PdfTextExtractor produces it for the real Case A transcripts (task 3.1).
    private const string Lakeshore = """
        --- page 1 of 1 ---
        LAKESHORE COMMUNITY COLLEGE   OFFICIAL ACADEMIC
        TRANSCRIPT
        Calendar: Semester | Credit unit: semester credit hour | Letter grades, 4.0 scale
        STUDENT NAME   Jordan A. Lee   STUDENT ID   LCC0048213
        FALL SEMESTER 2025   08/25/2025 - 12/12/2025
        COURSE   TITLE   CREDITS   GRADE   GRADE PTS   QUAL PTS
        MATH 151   Calculus I   4.00   A-   3.7   14.80
        ECON 201   Principles of Microeconomics   4.00   B+   3.3   13.20
        Term: Attempted 8.00 Earned 8.00 Quality Points 28.00 GPA 3.50
        """;

    private const string Harbor = """
        HARBOR COLLEGE
        NAME: Lee, Jordan A.   STUDENT NO.: H-26-114597
        WINTER QUARTER 2026   Quarter dates: 01/05/2026 - 03/20/2026
        SUBJ   CRS NO.   COURSE TITLE   QTR UNITS   GRADE   GRD PTS
        CS   12   Introduction to Programming   4.0   B+   13.2
        """;

    private static FieldConfidence Sure => new(0.99, 0.99, 0.99, 0.99, 0.99);

    private static ParsedCourse Math() => new("MATH 151", "Calculus I", 4m, "A-", "Fall Semester 2025", Sure);
    private static ParsedCourse Econ() => new("ECON 201", "Principles of Microeconomics", 4m, "B+", "Fall Semester 2025", Sure);

    private static ParsedTranscript Good(params ParsedCourse[] courses) => new(
        "transcript", 0.99, "Lakeshore Community College", 0.99, "semester", 0.95, "Jordan A. Lee", 0.99, "LCC0048213",
        courses.Length > 0 ? courses : [Math(), Econ()]);

    private static ParseReport Check(ParsedTranscript t, string text = Lakeshore, double threshold = 0.8) => ParseValidator.Validate(t, text, threshold);

    // ---------- a correct parse passes untouched ----------

    [Fact]
    public void A_correct_parse_has_no_review_flags()
    {
        var report = Check(Good());
        Assert.False(report.NeedsReview, string.Join("; ", report.ReviewFlags.Select(f => $"{f.Scope} {f.Field}: {f.Reason}")));
    }

    [Fact]
    public void A_correct_quarter_transcript_with_split_code_columns_passes()
    {
        var t = new ParsedTranscript("transcript", 0.99, "Harbor College", 0.99, "quarter", 0.95, "Lee, Jordan A.", 0.99, "H-26-114597",
            [new("CS 12", "Introduction to Programming", 4m, "B+", "Winter Quarter 2026", Sure)]);
        Assert.False(Check(t, Harbor).NeedsReview);
    }

    [Fact]
    public void Case_spacing_and_dash_differences_do_not_matter()
    {
        var t = Good(new ParsedCourse("math  151", "CALCULUS I", 4m, "A-", "fall semester 2025", Sure), Econ());
        Assert.False(Check(t).NeedsReview);
        // the document prints a Unicode minus sign (U+2212) where the model wrote a hyphen
        Assert.False(Check(t, Lakeshore.Replace("A-", "A−")).NeedsReview);
    }

    // A title that wraps onto a second line is extracted with the grade and credits of its row in between.
    private const string Youngstown = """
        Youngstown State University
        Mr Anuteja Reddy Gurram
        Term: Spring 2025
        CSCI 6950 GR Adv Database Design and A 3.000 12.00
        Admin
        CSCI 6962 GR Server Web Devel and A 3.000 12.00
        Program
        """;

    [Fact]
    public void A_title_that_wraps_over_two_lines_is_grounded()
    {
        var t = new ParsedTranscript("transcript", 0.99, "Youngstown State University", 0.99, "semester", 0.95, "Anuteja Reddy Gurram", 0.99, null,
            [new("CSCI 6950", "Adv Database Design and Admin", 3m, "A", "Spring 2025", Sure), new("CSCI 6962", "Server Web Devel and Program", 3m, "A", "Spring 2025", Sure)]);
        var report = Check(t, Youngstown);
        Assert.DoesNotContain(report.ReviewFlags, f => f.Field == "title");
    }

    [Theory]
    [InlineData("MATH 201 3.00 A Introduction to\nAdvanced Linear\nAlgebra")]                 // wrapped over three lines, columns first
    [InlineData("3.00 A MATH 201\nAlgebra, Linear (Advanced)\nIntroduction to")]            // other column order, punctuation
    public void Titles_are_grounded_in_other_layouts(string body)
    {
        var text = "Some University\nJordan Lee\n" + body;
        var t = new ParsedTranscript("transcript", 0.99, "Some University", 0.99, "semester", 0.95, "Jordan Lee", 0.99, null,
            [new("MATH 201", "Introduction to Advanced Linear Algebra", 3m, "A", null, Sure)]);
        Assert.DoesNotContain(Check(t, text).ReviewFlags, f => f.Field == "title");
    }

    [Fact]
    public void An_invented_wrapped_title_is_still_flagged()
    {
        var t = new ParsedTranscript("transcript", 0.99, "Youngstown State University", 0.99, "semester", 0.95, "Anuteja Reddy Gurram", 0.99, null,
            [new("CSCI 6950", "Adv Database Design and Quantum Computing", 3m, "A", "Spring 2025", Sure)]);
        Assert.Contains(Check(t, Youngstown).ReviewFlags, f => f.Field == "title");
    }

    // ---------- values that are not in the document ----------

    [Fact]
    public void An_invented_course_is_flagged_even_when_the_model_is_sure()
    {
        var report = Check(Good(Math(), new ParsedCourse("MATH 999", "Advanced Everything", 4m, "A", "Fall Semester 2025", Sure)));
        Assert.True(report.NeedsReview);
        Assert.Contains(report.ReviewFlags, f => f.CourseIndex == 2 && f.Field == "code" && f.Reason.Contains("does not appear"));
        Assert.Contains(report.ReviewFlags, f => f.CourseIndex == 2 && f.Field == "title");
        Assert.DoesNotContain(report.ReviewFlags, f => f.CourseIndex == 1);
    }

    [Fact]
    public void A_grade_that_is_not_printed_is_flagged() =>
        Assert.Contains(Check(Good(new ParsedCourse("MATH 151", "Calculus I", 4m, "A+", "Fall Semester 2025", Sure))).ReviewFlags, f => f.Field == "grade");

    [Fact]
    public void A_credit_value_that_is_not_printed_is_flagged() =>
        Assert.Contains(Check(Good(new ParsedCourse("MATH 151", "Calculus I", 3m, "A-", "Fall Semester 2025", Sure))).ReviewFlags, f => f.Field == "credits" && f.Reason.Contains("not on the same row"));

    [Fact]
    public void A_term_that_is_not_printed_is_flagged() =>
        Assert.Contains(Check(Good(new ParsedCourse("MATH 151", "Calculus I", 4m, "A-", "Spring Semester 2031", Sure))).ReviewFlags, f => f.Field == "term");

    [Fact]
    public void An_institution_that_is_not_in_the_document_is_flagged()
    {
        var t = Good() with { Institution = "Boston University" };
        Assert.Contains(Check(t).ReviewFlags, f => f.Scope == "document" && f.Field == "institution");
    }

    [Fact]
    public void A_student_name_with_a_word_that_is_not_in_the_document_is_flagged()
    {
        var t = Good() with { StudentName = "Jordan Q. Smith" };
        Assert.Contains(Check(t).ReviewFlags, f => f.Field == "student_name");
    }

    [Fact]
    public void A_student_name_in_either_order_is_accepted()
    {
        Assert.False(Check(Good() with { StudentName = "Lee, Jordan A." }).NeedsReview);
        Assert.False(Check(Good() with { StudentName = "Jordan A. Lee" }).NeedsReview);
    }

    [Theory]
    [InlineData("B?")]
    [InlineData("A#")]
    [InlineData("B+*")]
    public void A_grade_with_symbols_from_no_grading_scale_is_flagged(string grade)
    {
        var text = Lakeshore.Replace("B+", grade);
        var report = Check(Good(Math(), new ParsedCourse("ECON 201", "Principles of Microeconomics", 4m, grade, "Fall Semester 2025", Sure)), text);
        Assert.Contains(report.ReviewFlags, f => f.CourseIndex == 2 && f.Field == "grade" && f.Reason.Contains("garbled"));
    }

    [Theory]
    [InlineData("A")]
    [InlineData("B+")]
    [InlineData("C-")]
    [InlineData("85")]
    [InlineData("92.5%")]
    [InlineData("P")]
    [InlineData("CR")]
    [InlineData("Distinction")]
    [InlineData("1.0")]
    [InlineData("1,7")]
    public void Grades_from_other_scales_are_not_flagged_for_their_shape(string grade)
    {
        var text = Lakeshore.Replace("B+", grade);
        var report = Check(Good(Math(), new ParsedCourse("ECON 201", "Principles of Microeconomics", 4m, grade, "Fall Semester 2025", Sure)), text);
        Assert.DoesNotContain(report.ReviewFlags, f => f.Field == "grade" && f.Reason.Contains("garbled"));
    }

    // ---------- credit systems differ ----------

    private const string UkDoc = """
        Thornbury University
        Amelia J. Whitcombe
        Academic Year 2023/24
        Module   Title   Credits   Mark %   Result
        CS1010   Programming Fundamentals   20   72   Pass
        MA1020   Discrete Mathematics   20   65   Pass
        CS1030   Computer Systems   20   58   Pass
        PH1040   Academic Skills   10   81   Pass
        CS2010   Algorithms   20   61   Pass
        """;

    private static ParsedCourse Uk(string code, string title, decimal credits, string mark, string result) =>
        new(code, title, credits, mark, "Academic Year 2023/24", Sure, Result: result);

    private static ParsedTranscript UkTranscript(params ParsedCourse[] courses) =>
        new("transcript", 0.99, "Thornbury University", 0.99, "unknown", 0.9, "Amelia J. Whitcombe", 0.99, null, courses);

    [Fact]
    public void Uk_module_credits_of_twenty_are_normal_not_implausible()
    {
        var t = UkTranscript(Uk("CS1010", "Programming Fundamentals", 20, "72", "Pass"), Uk("MA1020", "Discrete Mathematics", 20, "65", "Pass"),
            Uk("CS1030", "Computer Systems", 20, "58", "Pass"), Uk("PH1040", "Academic Skills", 10, "81", "Pass"), Uk("CS2010", "Algorithms", 20, "61", "Pass"));
        var report = ParseValidator.Validate(t, UkDoc);
        Assert.False(report.NeedsReview, string.Join("; ", report.ReviewFlags.Select(f => $"{f.Field}: {f.Reason}")));
    }

    [Fact]
    public void A_course_far_larger_than_the_others_on_the_same_document_is_flagged()
    {
        var text = UkDoc.Replace("PH1040   Academic Skills   10", "PH1040   Academic Skills   100");
        var t = UkTranscript(Uk("CS1010", "Programming Fundamentals", 20, "72", "Pass"), Uk("MA1020", "Discrete Mathematics", 20, "65", "Pass"),
            Uk("CS1030", "Computer Systems", 20, "58", "Pass"), Uk("PH1040", "Academic Skills", 100, "81", "Pass"), Uk("CS2010", "Algorithms", 20, "61", "Pass"));
        Assert.Contains(ParseValidator.Validate(t, text).ReviewFlags, f => f.CourseIndex == 4 && f.Field == "credits");
    }

    [Fact]
    public void A_mark_and_a_separate_result_word_are_both_checked_against_the_row()
    {
        var good = UkTranscript(Uk("CS1010", "Programming Fundamentals", 20, "72", "Pass"));
        Assert.DoesNotContain(ParseValidator.Validate(good, UkDoc).ReviewFlags, f => f.Field is "result" or "grade");

        var wrongResult = UkTranscript(Uk("CS1010", "Programming Fundamentals", 20, "72", "Distinction"));
        Assert.Contains(ParseValidator.Validate(wrongResult, UkDoc).ReviewFlags, f => f.Field == "result");
    }

    // ---------- credits must add up to the document's own totals ----------

    [Fact]
    public void Transfer_credit_rows_are_left_out_of_the_comparison_when_the_document_leaves_them_out()
    {
        const string text = """
            Lakeshore University
            Jordan A. Lee
            FALL 2024
            MATH 101   Calculus I   4.00   B
            ENGL 100   Writing   3.00   A
            Transfer Credit Accepted
            MATH 099   College Algebra   3.00   T
            Cumulative: Attempted 7.00  Earned 7.00
            """;
        ParsedTranscript T(params ParsedCourse[] c) => new("transcript", 0.99, "Lakeshore University", 0.99, "unknown", 0.9, "Jordan A. Lee", 0.99, null, c);
        var math = new ParsedCourse("MATH 101", "Calculus I", 4m, "B", "FALL 2024", Sure);
        var engl = new ParsedCourse("ENGL 100", "Writing", 3m, "A", "FALL 2024", Sure);
        var transfer = new ParsedCourse("MATH 099", "College Algebra", 3m, "T", null, new FieldConfidence(0.99, 0.99, 0.99, 0.99, 0));

        Assert.False(ParseValidator.Validate(T(math, engl, transfer), text).NeedsReview);          // 7 without the transfer row matches
        Assert.Contains(ParseValidator.Validate(T(engl, transfer), text).ReviewFlags, f => f.Field == "credit_totals"); // a dropped row still breaks it (3 + 3 is not 7, and 3 is not 7)
    }

    [Fact]
    public void A_transfer_row_does_not_hide_a_wrong_number()
    {
        const string text = """
            Lakeshore University
            Jordan A. Lee
            MATH 101   Calculus I   4.00   B
            ENGL 100   Writing   3.00   A
            MATH 099   College Algebra   3.00   T
            Cumulative: Attempted 7.00
            """;
        var wrong = new ParsedTranscript("transcript", 0.99, "Lakeshore University", 0.99, "unknown", 0.9, "Jordan A. Lee", 0.99, null,
        [
            new("MATH 101", "Calculus I", 4m, "B", null, Sure), new("ENGL 100", "Writing", 4m, "A", null, Sure), new("MATH 099", "College Algebra", 3m, "T", null, Sure),
        ]);
        Assert.Contains(ParseValidator.Validate(wrong, text).ReviewFlags, f => f.Field is "credit_totals" or "credits");
    }

    // ---------- credits must add up to the document's own totals ----------

    [Fact]
    public void Credits_that_add_up_to_the_printed_total_pass() =>
        Assert.False(Check(Good()).NeedsReview); // 4 + 4 = "Attempted 8.00"

    [Fact]
    public void A_wrong_credit_column_breaks_the_sum_and_is_flagged()
    {
        // 3.7 is a grade point on MATH 151's own row, so the row check passes; the total (8.00) does not
        var report = Check(Good(new ParsedCourse("MATH 151", "Calculus I", 3.7m, "A-", "Fall Semester 2025", Sure), Econ()));
        Assert.Contains(report.ReviewFlags, f => f.Field == "credit_totals" && f.Reason.Contains("7.7") && f.Reason.Contains("8.00"));
    }

    [Fact]
    public void A_dropped_course_breaks_the_sum_and_is_flagged() =>
        Assert.Contains(Check(Good(Math())).ReviewFlags, f => f.Field == "credit_totals");

    [Fact]
    public void Term_lines_and_a_cumulative_line_are_both_understood()
    {
        const string text = Lakeshore + """

            SPRING SEMESTER 2026
            CIS 210   Data Structures   4.00   B   3.0   12.00
            Term: Attempted 4.00 Earned 4.00 GPA 3.00
            CUMULATIVE   Attempted 12.00 Earned 12.00
            """;
        var third = new ParsedCourse("CIS 210", "Data Structures", 4m, "B", "Spring Semester 2026", Sure);
        Assert.False(Check(Good(Math(), Econ(), third), text).NeedsReview);
        Assert.True(Check(Good(Math(), Econ()), text).NeedsReview); // 8 matches neither 12 nor 8+4
    }

    [Fact]
    public void A_document_without_printed_totals_is_not_cross_checked() =>
        Assert.False(Check(new ParsedTranscript("transcript", 0.99, "Harbor College", 0.99, "quarter", 0.95, "Lee, Jordan A.", 0.99, null,
            [new("CS 12", "Introduction to Programming", 4m, "B+", "Winter Quarter 2026", Sure)]), Harbor).NeedsReview);

    // ---------- the value must be on the course's own row ----------

    private const string WithGradingKey = Lakeshore + "\nGRADING KEY A 4.0 A- 3.7 B+ 3.3 B 3.0 B- 2.7 C+ 2.3 C 2.0";

    [Fact]
    public void A_grade_printed_elsewhere_but_not_on_the_courses_row_is_flagged()
    {
        // B+ is in the grading key, but MATH 151's row says A-
        var report = Check(Good(new ParsedCourse("MATH 151", "Calculus I", 4m, "B+", "Fall Semester 2025", Sure)), WithGradingKey);
        Assert.Contains(report.ReviewFlags, f => f.CourseIndex == 1 && f.Field == "grade");
    }

    [Fact]
    public void Credits_printed_elsewhere_but_not_on_the_courses_row_are_flagged()
    {
        // 3.7 is in the grading key and on MATH 151's own row as a grade point, but 3.3 is only a grade point for ECON 201
        var report = Check(Good(new ParsedCourse("MATH 151", "Calculus I", 3.3m, "A-", "Fall Semester 2025", Sure)), WithGradingKey);
        Assert.Contains(report.ReviewFlags, f => f.CourseIndex == 1 && f.Field == "credits" && f.Reason.Contains("same row"));
    }

    [Fact]
    public void The_real_values_on_the_row_still_pass_with_a_grading_key_present() =>
        Assert.False(Check(Good(), WithGradingKey).NeedsReview);

    // ---------- model confidence ----------

    [Fact]
    public void Low_confidence_on_one_field_flags_exactly_that_field()
    {
        var shaky = Math() with { Confidence = new FieldConfidence(0.99, 0.99, 0.99, 0.55, 0.99) };
        var report = Check(Good(shaky, Econ()));
        var flag = Assert.Single(report.ReviewFlags);
        Assert.Equal(1, flag.CourseIndex);
        Assert.Equal("grade", flag.Field);
        Assert.Contains("0.55", flag.Reason);
    }

    [Fact]
    public void The_threshold_is_adjustable_and_the_boundary_is_inclusive()
    {
        var edge = Math() with { Confidence = new FieldConfidence(0.8, 0.8, 0.8, 0.8, 0.8) };
        Assert.False(Check(Good(edge, Econ())).NeedsReview);
        Assert.True(Check(Good(edge, Econ()), threshold: 0.81).NeedsReview);
    }

    [Fact]
    public void Low_confidence_on_the_header_is_flagged()
    {
        var t = Good() with { InstitutionConfidence = 0.4, StudentNameConfidence = 0.3, DocumentTypeConfidence = 0.5 };
        var fields = Check(t).ReviewFlags.Select(f => f.Field).ToHashSet();
        Assert.Contains("institution", fields);
        Assert.Contains("student_name", fields);
        Assert.Contains("document_type", fields);
    }

    // ---------- missing values ----------

    [Fact]
    public void A_missing_essential_value_is_flagged_for_review()
    {
        var report = Check(Good(new ParsedCourse(null, "Calculus I", null, "A-", "Fall Semester 2025", new FieldConfidence(0, 0.9, 0, 0.9, 0.9))));
        Assert.Contains(report.ReviewFlags, f => f.Field == "code" && f.Reason.Contains("not found"));
        Assert.Contains(report.ReviewFlags, f => f.Field == "credits" && f.Reason.Contains("not found"));
    }

    [Fact]
    public void A_missing_term_is_only_information()
    {
        var report = Check(Good(new ParsedCourse("MATH 151", "Calculus I", 4m, "A-", null, new FieldConfidence(0.99, 0.99, 0.99, 0.99, 0)), Econ()));
        Assert.False(report.NeedsReview);
        Assert.Contains(report.Flags, f => f.Field == "term" && f.Severity == FlagSeverity.Info);
    }

    [Fact]
    public void No_courses_at_all_is_flagged() =>
        Assert.Contains(Check(new ParsedTranscript("transcript", 0.99, "Lakeshore Community College", 0.99, "semester", 0.9, "Jordan A. Lee", 0.99, null, [])).ReviewFlags,
            f => f.Field == "courses");

    // ---------- plausibility ----------

    [Theory]
    [InlineData(0)]
    [InlineData(-4)]
    [InlineData(70)]
    public void Implausible_credit_values_are_flagged(int credits)
    {
        var text = Lakeshore + $"\nMATH 152   Calculus II   {credits}.00   B   3.0   0";
        var report = Check(Good(new ParsedCourse("MATH 152", "Calculus II", credits, "B", "Fall Semester 2025", Sure)), text);
        Assert.Contains(report.ReviewFlags, f => f.Field == "credits" && f.Reason.Contains("plausible"));
    }

    // ---------- document type ----------

    [Theory]
    [InlineData("syllabus")]
    [InlineData("other")]
    public void A_document_that_is_not_a_transcript_is_flagged(string type) =>
        Assert.Contains(Check(Good() with { DocumentType = type }).ReviewFlags, f => f.Field == "document_type" && f.Reason.Contains(type));

    // ---------- information only ----------

    [Fact]
    public void An_unknown_calendar_is_information_not_review()
    {
        var report = Check(Good() with { Calendar = "unknown", CalendarConfidence = 0 });
        Assert.False(report.NeedsReview);
        Assert.Contains(report.Flags, f => f.Field == "calendar" && f.Severity == FlagSeverity.Info);
    }

    [Fact]
    public void A_repeated_row_is_noted_but_does_not_block()
    {
        var report = Check(Good(Math(), Math()));
        Assert.False(report.NeedsReview);
        Assert.Contains(report.Flags, f => f.Field == "courses" && f.Reason.Contains("2 times"));
    }
}
