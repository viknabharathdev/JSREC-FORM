# JSREC-FORM

Leave and On-Duty semester records for Jai Shriram Engineering College.

## Local development

Run these commands from the repository root with Python 3.12 or a supported Python 3.11 installation.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m flask --app jsrec_form run
```

Open the home page at `http://127.0.0.1:5000/`. An HTTP GET to `/health` returns `{"status":"ok"}` when Flask can serve requests. Both routes work without a running database. Bootstrap 5.3.3 is served locally from the pinned vendor assets.

For database development, create an empty MySQL 8.4 database, copy `.env.example` to `.env`, and set `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_DATABASE`, `MYSQL_USER`, and `MYSQL_PASSWORD`. The Flask CLI loads `.env` automatically. Keep credentials in your untracked `.env` and set a private random `SECRET_KEY` before adding Flask sessions or other signed state. Apply the schema with a database user that can run migrations.

```sh
python -m flask --app jsrec_form db upgrade
python -m flask --app jsrec_form db check
```

```sh
python -m pytest -q
```

The default test suite uses SQLite with foreign keys enabled. To run the same suite against MySQL 8.4, configure `MYSQL_TEST_HOST`, `MYSQL_TEST_PORT`, `MYSQL_TEST_USER`, and `MYSQL_TEST_PASSWORD` for a dedicated test server and run `python -m pytest --mysql -q`. The test user needs permission to create and drop the randomly named `jsrec_test_*` schemas and create triggers within them. The suite exercises synthetic student and staff accounts, sequential signatures, independent fines, semester PDF permissions, concurrent actions, and data-access boundaries.

## Local demo dashboards

```sh
JSREC_DEMO=1 python -m flask --app jsrec_form demo-init
JSREC_DEMO=1 python -m flask --app jsrec_form run
```

Open `http://127.0.0.1:5000/` and choose a sign-in portal. The initializer prints a separate random password for each synthetic account and stores only hashes. Save the displayed passwords. Use `demo-init --reset-passwords` to issue replacements and invalidate existing sessions without resetting workspace records.

| Portal | Demo identifier | Assignment |
| --- | --- | --- |
| Student Login | `DEMO-101` | Student |
| Faculty Login | `DEMO-F1` | Mentor and class advisor for the sample student |
| Faculty Login | `DEMO-F2` | Additional mentor account |
| HOD Login | `DEMO-H1` | Head of Computing |
| HOD Login | `DEMO-H2` | Head of Electronics |

Development demo mode uses the existing SQLite file in the Flask instance directory. Demo sign-in and workspaces require the opt-in flag and a development or testing environment. Use synthetic records and signatures. Use **Signature Settings** in each staff account to upload a synthetic image before trying Approve & Sign.

### Windows PowerShell

```powershell
git switch development/jsrec-form-v1
git pull --ff-only
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:JSREC_ENV = "development"
$env:JSREC_DEMO = "1"
.\.venv\Scripts\python.exe -m flask --app jsrec_form demo-init
.\.venv\Scripts\python.exe -m flask --app jsrec_form run --host 127.0.0.1
```

Use `py -3.11` to create the environment if that is the installed interpreter. The bundled `tzdata` dependency provides `Asia/Kolkata` on systems without an IANA timezone database.

## Institutional accounts

An institutional operator configures `JSREC_ENV=production`, MySQL credentials, and a privately generated `SECRET_KEY` of at least 32 characters. Production requires HTTPS for its Secure session cookie. Apply the migrations first. The application verifies accounts against existing student or staff records, and HOD provisioning requires the department's configured HOD assignment.

```sh
python -m flask --app jsrec_form accounts create student REGISTER_NUMBER
python -m flask --app jsrec_form accounts create faculty STAFF_CODE --department DEPARTMENT_CODE --mentor
python -m flask --app jsrec_form accounts create hod HOD_STAFF_CODE --department DEPARTMENT_CODE
python -m flask --app jsrec_form accounts set-active REGISTER_NUMBER active
python -m flask --app jsrec_form accounts reset-password REGISTER_NUMBER
python -m flask --app jsrec_form accounts set-active REGISTER_NUMBER inactive
```

