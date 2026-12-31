# JSREC-FORM

Leave and On-Duty semester records for Jai Shriram Engineering College.

## V2 migration and parity

V2 development branches from verified V1 CP-020 at `65a0b023fd55398db04290adb31ed12f7e890c3b`. The V1 instructions below continue to describe the reference application. The React and Express workspaces replace its runtime only after integration and PDF parity. V2 development and verification use an isolated MySQL 8.4 restore.

### CP-020.1 inventory and contracts

The V1 Flask URL map has 76 route registrations and 99 method/path bindings. The application CLI includes four academic commands (`add`, `list`, `import-roster`, `initialize-departments`) and six account commands (`create`, `create-admin`, `invite-student`, `issue-recovery`, `reset-password`, `set-active`). Alembic owns revisions 0001–0018. On MySQL 8.4.13, a separate synthetic restore matched the source's 42 table counts, 199 column definitions, 147 index entries, 159 constraints, 17 trigger definitions, representative IDs, and two private signature files. Alembic reported no schema drift. V1 has 115 collected regression cases across the suites below.

| V1 surface and owned data | V2 contract under `/api/v1` | Parity acceptance and V1 reference |
| --- | --- | --- |
| Four logins, staff department confirmation, profiles, contacts, signup, recovery, logout, administrator confirmation and provisioning. Accounts, admin scopes, sessions, throttles, contacts, invitations and recovery records | `auth`, `account`, `admin/accounts`, `admin/invitations` | Existing Werkzeug credentials, verified invitation expiry and single use, reset and revocation, confirmation timing, generic throttled failures, and no demo identities in production. `test_institutional_auth`, `test_registration`, `test_lifecycle`, `test_admin`, `test_demo_login`, `test_erp` |
| Academic catalogs, departments, archive tables, cohort semester numbers, class and member profiles, previews and roster drafts, promotion, transfer and reviewer changes | `admin/explorer`, `admin/catalog`, `admin/roster`, `admin/assignments` | Idempotent setup and alias reconciliation; folder-scoped dates with exclusive end, atomic import, shared calendars and records, immutable reviewer history, and fresh admin confirmation for restricted writes. `test_erp`, `test_academic_admin`, `test_workspace_models` |
| Student dashboard, shared semester records, Leave and OD, application details, signatures in the timeline, and offline payment | `student/dashboard`, `student/applications`, `student/fines`, `student/semesters` | Server-resolved student profile and current assignments, six entries per Leave and On-Duty category, exact-date/duplicate checks, and ownership of every record. `test_applications`, `test_dashboards`, `test_fines`, `test_semester_pdf` |
| Advisor class directories, mentor groups and exact cross-department lookup, department HOD directories, reviewer and payment inboxes, explicit HOD resolution | `faculty/classes`, `faculty/groups`, `hod`, `reviews/:stage`, `payments/:stage` | Date-effective assignments, department isolation, saved reviewer scope, separate mentor and advisor actions, terminal rejection, immutable decisions, advisor-only new fines and independent verification. `test_faculty_portal`, `test_workspace_models`, `test_approvals`, `test_fines`, `test_erp` |
| Signature version storage, semester sheet preview, final download permissions and history | `signatures`, `semesters/:id/preview`, `semesters/:id/download`, `faculty/classes/:id/pdf-permissions` | Private files, size and format checks, locked active version, saved IST dates, bilingual approved output, immediate revocation, and audited student-only downloads. `test_signatures`, `test_semester_pdf`, `test_institutional_auth` |
| Notifications, institutional and authentication audit, runtime policy and health | `notifications`, `admin/audit`, `admin/settings`, `ready` | Recipient-scoped notices, append-only audit, protected settings, restore readiness, triggers, indexes and benchmark at 100/1,000/5,000 students. `test_admin`, `test_lifecycle`, `test_institutional_auth`, `test_smoke` |

Express routes validate requests and select server-side policy. Services own business transactions, repositories bind SQL parameters, and React only renders authorized results. Successful JSON responses use `{ data }`, paginated responses add `pagination`, and errors use `{ error: { code, message, fields? } }`. Use 401 for absent or invalid sessions, 403 for a forbidden workspace or security precondition, 404 for out-of-scope objects, 409 for stale or conflicting writes, 422 for invalid input, and 429 for throttling. Serve signatures and PDFs as private binary responses. The API treats date-only values as ISO calendar dates in IST and versioned event times as UTC.

Use revocable database sessions and rotate the session on sign-in and credential changes. Verify existing Werkzeug scrypt and PBKDF2 with Node's standard primitives. Write current Werkzeug-compatible scrypt so V1 can still authenticate upgraded accounts on rollback. Each mutation checks CSRF, and privileged changes recheck the authenticated account and current assignments under lock. Lock the owning academic year for term changes, the semester sheet for submissions and permissions, the application for decisions and fines, and the affected profile or class for assignment replacement. Append audit, decision and notification rows in the transaction that changes their source record.

