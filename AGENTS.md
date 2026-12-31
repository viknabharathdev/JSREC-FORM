# JSREC-FORM project instructions

JSREC-FORM is the Jai Shriram Engineering College Leave and On-Duty (OD) semester record system. The repository is `viknabharathdev/JSREC-FORM`. V2 development uses `development/jsrec-form-v2` based on the verified CP-020 commit on `development/jsrec-form-v1`. Preserve V1 for rollback and keep main untouched.

## Development rules

- Read this file and the checkpoint status in README.md before making changes. Work only on the checkpoint the user authorized.
- Use React 19, Vite, Tailwind CSS 4, JavaScript JSX and ES modules, React Router, Lucide React, Motion, Inter Variable, Node.js 24 LTS, Express 5, mysql2/promise, Zod, Helmet, and npm workspaces for V2. Serve the production frontend and API from one Express origin. Use V1 Flask and its regression suite as the parity reference during the port. Keep the V1 database, IDs, constraints, triggers, and historical files compatible. Verify forward-only changes on a restored synthetic MySQL 8.4 schema. Avoid concurrent V1 and V2 writers on a live database.
- Preserve existing repository work. Inspect relevant files, reuse templates, functions, and services, and avoid unnecessary abstractions or regeneration. Keep tool output and explanations concise.
- CP-023 supports TiDB 8.5+ with verified TLS, pessimistic write transactions, enforced CHECK and foreign key constraints, and a separate restricted runtime identity. Import only an isolated MySQL V2 restore into an empty TiDB schema. Keep MySQL 8.4 and its triggers intact for V1 rollback. Report local TiDB and actual TiDB Cloud verification separately.
- Maintain AGENTS.md and README.md as the only permanent guidance and checkpoint documentation. Add necessary source, tests, dependencies, and migrations. Avoid extra reports, screenshots, demos, assets, and temporary documents in the repository.
- Never commit `.env`, real signatures, student records, credentials, or private documents. Use synthetic data and demo identities only in isolated tests.
- Keep database and private signature backups in encrypted, operator-controlled storage. Test recovery in an isolated database. Preserve authorization and audit history during migration or recovery.
- Perform development only. Do not deploy. Run relevant tests and resolve failures before claiming completion. Record the checkpoint in README.md and commit the completed work. Push the development branch when authorized and permitted.

## Semester records and student workflow

- Maintain one continuously updated sheet per student per semester. Each Leave or OD application has its own row with application details, three faculty signature representations, and their approval dates. Use one final semester PDF.
- Provide a student dashboard with Leave and OD application popups, auto-populated student details, from and to dates, reason or description, mentor and class advisor informed indicators, application and fine statuses, and semester sheet preview. OD has one description field. Keep application fields minimal.
- V2 permits six Leave and six On-Duty applications per student per semester. Each request has one application date and one description. Lock the semester sheet while checking usage and duplicates. Preserve stored V1 date ranges and records.
- Use `references/official-semester-template.pdf` for CP-008. Keep one document with the original two pages, Leave Details and On-Duty Details, and six rows on each. Preserve the college header and crest, department and academic year, register number, student name, year/section/semester, serial number, dates, reason or description, and three reviewer signature columns. Place actual authorized electronic signatures and approval dates in the corresponding cells. The six rows per type do not establish the allowance policy. The reference belongs outside the public static directory.
- Preserve source PDF vector artwork and table geometry. Generate from one consistent record snapshot with historical signatures and IST approval dates. Use numbered continuation pages and explicitly referenced appendices when the original layout cannot fit all content. Mark every development PDF preview non-final.
- Disable student PDF downloads by default. Enforce ownership and permission in the server API. Class advisors alone can enable or disable downloads for individuals or their entire assigned class. Mentors and HODs cannot grant downloads. Students download their own sheet, print it, and submit it physically to the advisor. Add bulk advisor export only if requested later.

## Roles, assignments, and approvals

- Keep demo identity and seed mechanisms test-only. Bind institutional accounts to verified profiles. Student self-service registration requires a single-use invitation issued by an authorized operator for a verified roster contact. Require the student to select the department, year of study, and section authorized by the verified enrollment. Activation uses that existing class placement and cannot change reviewer assignments. Provision faculty and HODs through the authorized Admin Portal or institutional CLI. Resolve identities, grants, and ownership server-side.