The CLI prompts for passwords without echoing them. Account creation starts inactive. Activate each account after checking its role and assignment. Faculty permissions to create class folders or mentor groups are granted through the optional staff flags. Existing roster and review access follows saved database assignments. When a department HOD changes, only the configured HOD can read the department directory or resolve unassigned applications. A still-active previous HOD can access reviews explicitly assigned to that account. Deactivation and password resets revoke open sessions.

Production disables synthetic login and demo initialization. Sessions expire after eight hours by default. `JSREC_AUTH_SESSION_MINUTES` configures the lifetime. Sign-in limits default to five failed attempts per identifier and 120 attempts per client address per 15-minute window. `JSREC_AUTH_NETWORK_ATTEMPTS` adjusts the client-address limit. Set `JSREC_TRUSTED_PROXY_HOPS` only if controlled proxies sanitize forwarding headers and direct clients cannot reach Flask. Verify recovery requests before resetting credentials. Migration 0011 preserves institutional accounts and authentication audit history by blocking downgrade once records exist.

Class folder and mentor group creation and new assignments use the current academic year. Class transfers and CSV import are deferred. The student can submit Leave and OD entries on the active semester sheet when a mentor and class advisor are assigned. `JSREC_SEMESTER_ALLOWANCE` defaults to six combined entries per semester. Each application uses one entry regardless of duration. Requests start at Pending Mentor Approval. Use the mentor, class advisor, and HOD inboxes to review them in order. Students can follow each decision and its remarks in the application timeline.

Approvals stay with the reviewers recorded for the application. CP-004 applications keep their saved mentor and advisor. Migration 0004 recovers their class when enrollment history identifies it unambiguously. If an application reaches HOD review without a saved HOD, the currently configured HOD for the saved class's department must confirm the assignment in **Resolve unassigned reviews** and enter a reason. Applications without a known class or a configured HOD remain blocked. Migration 0009 preserves the assignment and reason in append-only history and blocks downgrade once a resolution exists. Decision times are stored in UTC and shown in IST. Migration 0004 requires permission to create database triggers, and downgrade is blocked after any approval decision is recorded.

## Manual fines and payment verification

The assigned mentor and class advisor can each record one fine during their own review stage. The optional `JSREC_FINE_MAX_AMOUNT` sets a positive INR ceiling with two decimal places. Its default is the storage limit. Demo fine amounts are synthetic.

Students can record offline payments on the dashboard. Cash and other offline references are optional, and bank transfers require a reference. The faculty member who assigned the fine verifies the declaration or rejects it with a reason. Students may submit corrected evidence after rejection. An unverified fine blocks approval at that stage. Verification clears the hold and leaves the application awaiting a separate faculty decision.

Migration 0005 creates the fine and payment history tables, requires permission to create triggers, and blocks downgrade once fines exist. The college header uses the supplied PNG and a lossless WebP. The non-public template at `references/official-semester-template.pdf` preserves both supplied pages with identifying author metadata removed.

## Electronic signature images

In **Signature Settings**, demo faculty and HODs can upload or replace a synthetic PNG, JPEG, or WebP image. The upload limit is 1 MiB with normalized dimensions up to 2000 × 1000 pixels. The application stores normalized PNG versions in the private, Git-ignored `instance/signatures/` directory. Back up this directory alongside the database if preserving signed demo records.

**Approve & Sign** records the reviewer's current image version and the actual UTC decision time together. Approval requires explicit confirmation and an active image. Replacing the image preserves previous signed records. Prior unsigned approvals keep their original timestamps and are labeled as legacy. Semester previews display separate Leave and On-Duty sections, with IST approval dates and the saved signature in the respective reviewer cell.

Signature Settings associates the image with the authenticated faculty or HOD account. These electronic signature images carry no certificate-based verification. Migration 0006 preserves unsigned approvals and prevents downgrade after signature versions have been stored.

