"""Flask 应用工厂。"""
import os

from .db import close_db, init_db
from .routes import bp


def create_app(test_config=None):
    from flask import Flask

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    app = Flask(
        __name__,
        template_folder=os.path.join(root, "templates"),
        static_folder=os.path.join(root, "static"),
    )
    app.config.from_mapping(
        DATABASE=os.environ.get("KNIT_DB",
                               os.path.join(os.getcwd(), "data", "knitting.db")),
        SECRET_KEY=os.environ.get("FLASK_SECRET_KEY", "dev-secret"),
    )
    if test_config:
        app.config.update(test_config)

    os.makedirs(os.path.dirname(os.path.abspath(app.config["DATABASE"])),
                exist_ok=True)
    init_db(app)
    app.teardown_appcontext(close_db)
    app.register_blueprint(bp)
    return app
