IF OBJECT_ID('dbo.institutions') IS NULL
CREATE TABLE dbo.institutions (
    institution_id  NVARCHAR(20)  NOT NULL PRIMARY KEY,
    name            NVARCHAR(200) NOT NULL,
    aliases         NVARCHAR(MAX) NULL,
    country         NVARCHAR(50)  NULL,
    calendar        NVARCHAR(20)  NULL,
    credit_system   NVARCHAR(50)  NULL,
    grading_scale   NVARCHAR(50)  NULL,
    catalogue_url   NVARCHAR(500) NULL,
    profile_status  NVARCHAR(20)  NOT NULL DEFAULT 'unverified',
    created_at      DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME()
)
GO
IF OBJECT_ID('dbo.programs') IS NULL
CREATE TABLE dbo.programs (
    program_area    NVARCHAR(100) NOT NULL PRIMARY KEY,
    bu_program      NVARCHAR(200) NULL,
    bu_school       NVARCHAR(200) NULL,
    bu_degree       NVARCHAR(50)  NULL,
    bu_key_rules    NVARCHAR(MAX) NULL,
    bu_source_url   NVARCHAR(500) NULL,
    peer_programs   NVARCHAR(MAX) NULL,
    program_match   NVARCHAR(50)  NULL,
    notes           NVARCHAR(MAX) NULL
)
GO
IF OBJECT_ID('dbo.catalog_courses') IS NULL
CREATE TABLE dbo.catalog_courses (
    institution_id      NVARCHAR(20)  NOT NULL REFERENCES dbo.institutions(institution_id),
    code                NVARCHAR(40)  NOT NULL,
    title               NVARCHAR(300) NOT NULL,
    program             NVARCHAR(100) NULL,
    requirement_type    NVARCHAR(100) NULL,
    credits             DECIMAL(4,2)  NULL,
    verified            NVARCHAR(10)  NULL,
    notes               NVARCHAR(MAX) NULL,
    source_url          NVARCHAR(500) NULL,
    description         NVARCHAR(MAX) NULL,
    outcomes            NVARCHAR(MAX) NULL,
    description_origin  NVARCHAR(20)  NULL,
    CONSTRAINT PK_catalog_courses PRIMARY KEY (institution_id, code)
)
GO
IF COL_LENGTH('dbo.catalog_courses', 'prerequisites') IS NULL
ALTER TABLE dbo.catalog_courses ADD prerequisites NVARCHAR(MAX) NULL, description_source_url NVARCHAR(500) NULL
GO
IF COL_LENGTH('dbo.catalog_courses', 'outcomes_origin') IS NULL
ALTER TABLE dbo.catalog_courses ADD outcomes_origin NVARCHAR(20) NULL
GO
IF COL_LENGTH('dbo.catalog_courses', 'low_confidence') IS NULL
ALTER TABLE dbo.catalog_courses ADD low_confidence AS
    CAST(CASE WHEN verified = 'Yes' THEN 0 ELSE 1 END AS BIT)
GO
IF OBJECT_ID('dbo.equivalency_suggested') IS NULL
CREATE TABLE dbo.equivalency_suggested (
    id              INT IDENTITY(1,1) PRIMARY KEY,
    institution_id  NVARCHAR(20)  NOT NULL REFERENCES dbo.institutions(institution_id),
    code            NVARCHAR(40)  NULL,
    bu_course       NVARCHAR(40)  NOT NULL,
    match_level     NVARCHAR(40)  NULL,
    notes           NVARCHAR(MAX) NULL
)
GO
IF OBJECT_ID('dbo.students') IS NULL
CREATE TABLE dbo.students (
    bu_id       NVARCHAR(20)  NOT NULL PRIMARY KEY,
    name        NVARCHAR(200) NOT NULL,
    email       NVARCHAR(254) NOT NULL,
    program     NVARCHAR(100) NOT NULL,
    start_term  NVARCHAR(40)  NULL,
    active      BIT           NOT NULL DEFAULT 1,
    CONSTRAINT UQ_students_email UNIQUE (email)
)
GO
IF OBJECT_ID('dbo.evaluators') IS NULL
CREATE TABLE dbo.evaluators (
    id          INT IDENTITY(1,1) PRIMARY KEY,
    department  NVARCHAR(100) NOT NULL,
    name        NVARCHAR(200) NOT NULL,
    email       NVARCHAR(254) NOT NULL,
    active      BIT           NOT NULL DEFAULT 1,
    CONSTRAINT UQ_evaluators_dept_email UNIQUE (department, email)
)
GO
IF OBJECT_ID('dbo.status_folders') IS NULL
CREATE TABLE dbo.status_folders (
    status_key   NVARCHAR(40)  NOT NULL PRIMARY KEY,
    folder_path  NVARCHAR(200) NOT NULL,
    description  NVARCHAR(300) NULL,
    sort_order   INT           NOT NULL
)
GO
MERGE dbo.status_folders AS t
USING (VALUES
    ('intake',            'BU-Transfer/01-Intake',            'New student submissions, receipt sent', 1),
    ('needs_info',        'BU-Transfer/02-Needs-Info',        'Missing transcript, wrong file, unknown student', 2),
    ('awaiting_syllabus', 'BU-Transfer/03-Awaiting-Syllabus', 'Syllabus requested, waiting on student', 3),
    ('matching',          'BU-Transfer/04-Matching',          'Syllabus received, agents working', 4),
    ('with_evaluator',    'BU-Transfer/05-With-Evaluator',    'Packet sent, waiting on department', 5),
    ('decision_received', 'BU-Transfer/06-Decision-Received', 'Evaluator replied, confirmation sent', 6),
    ('ready_to_post',     'BU-Transfer/07-Ready-to-Post',     'Confirmed; on the posting list for Credit Evaluation', 7),
    ('closed',            'BU-Transfer/08-Closed',            'Posted and student notified', 8),
    ('evaluator_replies', 'BU-Transfer/90-Evaluator-Replies', 'Raw evaluator replies (audit)', 90),
    ('outbound_log',      'BU-Transfer/91-Outbound-Log',      'Copies of every email the agents sent (audit)', 91),
    ('new_institution',   'BU-Transfer/96-New-Institution',   'School not seen before; staff confirm calendar, credit and grade system once', 96),
    ('escalations',       'BU-Transfer/97-Escalations',       'Overdue: evaluator past SLA, student near deadline', 97),
    ('human_review',      'BU-Transfer/98-Human-Review',      'Unreadable scans, low confidence, ambiguous reply', 98),
    ('quarantine',        'BU-Transfer/99-Quarantine',        'Failed sender check, suspicious attachment, injection attempt', 99)
) AS s(status_key, folder_path, description, sort_order)
ON t.status_key = s.status_key
WHEN NOT MATCHED THEN
    INSERT (status_key, folder_path, description, sort_order) VALUES (s.status_key, s.folder_path, s.description, s.sort_order);
GO
IF OBJECT_ID('dbo.processed_messages') IS NULL
CREATE TABLE dbo.processed_messages (
    message_id    NVARCHAR(400) NOT NULL PRIMARY KEY,
    sender        NVARCHAR(254) NULL,
    subject       NVARCHAR(500) NULL,
    status        NVARCHAR(20)  NOT NULL DEFAULT 'processing',
    routed_to     NVARCHAR(200) NULL,
    outcome       NVARCHAR(100) NULL,
    claimed_at    DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    completed_at  DATETIME2     NULL
)
GO
IF OBJECT_ID('dbo.outbound_log') IS NULL
CREATE TABLE dbo.outbound_log (
    id             BIGINT IDENTITY(1,1) PRIMARY KEY,
    to_address     NVARCHAR(254) NOT NULL,
    subject        NVARCHAR(500) NULL,
    message_id     NVARCHAR(400) NULL,
    kind           NVARCHAR(40)  NULL,
    blocked        BIT           NOT NULL DEFAULT 0,
    block_reason   NVARCHAR(300) NULL,
    sent_at        DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME()
)
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_outbound_log_to_sent')
CREATE INDEX IX_outbound_log_to_sent ON dbo.outbound_log (to_address, sent_at)
GO
IF OBJECT_ID('dbo.case_counters') IS NULL
CREATE TABLE dbo.case_counters (
    year         INT NOT NULL PRIMARY KEY,
    last_number  INT NOT NULL
)
GO
IF OBJECT_ID('dbo.cases') IS NULL
CREATE TABLE dbo.cases (
    case_id             NVARCHAR(30)  NOT NULL PRIMARY KEY,
    bu_id               NVARCHAR(20)  NOT NULL REFERENCES dbo.students(bu_id),
    status              NVARCHAR(40)  NOT NULL DEFAULT 'INTAKE',
    thread_subject      NVARCHAR(500) NOT NULL,
    student_message_id  NVARCHAR(400) NULL,
    student_references  NVARCHAR(MAX) NULL,
    receipt_message_id  NVARCHAR(400) NULL,
    created_at          DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    updated_at          DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME()
)
GO
IF COL_LENGTH('dbo.processed_messages', 'case_id') IS NULL
ALTER TABLE dbo.processed_messages ADD case_id NVARCHAR(30) NULL
GO
IF COL_LENGTH('dbo.outbound_log', 'case_id') IS NULL
ALTER TABLE dbo.outbound_log ADD case_id NVARCHAR(30) NULL
GO
IF OBJECT_ID('dbo.documents') IS NULL
CREATE TABLE dbo.documents (
    doc_id         BIGINT IDENTITY(1,1) PRIMARY KEY,
    case_id        NVARCHAR(30)  NULL,
    message_id     NVARCHAR(400) NOT NULL,
    file_name      NVARCHAR(300) NOT NULL,
    content_type   NVARCHAR(150) NULL,
    size_bytes     BIGINT        NOT NULL,
    sha256         CHAR(64)      NOT NULL,
    kind           NVARCHAR(20)  NOT NULL DEFAULT 'unclassified',
    status         NVARCHAR(20)  NOT NULL,
    reject_reason  NVARCHAR(300) NULL,
    path           NVARCHAR(500) NULL,
    saved_at       DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME()
)
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'UX_documents_case_sha')
CREATE UNIQUE INDEX UX_documents_case_sha ON dbo.documents (case_id, sha256) WHERE status = 'stored' AND case_id IS NOT NULL
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_documents_sha')
CREATE INDEX IX_documents_sha ON dbo.documents (sha256)
GO
-- Remembered transcript templates (no student data): one row per distinct layout of one institution.
-- status: unverified (learned automatically, hints only) | verified (staff confirmed, calendar may be trusted) | retired (ignored).
IF OBJECT_ID('dbo.transcript_formats') IS NULL
CREATE TABLE dbo.transcript_formats (
    format_id      INT IDENTITY(1,1) PRIMARY KEY,
    institution_id NVARCHAR(20)  NOT NULL REFERENCES dbo.institutions(institution_id),
    fingerprint    CHAR(64)      NOT NULL,
    status         NVARCHAR(20)  NOT NULL DEFAULT 'unverified',
    calendar       NVARCHAR(20)  NULL,
    signature_json NVARCHAR(MAX) NOT NULL,
    first_sha256   CHAR(64)      NULL,
    model          NVARCHAR(60)  NULL,
    times_seen     INT           NOT NULL DEFAULT 1,
    times_flagged  INT           NOT NULL DEFAULT 0,
    first_seen     DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    last_seen      DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    confirmed_by   NVARCHAR(254) NULL,
    confirmed_at   DATETIME2     NULL,
    notes          NVARCHAR(500) NULL,
    CONSTRAINT UQ_transcript_formats_fingerprint UNIQUE (fingerprint)
)
GO
-- Every number the rules engine uses. confirmed = 1: stated in the brief or confirmed by BU. confirmed = 0: an assumption, and anything that
-- depends on it is sent to a person. Seeds are insert-only, so an edit here is never overwritten.
IF OBJECT_ID('dbo.rule_settings') IS NULL
CREATE TABLE dbo.rule_settings (
    setting_key  NVARCHAR(60)  NOT NULL PRIMARY KEY,
    value        NVARCHAR(500) NOT NULL,
    confirmed    BIT           NOT NULL DEFAULT 0,
    source       NVARCHAR(200) NULL,
    description  NVARCHAR(300) NULL
)
GO
MERGE dbo.rule_settings AS t
USING (VALUES
    ('credits.rounding',         'truncate', 1, 'brief',      'truncate or round: the brief shows 4 quarter credits = 2.66, so truncate'),
    ('credits.ratio.semester',   '1/1',      1, 'brief',      'BU credits per semester credit'),
    ('credits.ratio.quarter',    '2/3',      1, 'brief',      'BU credits per quarter credit: two-thirds'),
    ('credits.ratio.trimester',  '2/3',      0, 'assumption', 'confirm with BU; until then a conversion is proposed but always reviewed by a person'),
    ('grade.minimum',            'C',        1, 'brief',      'lowest letter grade that transfers: C or higher'),
    ('deadline.months',          '12',       1, 'brief',      'transfer credit must be evaluated within this many months of the start term'),
    ('deadline.reminder_days',   '60,30,7',  1, 'brief',      'reminders this many days before the deadline'),
    ('term.start.fall',          '09-01',    0, 'assumption', 'month-day a fall term starts; confirm with BU'),
    ('term.start.spring',        '01-15',    0, 'assumption', 'month-day a spring term starts; confirm with BU'),
    ('term.start.summer',        '05-15',    0, 'assumption', 'month-day a summer term starts; confirm with BU'),
    ('term.start.winter',        '01-01',    0, 'assumption', 'month-day a winter term starts; confirm with BU'),
    ('hub.note',                 'Note: transfer courses do not earn BU Hub units or count toward your BU GPA.', 1, 'brief', 'sentence added to student emails for every transferred course')
) AS s(setting_key, value, confirmed, source, description)
ON t.setting_key = s.setting_key
WHEN NOT MATCHED THEN
    INSERT (setting_key, value, confirmed, source, description) VALUES (s.setting_key, s.value, s.confirmed, s.source, s.description);
