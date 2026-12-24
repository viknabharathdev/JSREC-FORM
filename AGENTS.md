# JSREC-FORM project instructions

JSREC-FORM is the Jai Shriram Engineering College Leave and On-Duty (OD) semester record system. The repository is `viknabharathdev/JSREC-FORM`. Use `main` as the base and `development/jsrec-form-v1` as the development branch.

## Development rules

- Read this file and the checkpoint status in README.md before making changes. Work only on the checkpoint the user authorized.
- Use Python 3.12, Flask, Jinja2, HTML5, CSS3, Bootstrap 5, minimal vanilla JavaScript, MySQL, Flask-SQLAlchemy, Flask-Migrate, ReportLab, and Pytest. Keep one full-stack Flask application. Do not use React, Node.js, npm, separate frontend servers, external AI APIs, or microservices.
- Preserve existing repository work. Inspect relevant files, reuse templates, functions, and services, and avoid unnecessary abstractions or regeneration. Keep tool output and explanations concise.
- Maintain AGENTS.md and README.md as the only permanent guidance and checkpoint documentation. Add necessary source, tests, dependencies, and migrations. Avoid extra reports, screenshots, demos, assets, and temporary documents in the repository.
- Never commit `.env`, real signatures, student records, credentials, or private documents. Use synthetic data and isolated development-only demo identities until authentication is available.
- Perform development only. Do not deploy. Run relevant tests and resolve failures before claiming completion. Record the checkpoint in README.md and commit the completed work. Push the development branch when authorized and permitted.

## Semester records and student workflow

- Maintain one continuously updated sheet per student per semester. Each Leave or OD application has its own row with application details, three faculty signature representations, and their approval dates. Use one final semester PDF.
- Provide a student dashboard with Leave and OD application popups, auto-populated student details, from and to dates, reason or description, mentor and class advisor informed indicators, application and fine statuses, and semester sheet preview. OD has one description field. Keep application fields minimal.
- Make the allowance configurable and default to six entries until the original semester template and college policy are confirmed.
- Use the original college PDF, when supplied, for final wording, layout, field positions, rows, and signature placements. Defer final layout until the original arrives. Populate approved application details and signatures in the corresponding rows. Show pending and rejected records accurately and include only signatures from actual authorized approvals.
- Disable student PDF downloads by default. Enforce ownership and permission in Flask. Class advisors alone can enable or disable downloads for individuals or their entire assigned class. Mentors and HODs cannot grant downloads. Students download their own sheet, print it, and submit it physically to the advisor. Add bulk advisor export only if requested later.

## Roles, assignments, and approvals

- Account types are Student, Faculty, and HOD. Faculty may serve as mentor, class advisor, or both.
- Enforce Student → Mentor → Class Advisor → HOD in sequence. Mentor approval sends the request to the advisor. Advisor approval sends it to the HOD, who makes the final decision. Require a reason for every rejection, preserve the entire decision history, and prevent skipped stages or duplicate actions.
- Class advisors manage their assigned class of approximately 47 students. Mentors manage approximately 14 individually assigned students across departments and sections in the same academic year. HODs see records within their assigned department.
- Organize virtual folders as Academic Year → Department → Year → Section → Student → Semester. Limit each view to the appropriate assignments and reuse the same student records, applications, and PDFs across views.

## Fines and signatures

- Mentors and class advisors can independently reject requests and assign applicable authorized fines. After rejection with a recorded reason, the reviewing faculty member assigns the fine, the student records payment details, and faculty manually verifies payment. Faculty then reconsiders and explicitly approves when appropriate. Payment never approves a request automatically.
- Make fine amounts configurable. Use synthetic random amounts only for testing. Use manual payment verification without a gateway.
- On authorized Approve & Sign, record the approval, attach the approving faculty member's stored signature representation to the proper role on the row, and capture the actual approval timestamp. Display approval dates in Indian Standard Time. Preserve the signature version and timestamp permanently, including when regenerating a PDF.
- Keep signatures private. Use placeholders until secure authentication is available. Attach a signature only when its approval is recorded.

## Interface

Use responsive Jinja2 and Bootstrap 5 with a clean Bento-style academic dashboard, consistent sidebar navigation, reusable components, accessible contrast and controls, straightforward approval and rejection actions, and status badges. Keep JavaScript and visual clutter minimal. Omit unnecessary landing pages, decorative animations, and filler content.