Keep the Alembic `0018` schema and the V1 reference throughout acceptance. V2 revision 1 adds private signature BLOB storage, a signature preservation trigger, and immutable advisor intake separately from the Alembic history. Preserve the original template, signature files and digest checks. Copy the database snapshot and private images together for recovery, verify IDs and immutable triggers, and permit only one writer runtime per live database. A production cutover or rollback requires an operator-verified backup, stopped writers, and fresh sessions.

UI reference checked at MNC Career Navigator revision `c42768eac476cbbae8bda22556f07900aba2860a`. Adapt the Bento grid and cards, typography, color tokens, editable form grids, navigation, and feedback patterns. Retain the JSREC artwork and institutional workflows.

### V2 integration verification

The V2 Node suite passed six checks on MySQL 8.4.13. The scoped integration test covers V1 hashes, verified class selection and single-use enrollment, session and recovery revocation, exact-register cross-department mentorship, concurrent limits and approvals, advisor-only fines, immutable BLOB signatures, and revocable PDF downloads. The V1 reference passed 115 cases on SQLite and 115 on MySQL. A MySQL restore retained Alembic 0018, V2 revision 1, 21 triggers, four verified signature versions, and all three download permission events. Linux Chromium verified the full four-portal flow at 1920 × 1080, 1366 × 768, 768 × 1024, and 390 × 844.

The V2 regression test also verifies protected routes, roster CSV replay, stale advisor assignment confirmations, semester submission controls, terminal rejections, and notification ownership. Reapplying the migration and signature import to a restored database preserves existing signatures and trigger definitions.

The localhost benchmark used synthetic MySQL records, 10% application volume, and medians from five HTTP requests after warm-up. Directory responses are paginated and their SQL statement counts stayed constant across the three fixture sizes.

| Request | 100 students | 1,000 students | 5,000 students |
| --- | ---: | ---: | ---: |
| Administrator class roster | 17 ms | 64 ms | 66 ms |
| Faculty dashboard | 25 ms | 44 ms | 62 ms |
| Faculty class directory | 14 ms | 15 ms | 91 ms |
| Mentor inbox | 9 ms | 7 ms | 29 ms |
| HOD student directory | 7 ms | 11 ms | 70 ms |
| Official PDF preview | 550 ms | 454 ms | 431 ms |

### V2 backend verification

With Node.js 24 and an isolated V1 restore at revision 0018, copy `.env.example` to `.env`, set its MySQL values and a private `SECRET_KEY`, then run `npm ci`, `npm run db:migrate`, `npm run signatures:import`, and `npm run dev --workspace backend`. Point `JSREC_SIGNATURE_DIRECTORY` at the verified V1 signature backup for import. `npm run signatures:export` recreates hash-verified private files for an authorized V1 rollback. Check `GET /api/v1/ready`. The API includes institutional authentication, account lifecycle, student dashboard and submissions, approver and payment inboxes, transactional decisions, and notifications.

`npm test` runs the Node tests. For MySQL integration, supply the connection environment variables and set `JSREC_V2_TEST_SCHEMA` to a disposable `jsrec_v2_test_*` schema restored from the synthetic V1 fixture with an active semester. The test writes synthetic accounts, applications, payment history, and signed decisions to that schema. Apply the V2 database migration and complete the signature import on the disposable schema before the test. Signature versions and their bytes are tested together in MySQL.

Run `npm run dev` for the React and API workspaces and open `http://127.0.0.1:5173/`. The Vite proxy forwards API requests to Express. `npm run build` creates the compiled frontend for `npm start`. The login image is a locally bundled illustration of a generic campus. Replace it with the institution's approved photograph when available.

## Windows PowerShell with V2

Install Node.js 24 LTS. Use your existing MySQL 8.4 database at V1 revision `0018` or an authorized isolated restore. Back up the database and private signature directory before migration and stop the V1 writer. In the repository root, configure a private `.env` with the MySQL connection, a stable random `SECRET_KEY` of at least 32 characters, and the existing private `JSREC_SIGNATURE_DIRECTORY` for migration.

```powershell
git fetch origin
git switch development/jsrec-form-v2
git pull --ff-only
if (!(Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
npm.cmd ci
npm.cmd run db:migrate
npm.cmd run signatures:import
npm.cmd run dev
```

Open `http://127.0.0.1:5173/`. V2 uses the existing institutional accounts. For a new administrator, run these commands from the authorized operator terminal. Password entry is interactive and hidden.

```powershell
npm.cmd run accounts -- create-admin ADMIN_ID "Institution administrator"
npm.cmd run accounts -- set-active ADMIN_ID active
```

Supply scoped permissions after the display name when needed. Existing administrators can provision staff, grant roles, activate accounts, issue student invitations, and create CSE class folders from the website. Testing uses an isolated database restored from synthetic V1 fixtures.

For the combined runtime, stop the development services and run:

