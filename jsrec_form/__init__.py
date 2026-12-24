from flask import Flask

from .config import load_config
from .extensions import db, migrate
from .routes import pages


def create_app():
    app = Flask(__name__)
    app.config.update(load_config())

    db.init_app(app)
    migrate.init_app(app, db)
    app.register_blueprint(pages)
    return app