GO
-- Program rules from the BU workbook (sheet Programs). beyond_intro_total is deliberately not seeded: how many BI courses beyond BI 107/108
-- the degree has is not in the workbook, so no residency breach can be computed until someone sets it.
MERGE dbo.rule_settings AS t
USING (VALUES
    ('program.group_c.marker',                'BU only',        1, 'workbook', 'a BU course whose requirement_type contains this text cannot be transferred (Group C: CS 320, 332, 350)'),
    ('program.economics.name',                'Economics',      1, 'workbook', 'the program the Economics cap applies to'),
    ('program.economics.upper_level_from',    '200',            1, 'workbook', 'EC courses numbered at or above this count toward the cap'),
    ('program.economics.upper_transfer_max',  '4',              1, 'workbook', 'max Economics courses at the upper level transferred after matriculation'),
    ('program.biology.name',                  'Biology',        1, 'workbook', 'the program the residency rule applies to'),
    ('program.biology.intro_courses',         'BI 107,BI 108',  1, 'workbook', 'the intro pair that does not count toward the residency rule'),
    ('program.biology.beyond_intro_min_at_bu','5',              1, 'workbook', 'at least this many BI courses beyond the intro pair must be taken at BU')
) AS s(setting_key, value, confirmed, source, description)
ON t.setting_key = s.setting_key
WHEN NOT MATCHED THEN
    INSERT (setting_key, value, confirmed, source, description) VALUES (s.setting_key, s.value, s.confirmed, s.source, s.description);
