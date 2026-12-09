"""Aplikasi web Sistem Optimasi Rute Bank Sampah Bersinar."""
import os

from flask import Flask

from . import db


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=False)
    data_dir = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(__file__)), "data"))
    os.makedirs(os.path.join(data_dir, "uploads"), exist_ok=True)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "ganti-dengan-kunci-rahasia"),
        DATABASE=os.path.join(data_dir, "bsb.sqlite3"),
        DATA_DIR=data_dir,
        UPLOAD_DIR=os.path.join(data_dir, "uploads"),
        APP_USER=os.environ.get("APP_USER", "admin"),
        APP_PASSWORD=os.environ.get("APP_PASSWORD", ""),
        MAX_CONTENT_LENGTH=50 * 1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)
    db.init_db(app.config["DATABASE"])
    app.teardown_appcontext(db.close_db)

    from .views import bp
    app.register_blueprint(bp)
    from .filters import register
    register(app)
    return app