```powershell
npm.cmd run build
npm.cmd start
```

Open `http://127.0.0.1:5000/` for local review. For institutional service, set `JSREC_ENV=production` and `JSREC_PUBLIC_ORIGIN` to the authorized HTTPS origin. Keep Express on loopback behind the institution's TLS proxy. The proxy must discard untrusted forwarding headers. Set `MYSQL_SSL_CA` for remote MySQL. Keep the existing application database user separate from the migration and recovery operator.

### V2 backup and rollback

Include triggers and binary data when backing up with MySQL 8.4. Use `mysqldump --single-transaction --triggers --hex-blob --no-tablespaces --set-gtid-purged=OFF --skip-add-drop-table` with the authorized backup identity and restore to an isolated database. Verify the two schema revisions and match each stored BLOB's SHA-256 to its version record. V2 revision 1 is forward-only. To test V1 rollback against the restored data, run `npm.cmd run signatures:export` to an operator-controlled private directory and verify the result using the V1 reference. Stop V2 before starting a V1 writer and obtain institutional approval before changing the live system.

### CP-023 TiDB Cloud

Use TiDB 8.5 or later and a dedicated, empty database. In the TiDB Cloud console, obtain the SQL endpoint hostname, port, and complete login name. Configure these private environment values. The TiDB driver always verifies the TLS certificate and hostname. Node uses its built-in trust roots unless `MYSQL_SSL_CA` points to the cluster's PEM CA.

```dotenv
JSREC_DB_ENGINE=tidb
MYSQL_HOST=<SQL endpoint hostname>
MYSQL_PORT=<SQL endpoint port, normally 4000>
MYSQL_DATABASE=<dedicated JSREC database>
MYSQL_USER=<SQL login name>
MYSQL_PASSWORD=<SQL password>
JSREC_STUDENT_SESSION_MINUTES=14400
```

