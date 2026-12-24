from flask import Flask
from sqlalchemy import event

from . import models  # noqa: F401  (register model metadata for Flask-Migrate)
from .config import load_config
from .extensions import db, migrate
from .routes import pages


def _enable_sqlite_foreign_keys(connection, _record):
    connection.execute("PRAGMA foreign_keys=ON")


def create_app():
    app = Flask(__name__)
    app.config.update(load_config())

    db.init_app(app)
    if app.testing:
        with app.app_context():
            event.listen(db.engine, "connect", _enable_sqlite_foreign_keys)
    migrate.init_app(app, db)
    app.register_blueprint(pages)
    return app
