"""展馆配色试配台 Flask 应用包。"""

from __future__ import annotations

import os

from flask import Flask

from .routes import bp


def create_app() -> Flask:
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.json.ensure_ascii = False  # 中文错误/数据直接以 UTF-8 输出
    app.config["DATA_DIR"] = os.environ.get("DATA_DIR") or None
    app.register_blueprint(bp)
    return app