Keep `SECRET_KEY` in the same private environment or secret store. Have the cluster operator enable `tidb_enable_check_constraint` and confirm foreign key enforcement before creating tables. TiDB 8.5 disables CHECK constraints by default. Migration checks for these capabilities and stops if the cluster tier or privileges prevent their use. Use an operator identity for schema creation and grants, and a dedicated TLS-only account for the running application. [TiDB constraint documentation](https://docs.pingcap.com/tidb/stable/constraints/)

Restore an authorized MySQL 8.4 backup with V2 revision 1 to an isolated source. Complete any V1 signature-file imports on that restore first. Set `JSREC_SOURCE_MYSQL_HOST`, `JSREC_SOURCE_MYSQL_PORT`, `JSREC_SOURCE_MYSQL_DATABASE`, `JSREC_SOURCE_MYSQL_USER`, and `JSREC_SOURCE_MYSQL_PASSWORD` for the read-only source connection. A remote source also requires `JSREC_SOURCE_MYSQL_SSL_CA`. Provide the pre-created runtime account's SQL grantee name in `JSREC_TIDB_RUNTIME_USER` and set `JSREC_TIDB_RUNTIME_HOST` if the grantee uses a host other than `%`.

```powershell
npm.cmd run db:tidb -- copy
npm.cmd run db:tidb -- verify
npm.cmd run db:tidb -- grant
```

The copy transfers tables in foreign-key order, compares their structure and row digests, verifies signature images, and advances the destination to V2 revision 2. Run verification before opening the destination to application traffic. If copying fails, retain the source and repeat using a new empty destination. For a fresh installation without records, use `npm.cmd run db:tidb -- init` followed by the grant command. Switch `MYSQL_USER` and `MYSQL_PASSWORD` to the runtime identity and run `npm.cmd run db:tidb -- check` before `npm.cmd start`. At an authorized cutover, freeze MySQL writes before taking the final snapshot and retain the original database and V1 rollback files. Apply later revision checks with `npm.cmd run db:migrate` as the operator.

The TiDB schema recreates all 45 baseline tables, 119 indexes, 63 foreign keys and 27 checks. The 21 MySQL triggers cover append-only histories, version changes and signatures on new approvals. On TiDB, exact table grants avoid database-name wildcard matching and allow changing only the activation column on a signature version. A new CHECK requires signed approvals and permits imported unsigned approvals through an operator-only column. Academic-year creation serializes on a locked revision row. The application uses pessimistic transactions, validated integer pagination offsets, portable semester queries in place of `LATERAL`, and TiDB's monotonic auto-increment mode. MySQL retains its V1 tables, triggers and revision 1.

Historical signature images are copied byte-for-byte. The importer requests a 10 MiB TiDB entry limit only when a record exceeds 5 MiB. Confirm large-entry support with the cluster operator if the source contains such records. For the TiDB regression suite use the isolated schema and operator variables documented above, set `JSREC_V2_TEST_SCHEMA` to its `jsrec_v2_test_*` name, and provide `JSREC_V2_TEST_RUNTIME_USER` and `JSREC_V2_TEST_RUNTIME_PASSWORD` for API execution under the restricted identity.

The local checkpoint passed seven Node tests on MySQL 8.4.13 and seven on TiDB 8.5.6 backed by TiKV. Two TiDB SQL nodes accepted concurrent requests for the same student and preserved both six-entry limits and single-winner approval. The restored 741 rows matched the MySQL source, including nine signature BLOBs and one legacy unsigned approval. Chromium verified all four portals using the restricted TiDB identity. TiDB Cloud acceptance requires its actual endpoint and credentials.

The following Python and Flask sections document the V1 reference and rollback branch.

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

## Windows PowerShell with MySQL

For a fresh local MySQL 8.4 installation, open the MySQL client with `mysql --user=root --password`. Create a dedicated database and local application account. Store the generated MySQL password privately.

```sql
CREATE DATABASE jsrec_form CHARACTER SET utf8mb4;
CREATE USER 'jsrec_form'@'127.0.0.1' IDENTIFIED BY RANDOM PASSWORD;
GRANT ALL PRIVILEGES ON jsrec_form.* TO 'jsrec_form'@'127.0.0.1';
```

Run these commands from the JSREC-FORM checkout for a loopback-only review. Use an authorized database identity with migration privileges.

```powershell
git switch development/jsrec-form-v1
git pull --ff-only
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:JSREC_ENV = "development"
$env:MYSQL_HOST = "127.0.0.1"
$env:MYSQL_PORT = "3306"
$env:MYSQL_DATABASE = Read-Host "MySQL database"
$env:MYSQL_USER = Read-Host "MySQL user"
$mysqlPassword = Read-Host "MySQL password" -AsSecureString
$env:MYSQL_PASSWORD = [System.Net.NetworkCredential]::new("", $mysqlPassword).Password
Remove-Variable mysqlPassword
$env:SECRET_KEY = .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
.\.venv\Scripts\python.exe -m flask --app jsrec_form db upgrade
.\.venv\Scripts\python.exe -m flask --app jsrec_form db check
$adminId = Read-Host "Initial administrator identifier"
$adminName = Read-Host "Administrator display name"
.\.venv\Scripts\python.exe -m flask --app jsrec_form accounts create-admin $adminId $adminName
.\.venv\Scripts\python.exe -m flask --app jsrec_form accounts set-active $adminId active
.\.venv\Scripts\python.exe -m flask --app jsrec_form run --host 127.0.0.1
```

Open `http://127.0.0.1:5000/`. Use `py -3.11` if needed. The bundled `tzdata` supplies `Asia/Kolkata`. For consistent sessions across restarts, retain the same secret in an untracked `.env` or supply it through the institutional secret store. The default website runs with MySQL, and synthetic demo tooling is confined to the opt-in test environment.

Sign in through **Authorized Admin Login**. Create the departments, year, semester, year levels, sections and classes. Configure faculty, class advisors, mentor groups and department HODs. Import and confirm the verified roster, then privately deliver single-use student invitations. Use an isolated database and synthetic identities for demonstration.

## Academic setup and roster import

Run the institutional CLI with the same database configuration as the website. Substitute verified institutional values for uppercase placeholders. Use `academic list KIND` to find IDs after each step. Dates use ISO format with an exclusive end date. Start with departments, periods and staff, then set up classes and assignments.

The administrator's semester form shows the dates saved for the selected academic year. A semester starts within that window and can end on the academic year's exclusive end date. Semester dates cannot overlap another semester in the same year.

```text
flask --app jsrec_form academic add department CODE "Department name"
flask --app jsrec_form academic add year "Academic year" START_DATE END_DATE
flask --app jsrec_form academic add semester YEAR_ID "Semester name" START_DATE END_DATE
flask --app jsrec_form academic add level "Year level"
flask --app jsrec_form academic add section "Section"
flask --app jsrec_form academic add class YEAR_ID DEPARTMENT_ID LEVEL_ID SECTION_ID "Class name"
flask --app jsrec_form academic add staff STAFF_CODE "Full name"
flask --app jsrec_form academic add hod DEPARTMENT_ID FACULTY_ID
flask --app jsrec_form academic add advisor CLASS_ID FACULTY_ID START_DATE
flask --app jsrec_form academic add group YEAR_ID FACULTY_ID "Mentor group"
```

On Windows, replace `flask` with `.\.venv\Scripts\python.exe -m flask`. Reviewer IDs in setup are internal faculty IDs. Use staff codes in the `accounts` commands. A provisioned mentor can also manage group membership in the faculty portal.

Prepare a private UTF-8 CSV with the header `registration_number,name,college_email,class_id,starts_on,mentor_group_id`. Omit the final column or leave it blank for students without a mentor group. Verify every roster entry and college email against the institutional source. Run `flask --app jsrec_form academic import-roster PATH` for a dry run. After reviewing the register numbers, class IDs, dates and group IDs, rerun with `--apply` and confirm. Validation rejects duplicate identities, mismatched profiles and conflicting enrollments. The import commits as one transaction and creates semester sheets for applicable periods. Adding a later semester creates eligible sheets for existing enrollments.

## Student registration

Issue an invitation with `flask --app jsrec_form accounts invite-student REGISTER_NUMBER` after reviewing the student's current enrollment and roster contact. Deliver the printed code privately to that verified college email. The code expires in 24 hours, and issuing a replacement invalidates the previous code. The student opens **First-Time Account Activation** and verifies the code and college email. The site then shows the verified name, register number and enrollment before the student sets a password. Successful verification activates the student account without touching assignments. Migration 0012 retains registration contacts and blocks downgrade when these records exist.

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

Class folder and mentor group creation and new assignments use the current academic year. Class transfers use the existing institutional maintenance process. The student can submit Leave and OD entries on the active semester sheet when a mentor and class advisor are assigned. `JSREC_SEMESTER_ALLOWANCE` defaults to six combined entries per semester. Each application uses one entry regardless of duration. Requests start at Pending Mentor Approval. Use the mentor, class advisor, and HOD inboxes to review them in order. Students can follow each decision and its remarks in the application timeline.

Approvals stay with the reviewers recorded for the application. CP-004 applications keep their saved mentor and advisor. Migration 0004 recovers their class when enrollment history identifies it unambiguously. If an application reaches HOD review without a saved HOD, the currently configured HOD for the saved class's department must confirm the assignment in **Resolve unassigned reviews** and enter a reason. Applications without a known class or a configured HOD remain blocked. Migration 0009 preserves the assignment and reason in append-only history and blocks downgrade once a resolution exists. Decision times are stored in UTC and shown in IST. Migration 0004 requires permission to create database triggers, and downgrade is blocked after any approval decision is recorded.

## Administrator portal

Run `flask --app jsrec_form accounts create-admin ADMIN_ID "Administrator name"` from the authorized operator console. Enter a new password when prompted, then run `flask --app jsrec_form accounts set-active ADMIN_ID active`. Omit `--scope` for a full institutional administrator, or repeat `--scope` to grant only the necessary permissions from `academic`, `accounts`, `invitations`, `settings` and `audit`. Use **Authorized Admin Login** at `/admin/login`. Initial provisioning and changes to administrator access stay with the operator console.

Open **Institution folders** to navigate departments, shared academic years and semesters, years of study, and class rosters. Create classes, add students with verified college emails, preview CSV imports, and assign reviewers from the relevant folder. Completed academic periods can be archived and restored with their history. Academic tools provide institution-wide catalog and assignment views. Private CSV drafts expire after 15 minutes and are scoped to the issuing administrator.

After running `flask --app jsrec_form db upgrade`, choose **Initialize standard departments** in Institution folders or run `flask --app jsrec_form academic initialize-departments`. The operation adds only missing CSE, AIDS, IT, ECE, EEE, FT, CIVIL, and MECH codes. If an existing department uses another code, open its **Folder settings → Reconcile department code**. Confirm the equivalence with the institution first. Reconciliation retains the original department ID and archives an unused standard-code placeholder if one exists. Linked standard-code records require individual institutional review before reconciliation.

Provision inactive staff accounts, verify their roles, and activate them through Account Management. Faculty and HODs confirm their authorized department on first sign-in. Staff who lack a department can request one. Review the request through **Department and permissions** before granting access. Administrative changes revoke prior sessions and require the staff member to reconfirm. Authorized mentors can confirm a new assignment from an exact eligible register-number lookup in **My Mentees**. Class-advisor access follows assignments in **My Class**.

Re-enter the administrator password to change account status or system settings. Deactivation revokes existing sessions. A cleared setting restores its environment default. Type-specific allowances configured in the environment remain in effect. Revision 0018 stores staff confirmations and academic folder archives. Its downgrade guard preserves recorded confirmations and archives.

Use the Assignments and HOD Management pages to preview transfers, promotions and reviewer changes before confirming. Current requests retain their saved reviewers. If an administrator explicitly resolves a pending review, the portal shows the current authorized replacement and records the previous assignment and reason. Requests with a fine at that stage stay with the reviewer who assigned it. Pausing a period closes it to new requests while preserving its records. Migration 0014 adds department archives and private roster review drafts.

## Invitations and account recovery

In Registration Invitations, confirm your identity before issuing codes for one student, selected verified students or a whole class. Copy the displayed codes privately and deliver each to its verified college email. Pending codes must be revoked before reissuing them in the portal. No email is sent by the application.

Verify the account owner through the college’s authorized process before issuing a **recovery code** in Account Management. Administrators obtain codes from an authorized operator using `flask --app jsrec_form accounts issue-recovery ADMIN_ID`. The owner opens **Account assistance** from their sign-in screen. Each code expires after 30 minutes and is consumed on use. A successful recovery, password change or deactivation invalidates previous sessions as applicable. Optional phone numbers in Profile are contact details only. Migration 0015 stores invitation revocations, hashed recovery tokens and optional phone numbers.

**Remember my User ID** saves the opted-in identifier for the selected portal on that browser. The returning account card requires the account password. Use **Switch account** or **Forget this account** on shared devices.

## Manual fines and payment verification

The assigned mentor and class advisor can each record one fine during their own review stage. The optional `JSREC_FINE_MAX_AMOUNT` sets a positive INR ceiling with two decimal places. Its default is the storage limit.

Students can record offline payments on the dashboard. Cash and other offline references are optional, and bank transfers require a reference. The faculty member who assigned the fine verifies the declaration or rejects it with a reason. Students may submit corrected evidence after rejection. An unverified fine blocks approval at that stage. Verification clears the hold and leaves the application awaiting a separate faculty decision.

Migration 0005 creates the fine and payment history tables, requires permission to create triggers, and blocks downgrade once fines exist. The supplied college header artwork remains in `jsrec_form/static/images/`. Replace the portal placeholders at `college-logo.svg`, `campus.svg`, `login-background.svg`, and `dashboard-welcome.svg` in that directory. The non-public template at `references/official-semester-template.pdf` preserves both supplied pages with identifying author metadata removed.

## Electronic signature images

In **Signature Settings**, authorized faculty and HODs can upload or replace a PNG, JPEG, or WebP image. The upload limit is 1 MiB with normalized dimensions up to 2000 × 1000 pixels. The application stores normalized PNG versions in the private, Git-ignored `instance/signatures/` directory. Back up this directory alongside the database to preserve signed records.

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

Assignment dates use the college calendar in `Asia/Kolkata`, with an inclusive start and an exclusive end. A null end represents an open assignment. Same-day mentor removals preserve a zero-day history entry and allow immediate reassignment. Revision 0001 cannot represent that history, so the downgrade stops if such records exist. To transfer a student or replace an advisor, set the old assignment's end, flush it, then insert the replacement in the same transaction. Later workflows must validate that effective dates are within the academic year and that any backdated periods do not overlap.

Revisions 0001 and 0003 block downgrades that would delete academic records or applications. Revisions 0002, 0004–0007, and 0009–0011 also stop when dropping their data would lose assignment history, decisions, fines, signature versions, semester numbers, or audit records. Revision 0016 blocks downgrades when notification history exists. Revision 0017 adds an audit index. Use a tested backup and forward migration to recover a populated database.

## Dashboard refresh and dependency review

Dashboard activity and inbox pages refresh while visible and pause while a form is being edited. Configure the interval through `JSREC_POLL_SECONDS` (5–300 seconds, default 30) or System Settings. Set it to 0 to disable polling.

All four portals include an account-specific notification inbox with read and unread views. Migration 0016 adds notices for new reviews, decisions, fines, payments, PDF access changes and account updates. The inbox links to existing authorized pages. Notices are delivered inside the application.

The CP-017 dependency audit identified one open advisory, CVE-2026-137940 in Pillow 13.0.0, with no published fix. Signature normalization accepts bounded PNG, JPEG, and WebP files. Normalization and PDF compositing do not call ImageMath, the API covered by the advisory. Recheck the installed dependencies when preparing a release. [Pillow advisory](https://osv.dev/vulnerability/GHSA-rr9w-vmjp-9cg9)

## Audit and recovery

Administrators with **Audit Logs** access can search institutional changes or account and authentication activity. Search by event, subject, account identifier or role. Results show up to 30 entries per page ordered by time, with the latest first. Authentication entries omit network digests and credential material.

Back up MySQL before copying private signature files so all signatures referenced by the database snapshot can be included. Avoid schema changes during the snapshot. Use a dedicated database backup identity and TLS with certificate verification. Keep the backup on an encrypted volume accessible only to authorized operators. Back up the secret-store configuration, credentials, and encryption recovery keys through the institution’s secure secret-store process. They are excluded from the commands below.

Run these commands from the checkout in Bash with MySQL 8.4 client tools. Set `BACKUP_VOLUME` to the mounted encrypted backup directory, `MYSQL_CA` to the authorized MySQL CA file, and `SIGNATURE_ROOT` to the private signature directory. These steps copy the policy overrides in MySQL, selected non-secret runtime settings, and the source revision.

```bash
umask 077
mysql_config_editor set --login-path=jsrec-backup --host=mysql.institution.example --user=jsrec_backup --password
read -r -p 'Source MySQL database: ' source_database
backup_dir="$(mktemp -d "$BACKUP_VOLUME/jsrec-$(date -u +%Y%m%d)-XXXXXX")"
mysqldump --login-path=jsrec-backup --ssl-mode=VERIFY_IDENTITY --ssl-ca="$MYSQL_CA" \
  --single-transaction --triggers --no-tablespaces --set-gtid-purged=OFF \
  --skip-add-drop-table --result-file="$backup_dir/database.sql" "$source_database" || exit 1
tar -C "$SIGNATURE_ROOT" -cf "$backup_dir/signatures.tar" . || exit 1
git rev-parse HEAD > "$backup_dir/revision.txt"
for key in JSREC_ENV JSREC_SEMESTER_ALLOWANCE JSREC_LEAVE_ALLOWANCE JSREC_OD_ALLOWANCE JSREC_FINE_MAX_AMOUNT JSREC_POLL_SECONDS JSREC_AUTH_SESSION_MINUTES JSREC_AUTH_NETWORK_ATTEMPTS JSREC_TRUSTED_PROXY_HOPS; do
  if [[ -v $key ]]; then printf '%s=%q\n' "$key" "${!key}"; fi
done > "$backup_dir/runtime-policy.txt"
(cd "$backup_dir" && sha256sum database.sql signatures.tar revision.txt runtime-policy.txt > SHA256SUMS)
```

Restore only into a new database on the approved isolated restore server. Set `RESTORE_VOLUME` to an encrypted location and `RESTORE_MYSQL_CA` to that server’s CA. Use a restore operator authorized to recreate the saved triggers with their stored definer. Verify the archive manifest and use the source revision and a fresh application secret in the isolated instance.

```bash
umask 077
(cd "$backup_dir" && sha256sum --check SHA256SUMS) || exit 1
mysql_config_editor set --login-path=jsrec-restore --host=mysql-restore.institution.example --user=jsrec_restore --password
restore_mysql=(mysql --login-path=jsrec-restore --ssl-mode=VERIFY_IDENTITY --ssl-ca="$RESTORE_MYSQL_CA")
restore_database="jsrec_restore_$(date -u +%Y%m%d%H%M%S)_$RANDOM"
"${restore_mysql[@]}" --execute="CREATE DATABASE $restore_database CHARACTER SET utf8mb4" || exit 1
"${restore_mysql[@]}" --database="$restore_database" < "$backup_dir/database.sql" || exit 1
restore_signatures="$(mktemp -d "$RESTORE_VOLUME/jsrec-signatures-XXXXXX")"
tar --no-same-owner --no-same-permissions -xf "$backup_dir/signatures.tar" -C "$restore_signatures" || exit 1
export MYSQL_DATABASE="$restore_database"
```

Configure the isolated app’s MySQL host, user and password from the restore environment. Keep it on an isolated network. Run `python -m flask --app jsrec_form db current` and `python -m flask --app jsrec_form db check`, compare row counts and trigger definitions with the backup, and verify the private images using the stored hashes. This check uses the application's signature reader.

```bash
export JSREC_RESTORE_SIGNATURES="$restore_signatures"
python - <<'PY'
import os
from sqlalchemy import select
from jsrec_form import create_app
from jsrec_form.extensions import db
from jsrec_form.models import SignatureVersion
from jsrec_form.signatures import read_signature

app = create_app()
app.config["SIGNATURE_DIRECTORY"] = os.environ["JSREC_RESTORE_SIGNATURES"]
with app.app_context():
    versions = db.session.scalars(select(SignatureVersion)).all()
    for version in versions:
        read_signature(version)
    print(f"Verified {len(versions)} private signature images")
PY
```

Review access changes made since the snapshot before authorizing any recovery cutover. Use a fresh signing secret and invalidate restored sessions, unused recovery codes, and pending invitations before returning a recovered instance to service. Preserve the original database and backup until the restore is accepted.

## Production configuration

- Supply `JSREC_ENV=production`, a stable private `SECRET_KEY` of at least 32 characters, and `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_DATABASE`, `MYSQL_USER`, and `MYSQL_PASSWORD` through the service environment. When using the Flask CLI for local operations, the CLI can also read an untracked `.env`. Keep credentials in the institutional secret store.
- Use MySQL 8.4 with utf8mb4. When MySQL runs on another host, use an account requiring TLS and set `MYSQL_SSL_CA` to its trusted CA file. The app verifies the MySQL hostname. Use a separate restricted application account with `SELECT`, `INSERT`, `UPDATE`, and `DELETE` privileges on the application database. Use an authorized migration account for DDL and triggers.
- Set `JSREC_SIGNATURE_DIRECTORY` to an absolute directory on persistent storage writable only by the service account and authorized operators. Keep the directory outside the public web root. Protect SQL and signature backups and verify restores before relying on them.
- Run `python -m flask --app jsrec_form db upgrade` and `python -m flask --app jsrec_form db check` with migration credentials. Provision the first administrator from the operator CLI. Confirm institutional policies, identities, reviewer assignments, and access permissions before opening the portals.
- Terminate HTTPS on a controlled reverse proxy. Pass one clean `X-Forwarded-For` and `X-Forwarded-Proto` value from that proxy and keep the app port on loopback. Production sessions use Secure, HttpOnly, SameSite=Lax cookies. The session lifetime defaults to 480 minutes and can be set with `JSREC_AUTH_SESSION_MINUTES`.

For a single reverse proxy on the same host, use the following Waitress command with `JSREC_TRUSTED_PROXY_HOPS=0` so Waitress handles proxy headers. Set the proxy’s request body limit to 2 MiB. On Windows use `.\.venv\Scripts\waitress-serve.exe` from the configured environment.

```sh
waitress-serve --listen=127.0.0.1:8080 --trusted-proxy=127.0.0.1 --trusted-proxy-count=1 --trusted-proxy-headers="x-forwarded-for x-forwarded-proto" --max-request-body-size=2097152 --call jsrec_form:create_app
```

## Integration performance

The CP-018 benchmark used synthetic MySQL 8.4 data on a shared Linux development machine. It assigned 100 students per class and group and added one pending application per ten students. The Flask test client measured request handling and database time. Each figure is a median after a warm-up, using five requests per route and three trials per CSV review. Other verification jobs shared the machine.

| Operation | 100 students | 1,000 students | 5,000 students |
| --- | ---: | ---: | ---: |
| Admin dashboard | 120 ms | 187 ms | 239 ms |
| Admin roster, page 2 | 135 ms | 225 ms | 235 ms |
| Faculty dashboard | 104 ms | 530 ms | 581 ms |
| HOD dashboard | 96 ms | 691 ms | 178 ms |
| Faculty semester record directory | 181 ms | 42 ms | 253 ms |
| HOD student directory | 114 ms | 179 ms | 118 ms |
| Notification count refresh | 35 ms | 8 ms | 6 ms |
| Two-page semester PDF preview | 219 ms | 444 ms | 435 ms |
| Four dashboard requests issued together | 684 ms | 1.88 s | 1.43 s |
| Review a CSV with 100 new students | 26.90 s | 24.31 s | 22.39 s |

Staff directories load 30 students at a time. At 5,000 students, the HOD directory went from 5,010 SQL statements to 10 and the faculty dashboard went from 118 to 15. The faculty directory used five statements per page at every tested size. MySQL selected the class enrollment and notification inbox indexes for the corresponding lookups. The CSV review exercised row-level validation and rolled back the staged writes. The browser separately confirmed a 33-student import.

CP-018 verification covered 109 SQLite tests, the 108-test MySQL 8.4.13 suite, and two focused MySQL checks after the IST date change. Ten Python 3.11 compatibility checks passed. Windows x64 wheels resolved for Python 3.11 and 3.12. The browser exercised all four portals over HTTPS at 1920 × 1080, 1440 × 900, 768 × 1024, and 390 × 844. The isolated MySQL restore verified the signed semester PDF, seven private signature files, schema revision 0017, and saved triggers.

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
| CP-012 | Institutional registration, academic setup, and live MySQL workspaces | Implemented |
| CP-013 | Institutional admin portal and scoped administrative access | Implemented |
| CP-014 | Browser-based academic setup, roster imports, and assignment history | Implemented |
| CP-015 | Verified signup, invitation management, and assisted account recovery | Implemented |
| CP-016 | Four-portal frontend refinement, live updates, and private notifications | Implemented |
| CP-017 | Searchable audit, security regression checks, and backup recovery | Implemented |
| CP-018 | Final institutional integration, performance verification, and production configuration | Implemented |
| CP-019 | Institutional folder explorer, department confirmation, and four-portal redesign | Implemented |
| CP-020 | Shared portal forms, navigation, tables, and semester date feedback | Implemented |
| CP-020.1 | V2 architecture, contracts, parity inventory, and synthetic restore | Verified |
| CP-020.2 | Express API foundation, V1 account compatibility, transactional approvals and payments | Verified |
| CP-020.3 | React Bento design system, four login pages, account activation, profiles and responsive navigation | Verified |
| CP-020.4 | Administrator explorer, idempotent CSE setup, roster drafts, accounts, invitations, and assignment history | Focused checks passed |
| CP-020.5 | Student dashboard, single-date forms, separate allowances, payments, and shared semester records | Focused checks passed |
| CP-020.6 | Faculty and HOD workspaces, exact-register mentorship, sequential reviews, advisor fines, and signature settings | Focused checks passed |
| CP-020.7 | Original PDF template, English/Tamil shaping, advisor download permissions, and signed record exports | Focused checks passed |
| CP-020.8 | Restored-MySQL integration, authorization, browser and PDF verification, and performance | Verified |
| CP-020.9 | Operator provisioning, clean install, same-origin startup, and Windows instructions | Verified on Linux |
| CP-023 | TiDB schema, secure connection, and MySQL restore tooling | Local verification, Cloud acceptance pending |

The PDF renderer uses the supplied college semester template. See [AGENTS.md](AGENTS.md) for permanent requirements and development rules.