GO
IF OBJECT_ID('dbo.email_templates') IS NULL
CREATE TABLE dbo.email_templates (
    template_key      NVARCHAR(40)  NOT NULL PRIMARY KEY,
    description       NVARCHAR(200) NULL,
    subject_template  NVARCHAR(300) NOT NULL,
    text_template     NVARCHAR(MAX) NOT NULL,
    html_template     NVARCHAR(MAX) NULL
)
GO
-- Seeds are insert-only: edit a template in SSMS and it is never overwritten by a later run.
MERGE dbo.email_templates AS t
USING (VALUES (
    'receipt',
    'T1 - receipt sent to a student when a new case is opened',
    '[{{ case_id }}] Transfer credit evaluation',
    'Hi {{ first_name }},

Thanks for sending your transcripts. We received your email and opened a transfer credit case for you.

Case ID: {{ case_id }}
Received: {{ received_date }}

Files we received:
{{- for f in files }}
  - {{ f.name }} ({{ f.size }})
{{- end }}
{{- if skipped_files.size > 0 }}

We could not use these file(s):
{{- for f in skipped_files }}
  - {{ f.name }} ({{ f.reason }})
{{- end }}
{{- end }}

What happens next:
  1. We read each transcript and check the basics: grades, credits and dates.
  2. We look for matching BU courses.
  3. If we need more detail about a course, we will email you to ask for its syllabus.
  4. Faculty evaluators review the courses that need a human decision.
  5. You get an email after each step, and again when your evaluation is final.

Please keep {{ case_id }} in the subject line when you reply, so your message goes straight to your case. If you have a question, just reply to this email.

BU Transfer Credit Evaluation',
    '<p style="margin:0 0 6px;font-size:12px;font-weight:bold;letter-spacing:1.5px;text-transform:uppercase;color:#cc0000;">We have your transcripts</p>
<h1 style="margin:0 0 6px;font-size:25px;line-height:1.25;color:#1b1f27;">Your transfer credit case is open</h1>
<p style="margin:0 0 18px;">Hi {{ first_name | html.escape }}, thanks for sending your transcripts. We opened a case for you and will keep you posted by email at every step.</p>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 20px;background:#f6f7f9;border-radius:10px;"><tr>
<td style="padding:16px 18px;"><div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280;">Case ID</div><div style="font-size:22px;font-weight:bold;color:#1b1f27;margin-top:2px;">{{ case_id }}</div></td>
<td style="padding:16px 18px;" align="right"><div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280;">Received</div><div style="font-size:15px;color:#1b1f27;margin-top:2px;">{{ received_date }}</div></td></tr></table>
<div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; margin-bottom:8px;">Files we received</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 18px;font-size:14px;">{{ for f in files }}<tr><td style="padding:7px 0;border-top:1px solid #eceef1;">{{ f.name | html.escape }}</td><td align="right" style="padding:7px 0;border-top:1px solid #eceef1;color:#6b7280;">{{ f.size }}</td></tr>{{ end }}</table>
{{ if skipped_files.size > 0 }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 20px;background:#fff8e6;border:1px solid #f2dfa7;border-radius:10px;"><tr><td style="padding:12px 16px;font-size:14px;color:#6b4a00;"><strong>We could not use {{ if skipped_files.size == 1 }}this file{{ else }}these files{{ end }}</strong><ul style="margin:6px 0 0 18px;padding:0;">{{ for f in skipped_files }}<li>{{ f.name | html.escape }} ({{ f.reason }})</li>{{ end }}</ul></td></tr></table>{{ end }}
<div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; margin-bottom:10px;">What happens next</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 20px;font-size:14px;line-height:1.5;">
<tr><td width="34" valign="top" style="padding:0 0 10px 0;"><div style="width:24px;height:24px;line-height:24px;text-align:center;background:#cc0000;color:#fff;border-radius:50%;font-size:12px;font-weight:bold;">1</div></td><td style="padding:2px 0 10px 0;">We read each transcript and check the basics: grades, credits and dates.</td></tr>
<tr><td valign="top" style="padding:0 0 10px 0;"><div style="width:24px;height:24px;line-height:24px;text-align:center;background:#cc0000;color:#fff;border-radius:50%;font-size:12px;font-weight:bold;">2</div></td><td style="padding:2px 0 10px 0;">We look for matching BU courses.</td></tr>
<tr><td valign="top" style="padding:0 0 10px 0;"><div style="width:24px;height:24px;line-height:24px;text-align:center;background:#cc0000;color:#fff;border-radius:50%;font-size:12px;font-weight:bold;">3</div></td><td style="padding:2px 0 10px 0;">If we need more detail about a course, we email you to ask for its syllabus.</td></tr>
<tr><td valign="top" style="padding:0 0 10px 0;"><div style="width:24px;height:24px;line-height:24px;text-align:center;background:#cc0000;color:#fff;border-radius:50%;font-size:12px;font-weight:bold;">4</div></td><td style="padding:2px 0 10px 0;">A BU faculty member reviews the courses that need a human decision.</td></tr>
<tr><td valign="top"><div style="width:24px;height:24px;line-height:24px;text-align:center;background:#cc0000;color:#fff;border-radius:50%;font-size:12px;font-weight:bold;">5</div></td><td style="padding:2px 0 0 0;">You get an email after each step, and again when your evaluation is final.</td></tr></table>
<p style="margin:0;color:#5d6675;font-size:14px;">Please keep <strong style="color:#1b1f27;">{{ case_id }}</strong> in the subject line when you reply, so your message goes straight to your case. If you have a question, just reply to this email.</p>'
), (
    'needs_info',
    'T2 - missing or unreadable transcript',
    '{{ subject }}',
    'Hello{{ if first_name }} {{ first_name }}{{ end }},

{{ if reason == "unreadable" -}}
We could not open the file(s) you attached:
{{- for f in files }}
  - {{ f }}
{{- end }}
{{- else -}}
Your email did not include an attachment, so there is nothing for us to evaluate yet.
{{- end }}

To start your transfer credit evaluation, please reply to this email with your transcript attached. We can read PDF, Word (.docx, .doc), PNG, JPG and TIFF files up to 15 MB each. Send each transcript as its own file.

BU Transfer Credit Evaluation',
    '<p>Hello{{ if first_name }} {{ first_name | html.escape }}{{ end }},</p>
{{ if reason == "unreadable" }}<p>We could not open the file(s) you attached:</p>
<ul>{{ for f in files }}<li>{{ f | html.escape }}</li>{{ end }}</ul>
{{ else }}<p>Your email did not include an attachment, so there is nothing for us to evaluate yet.</p>
{{ end }}<p>To start your transfer credit evaluation, please reply to this email with your transcript attached. We can read PDF, Word (.docx, .doc), PNG, JPG and TIFF files up to 15 MB each. Send each transcript as its own file.</p>
<p>BU Transfer Credit Evaluation</p>'
), (
    'unknown_sender',
    'T3 - sender is not in the admitted-student roster',
    '{{ subject }}',
    'Hello,

We could not match this email address to an admitted student record, so we have not started an evaluation.

Please send your transcripts again from the email address registered with your BU admission record.

BU Transfer Credit Evaluation',
    '<p>Hello,</p>
<p>We could not match this email address to an admitted student record, so we have not started an evaluation.</p>
<p>Please send your transcripts again from the email address registered with your BU admission record.</p>
<p>BU Transfer Credit Evaluation</p>'
), (
    'unsafe_file',
    'T2b - a file was refused for safety (program, script or macro-enabled document)',
    '{{ subject }}',
    'Hello{{ if first_name }} {{ first_name }}{{ end }},

We could not accept these file(s):
{{- for f in files }}
  - {{ f }}
{{- end }}

For security we do not open programs, scripts or macro-enabled documents. Nothing in your email was processed.

Please reply with your transcript as a PDF or a Word document (.docx, .doc) without macros. PNG, JPG and TIFF scans also work, up to 15 MB each.

BU Transfer Credit Evaluation',
    '<p>Hello{{ if first_name }} {{ first_name | html.escape }}{{ end }},</p>
<p>We could not accept these file(s):</p>
<ul>{{ for f in files }}<li>{{ f | html.escape }}</li>{{ end }}</ul>
<p>For security we do not open programs, scripts or macro-enabled documents. Nothing in your email was processed.</p>
<p>Please reply with your transcript as a PDF or a Word document (.docx, .doc) without macros. PNG, JPG and TIFF scans also work, up to 15 MB each.</p>
<p>BU Transfer Credit Evaluation</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
-- Task 3.8: what the content check found for each document. No names are stored here, only the outcome and a reason without personal data.
IF COL_LENGTH('dbo.documents', 'content_status') IS NULL
ALTER TABLE dbo.documents ADD content_status NVARCHAR(30) NULL, content_reason NVARCHAR(500) NULL, content_checked_at DATETIME2 NULL
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'document_issues',
    'T2c - something is wrong with a document: not a transcript, someone else name, a scan, an unreadable file',
    '{{ subject }}',
    'Hello{{ if first_name }} {{ first_name }}{{ end }},

We checked the documents you sent for case {{ case_id }} and need to tell you about the following:
{{- for i in items }}

  - {{ i.message }}
{{- end }}

{{ if ask_student }}Please reply to this email with the correct file attached. {{ end }}{{ if needs_person }}A person at BU has also been told about this, so you do not need to send anything again unless we ask. {{ end }}Your case number stays {{ case_id }}.

BU Transfer Credit Evaluation',
    '<p>Hello{{ if first_name }} {{ first_name | html.escape }}{{ end }},</p>
<p>We checked the documents you sent for case {{ case_id }} and need to tell you about the following:</p>
<ul>{{ for i in items }}<li>{{ i.message | html.escape }}</li>{{ end }}</ul>
<p>{{ if ask_student }}Please reply to this email with the correct file attached. {{ end }}{{ if needs_person }}A person at BU has also been told about this, so you do not need to send anything again unless we ask. {{ end }}Your case number stays {{ case_id }}.</p>
<p>BU Transfer Credit Evaluation</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
-- the outcome text of a processed message can describe a whole case (files stored, review result), so 100 characters was too few
IF EXISTS (SELECT 1 FROM sys.columns WHERE object_id = OBJECT_ID('dbo.processed_messages') AND name = 'outcome' AND max_length < 1000)
ALTER TABLE dbo.processed_messages ALTER COLUMN outcome NVARCHAR(500) NULL
GO
-- Task 3.12: the courses read from a VERIFIED document, kept exactly as printed, with what the rules decided for each.
-- Nothing is stored from a document whose content check failed (another person's transcript, a syllabus, ...).
IF OBJECT_ID('dbo.courses') IS NULL
CREATE TABLE dbo.courses (
    course_id          BIGINT IDENTITY(1,1) PRIMARY KEY,
    case_id            NVARCHAR(30)  NOT NULL REFERENCES dbo.cases(case_id),
    doc_id             BIGINT        NOT NULL REFERENCES dbo.documents(doc_id),
    row_no             INT           NOT NULL,
    institution_id     NVARCHAR(20)  NULL REFERENCES dbo.institutions(institution_id),
    format_id          INT           NULL,
    code               NVARCHAR(60)  NULL,
    title              NVARCHAR(300) NULL,
    credits_raw        DECIMAL(8,2)  NULL,
    credits_earned     DECIMAL(8,2)  NULL,
    calendar           NVARCHAR(20)  NULL,
    grade              NVARCHAR(30)  NULL,
    result             NVARCHAR(30)  NULL,
    term               NVARCHAR(60)  NULL,
    confidence_json    NVARCHAR(MAX) NULL,
    parse_flags_json   NVARCHAR(MAX) NULL,
    status             NVARCHAR(30)  NOT NULL DEFAULT 'PARSED',
    rule_outcome       NVARCHAR(30)  NULL,
    credits_bu         DECIMAL(6,2)  NULL,
    rule_reasons_json  NVARCHAR(MAX) NULL,
    rule_notes_json    NVARCHAR(MAX) NULL,
    evaluator_confirms BIT           NOT NULL DEFAULT 0,
    created_at         DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_courses_doc_row UNIQUE (doc_id, row_no)
)
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_courses_case')
CREATE INDEX IX_courses_case ON dbo.courses (case_id)
GO
-- Task 1.7 and 4.1: decisions BU's Credit Evaluation already made. Keyed by institution + normalised code + credits (the same code with other credits
-- is another course). Hits are applied automatically and counted (times_reused, reuse_log). equivalency_suggested (workbook hints) is separate and never applied.
IF OBJECT_ID('dbo.equivalency_official') IS NULL
CREATE TABLE dbo.equivalency_official (
    equivalency_id  INT IDENTITY(1,1) PRIMARY KEY,
    institution_id  NVARCHAR(20)  NOT NULL REFERENCES dbo.institutions(institution_id),
    code_normalised NVARCHAR(60)  NOT NULL,
    code_as_printed NVARCHAR(60)  NULL,
    title           NVARCHAR(300) NULL,
    credits         DECIMAL(6,2)  NULL,
    bu_course       NVARCHAR(40)  NOT NULL,
    bu_credits      DECIMAL(6,2)  NULL,
    approved_by     NVARCHAR(254) NULL,
    approved_at     DATETIME2     NULL,
    scope           NVARCHAR(20)  NOT NULL DEFAULT 'reusable',
    status          NVARCHAR(20)  NOT NULL DEFAULT 'active',
    valid_from      DATE          NULL,
    valid_to        DATE          NULL,
    catalog_version NVARCHAR(40)  NULL,
    syllabus_hash   CHAR(64)      NULL,
    times_reused    INT           NOT NULL DEFAULT 0,
    notes           NVARCHAR(500) NULL
)
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_equivalency_official_lookup')
CREATE INDEX IX_equivalency_official_lookup ON dbo.equivalency_official (institution_id, code_normalised)
GO
IF OBJECT_ID('dbo.reuse_log') IS NULL
CREATE TABLE dbo.reuse_log (
    id             BIGINT IDENTITY(1,1) PRIMARY KEY,
    ts             DATETIME2    NOT NULL DEFAULT SYSUTCDATETIME(),
    case_id        NVARCHAR(30) NULL,
    course_id      BIGINT       NULL,
    step           NVARCHAR(20) NOT NULL,   -- file | exact | fuzzy | match_cache | pending | ai
    saved_llm_call BIT          NOT NULL DEFAULT 0,
    detail         NVARCHAR(300) NULL
)
GO
IF COL_LENGTH('dbo.courses', 'bu_course') IS NULL
ALTER TABLE dbo.courses ADD bu_course NVARCHAR(40) NULL, match_source NVARCHAR(20) NULL, official_id INT NULL,
    match_detail_json NVARCHAR(MAX) NULL, program_flags_json NVARCHAR(MAX) NULL
GO
-- Task 4.2: one row per course a syllabus was requested for (used to attach the reply, 4.3, and for the day-5 / day-10 reminders, 4.4).
IF OBJECT_ID('dbo.syllabus_requests') IS NULL
CREATE TABLE dbo.syllabus_requests (
    request_id       BIGINT IDENTITY(1,1) PRIMARY KEY,
    case_id          NVARCHAR(30) NOT NULL REFERENCES dbo.cases(case_id),
    course_id        BIGINT       NOT NULL REFERENCES dbo.courses(course_id),
    requested_at     DATETIME2    NOT NULL DEFAULT SYSUTCDATETIME(),
    reminders_sent   INT          NOT NULL DEFAULT 0,
    last_reminder_at DATETIME2    NULL,
    status           NVARCHAR(20) NOT NULL DEFAULT 'requested',   -- requested | received | cancelled
    received_at      DATETIME2    NULL,
    received_doc_id  BIGINT       NULL,
    CONSTRAINT UQ_syllabus_requests_course UNIQUE (course_id)
)
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'syllabus_request',
    'T4 - asks the student for the syllabus of each course that needs one, grouped by school',
    '{{ subject }}',
    'Hello{{ if first_name }} {{ first_name }}{{ end }},

We have looked at the courses on your transcripts for case {{ case_id }}.
{{- if matched.size > 0 }}

{{ matched.size }} of your courses are already covered by an earlier BU decision, so there is nothing for you to do for them:
{{- for c in matched }}
  - {{ c.code }} {{ c.title }} ({{ c.school }}): counts as {{ c.bu_course }} {{ c.bu_title }}, {{ c.bu_credits }} BU credits
{{- end }}
{{- end }}

For the courses below we need the syllabus before a BU faculty member can decide how they transfer:
{{- for g in groups }}

{{ g.school }}
{{- for c in g.courses }}
  - {{ c.code }} {{ c.title }}{{ if c.term }} ({{ c.term }}){{ end }}
{{- end }}
{{- end }}

Please reply to this email with ONE syllabus for each course, as a PDF or Word file, and name each file with the course code (for example "{{ example }}.pdf").

A good syllabus shows the course description, the weekly topics or schedule, the learning outcomes, the textbook or readings, how the grade is worked out, and the credits or contact hours. It should be the syllabus from the term you took the course.

If you no longer have it, look in your old course pages on the learning system, in the department archive or website, or ask your instructor. Many schools also keep old catalogues online.
{{- if any_new_school }}

{{ new_schools }} is new to us, so you can also send a link to the course page in the catalogue of that school.
{{- end }}

Please keep {{ case_id }} in the subject line when you reply, so your message goes straight to your case.

BU Transfer Credit Evaluation',
    '<p style="margin:0 0 6px;font-size:12px;font-weight:bold;letter-spacing:1.5px;text-transform:uppercase;color:#cc0000;">Action needed</p>
<h1 style="margin:0 0 6px;font-size:25px;line-height:1.25;color:#1b1f27;">We need {{ if groups.size == 1 && groups[0].courses.size == 1 }}a syllabus{{ else }}some syllabi{{ end }} from you</h1>
<p style="margin:0 0 18px;">Hello{{ if first_name }} {{ first_name | html.escape }}{{ end }}, we have looked at the courses on your transcripts for case <strong>{{ case_id }}</strong>.</p>
{{ if matched.size > 0 }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 20px;background:#e7f5ec;border-radius:10px;"><tr><td style="padding:14px 16px;font-size:14px;color:#14532d;"><strong>Good news: {{ matched.size }} of your courses {{ if matched.size == 1 }}is{{ else }}are{{ end }} already covered by an earlier BU decision.</strong> There is nothing for you to do for {{ if matched.size == 1 }}it{{ else }}them{{ end }}.
<ul style="margin:8px 0 0 18px;padding:0;">{{ for c in matched }}<li style="margin:0 0 3px 0;">{{ c.code | html.escape }} {{ c.title | html.escape }} ({{ c.school | html.escape }}) counts as <strong>{{ c.bu_course }} {{ c.bu_title | html.escape }}</strong>, {{ c.bu_credits }} BU credits</li>{{ end }}</ul></td></tr></table>{{ end }}
<p style="margin:0 0 10px;">For the courses below we need the syllabus before a BU faculty member can decide how they transfer:</p>
{{ for g in groups }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 14px;border:1px solid #dfe3ea;border-radius:12px;">
<tr><td style="padding:11px 18px;background:#fbfbfc;border-radius:12px 12px 0 0;border-bottom:1px solid #eceef1;font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280;">{{ g.school | html.escape }}</td></tr>
{{ for c in g.courses }}<tr><td style="padding:12px 18px;border-top:{{ if for.first }}0{{ else }}1px solid #eceef1{{ end }};font-size:15px;"><strong>{{ c.code | html.escape }}</strong> &middot; {{ c.title | html.escape }}{{ if c.term }} <span style="color:#6b7280;font-size:13px;">({{ c.term | html.escape }})</span>{{ end }}</td></tr>{{ end }}</table>{{ end }}
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:6px 0 20px;background:#fff4f4;border:1px solid #f3caca;border-radius:10px;"><tr><td style="padding:14px 16px;font-size:14px;line-height:1.55;color:#5a1a1a;">
<strong>How to send them:</strong> reply to this email with <strong>one syllabus for each course</strong>, as a PDF or Word file, and name each file with the course code, for example <strong>&ldquo;{{ example | html.escape }}.pdf&rdquo;</strong>.</td></tr></table>
<div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; margin-bottom:6px;">What a good syllabus shows</div>
<p style="margin:0 0 14px;font-size:14px;">The course description, the weekly topics or schedule, the learning outcomes, the textbook or readings, how the grade is worked out, and the credits or contact hours, from the term you took the course.</p>
<div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; margin-bottom:6px;">Cannot find it?</div>
<p style="margin:0 0 14px;font-size:14px;">Look in your old course pages on the learning system, in the department archive or website, or ask your instructor. Many schools also keep old catalogues online.{{ if any_new_school }} {{ new_schools | html.escape }} is new to us, so you can also send a link to the course page in that school&#39;s catalogue.{{ end }}</p>
<p style="margin:0;color:#5d6675;font-size:14px;">Please keep <strong style="color:#1b1f27;">{{ case_id }}</strong> in the subject line when you reply, so your message goes straight to your case.</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
-- Task 4.3: a syllabus can arrive as a link instead of a file.
IF COL_LENGTH('dbo.syllabus_requests', 'source_url') IS NULL
ALTER TABLE dbo.syllabus_requests ADD source_url NVARCHAR(500) NULL
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'syllabus_received',
    'T5 - tells the student which syllabi arrived, which course each was attached to, and what is still missing',
    '{{ subject }}',
    'Hello{{ if first_name }} {{ first_name }}{{ end }},

Thank you for your reply on case {{ case_id }}.
{{- if received.size > 0 }}

We have attached these syllabi to your courses:
{{- for c in received }}
  - {{ c.code }} {{ c.title }} ({{ c.school }}): {{ c.what }}
{{- end }}
{{- end }}
{{- if unmatched.size > 0 }}

We could not tell which course these belong to, so we have not used them yet:
{{- for u in unmatched }}
  - {{ u.name }}
{{- end }}
Please send them again and name each file with the course code (for example "{{ example }}.pdf").
{{- end }}
{{- if loose_links.size > 0 }}

We could not tell which course these links are for:
{{- for l in loose_links }}
  - {{ l }}
{{- end }}
Please send each link again next to the course code it is for.
{{- end }}
{{- if skipped.size > 0 }}

We could not use these files:
{{- for s in skipped }}
  - {{ s.name }} ({{ s.reason }})
{{- end }}
{{- end }}
{{- if missing.size > 0 }}

We are still waiting for:
{{- for c in missing }}
  - {{ c.code }} {{ c.title }} ({{ c.school }})
{{- end }}
{{- else }}

That is every syllabus we asked for. A BU faculty member will now compare your courses with BU courses, and we will write to you when there is news.
{{- end }}

Please keep {{ case_id }} in the subject line when you reply.

BU Transfer Credit Evaluation',
    '{{ if missing.size > 0 }}<p style="margin:0 0 6px;font-size:12px;font-weight:bold;letter-spacing:1.5px;text-transform:uppercase;color:#cc0000;">Thank you</p><h1 style="margin:0 0 6px;font-size:25px;line-height:1.25;color:#1b1f27;">We still need {{ missing.size }} more</h1>{{ else }}<p style="margin:0 0 6px;font-size:12px;font-weight:bold;letter-spacing:1.5px;text-transform:uppercase;color:#cc0000; color:#17803d;">All received</p><h1 style="margin:0 0 6px;font-size:25px;line-height:1.25;color:#1b1f27;">We have every syllabus we asked for</h1>{{ end }}
<p style="margin:0 0 18px;">Hello{{ if first_name }} {{ first_name | html.escape }}{{ end }}, thank you for your reply on case <strong>{{ case_id }}</strong>.</p>
{{ if received.size > 0 }}<div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; margin-bottom:8px;">Attached to your courses</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 18px;border:1px solid #dfe3ea;border-radius:12px;">{{ for c in received }}<tr><td style="padding:12px 18px;border-top:{{ if for.first }}0{{ else }}1px solid #eceef1{{ end }};font-size:14px;"><span style="color:#17803d;font-weight:bold;">&#10003;</span>&nbsp; <strong>{{ c.code | html.escape }}</strong> {{ c.title | html.escape }} <span style="color:#6b7280;">({{ c.school | html.escape }})</span><div style="font-size:13px;color:#6b7280;margin:2px 0 0 22px;">{{ c.what | html.escape }}</div></td></tr>{{ end }}</table>{{ end }}
{{ if unmatched.size > 0 }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 18px;background:#fff8e6;border:1px solid #f2dfa7;border-radius:10px;"><tr><td style="padding:12px 16px;font-size:14px;color:#6b4a00;"><strong>We could not tell which course these belong to, so we have not used them yet</strong><ul style="margin:6px 0 6px 18px;padding:0;">{{ for u in unmatched }}<li>{{ u.name | html.escape }}</li>{{ end }}</ul>Please send them again and name each file with the course code (for example &ldquo;{{ example | html.escape }}.pdf&rdquo;).</td></tr></table>{{ end }}
{{ if loose_links.size > 0 }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 18px;background:#fff8e6;border:1px solid #f2dfa7;border-radius:10px;"><tr><td style="padding:12px 16px;font-size:14px;color:#6b4a00;"><strong>We could not tell which course these links are for</strong><ul style="margin:6px 0 6px 18px;padding:0;">{{ for l in loose_links }}<li>{{ l | html.escape }}</li>{{ end }}</ul>Please send each link again next to the course code it is for.</td></tr></table>{{ end }}
{{ if skipped.size > 0 }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 18px;background:#fdeaea;border:1px solid #f3caca;border-radius:10px;"><tr><td style="padding:12px 16px;font-size:14px;color:#7a1c1c;"><strong>We could not use these files</strong><ul style="margin:6px 0 0 18px;padding:0;">{{ for s in skipped }}<li>{{ s.name | html.escape }} ({{ s.reason | html.escape }})</li>{{ end }}</ul></td></tr></table>{{ end }}
{{ if missing.size > 0 }}<div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; margin-bottom:8px;">Still waiting for</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 18px;border:1px solid #f3caca;background:#fff4f4;border-radius:12px;">{{ for c in missing }}<tr><td style="padding:12px 18px;border-top:{{ if for.first }}0{{ else }}1px solid #f3caca{{ end }};font-size:14px;"><strong>{{ c.code | html.escape }}</strong> {{ c.title | html.escape }} <span style="color:#6b7280;">({{ c.school | html.escape }})</span></td></tr>{{ end }}</table>
{{ else }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 18px;background:#e7f5ec;border-radius:10px;"><tr><td style="padding:14px 16px;font-size:14px;color:#14532d;">A BU faculty member will now compare your courses with BU courses. We will write to you when there is news.</td></tr></table>{{ end }}
<p style="margin:0;color:#5d6675;font-size:14px;">Please keep <strong style="color:#1b1f27;">{{ case_id }}</strong> in the subject line when you reply.</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
-- Task 4.4: reminders for syllabi that have not arrived. Calendar days since the request. Edit the rows in SSMS to change them.
MERGE dbo.rule_settings AS t
USING (VALUES
    ('syllabus.reminder_days',  '5,10', 0, 'plan', 'send a reminder this many days after the syllabus request (one reminder per listed day)'),
    ('syllabus.escalate_days',  '14',   0, 'plan', 'after this many days with syllabi still missing, the case goes to a person (HUMAN_REVIEW)')
) AS s(setting_key, value, confirmed, source, description)
ON t.setting_key = s.setting_key
WHEN NOT MATCHED THEN
    INSERT (setting_key, value, confirmed, source, description) VALUES (s.setting_key, s.value, s.confirmed, s.source, s.description);
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'syllabus_reminder',
    'T6 - reminds the student which syllabi are still missing',
    '{{ subject }}',
    'Hello{{ if first_name }} {{ first_name }}{{ end }},

This is a {{ if final }}final {{ end }}reminder for case {{ case_id }}. We asked for course syllabi {{ days }} days ago and are still waiting for:
{{- for c in missing }}
  - {{ c.code }} {{ c.title }} ({{ c.school }})
{{- end }}

Please reply to this email with one PDF or Word file per course, named with the course code (for example "{{ example }}.pdf"). If you cannot find a syllabus, send a link to the course page in your school''s catalogue, or tell us and we will ask a BU faculty member how to proceed.
{{- if final }}

If we do not hear from you soon, a member of the BU transfer credit team will contact you about your case.
{{- end }}

Please keep {{ case_id }} in the subject line when you reply.

BU Transfer Credit Evaluation',
    '<p>Hello{{ if first_name }} {{ first_name | html.escape }}{{ end }},</p>
<p>This is a {{ if final }}final {{ end }}reminder for case {{ case_id }}. We asked for course syllabi {{ days }} days ago and are still waiting for:</p>
<ul>{{ for c in missing }}<li>{{ c.code | html.escape }} {{ c.title | html.escape }} ({{ c.school | html.escape }})</li>{{ end }}</ul>
<p>Please reply to this email with one PDF or Word file per course, named with the course code (for example &quot;{{ example | html.escape }}.pdf&quot;). If you cannot find a syllabus, send a link to the course page in your school''s catalogue, or tell us and we will ask a BU faculty member how to proceed.</p>
{{ if final }}<p>If we do not hear from you soon, a member of the BU transfer credit team will contact you about your case.</p>
{{ end }}<p>Please keep <strong>{{ case_id }}</strong> in the subject line when you reply.</p>
<p>BU Transfer Credit Evaluation</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
-- Task 1.10: the simulated BU portal syllabus store. One CURRENT PDF per BU catalog course, plus the history of earlier versions.
-- Loaded by: dotnet run --project src/TransferAgent.Worker -- --load-bu-syllabi   (folder data/synthetic/syllabi)
IF OBJECT_ID('dbo.bu_syllabi') IS NULL
CREATE TABLE dbo.bu_syllabi (
    syllabus_id    INT IDENTITY(1,1) PRIMARY KEY,
    institution_id NVARCHAR(20)  NOT NULL,
    course_code    NVARCHAR(40)  NOT NULL,
    term           NVARCHAR(40)  NULL,
    version        NVARCHAR(20)  NULL,
    title          NVARCHAR(300) NULL,
    units          DECIMAL(4,2)  NULL,
    file_name      NVARCHAR(300) NOT NULL,
    content_type   NVARCHAR(100) NOT NULL DEFAULT 'application/pdf',
    size_bytes     INT           NOT NULL,
    sha256         CHAR(64)      NOT NULL,
    page_count     INT           NOT NULL,
    text_content   NVARCHAR(MAX) NOT NULL,
    pdf            VARBINARY(MAX) NOT NULL,
    is_current     BIT           NOT NULL DEFAULT 1,
    last_updated   DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT FK_bu_syllabi_course FOREIGN KEY (institution_id, course_code) REFERENCES dbo.catalog_courses (institution_id, code),
    CONSTRAINT UQ_bu_syllabi_sha UNIQUE (institution_id, course_code, sha256)
)
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'UX_bu_syllabi_current')
CREATE UNIQUE INDEX UX_bu_syllabi_current ON dbo.bu_syllabi (institution_id, course_code) WHERE is_current = 1
GO
-- Phase 5: the matcher's recommendation for a transfer course (one current row per course) and the cache of model answers (task 5.6).
IF OBJECT_ID('dbo.course_matches') IS NULL
CREATE TABLE dbo.course_matches (
    match_id        BIGINT IDENTITY(1,1) PRIMARY KEY,
    case_id         NVARCHAR(30)  NOT NULL REFERENCES dbo.cases(case_id),
    course_id       BIGINT        NOT NULL REFERENCES dbo.courses(course_id),
    kind            NVARCHAR(20)  NOT NULL,   -- Equivalent | Combined | Elective | NoCredit | NeedsReview
    bu_course       NVARCHAR(40)  NULL,       -- the proposed equivalent (Equivalent only)
    closest_course  NVARCHAR(40)  NULL,       -- most similar BU course, information only
    combined_with   NVARCHAR(200) NULL,       -- JSON list (Combined only)
    confidence      NVARCHAR(10)  NOT NULL,   -- High | Medium | Low
    summary         NVARCHAR(MAX) NULL,
    decision_json   NVARCHAR(MAX) NOT NULL,   -- the checked recommendation with evidence, adjustments and warnings
    candidates_json NVARCHAR(MAX) NULL,       -- the BU courses offered to the model, with search scores
    source          NVARCHAR(12)  NOT NULL,   -- ai | cache | none (nothing resembled the course) | unreadable | link
    syllabus_sha    CHAR(64)      NULL,
    catalog_version NVARCHAR(32)  NULL,
    model           NVARCHAR(60)  NULL,
    input_tokens    INT           NULL,
    output_tokens   INT           NULL,
    cached_tokens   INT           NULL,
    created_at      DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_course_matches_course UNIQUE (course_id)
)
GO
IF OBJECT_ID('dbo.match_cache') IS NULL
CREATE TABLE dbo.match_cache (
    cache_key   CHAR(64)      NOT NULL PRIMARY KEY,   -- sha256 of prompt version + BU catalogue version + the syllabus text + the courses offered
    result_json NVARCHAR(MAX) NOT NULL,               -- the model's answer, before checking (the checks run again every time)
    model       NVARCHAR(60)  NULL,
    created_at  DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    hits        INT           NOT NULL DEFAULT 0
)
GO
MERGE dbo.rule_settings AS t
USING (VALUES
    ('match.min_coverage', '0.6', 0, 'assumption', 'an equivalent needs the student course to cover at least this share of the BU course (0 to 1)'),
    ('match.min_evidence', '2',   0, 'assumption', 'an equivalent needs at least this many verified overlaps (quotes found in both syllabi)'),
    ('match.top_k',        '6',   0, 'assumption', 'how many BU courses the model is shown for each transfer course'),
    ('match.min_score',    '25',  0, 'measured',   'search score below which nothing in the BU catalogue resembles the course (no model call, proposed as elective)')
) AS s(setting_key, value, confirmed, source, description)
ON t.setting_key = s.setting_key
WHEN NOT MATCHED THEN
    INSERT (setting_key, value, confirmed, source, description) VALUES (s.setting_key, s.value, s.confirmed, s.source, s.description);
GO
-- Phase 6: the packet an evaluator receives (one per student, per department, per evaluator) and which courses it covers.
-- A packet has a version: when the case changes and a new packet is sent, the old one becomes 'superseded' and its token stops working.
IF OBJECT_ID('dbo.evaluator_packets') IS NULL
CREATE TABLE dbo.evaluator_packets (
    packet_id       INT IDENTITY(1,1) PRIMARY KEY,
    case_id         NVARCHAR(30)  NOT NULL REFERENCES dbo.cases(case_id),
    department      NVARCHAR(100) NOT NULL,
    evaluator_email NVARCHAR(254) NOT NULL,
    evaluator_name  NVARCHAR(200) NULL,
    version         INT           NOT NULL,
    status          NVARCHAR(12)  NOT NULL DEFAULT 'open',   -- open | decided | superseded
    message_id      NVARCHAR(400) NULL,
    sent_at         DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    decided_at      DATETIME2     NULL,
    CONSTRAINT UQ_evaluator_packets UNIQUE (case_id, department, evaluator_email, version)
)
GO
IF OBJECT_ID('dbo.packet_items') IS NULL
CREATE TABLE dbo.packet_items (
    packet_id INT    NOT NULL REFERENCES dbo.evaluator_packets(packet_id),
    item_no   INT    NOT NULL,                 -- C1, C2, ... as the evaluator sees them
    course_id BIGINT NOT NULL REFERENCES dbo.courses(course_id),
    CONSTRAINT PK_packet_items PRIMARY KEY (packet_id, item_no)
)
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'evaluator_packet',
    'T7 - the decision packet an evaluator receives: one student, one department, every course with the recommendation, the evidence and how to answer',
    '[{{ case_id }}][{{ token }}] Decision needed: {{ student_name }}, {{ department }} ({{ items.size }} course{{ if items.size != 1 }}s{{ end }})',
    'Dear {{ evaluator_name }},

{{ student_name }} ({{ bu_id }}, {{ program }}) has asked BU to accept transfer credit. {{ if items.size == 1 }}One course is{{ else }}{{ items.size }} courses are{{ end }} waiting for a {{ department }} decision. The recommendations below come from our AI assistant; every one is only a recommendation and needs your decision.

HOW TO ANSWER: reply to this email (keep the subject line as it is) with one line per course:
  C1: APPROVE <BU course>      for example  C1: APPROVE CAS CS 112
  C1: ELECTIVE <credits>       for example  C1: ELECTIVE 4
  C1: DENY  reason: <why>
  C1: INFO  <your question for the student>
Or click a link under a course to start a reply that is already filled in. We will read your reply back to you and ask you to confirm before anything is final.
{{- for it in items }}

================================================================
{{ it.label }}: {{ it.code }} {{ it.title }}
{{ it.school }}, {{ it.term }}. {{ it.credits_line }}. Grade {{ it.grade }}.
AI RECOMMENDATION: {{ it.recommendation }} ({{ it.confidence }} confidence)
{{ it.summary }}
{{- if it.warnings.size > 0 }}
Please note:
{{- for w in it.warnings }}
  ! {{ w }}
{{- end }}
{{- end }}
{{- if it.candidates.size > 0 }}

Closest BU courses:
{{- for c in it.candidates }}
  {{ c.rank }}. {{ c.code }} {{ c.title }} ({{ c.credits }} credits): about {{ c.coverage }} of the BU course covered, {{ c.overlaps }} verified overlap(s), level {{ c.level }}. BU syllabus: {{ c.origin }}.
{{- end }}
{{- end }}
{{- if it.evidence.size > 0 }}

Side by side ({{ it.evidence_course }}):
{{- for e in it.evidence }}
  Student syllabus: "{{ e.student }}"
  BU syllabus:      "{{ e.bu }}"
{{- end }}
{{- end }}
Student syllabus: {{ it.syllabus }}
Reply: {{ it.reply_line }}
Start a reply: {{ it.mailto_primary }}
{{- end }}

Attached: the student''s syllabus files and the official BU syllabi of the courses compared.

Case {{ case_id }}. BU Transfer Credit Evaluation',
    '{{ solid = "display:inline-block;padding:11px 18px;border-radius:9px;font-family:Arial,Helvetica,sans-serif;font-size:14px;font-weight:bold;text-decoration:none;margin:0 8px 10px 0;background:#cc0000;color:#ffffff;border:2px solid #cc0000;" }}{{ ghost = "display:inline-block;padding:11px 18px;border-radius:9px;font-family:Arial,Helvetica,sans-serif;font-size:14px;font-weight:bold;text-decoration:none;margin:0 8px 10px 0;background:#ffffff;color:#3d4b5c;border:2px solid #b8c0cc;" }}
<p style="margin:0 0 6px;font-size:12px;font-weight:bold;letter-spacing:1.5px;text-transform:uppercase;color:#cc0000;">Decision needed</p>
<h1 style="margin:0 0 6px;font-size:25px;line-height:1.25;color:#1b1f27;">{{ student_name | html.escape }}</h1>
<p style="margin:0 0 22px;color:#5d6675;font-size:14px;">{{ bu_id | html.escape }} &middot; {{ program | html.escape }} &nbsp;&rarr;&nbsp; <strong style="color:#1b1f27;">{{ department | html.escape }}</strong> decision &middot; {{ items.size }} course{{ if items.size != 1 }}s{{ end }}</p>
<p style="margin:0 0 18px;">Dear {{ evaluator_name | html.escape }},<br>{{ student_name | html.escape }} is asking BU to accept transfer credit for {{ if items.size == 1 }}one course{{ else }}{{ items.size }} courses{{ end }} taken at another school. Please decide {{ if items.size == 1 }}it{{ else }}each one{{ end }}.</p>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 16px;background:#fff4f4;border:1px solid #f3caca;border-radius:10px;"><tr><td style="padding:14px 16px;font-size:14px;line-height:1.5;color:#5a1a1a;">
<strong>The recommendations below come from our AI assistant.</strong> Each one is only a suggestion, backed by quotes from both syllabi. <strong>You make the final decision.</strong></td></tr></table>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 26px;background:#f6f7f9;border-radius:10px;"><tr><td style="padding:16px 18px;font-size:14px;line-height:1.55;color:#1b1f27;">
<div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; margin-bottom:8px;">How to answer</div>
<table role="presentation" cellpadding="0" cellspacing="0" border="0">
<tr><td valign="top" style="padding:0 10px 6px 0;font-weight:bold;color:#cc0000;">1</td><td style="padding:0 0 6px 0;">Look at each course below: the AI recommendation, the evidence and the syllabi.</td></tr>
<tr><td valign="top" style="padding:0 10px 6px 0;font-weight:bold;color:#cc0000;">2</td><td style="padding:0 0 6px 0;">Click a button under a course. Your email opens with the answer already typed in; just press Send. Or reply with a line such as <span style="font-family:Consolas,Menlo,monospace;background:#ffffff;border:1px solid #e1e5eb;padding:1px 6px;border-radius:5px;">C1: APPROVE CAS CS 112</span></td></tr>
<tr><td valign="top" style="padding:0 10px 0 0;font-weight:bold;color:#cc0000;">3</td><td style="padding:0;">We send your answer back to you. Reply <strong>CONFIRM</strong> to make it final.</td></tr>
</table></td></tr></table>
{{ for it in items }}{{ if it.tone == "green" }}{{ bbg = "#e7f5ec" }}{{ bfg = "#17803d" }}{{ else if it.tone == "amber" }}{{ bbg = "#fff4d6" }}{{ bfg = "#8a5a00" }}{{ else if it.tone == "red" }}{{ bbg = "#fdeaea" }}{{ bfg = "#b3261e" }}{{ else }}{{ bbg = "#eef1f5" }}{{ bfg = "#3d4b5c" }}{{ end }}
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 24px;border:1px solid #dfe3ea;border-radius:12px;">
<tr><td style="padding:18px 20px 8px 20px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
<td width="50" valign="top"><div style="width:38px;height:38px;line-height:38px;text-align:center;background:#1b1f27;color:#ffffff;border-radius:9px;font-weight:bold;font-size:15px;">{{ it.label | html.escape }}</div></td>
<td valign="top"><div style="font-size:18px;font-weight:bold;line-height:1.3;color:#1b1f27;">{{ it.code | html.escape }} &middot; {{ it.title | html.escape }}</div>
<div style="font-size:13px;color:#5d6675;margin-top:3px;">{{ it.school | html.escape }} &middot; {{ it.term | html.escape }} &middot; {{ it.credits_line | html.escape }} &middot; Grade {{ it.grade | html.escape }}</div></td>
</tr></table></td></tr>
<tr><td style="padding:12px 20px 8px 20px;">
<div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; margin-bottom:8px;">AI recommendation</div>
<span style="display:inline-block;padding:5px 13px;border-radius:999px;background:{{ bbg }};color:{{ bfg }};font-weight:bold;font-size:14px;">{{ it.badge | html.escape }}</span><span style="display:inline-block;padding:5px 12px;border-radius:999px;background:#eef1f5;color:#3d4b5c;font-size:13px;margin-left:6px;">{{ it.confidence | html.escape }} confidence</span>
<div style="margin-top:12px;font-size:16px;font-weight:bold;line-height:1.35;color:#1b1f27;">{{ it.headline | html.escape }}</div>
<div style="margin-top:6px;color:#374151;">{{ it.summary | html.escape }}</div></td></tr>
{{ if it.warnings.size > 0 }}<tr><td style="padding:6px 20px 8px 20px;"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#fff8e6;border:1px solid #f2dfa7;border-radius:10px;"><tr><td style="padding:11px 14px;font-size:13.5px;line-height:1.5;color:#6b4a00;"><strong>Please check</strong><ul style="margin:6px 0 0 18px;padding:0;">{{ for w in it.warnings }}<li style="margin:0 0 3px 0;">{{ w | html.escape }}</li>{{ end }}</ul></td></tr></table></td></tr>{{ end }}
{{ if it.candidates.size > 0 }}<tr><td style="padding:10px 20px 4px 20px;">
<div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; margin-bottom:8px;">How the AI compared it with BU courses</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="font-size:13px;">
<tr><td style="padding:0 8px 6px 0;color:#6b7280;font-size:12px;">BU course</td><td width="150" style="padding:0 8px 6px 0;color:#6b7280;font-size:12px;">How much it covers</td><td width="105" style="padding:0 0 6px 0;color:#6b7280;font-size:12px;">Level</td></tr>
{{ for c in it.candidates }}<tr>
<td valign="top" style="padding:7px 8px 7px 0;border-top:1px solid #eceef1;"><strong>{{ c.code | html.escape }}</strong> {{ c.title | html.escape }}<div style="font-size:11.5px;color:#6b7280;">{{ c.origin | html.escape }} &middot; {{ c.overlaps }} matching topic{{ if c.overlaps != 1 }}s{{ end }}</div></td>
<td valign="top" style="padding:9px 8px 7px 0;border-top:1px solid #eceef1;"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>{{ if c.coverage_pct > 0 }}<td width="{{ c.coverage_pct }}%" style="background:#cc0000;height:8px;font-size:0;line-height:0;border-radius:4px;">&nbsp;</td>{{ end }}{{ if c.coverage_pct < 100 }}<td style="background:#e6e8ec;height:8px;font-size:0;line-height:0;border-radius:4px;">&nbsp;</td>{{ end }}</tr></table><div style="font-size:12px;color:#374151;margin-top:3px;"><strong>{{ c.coverage }}</strong> of the BU course</div></td>
<td valign="top" style="padding:7px 0;border-top:1px solid #eceef1;font-size:12px;color:#374151;">{{ if c.level == "same" }}Same level{{ else if c.level == "student higher" }}Student''s course is more advanced{{ else if c.level == "student lower" }}Student''s course is more introductory{{ else }}Level unclear{{ end }}</td>
</tr>{{ end }}</table></td></tr>{{ end }}
{{ if it.evidence.size > 0 }}<tr><td style="padding:12px 20px 4px 20px;">
<div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; margin-bottom:8px;">The same topics in both syllabi ({{ it.evidence_course | html.escape }})</div>
{{ for e in it.evidence }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 8px 0;"><tr>
<td width="49%" valign="top" style="background:#f6f7f9;border-left:3px solid #9aa5b4;padding:9px 11px;font-size:13px;line-height:1.5;color:#1b1f27;"><div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; margin-bottom:3px;">Student''s syllabus</div>&ldquo;{{ e.student | html.escape }}&rdquo;</td>
<td width="2%"></td>
<td width="49%" valign="top" style="background:#fff5f5;border-left:3px solid #cc0000;padding:9px 11px;font-size:13px;line-height:1.5;color:#1b1f27;"><div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; margin-bottom:3px;">BU syllabus</div>&ldquo;{{ e.bu | html.escape }}&rdquo;</td>
</tr></table>{{ end }}</td></tr>{{ end }}
<tr><td style="padding:6px 20px 14px 20px;font-size:13px;color:#5d6675;">Student''s syllabus: {{ it.syllabus | html.escape }}</td></tr>
<tr><td style="padding:16px 20px 8px 20px;background:#fbfbfc;border-top:1px solid #eceef1;border-radius:0 0 12px 12px;">
<div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; margin-bottom:10px;">Your decision for {{ it.label | html.escape }}</div>
{{ if it.can_approve }}<a href="{{ it.mailto_approve | html.escape }}" style="{{ if it.primary == "approve" }}{{ solid }}{{ else }}{{ ghost }}{{ end }}">Approve as {{ it.approve_course | html.escape }}</a>{{ end }}<a href="{{ it.mailto_elective | html.escape }}" style="{{ if it.primary == "elective" }}{{ solid }}{{ else }}{{ ghost }}{{ end }}">Elective credit ({{ it.elective_credits | html.escape }})</a><a href="{{ it.mailto_deny | html.escape }}" style="{{ if it.primary == "deny" }}{{ solid }}{{ else }}{{ ghost }}{{ end }}">No credit</a><a href="{{ it.mailto_info | html.escape }}" style="{{ if it.primary == "info" }}{{ solid }}{{ else }}{{ ghost }}{{ end }}">Ask the student</a>
<div style="font-size:12.5px;color:#6b7280;margin:0 0 8px 0;">Our suggested answer: <span style="font-family:Consolas,Menlo,monospace;">{{ it.reply_line | html.escape }}</span></div>
</td></tr>
</table>{{ end }}
<p style="margin:0 0 4px 0;font-size:13px;color:#5d6675;">Attached: the student&#39;s syllabus files and the official BU syllabi of the courses compared.</p>
<p style="margin:0;font-size:13px;color:#5d6675;">Case {{ case_id | html.escape }}</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
-- Tasks 6.3 and 6.5: what an evaluator decided for each course of a packet. A reply makes PROPOSED decisions (read back to the evaluator);
-- only a CONFIRM makes them CONFIRMED. A newer proposal for the same course supersedes the older one.
IF OBJECT_ID('dbo.evaluator_decisions') IS NULL
CREATE TABLE dbo.evaluator_decisions (
    decision_id  BIGINT IDENTITY(1,1) PRIMARY KEY,
    packet_id    INT           NOT NULL REFERENCES dbo.evaluator_packets(packet_id),
    course_id    BIGINT        NOT NULL REFERENCES dbo.courses(course_id),
    item_no      INT           NOT NULL,
    action       NVARCHAR(10)  NOT NULL,   -- Approve | Elective | Deny | Info
    bu_course    NVARCHAR(40)  NULL,       -- Approve only
    credits      DECIMAL(6,2)  NULL,       -- Approve: BU credits of the course; Elective: credits granted
    text         NVARCHAR(1000) NULL,      -- Deny: the reason; Info: the question for the student
    source       NVARCHAR(8)   NOT NULL,   -- regex | llm
    status       NVARCHAR(12)  NOT NULL DEFAULT 'proposed',   -- proposed | confirmed | superseded
    message_id   NVARCHAR(400) NULL,       -- the evaluator's email this came from
    created_at   DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    confirmed_at DATETIME2     NULL
)
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_evaluator_decisions_packet')
CREATE INDEX IX_evaluator_decisions_packet ON dbo.evaluator_decisions (packet_id, item_no, status)
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'decision_confirm',
    'T9 - reads the evaluator''s decisions back and asks for CONFIRM; also the final "recorded" note and the help when nothing could be read',
    '{{ subject }}',
    'Dear {{ evaluator_name }},
{{- if final }}

Thank you. These decisions are now recorded:
{{- else if decisions.size > 0 }}

{{ if from_text }}We read your reply as free text. Please check that we understood it correctly.{{ else }}Here is what we understood from your reply.{{ end }} You decided:
{{- else }}

We could not find a decision we can use in your reply.
{{- end }}
{{- for d in decisions }}
  {{ d.label }}: {{ d.course }} -> {{ d.text }}
{{- end }}
{{- if errors.size > 0 }}

We could not use {{ if errors.size == 1 }}this line{{ else }}these lines{{ end }}:
{{- for e in errors }}
  - {{ e }}
{{- end }}
{{- end }}
{{- if waiting.size > 0 }}

Still waiting for your decision on:
{{- for w in waiting }}
  {{ w }}
{{- end }}
{{- end }}
{{- if final }}
{{- if notes.size > 0 }}
{{- for n in notes }}

{{ n }}
{{- end }}
{{- end }}
{{- else if decisions.size > 0 }}

Reply CONFIRM to make this final. To change anything, reply with the corrected lines; they replace the ones above. Nothing is final until you confirm.
{{- else }}

Please answer with one line per course, for example:
  C1: APPROVE CAS CS 112
  C2: ELECTIVE 4
  C3: DENY  reason: ...
  C4: INFO  your question for the student
{{- end }}

Case {{ case_id }}. BU Transfer Credit Evaluation',
    '{{ solid = "display:inline-block;padding:11px 18px;border-radius:9px;font-family:Arial,Helvetica,sans-serif;font-size:14px;font-weight:bold;text-decoration:none;margin:0 8px 10px 0;background:#cc0000;color:#ffffff;border:2px solid #cc0000;" }}
{{ if final }}<p style="margin:0 0 6px;font-size:12px;font-weight:bold;letter-spacing:1.5px;text-transform:uppercase;color:#cc0000; color:#17803d;">Recorded</p><h1 style="margin:0 0 6px;font-size:25px;line-height:1.25;color:#1b1f27;">Thank you. Your decisions are recorded</h1>
{{ else if decisions.size > 0 }}<p style="margin:0 0 6px;font-size:12px;font-weight:bold;letter-spacing:1.5px;text-transform:uppercase;color:#cc0000;">One more step</p><h1 style="margin:0 0 6px;font-size:25px;line-height:1.25;color:#1b1f27;">Please confirm your decisions</h1>
{{ else }}<p style="margin:0 0 6px;font-size:12px;font-weight:bold;letter-spacing:1.5px;text-transform:uppercase;color:#cc0000;">We need your help</p><h1 style="margin:0 0 6px;font-size:25px;line-height:1.25;color:#1b1f27;">We could not find a decision we can use</h1>{{ end }}
<p style="margin:0 0 18px;">Dear {{ evaluator_name | html.escape }},{{ if final }}<br>These decisions are now final.{{ else if decisions.size > 0 }}<br>{{ if from_text }}We read your reply as free text, so please check that we understood it correctly.{{ else }}Here is what we understood from your reply.{{ end }}{{ end }}</p>
{{ if decisions.size > 0 }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 20px;border:1px solid #dfe3ea;border-radius:12px;">
{{ for d in decisions }}{{ if d.tone == "green" }}{{ bbg = "#e7f5ec" }}{{ bfg = "#17803d" }}{{ else if d.tone == "amber" }}{{ bbg = "#fff4d6" }}{{ bfg = "#8a5a00" }}{{ else if d.tone == "red" }}{{ bbg = "#fdeaea" }}{{ bfg = "#b3261e" }}{{ else }}{{ bbg = "#eef1f5" }}{{ bfg = "#3d4b5c" }}{{ end }}<tr><td style="padding:14px 18px;border-top:{{ if for.first }}0{{ else }}1px solid #eceef1{{ end }};">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
<td width="50" valign="top"><div style="width:38px;height:38px;line-height:38px;text-align:center;background:#1b1f27;color:#ffffff;border-radius:9px;font-weight:bold;font-size:15px;">{{ d.label | html.escape }}</div></td>
<td valign="top"><div style="font-size:15px;font-weight:bold;color:#1b1f27;">{{ d.course | html.escape }}</div><div style="margin-top:5px;"><span style="display:inline-block;padding:4px 12px;border-radius:999px;background:{{ bbg }};color:{{ bfg }};font-weight:bold;font-size:13px;">{{ d.text | html.escape }}</span></div></td>
</tr></table></td></tr>{{ end }}</table>{{ end }}
{{ if errors.size > 0 }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 16px;background:#fff8e6;border:1px solid #f2dfa7;border-radius:10px;"><tr><td style="padding:12px 16px;font-size:14px;color:#6b4a00;"><strong>We could not use {{ if errors.size == 1 }}this line{{ else }}these lines{{ end }}</strong><ul style="margin:6px 0 0 18px;padding:0;">{{ for e in errors }}<li>{{ e | html.escape }}</li>{{ end }}</ul></td></tr></table>{{ end }}
{{ if waiting.size > 0 }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 20px;background:#eef1f5;border-radius:10px;"><tr><td style="padding:12px 16px;font-size:14px;color:#3d4b5c;"><strong>Still waiting for your decision</strong><ul style="margin:6px 0 0 18px;padding:0;">{{ for w in waiting }}<li>{{ w | html.escape }}</li>{{ end }}</ul></td></tr></table>{{ end }}
{{ if final }}{{ for n in notes }}<p style="margin:0 0 12px;">{{ n | html.escape }}</p>{{ end }}
{{ else if decisions.size > 0 }}{{ if mailto_confirm != "" }}<p style="margin:0 0 6px;"><a href="{{ mailto_confirm | html.escape }}" style="{{ solid }}">Confirm these decisions</a></p><p style="margin:0 0 14px;color:#5d6675;font-size:14px;">The button opens a reply that says CONFIRM; press Send. Or reply with the word <strong>CONFIRM</strong> yourself.</p>{{ else }}<p style="margin:0 0 14px;"><strong>Reply CONFIRM to make this final.</strong></p>{{ end }}<p style="margin:0;color:#5d6675;font-size:14px;">To change anything, reply with the corrected lines; they replace the ones above. Nothing is final until you confirm.</p>
{{ else }}<p style="margin:0 0 8px;">Please answer with one line per course, for example:</p><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#f6f7f9;border-radius:10px;"><tr><td style="padding:12px 16px;font-family:Consolas,Menlo,monospace;font-size:13.5px;line-height:1.7;color:#1b1f27;">C1: APPROVE CAS CS 112<br>C2: ELECTIVE 4<br>C3: DENY  reason: ...<br>C4: INFO  your question for the student</td></tr></table>{{ end }}
<p style="margin:18px 0 0;font-size:13px;color:#5d6675;">Case {{ case_id | html.escape }}</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'student_question',
    'T10 - passes an evaluator''s question about a course on to the student',
    '{{ subject }}',
    'Hello{{ if first_name }} {{ first_name }}{{ end }},

The BU faculty member reviewing your transfer credit has a question about {{ course }}:

  "{{ question }}"

Please reply to this email with your answer, and attach any file that helps (for example a lab manual or a fuller syllabus). Keep {{ case_id }} in the subject line so your message goes straight to your case.

BU Transfer Credit Evaluation',
    '<p>Hello{{ if first_name }} {{ first_name | html.escape }}{{ end }},</p>
<p>The BU faculty member reviewing your transfer credit has a question about <strong>{{ course | html.escape }}</strong>:</p>
<blockquote>{{ question | html.escape }}</blockquote>
<p>Please reply to this email with your answer, and attach any file that helps (for example a lab manual or a fuller syllabus). Keep <strong>{{ case_id }}</strong> in the subject line so your message goes straight to your case.</p>
<p>BU Transfer Credit Evaluation</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
-- The student's answer to an evaluator's INFO question: kept with the course, shown to the evaluator in the next packet.
IF OBJECT_ID('dbo.info_answers') IS NULL
CREATE TABLE dbo.info_answers (
    answer_id  BIGINT IDENTITY(1,1) PRIMARY KEY,
    case_id    NVARCHAR(30)   NOT NULL REFERENCES dbo.cases(case_id),
    course_id  BIGINT         NOT NULL REFERENCES dbo.courses(course_id),
    message_id NVARCHAR(400)  NULL,
    text       NVARCHAR(MAX)  NULL,
    created_at DATETIME2      NOT NULL DEFAULT SYSUTCDATETIME()
)
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'decision_notice',
    'T9b - a short note to an evaluator whose reply could not change anything (packet already decided or replaced)',
    '{{ subject }}',
    'Dear {{ evaluator_name }},

{{ message }}

Case {{ case_id }}. BU Transfer Credit Evaluation',
    '<p>Dear {{ evaluator_name | html.escape }},</p><p>{{ message | html.escape }}</p><p>Case {{ case_id }}. BU Transfer Credit Evaluation</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'info_received',
    'T10b - tells the student their answer to the evaluator''s question was received and passed on',
    '{{ subject }}',
    'Hello{{ if first_name }} {{ first_name }}{{ end }},

Thank you. We have passed your answer about {{ course }} to the BU faculty member, and we will write to you when there is news.

Please keep {{ case_id }} in the subject line when you write to us.

BU Transfer Credit Evaluation',
    '<p>Hello{{ if first_name }} {{ first_name | html.escape }}{{ end }},</p><p>Thank you. We have passed your answer about <strong>{{ course | html.escape }}</strong> to the BU faculty member, and we will write to you when there is news.</p><p>Please keep <strong>{{ case_id }}</strong> in the subject line when you write to us.</p><p>BU Transfer Credit Evaluation</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
-- Phase 7: what the student was last told (so the same news is not sent twice), and what was sent to staff to post.
IF OBJECT_ID('dbo.status_notifications') IS NULL
CREATE TABLE dbo.status_notifications (
    notification_id BIGINT IDENTITY(1,1) PRIMARY KEY,
    case_id    NVARCHAR(30) NOT NULL REFERENCES dbo.cases(case_id),
    signature  CHAR(64)     NOT NULL,
    reason     NVARCHAR(100) NULL,
    sent_at    DATETIME2    NOT NULL DEFAULT SYSUTCDATETIME()
)
GO
IF OBJECT_ID('dbo.posting_batches') IS NULL
CREATE TABLE dbo.posting_batches (
    batch_id   INT IDENTITY(1,1) PRIMARY KEY,
    recipient  NVARCHAR(254) NOT NULL,
    row_count  INT          NOT NULL,
    message_id NVARCHAR(400) NULL,
    sent_at    DATETIME2    NOT NULL DEFAULT SYSUTCDATETIME()
)
GO
IF OBJECT_ID('dbo.posting_items') IS NULL
CREATE TABLE dbo.posting_items (
    batch_id  INT    NOT NULL REFERENCES dbo.posting_batches(batch_id),
    case_id   NVARCHAR(30) NOT NULL REFERENCES dbo.cases(case_id),
    course_id BIGINT NOT NULL REFERENCES dbo.courses(course_id),
    CONSTRAINT PK_posting_items PRIMARY KEY (batch_id, course_id)
)
GO
MERGE dbo.rule_settings AS t
USING (VALUES
    ('staff.posting_email', 'bu.credit.evaluator@gmail.com', 0, 'assumption', 'Credit Evaluation staff: receives the posting-ready list, and is the only address allowed to close a case with POSTED <case id>. Several addresses may be separated by commas. Change to the real staff mailbox.'),
    ('staff.posting_every_hours', '24', 0, 'plan', 'the posting list is sent at most this often (hours) by the automatic check; staff can also be sent one on request')
) AS s(setting_key, value, confirmed, source, description)
ON t.setting_key = s.setting_key
WHEN NOT MATCHED THEN
    INSERT (setting_key, value, confirmed, source, description) VALUES (s.setting_key, s.value, s.confirmed, s.source, s.description);
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'status_update',
    'T5 - plain-language status for the student: credit secured, courses still in review, courses not accepted, what it means for the degree, the deadline',
    '{{ subject }}',
    'Hello{{ if first_name }} {{ first_name }}{{ end }},

{{ intro }}

{{ headline }} (case {{ case_id }}).
{{- if secured.size > 0 }}

Secured so far: {{ secured_credits }} BU credits
{{- for l in secured }}
  [done] {{ l }}
{{- end }}
{{- end }}
{{- if pending.size > 0 }}

Still in review
{{- for l in pending }}
  [waiting] {{ l }}
{{- end }}
{{- end }}
{{- if not_accepted.size > 0 }}

Not accepted
{{- for l in not_accepted }}
  [no credit] {{ l }}
{{- end }}
{{- end }}
{{- if progress.size > 0 }}

What this means for your degree ({{ program }})
{{- for l in progress }}
  - {{ l }}
{{- end }}
{{- end }}
{{- if deadline_line != "" }}

{{ deadline_line }}
{{- end }}

Transfer courses do not earn BU Hub units or count toward your BU GPA. This message is informational; it is not an official degree audit.

Please keep {{ case_id }} in the subject line when you write to us.

BU Transfer Credit Evaluation',
    '<p style="margin:0 0 6px;font-size:12px;font-weight:bold;letter-spacing:1.5px;text-transform:uppercase;color:#cc0000;">Case {{ case_id }}</p>
<h1 style="margin:0 0 6px;font-size:25px;line-height:1.25;color:#1b1f27;">{{ headline | html.escape }}</h1>
<p style="margin:0 0 20px;">Hello{{ if first_name }} {{ first_name | html.escape }}{{ end }}, {{ intro | html.escape }}</p>
{{ if secured.size > 0 }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 16px;border:1px solid #bfe3cb;background:#f3fbf6;border-radius:12px;">
<tr><td style="padding:14px 18px 6px 18px;"><div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; color:#17803d;">Secured so far</div><div style="font-size:26px;font-weight:bold;color:#14532d;margin-top:2px;">{{ secured_credits }} <span style="font-size:15px;font-weight:normal;">BU credits</span></div></td></tr>
{{ for l in secured }}<tr><td style="padding:8px 18px;border-top:1px solid #d7eddf;font-size:14px;color:#1b1f27;"><span style="color:#17803d;font-weight:bold;">&#10003;</span>&nbsp; {{ l | html.escape }}</td></tr>{{ end }}</table>{{ end }}
{{ if pending.size > 0 }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 16px;border:1px solid #dfe3ea;background:#f6f7f9;border-radius:12px;">
<tr><td style="padding:14px 18px 6px 18px;font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280;">Still in review</td></tr>
{{ for l in pending }}<tr><td style="padding:8px 18px;border-top:1px solid #e6e8ec;font-size:14px;color:#1b1f27;"><span style="color:#6b7280;">&#9719;</span>&nbsp; {{ l | html.escape }}</td></tr>{{ end }}</table>{{ end }}
{{ if not_accepted.size > 0 }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 16px;border:1px solid #f3caca;background:#fff6f6;border-radius:12px;">
<tr><td style="padding:14px 18px 6px 18px;font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; color:#b3261e;">Not accepted</td></tr>
{{ for l in not_accepted }}<tr><td style="padding:8px 18px;border-top:1px solid #f6dcdc;font-size:14px;color:#1b1f27;"><span style="color:#b3261e;font-weight:bold;">&#10007;</span>&nbsp; {{ l | html.escape }}</td></tr>{{ end }}</table>{{ end }}
{{ if progress.size > 0 }}<div style="font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280; margin:20px 0 8px;">What this means for your degree ({{ program | html.escape }})</div>
<ul style="margin:0 0 16px 18px;padding:0;font-size:14px;">{{ for l in progress }}<li style="margin:0 0 4px 0;">{{ l | html.escape }}</li>{{ end }}</ul>{{ end }}
{{ if deadline_line != "" }}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 16px;background:#fff8e6;border:1px solid #f2dfa7;border-radius:10px;"><tr><td style="padding:12px 16px;font-size:14px;color:#6b4a00;">{{ deadline_line | html.escape }}</td></tr></table>{{ end }}
<p style="margin:0 0 10px;font-size:12.5px;color:#6b7280;"><em>Transfer courses do not earn BU Hub units or count toward your BU GPA. This message is informational; it is not an official degree audit.</em></p>
<p style="margin:0;color:#5d6675;font-size:14px;">Please keep <strong style="color:#1b1f27;">{{ case_id }}</strong> in the subject line when you write to us.</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'posting_list',
    'T12 - the posting-ready list for Credit Evaluation staff (the CSV is attached)',
    'Posting-ready transfer credit: {{ rows }} course{{ if rows != 1 }}s{{ end }} for {{ cases.size }} case{{ if cases.size != 1 }}s{{ end }}',
    'Hello,

The attached file lists transfer credit that is decided and ready to be posted to the student records ({{ rows }} course{{ if rows != 1 }}s{{ end }}, {{ cases.size }} case{{ if cases.size != 1 }}s{{ end }}).
{{- for c in cases }}
  {{ c.case_id }}: {{ c.student }} ({{ c.bu_id }}), {{ c.courses }} course(s), {{ c.credits }} credits
{{- end }}

Email cannot write to the student system, so please post these by hand. When a case is posted, reply to this email with a line for each case:
  POSTED <case id>      for example  POSTED {{ example }}
The case is then closed and the student is told.

Every grade is posted as T (transfer). Credit that is not shown in the file was not approved.

BU Transfer Credit Evaluation',
    '<p>Hello,</p><p>The attached file lists transfer credit that is decided and ready to be posted to the student records ({{ rows }} course{{ if rows != 1 }}s{{ end }}, {{ cases.size }} case{{ if cases.size != 1 }}s{{ end }}).</p>
<ul>{{ for c in cases }}<li>{{ c.case_id }}: {{ c.student | html.escape }} ({{ c.bu_id | html.escape }}), {{ c.courses }} course(s), {{ c.credits }} credits</li>{{ end }}</ul>
<p>Email cannot write to the student system, so please post these by hand. When a case is posted, reply to this email with a line for each case:<br><code>POSTED &lt;case id&gt;</code> &nbsp; for example <code>POSTED {{ example }}</code><br>The case is then closed and the student is told.</p>
<p>Every grade is posted as T (transfer). Credit that is not shown in the file was not approved.</p><p>BU Transfer Credit Evaluation</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'case_closed',
    'T11 - the case is complete: what was posted',
    '{{ subject }}',
    'Hello{{ if first_name }} {{ first_name }}{{ end }},

Your transfer credit case {{ case_id }} is complete.
{{- if posted.size > 0 }}

Posted to your record: {{ posted_credits }} BU credits
{{- for l in posted }}
  [done] {{ l }}
{{- end }}
{{- end }}
{{- if not_accepted.size > 0 }}

Not accepted
{{- for l in not_accepted }}
  [no credit] {{ l }}
{{- end }}
{{- end }}

Transfer courses do not earn BU Hub units or count toward your BU GPA. Please check your student record in a few days; if something looks wrong, reply to this email and keep {{ case_id }} in the subject line.

BU Transfer Credit Evaluation',
    '<p>Hello{{ if first_name }} {{ first_name | html.escape }}{{ end }},</p><p>Your transfer credit case <strong>{{ case_id }}</strong> is complete.</p>
{{ if posted.size > 0 }}<p><strong>Posted to your record: {{ posted_credits }} BU credits</strong></p><ul>{{ for l in posted }}<li>&#10004; {{ l | html.escape }}</li>{{ end }}</ul>{{ end }}
{{ if not_accepted.size > 0 }}<p><strong>Not accepted</strong></p><ul>{{ for l in not_accepted }}<li>&#10006; {{ l | html.escape }}</li>{{ end }}</ul>{{ end }}
<p><em>Transfer courses do not earn BU Hub units or count toward your BU GPA.</em> Please check your student record in a few days; if something looks wrong, reply to this email and keep <strong>{{ case_id }}</strong> in the subject line.</p><p>BU Transfer Credit Evaluation</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
-- Phase 8: every call to the language model, with the case it was for and the tokens it used (task 8.1).
IF OBJECT_ID('dbo.llm_usage') IS NULL
CREATE TABLE dbo.llm_usage (
    usage_id      BIGINT IDENTITY(1,1) PRIMARY KEY,
    case_id       NVARCHAR(30) NULL,
    agent         NVARCHAR(20) NOT NULL,   -- parse | match | interpret
    model         NVARCHAR(60) NULL,
    input_tokens  INT NOT NULL,
    output_tokens INT NOT NULL,
    cached_tokens INT NOT NULL DEFAULT 0,
    elapsed_ms    INT NULL,
    note          NVARCHAR(200) NULL,
    created_at    DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
)
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_llm_usage_case')
CREATE INDEX IX_llm_usage_case ON dbo.llm_usage (case_id, agent)
GO
MERGE dbo.rule_settings AS t
USING (VALUES
    ('llm.price_input_per_1m',  '2.50',  0, 'third-party', 'USD per million input tokens for gpt-4o (unverified: from a third-party price list; check the Azure price for your deployment)'),
    ('llm.price_cached_per_1m', '1.25',  0, 'third-party', 'USD per million CACHED input tokens (half the input price; unverified)'),
    ('llm.price_output_per_1m', '10.00', 0, 'third-party', 'USD per million output tokens for gpt-4o (unverified)')
) AS s(setting_key, value, confirmed, source, description)
ON t.setting_key = s.setting_key
WHEN NOT MATCHED THEN
    INSERT (setting_key, value, confirmed, source, description) VALUES (s.setting_key, s.value, s.confirmed, s.source, s.description);
GO
-- Task T13 and the evaluator reminders: staff are told once when a case needs a person, and an evaluator who has not answered is reminded, then staff are told.
-- staff_alerts holds one row per issue so that nothing is sent twice. What already existed when this was switched on is recorded as already known (nothing is sent for it).
IF OBJECT_ID('dbo.staff_alerts') IS NULL
BEGIN
    CREATE TABLE dbo.staff_alerts (
        alert_id   BIGINT IDENTITY(1,1) PRIMARY KEY,
        kind       NVARCHAR(120)  NOT NULL,   -- human_review:<case> | evaluator_overdue:<packet> | quarantine:<sha-256 of the message id>
        case_id    NVARCHAR(30)   NULL,
        reason     NVARCHAR(1000) NULL,
        created_at DATETIME2      NOT NULL DEFAULT SYSUTCDATETIME(),
        emailed_at DATETIME2      NULL,       -- NULL = recorded but no email (already known when alerts were switched on, or no staff address, or the send was blocked)
        CONSTRAINT UQ_staff_alerts_kind UNIQUE (kind)
    );
    INSERT dbo.staff_alerts (kind, case_id, reason) SELECT 'human_review:' + case_id, case_id, 'already in human review when alerts were switched on' FROM dbo.cases WHERE status = 'HUMAN_REVIEW';
    INSERT dbo.staff_alerts (kind, reason) SELECT 'quarantine:' + CONVERT(VARCHAR(64), HASHBYTES('SHA2_256', message_id), 2), 'already quarantined when alerts were switched on' FROM dbo.processed_messages WHERE routed_to LIKE '%Quarantine';
END
GO
IF OBJECT_ID('dbo.packet_reminders') IS NULL
CREATE TABLE dbo.packet_reminders (
    packet_id INT       NOT NULL REFERENCES dbo.evaluator_packets(packet_id),
    stage     INT       NOT NULL,           -- 1, 2, ... reminders; the last stage is the escalation to staff
    sent_at   DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_packet_reminders PRIMARY KEY (packet_id, stage)
)
GO
MERGE dbo.rule_settings AS t
USING (VALUES
    ('staff.alert_email',        '',     0, 'assumption', 'who is emailed when a case needs a person (human review, quarantined mail, an evaluator who has not answered). Empty = the staff.posting_email address(es). Comma separated.'),
    ('evaluator.reminder_days',  '3,7',  0, 'assumption', 'an evaluator who has not answered a packet is reminded this many calendar days after it was sent (one reminder per listed day)'),
    ('evaluator.escalate_days',  '10',   0, 'assumption', 'after this many days without an answer, Credit Evaluation staff are told')
) AS s(setting_key, value, confirmed, source, description)
ON t.setting_key = s.setting_key
WHEN NOT MATCHED THEN
    INSERT (setting_key, value, confirmed, source, description) VALUES (s.setting_key, s.value, s.confirmed, s.source, s.description);
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'staff_alert',
    'T13 - tells Credit Evaluation staff that a case or a message needs a person, once',
    '[{{ case_id }}] Needs a person: {{ headline }}',
    'Hello,

The transfer-credit agent needs a person.

{{ headline }}
Case: {{ case_id }}{{ if student }} ({{ student }}){{ end }}

What happened:
{{ reason }}

What to do:
{{ action }}

You get this message once for each issue.
BU Transfer Credit Evaluation',
    '<p>Hello,</p><p>The transfer-credit agent needs a person.</p><p><strong>{{ headline | html.escape }}</strong><br>Case: {{ case_id | html.escape }}{{ if student }} ({{ student | html.escape }}){{ end }}</p><p><strong>What happened:</strong><br>{{ reason | html.escape }}</p><p><strong>What to do:</strong><br>{{ action | html.escape }}</p><p>You get this message once for each issue.<br>BU Transfer Credit Evaluation</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'evaluator_reminder',
    'T14 - reminds an evaluator of a packet that has not been answered; the subject keeps the signed decision tag so a reply to this email is accepted too',
    'Reminder: [{{ case_id }}][{{ token }}] Decision still needed: {{ student_name }}, {{ department }} ({{ waiting.size }} course{{ if waiting.size != 1 }}s{{ end }})',
    'Dear {{ evaluator_name }},

This is a reminder: {{ student_name }}''s transfer-credit request ({{ case_id }}) has been waiting {{ days }} days for a {{ department }} decision.{{ if final }} This is the last reminder; after it Credit Evaluation staff are told.{{ end }}

Still waiting for your decision:
{{- for w in waiting }}
  {{ w.label }}: {{ w.code }} {{ w.title }}
{{- end }}

Everything you need (the recommendation, the evidence and the syllabi) is in our earlier email "{{ original_subject }}". You can answer by replying to that email or to this one; keep the subject line as it is, and write one line per course:
  C1: APPROVE <BU course>
  C1: ELECTIVE <credits>
  C1: DENY  reason: <why>
  C1: INFO  <your question for the student>

Case {{ case_id }}. BU Transfer Credit Evaluation',
    '<p style="margin:0 0 6px;font-size:12px;font-weight:bold;letter-spacing:1.5px;text-transform:uppercase;color:#cc0000;">Reminder</p>
<h1 style="margin:0 0 6px;font-size:25px;line-height:1.25;color:#1b1f27;">Your decision is still needed</h1>
<p style="margin:0 0 18px;">Dear {{ evaluator_name | html.escape }},<br>{{ student_name | html.escape }}&#39;s transfer-credit request has been waiting <strong>{{ days }} days</strong> for a {{ department | html.escape }} decision.{{ if final }} <strong>This is the last reminder;</strong> after it, Credit Evaluation staff are told.{{ end }}</p>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 20px;border:1px solid #dfe3ea;border-radius:12px;">
<tr><td style="padding:12px 18px;background:#fbfbfc;border-radius:12px 12px 0 0;border-bottom:1px solid #eceef1;font-size:11px;font-weight:bold;letter-spacing:1.4px;text-transform:uppercase;color:#6b7280;">Waiting for your decision</td></tr>
{{ for w in waiting }}<tr><td style="padding:13px 18px;border-top:{{ if for.first }}0{{ else }}1px solid #eceef1{{ end }};"><table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr><td width="50" valign="top"><div style="width:38px;height:38px;line-height:38px;text-align:center;background:#1b1f27;color:#ffffff;border-radius:9px;font-weight:bold;font-size:15px;">{{ w.label | html.escape }}</div></td><td valign="middle" style="font-size:15px;font-weight:bold;color:#1b1f27;">{{ w.code | html.escape }} &middot; {{ w.title | html.escape }}</td></tr></table></td></tr>{{ end }}
</table>
<p style="margin:0 0 10px;">Everything you need (the AI recommendation, the evidence and the syllabi) is in our earlier email <em>&ldquo;{{ original_subject | html.escape }}&rdquo;</em>. Reply to that email or to this one, keeping the subject line, with one line per course:</p>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 6px;background:#f6f7f9;border-radius:10px;"><tr><td style="padding:12px 16px;font-family:Consolas,Menlo,monospace;font-size:13.5px;line-height:1.7;color:#1b1f27;">C1: APPROVE &lt;BU course&gt;<br>C1: ELECTIVE &lt;credits&gt;<br>C1: DENY  reason: &lt;why&gt;<br>C1: INFO  &lt;your question for the student&gt;</td></tr></table>
<p style="margin:14px 0 0;font-size:13px;color:#5d6675;">Case {{ case_id | html.escape }}</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
GO
-- Web sign-in (staff and students): a one-time code is emailed to the address on record. Only a keyed hash of the code is stored, never the code itself.
IF OBJECT_ID('dbo.login_codes') IS NULL
CREATE TABLE dbo.login_codes (
    code_id    BIGINT IDENTITY(1,1) PRIMARY KEY,
    role       NVARCHAR(10)  NOT NULL,      -- student | admin
    subject    NVARCHAR(254) NOT NULL,      -- student: BU id; admin: email address (lower case)
    code_hash  CHAR(64)      NOT NULL,
    expires_at DATETIME2     NOT NULL,
    attempts   INT           NOT NULL DEFAULT 0,
    used_at    DATETIME2     NULL,
    created_at DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME()
)
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_login_codes_subject')
CREATE INDEX IX_login_codes_subject ON dbo.login_codes (role, subject, created_at)
GO
MERGE dbo.rule_settings AS t
USING (VALUES
    ('admin.emails',            'bu.credit.evaluator@gmail.com', 0, 'assumption', 'who may sign in to the staff dashboard (a one-time code is emailed to the address). Comma separated. The staff.posting_email addresses may sign in too. Change to the real staff mailboxes.'),
    ('web.login_code_minutes',  '10',  0, 'plan', 'how long an emailed sign-in code works (minutes)'),
    ('web.session_hours',       '8',   0, 'plan', 'how long a web sign-in lasts (hours)')
) AS s(setting_key, value, confirmed, source, description)
ON t.setting_key = s.setting_key
WHEN NOT MATCHED THEN
    INSERT (setting_key, value, confirmed, source, description) VALUES (s.setting_key, s.value, s.confirmed, s.source, s.description);
GO
MERGE dbo.email_templates AS t
USING (VALUES (
    'login_code',
    'T15 - the one-time code for signing in to the web portal (students and staff)',
    'Your sign-in code for Boston University Credit Transfer',
    'Hello,

Your sign-in code is {{ code }}.

It works for {{ minutes }} minutes and only once. If you did not ask to sign in, ignore this email: nobody can sign in without the code.

BU Transfer Credit Evaluation',
    '<p>Hello,</p><p>Your sign-in code is:</p><p style="font-size:28px;letter-spacing:6px;font-weight:700;margin:12px 0">{{ code }}</p><p>It works for {{ minutes }} minutes and only once. If you did not ask to sign in, ignore this email: nobody can sign in without the code.</p><p>BU Transfer Credit Evaluation</p>'
)) AS s(template_key, description, subject_template, text_template, html_template)
ON t.template_key = s.template_key
WHEN NOT MATCHED THEN
    INSERT (template_key, description, subject_template, text_template, html_template)
    VALUES (s.template_key, s.description, s.subject_template, s.text_template, s.html_template);
