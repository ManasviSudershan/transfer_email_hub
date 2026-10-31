using TransferAgent.Core.Parsing;

namespace TransferAgent.Core.Tests;

public class NameMatcherTests
{
    [Theory]
    [InlineData("Jordan Lee", "Jordan A. Lee")]                 // a middle initial
    [InlineData("Jordan Lee", "Lee, Jordan A.")]                // surname first, with a comma
    [InlineData("Jordan Lee", "LEE JORDAN")]                    // case and no comma
    [InlineData("Jordan Lee", "  jordan   lee  ")]
    [InlineData("Jordan Alexander Lee", "Jordan Lee")]          // a middle name on the record only
    [InlineData("Jordan Lee", "Jordan Alexander Lee")]          // a middle name on the document only
    [InlineData("Jose Garcia", "José García")]                  // accents
    [InlineData("Zoe Muller", "Zoë Müller")]
    [InlineData("Anna Schmidt-Weber", "Anna Schmidt Weber")]    // a hyphenated surname
    [InlineData("Anna Weber", "Anna Schmidt-Weber")]
    [InlineData("Sean OBrien", "Sean O'Brien")]
    [InlineData("Jordan Lee", "Jordan Lee Jr.")]                // suffix
    [InlineData("Jordan Lee", "Dr. Jordan Lee")]
    [InlineData("Priya Nair", "Nair Priya")]                    // surname first without a comma
    public void The_same_person_written_differently_matches(string record, string document) =>
        Assert.Equal(NameMatch.Match, NameMatcher.Compare(record, document));

    [Theory]
    [InlineData("Jordan Lee", "J. Lee")]                        // only an initial
    [InlineData("Jordan Lee", "Lee, J")]
    [InlineData("Jonathan Lee", "Jon Lee")]                     // a clear prefix of the first name
    [InlineData("Jon Lee", "Jonathan Lee")]
    public void A_close_but_not_certain_name_is_likely_and_a_person_confirms(string record, string document) =>
        Assert.Equal(NameMatch.Likely, NameMatcher.Compare(record, document));

    [Theory]
    [InlineData("Jordan Lee", "Riley Parker")]                  // someone else entirely
    [InlineData("Jordan Lee", "Jordan Parker")]                 // same first name, other surname
    [InlineData("Jordan Lee", "Anjali Lee")]                    // same surname, other first name (a relative)
    [InlineData("Jordan Lee", "Jamie Lee")]                     // first name only shares a letter and is not an initial
    [InlineData("Jordan Lee", "Jo Lee")]                        // too short to count as a prefix
    [InlineData("Jordan Alexander Lee", "Jordan Alexander Smith")]  // the middle name must not be mistaken for the surname
    [InlineData("Maria Garcia Lopez", "Maria Garcia")]          // a dropped second surname is left to a person, never guessed
    public void A_different_person_does_not_match(string record, string document) =>
        Assert.Equal(NameMatch.Mismatch, NameMatcher.Compare(record, document));

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("   ")]
    [InlineData("12345")]
    public void No_name_on_the_document_is_missing(string? document) =>
        Assert.Equal(NameMatch.Missing, NameMatcher.Compare("Jordan Lee", document));

    [Fact]
    public void A_single_word_record_name_must_appear_in_full()
    {
        Assert.Equal(NameMatch.Match, NameMatcher.Compare("Sukarno", "Sukarno"));
        Assert.Equal(NameMatch.Mismatch, NameMatcher.Compare("Sukarno", "Suharto"));
    }

    [Fact]
    public void Tokens_are_folded_and_ordered_first_name_first()
    {
        Assert.Equal(["jordan", "a", "lee"], NameMatcher.Tokens("Lee, Jordan A."));
        Assert.Equal(["jose", "garcia"], NameMatcher.Tokens("José García"));
        Assert.Empty(NameMatcher.Tokens(null));
    }
}

public class ContentCheckTests
{
    private const string Record = "Jordan Lee";
    private static FieldConfidence Sure => new(0.99, 0.99, 0.99, 0.99, 0.99);

    private static ParsedTranscript Transcript(string type = "transcript", string? name = "Jordan A. Lee", string? school = "Lakeshore Community College", int courses = 2) =>
        new(type, 0.99, school, 0.99, "semester", 0.95, name, 0.99, null,
            Enumerable.Range(1, courses).Select(i => new ParsedCourse($"MATH {i}00", $"Course {i}", 4m, "B", "Fall 2025", Sure)).ToList());

