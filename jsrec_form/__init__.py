from datetime import timedelta
from pathlib import Path
from secrets import token_urlsafe

from flask import Flask, render_template, request
from sqlalchemy import event
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import generate_password_hash

from . import models  # noqa: F401  (register model metadata for Flask-Migrate)
from .account_cli import accounts
from .admin import SECTIONS, admin
from . import admin_academics, admin_explorer, admin_lifecycle  # noqa: F401 (register administrative routes)
from .institutional import policy
from .academic_cli import academic
from .config import load_config
from .demo import init_demo
from .extensions import db, migrate
from .notifications import unread_count
from .routes import pages
from .workspaces import account_phone, workspace


def _enable_sqlite_foreign_keys(connection, _record):
    connection.execute("PRAGMA foreign_keys=ON")


def create_app():
    app = Flask(__name__)
    app.config.update(load_config())
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024
    if location := app.config.get("SIGNATURE_DIRECTORY"):
        private_directory = Path(location).expanduser()
        if not private_directory.is_absolute():
            raise ValueError("JSREC_SIGNATURE_DIRECTORY must be an absolute private directory.")
        private_directory = private_directory.resolve()
        static_directory = Path(app.static_folder).resolve()
        if private_directory.is_relative_to(static_directory) or static_directory.is_relative_to(private_directory):
            raise ValueError("The signature directory must be separate from public static files.")
        app.config["SIGNATURE_DIRECTORY"] = private_directory

    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    if app.config["DEMO_ENABLED"]:
        app.secret_key = app.secret_key or token_urlsafe(32)
    if app.config["AUTH_ENABLED"]:
        app.config["AUTH_DUMMY_HASH"] = generate_password_hash(token_urlsafe(32))
        app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=app.config["AUTH_SESSION_MINUTES"])
        app.config["SESSION_REFRESH_EACH_REQUEST"] = False
    if app.config["ENVIRONMENT"] == "production":
        app.config.update(SESSION_COOKIE_NAME="__Host-jsrec", SESSION_COOKIE_SECURE=True, SESSION_COOKIE_HTTPONLY=True)
    if hops := app.config["TRUSTED_PROXY_HOPS"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=0, x_port=0, x_prefix=0)
    db.init_app(app)
    with app.app_context():
        if db.engine.dialect.name == "sqlite":
            event.listen(db.engine, "connect", _enable_sqlite_foreign_keys)
    migrate.init_app(app, db)
    app.register_blueprint(pages)
    app.register_blueprint(workspace)
    app.register_blueprint(admin)
    app.jinja_env.globals.update(policy=policy, admin_sections=SECTIONS, account_phone=account_phone,
                                 unread_count=unread_count, explorer_return=admin_academics.explorer_return)
    if app.config["DEMO_ENABLED"]:
        app.cli.add_command(init_demo)
    app.cli.add_command(accounts)
    app.cli.add_command(academic)

    @app.errorhandler(HTTPException)
    def error_page(error):
        messages = {
            401: "Sign in again to continue.",
            403: "You do not have access to perform this action.",
            404: "The page or record you requested could not be found.",
            405: "This action is unavailable from the requested page.",
            413: "The submitted file or form exceeds the allowed size.",
            429: "Please wait before trying again.",
        }
        custom_message = error.description if error.description != type(error).description else None
        response = error.get_response()
        message = ("This request could not be completed. Try again later." if error.code >= 500 else
                   custom_message or messages.get(error.code, error.description))
        response.set_data(render_template("error.html", title=error.name, message=message))
        response.content_type = "text/html; charset=utf-8"
        return response

    @app.after_request
    def secure_response(response):
        if request.blueprint in {"workspace", "admin"} or request.endpoint in {
            "pages.login", "pages.signup", "pages.recover_account", "pages.staff_department",
        }:
            response.headers["Cache-Control"] = "private, no-store"
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        if response.mimetype == "text/html":
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                "base-uri 'none'; object-src 'none'; form-action 'self'; frame-ancestors 'none'"
            )
            response.headers["Referrer-Policy"] = "same-origin"
        if app.config["ENVIRONMENT"] == "production" and request.is_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    return app
