from secrets import token_urlsafe

from flask import Flask
from sqlalchemy import event

from . import models  # noqa: F401  (register model metadata for Flask-Migrate)
from .config import load_config
from .demo import init_demo
from .extensions import db, migrate
from .routes import pages
from .workspaces import workspace


def _enable_sqlite_foreign_keys(connection, _record):
    connection.execute("PRAGMA foreign_keys=ON")


def create_app():
    app = Flask(__name__)
    app.config.update(load_config())

    if app.config["DEMO_ENABLED"]:
        app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
        app.secret_key = app.secret_key or token_urlsafe(32)
    db.init_app(app)
    with app.app_context():
        if db.engine.dialect.name == "sqlite":
            event.listen(db.engine, "connect", _enable_sqlite_foreign_keys)
    migrate.init_app(app, db)
    app.register_blueprint(pages)
    app.register_blueprint(workspace)
    app.cli.add_command(init_demo)
    return app