- Account types are Student, Faculty, HOD, and Administrator. Provision administrators only through the operator CLI and scope their permissions. Require fresh password confirmation for sensitive administrative actions. Administrator accounts cannot enter reviewer or student workspaces. Faculty may serve as mentor, class advisor, or both.
- Expose institutional and authentication audit events only to administrators with Audit Logs access. Exclude passwords, invitation and recovery codes, session tokens, and signature image contents from logs.
- Enforce Student → Mentor → Class Advisor → HOD in sequence. Mentor approval sends the request to the advisor. Advisor approval sends it to the HOD, who makes the final decision. Require a reason for every rejection, preserve the entire decision history, and prevent skipped stages or duplicate actions.
- Class and mentee group sizes vary without fixed counts, mandatory sizes, or hardcoded capacity limits. HODs see records within their assigned department.

## Advisor and mentor workspaces

- Configure departments, academic years, student year levels, sections, and classes as data. CSE, IT, ECE, EEE, MECH, and CIVIL are supported examples, and additional departments must work through the same configuration.
- Organize advisor folders as Academic Year → Department → Year → Section → Student → Semester. Use virtual, database-backed folders and an original interface inspired by Google Drive.
- Authorized advisors must eventually be able to create, rename, and archive class folders, add students individually, import students by CSV, enroll existing students, search students, manage semester sheets, and control student PDF download permissions for their assigned classes.
- Mentors must eventually be able to create groups, search and select existing students across departments and sections in the applicable academic year, add or remove authorized mentee assignments, and view individual semester records.
- Keep one central student profile with a stable ID. Track class enrollments, advisor assignments, and mentor assignments separately with effective periods. Close an old assignment and create its replacement in one transaction to preserve history. Keep a class folder's academic coordinates and a mentor group's owning mentor and academic year stable while they have history.
- Prevent duplicate enrollments and conflicting active assignments. Advisors and mentors access the same semester sheet through authorized relationships. Preserve a sheet across class or mentor transfers, and reuse the same student, application, and PDF records in each workspace.
- Use synthetic test data with varying class and group sizes. CP-002 supplies models, migrations, and tests. Workspace UI, search, CSV import, and role-based workflows belong to later checkpoints.

## Fines and signatures

- Ordinary rejection is terminal. Only the assigned class advisor may assign a new fine for an uninformed application. Preserve historical mentor fines and evidence. The saved class advisor may verify those historical payments so existing holds can be resolved. Verification stays separate from approval. Preserve rejected declarations and accept corrected submissions as new records. Verification clears the hold, and the reviewer then makes a separate approval or rejection decision.
- Make fine amounts configurable. Use synthetic random amounts only for testing. Use manual payment verification without a gateway.
- On authorized Approve & Sign, record the approval, attach the approving faculty member's stored signature representation to the proper role on the row, and capture the actual approval timestamp. Display approval dates in Indian Standard Time. Preserve the signature version and timestamp permanently, including when regenerating a PDF.
- Use only synthetic signature images until production authentication and faculty enrollment are available. Store normalized, immutable signature images in private MySQL BLOB rows and serve them only through authorized routes. Import V1 files with version and digest verification, and retain them for rollback. Approve & Sign records the current confirmed image version with the decision. Preserve legacy unsigned decisions and display the saved time in IST. These representations carry no certificate-based or legal verification.

## Interface

Use a shared institutional header with the exact college name and management system title on every portal. Keep the replaceable logo, campus, login background, and dashboard artwork local. Preserve the original college banner files and the official printed PDF template.

Organize administration around virtual Department → Academic Year → Semester → Year of Study → Class folders. Reuse the institution-wide calendar and retain stable record identities when renaming, reconciling, or archiving folders. Staff confirm an authorized department on first sign-in. Only an authorized administrator can grant or change that assignment.

Use the MNC Career Navigator design tokens and Bento component patterns as the reference for responsive V2 layouts. Keep the JSREC institutional identity, accessible light and dark themes, consistent sidebar navigation, reusable controls, and clear feedback. Retain the V1 Jinja2 and Bootstrap reference through parity verification.

Reuse the shared form, feedback, table, and navigation styles across portals. Place validation messages by the affected controls and keep server-side validation authoritative. In semester forms, show the selected academic year's actual dates and use the folder's academic year when launched from the explorer. Treat period ends as exclusive and allow a semester to end at its academic year's exclusive boundary.

Use focused API, database migration, and build checks during development. Perform browser, visual, load, and comprehensive regression testing after implementation.

Scope in-app notifications to their recipient accounts and record them with the relevant transaction. Authorize linked records independently. Pause live refreshes while tabs are hidden or forms are being edited.

Use First-Time Account Activation with a verified roster and single-use invitation. Remember only an identifier for the selected portal after explicit opt-in. Keep mentor lookup tied to an exact register number and eligibility checks on the server.