    private static ContentVerdict Check(ParsedTranscript? t, bool scanned = false, ParseReport? report = null, string file = "transcript.pdf") =>
        ContentCheck.Evaluate(file, scanned, t, report, Record);

    // ---- a correct transcript passes untouched ----

    [Fact]
    public void A_transcript_in_the_students_name_passes_with_nothing_to_say()
    {
        var v = Check(Transcript(), report: new ParseReport([]));
        Assert.True(v.Passed);
        Assert.Equal("", v.StudentMessage);
        Assert.False(v.NeedsPerson);
        Assert.False(v.AskStudent);
        Assert.True(v.Retain);
    }

    [Fact]
    public void Info_flags_alone_do_not_stop_a_good_transcript() =>
        Assert.True(Check(Transcript(), report: new ParseReport([new ParseFlag("document", null, "calendar", "unknown", FlagSeverity.Info, null)])).Passed);

    // ---- the wrong document ----

    [Fact]
    public void A_syllabus_sent_as_a_transcript_is_held_and_the_student_is_asked_for_the_transcript()
    {
        var v = Check(Transcript(type: "syllabus"), file: "CS112_syllabus.pdf");
        Assert.Equal(ContentOutcome.NotATranscript, v.Outcome);
        Assert.True(v.AskStudent);
        Assert.False(v.Retain);
        Assert.Contains("\"CS112_syllabus.pdf\" looks like a course syllabus, not a transcript", v.StudentMessage);
        Assert.Contains("separately", v.StudentMessage);
    }

    [Fact]
    public void Unrelated_text_is_not_a_transcript()
    {
        var v = Check(Transcript(type: "other", courses: 0));
        Assert.Equal(ContentOutcome.NotATranscript, v.Outcome);
        Assert.Contains("does not look like a transcript", v.StudentMessage);
    }

    [Fact]
    public void A_transcript_with_no_readable_courses_is_reported_as_such()
    {
        var v = Check(Transcript(courses: 0));
        Assert.Equal(ContentOutcome.NoCourses, v.Outcome);
        Assert.True(v.AskStudent);
    }

    [Fact]
    public void A_document_that_could_not_be_parsed_at_all_asks_for_a_resend()
    {
        var v = Check(null);
        Assert.Equal(ContentOutcome.NoCourses, v.Outcome);
        Assert.Contains("send your transcript again", v.StudentMessage);
    }

    // ---- someone else's document ----

    [Fact]
    public void Another_persons_transcript_is_held_for_a_person_and_its_data_is_not_kept()
    {
        var v = Check(Transcript(name: "Riley M. Parker"));
        Assert.Equal(ContentOutcome.NameMismatch, v.Outcome);
        Assert.True(v.NeedsPerson);
        Assert.True(v.AskStudent);
        Assert.False(v.Retain);
        Assert.Contains("Riley M. Parker", v.StudentMessage);                     // the name on the document the student sent
        Assert.Contains("does not match the name in your admission record", v.StudentMessage);
        Assert.Contains("If your name has changed", v.StudentMessage);            // a legal name change is a real case
    }

    [Fact]
    public void The_message_to_the_student_never_reveals_the_name_in_the_record()
    {
        foreach (var name in new[] { "Riley M. Parker", null, "J. Lee" })
        {
            var v = Check(Transcript(name: name));
            Assert.DoesNotContain("Jordan", v.StudentMessage);
            Assert.DoesNotContain("Lee", v.StudentMessage.Replace("J. Lee", "")); // the only "Lee" allowed is the one printed on their own document
        }
    }

    [Fact]
    public void A_document_without_a_name_goes_to_a_person()
    {
        var v = Check(Transcript(name: null));
        Assert.Equal(ContentOutcome.NameMissing, v.Outcome);
        Assert.True(v.NeedsPerson);
    }

    [Fact]
    public void An_initial_only_match_is_confirmed_by_a_person_without_bothering_the_student()
    {
        var v = Check(Transcript(name: "J. Lee"));
        Assert.Equal(ContentOutcome.NameUncertain, v.Outcome);
        Assert.True(v.NeedsPerson);
        Assert.False(v.AskStudent);
    }

