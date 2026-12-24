# JSREC-FORM

Leave and On-Duty semester records for Jai Shriram Engineering College.

## Local development

Run these commands from the repository root with Python 3.12.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m flask --app jsrec_form run
```

Open the home page at `http://127.0.0.1:5000/`. An HTTP GET to `/health` returns `{"status":"ok"}` when Flask can serve requests. Both routes work without a running database. The home template loads Bootstrap 5 CSS from jsDelivr.

For local overrides, copy `.env.example` to `.env`. The Flask CLI loads it automatically. Set `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_DATABASE`, `MYSQL_USER`, and `MYSQL_PASSWORD` when a development MySQL database becomes necessary. Keep local credentials in your untracked `.env`. Set a private random `SECRET_KEY` before adding Flask sessions or other signed state. SQLAlchemy constructs the MySQL connection lazily. Flask-Migrate is registered and schema migrations start in CP-002.

```sh
python -m pytest -q
```

The tests exercise the factory, both routes, Jinja inheritance, and extension registration. The testing configuration uses SQLite in memory. A separate test checks that the development configuration builds the MySQL URL and serves the health endpoint without connecting to MySQL.

## Checkpoint status

| Checkpoint | Scope | Status |
| --- | --- | --- |
| CP-001 | Flask project foundation | Implemented |
| CP-002 | MySQL database architecture and models | Pending |
| CP-003 | Student, Faculty, and HOD dashboards | Pending |
| CP-004 | Leave and OD application popups | Pending |
| CP-005 | Faculty assignments and sequential approvals | Pending |
| CP-006 | Fines and payment verification | Pending |
| CP-007 | Electronic signatures and immutable approval dates | Pending |
| CP-008 | Semester sheet automation and PDF generation | Pending |
| CP-009 | Advisor-controlled student PDF downloads | Pending |
| CP-010 | Authentication and role-based authorization | Pending |
| CP-011 | Integration testing, security hardening, and final development verification | Pending |

The final PDF layout depends on the original college semester sheet. See [AGENTS.md](AGENTS.md) for permanent requirements and development rules.
