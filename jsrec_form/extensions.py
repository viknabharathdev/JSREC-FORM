from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text


db = SQLAlchemy()
migrate = Migrate()


def begin_write():
    """Provide a consistent serialization strategy for workspace writes."""
    if db.engine.dialect.name == "sqlite":
        db.session.execute(text("BEGIN IMMEDIATE"))
    elif db.engine.dialect.name == "mysql":
        db.session.connection(execution_options={"isolation_level": "READ COMMITTED"})