    // ---- other doubts ----

    [Fact]
    public void A_scan_goes_to_a_person_until_the_scan_path_exists()
    {
        var v = Check(null, scanned: true);
        Assert.Equal(ContentOutcome.Scanned, v.Outcome);
        Assert.True(v.NeedsPerson);
        Assert.False(v.AskStudent);
        Assert.True(v.Retain);
    }

    [Fact]
    public void A_word_file_or_photo_is_kept_for_a_person_and_the_student_is_not_asked_to_resend()
    {
        var v = ContentCheck.NotReadableYet("transcript.docx");
        Assert.Equal(ContentOutcome.NotReadableYet, v.Outcome);
        Assert.True(v.NeedsPerson);
        Assert.False(v.AskStudent);
        Assert.True(v.Retain);
        Assert.Contains("\"transcript.docx\"", v.StudentMessage);
    }

    [Fact]
    public void Internal_reasons_never_copy_a_name_from_the_document()
    {
        Assert.DoesNotContain("Riley", Check(Transcript(name: "Riley M. Parker")).InternalReason);
        Assert.DoesNotContain("Lee", Check(Transcript(name: "J. Lee")).InternalReason);
    }

    [Fact]
    public void A_document_with_no_school_goes_to_a_person() =>
        Assert.Equal(ContentOutcome.SchoolUnknown, Check(Transcript(school: null)).Outcome);

    [Fact]
    public void A_failed_value_on_one_row_holds_only_that_row_not_the_document()
    {
        var report = new ParseReport([new ParseFlag("course 2", 2, "grade", "this text does not appear in the document", FlagSeverity.Review, "A")]);
        Assert.Equal(ContentOutcome.Pass, Check(Transcript(courses: 4), report: report).Outcome);
    }

    [Fact]
    public void A_document_level_doubt_holds_the_document()
    {
        var report = new ParseReport([new ParseFlag("document", null, "credit_totals", "the extracted credits add up to 7, but the document's own totals say 8", FlagSeverity.Review, "7")]);
        Assert.Equal(ContentOutcome.NeedsLookingAt, Check(Transcript(), report: report).Outcome);
    }

    [Fact]
    public void Failed_checks_on_most_rows_go_to_a_person_and_the_reasons_are_kept_for_staff()
    {
        var report = new ParseReport([new ParseFlag("course 2", 2, "grade", "this text does not appear in the document", FlagSeverity.Review, "A")]);
        var v = Check(Transcript(courses: 1), report: report);
        Assert.Equal(ContentOutcome.NeedsLookingAt, v.Outcome);
        Assert.Contains("course 2 grade", v.InternalReason);
        Assert.DoesNotContain("grade", v.StudentMessage);   // the student only hears that someone is looking
    }

    // ---- order of the checks ----

    [Fact]
    public void A_wrong_document_type_is_reported_before_the_name_is_looked_at() =>
        Assert.Equal(ContentOutcome.NotATranscript, Check(Transcript(type: "syllabus", name: "Someone Else")).Outcome);

    [Fact]
    public void A_name_mismatch_wins_over_failed_value_checks()
    {
        var report = new ParseReport([new ParseFlag("document", null, "credit_totals", "x", FlagSeverity.Review, null)]);
        Assert.Equal(ContentOutcome.NameMismatch, Check(Transcript(name: "Riley Parker"), report: report).Outcome);
    }

    [Fact]
    public void A_scan_is_judged_before_anything_else() =>
        Assert.Equal(ContentOutcome.Scanned, Check(Transcript(type: "syllabus"), scanned: true).Outcome);

    // ---- file names are chosen by the sender ----

    [Fact]
    public void A_hostile_file_name_cannot_inject_lines_or_markup_into_the_message()
    {
        var v = Check(Transcript(type: "syllabus"), file: "x.pdf\r\nBcc: victim@test.invalid <script>\"");
        Assert.DoesNotContain('\r', v.StudentMessage);
        Assert.DoesNotContain('\n', v.StudentMessage);
        Assert.DoesNotContain('<', v.StudentMessage);
    }

    [Fact]
    public void A_very_long_file_name_is_shortened()
    {
        var v = Check(Transcript(type: "syllabus"), file: new string('a', 500) + ".pdf");
        Assert.True(v.StudentMessage.Length < 300);
    }
}