## Official semester PDF

Open the semester record and choose **Open non-final PDF preview**. The inline PDF uses the two original college pages and marks every page as a preview. A HOD can open a complete sheet only when its academic record and applications are within that department.

Class advisors open **PDF download permissions** from an assigned class folder. Select a semester, review warnings about unfinished applications, unresolved fines, and missing signatures, then confirm a change for selected students or the entire class. A student can download their own sheet only when the advisor has enabled that semester. Print the sheet and submit it in person to the class advisor. Revocation blocks subsequent requests. Migration 0010 records permission changes and downloads in append-only history and blocks downgrade when that history exists.

The generation service overlays the original vector PDF in memory. It derives the student information from the latest class enrollment overlapping the semester and preserves saved approval dates and signature versions. A missing or changed signature file stops generation with an error. Pending and rejected requests are labeled. Legacy unsigned approvals show the saved IST date and an unsigned label.

Migration 0007 adds optional cohort semester numbers keyed by semester and year level. A numeric or Roman-numbered semester label also supplies a number and odd/even designation. Named terms without a configured number retain their label. Set both `JSREC_LEAVE_ALLOWANCE` and `JSREC_OD_ALLOWANCE` to enable separate allowances. The default remains six combined entries. Entries beyond the six printed slots go on numbered continuation pages. Long values are printed in full on referenced appendix pages. The embedded Noto fonts use the SIL Open Font License and support Latin, Greek, Cyrillic, Tamil, and Devanagari. Unsupported characters produce a clear error.

## Academic workspace data

Each class folder represents one academic year, department, year level, and section. Its name and archive timestamp are independent of its academic coordinates. A mentor group belongs to one faculty member and academic year, and can include students from multiple departments and sections.

A student has one profile and one shared academic-year record per year. Class enrollments, mentor assignments, and semester sheets reference that record. The database allows one open class enrollment and one open mentor assignment per student per academic year, one open advisor assignment per class, and one sheet per student per semester. A sheet starts with PDF download disabled.

Assignment dates use an inclusive start and an exclusive end. A null end represents an open assignment. Same-day mentor removals preserve a zero-day history entry and allow immediate reassignment. Revision 0001 cannot represent that history, so the downgrade stops if such records exist. To transfer a student or replace an advisor, set the old assignment's end, flush it, then insert the replacement in the same transaction. Later workflows must validate that effective dates are within the academic year and that any backdated periods do not overlap.

Revisions 0001 and 0003 block downgrades that would delete academic records or applications. Revisions 0002, 0004–0007, and 0009–0011 also stop when dropping their data would lose assignment history, decisions, fines, signature versions, semester numbers, or audit records. Use a tested backup and forward migration to recover a populated database.

## Checkpoint status

| Checkpoint | Scope | Status |
| --- | --- | --- |
| CP-001 | Flask project foundation | Implemented |
| CP-002 | MySQL database architecture and models | Implemented |
| CP-003 | Student, Faculty, and HOD dashboards | Implemented |
| CP-004 | Leave and OD application popups | Implemented |
| CP-005 | Faculty assignments and sequential approvals | Implemented |
| CP-006 | Fines, payment verification, and official branding | Implemented |
| CP-007 | Electronic signatures and immutable approval dates | Implemented |
| CP-008 | Semester sheet automation and PDF generation | Implemented |
| CP-008.1 | Student portal redesign and isolated demo sign-in | Implemented |
| CP-008.2 | Faculty portal frontend redesign | Implemented |
| CP-008.3 | HOD portal frontend redesign | Implemented |
| CP-009 | Advisor-controlled student PDF downloads | Implemented |
| CP-010 | Authentication and role-based authorization | Implemented |
| CP-011 | Integration testing, security hardening, and final development verification | Implemented |

The PDF renderer uses the supplied college semester template. See [AGENTS.md](AGENTS.md) for permanent requirements and development rules.
