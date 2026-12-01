"""Flask application entry point and factory for NSE Market Research & Portfolio Risk Platform."""

import logging

from flask import Flask, jsonify, render_template, request

from config import Config, get_config
from routes import api_legacy_bp, api_v1_bp, ui_bp
from services.nse_client import NSEMarketService


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def _wants_json_response() -> bool:
    return request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json"


def _register_error_handlers(app: Flask) -> None:
    @app.errorhandler(400)
    def handle_bad_request(err):
        if _wants_json_response():
            return jsonify({"error": "Bad request", "details": str(err)}), 400
        return render_template("index.html", show_workflow=False), 400

    @app.errorhandler(404)
    def handle_not_found(err):
        if _wants_json_response():
            return jsonify({"error": "Endpoint not found"}), 404
        return render_template("index.html", show_workflow=False), 404

    @app.errorhandler(405)
    def handle_method_not_allowed(err):
        if _wants_json_response():
            return jsonify({"error": "Method not allowed"}), 405
        return render_template("index.html", show_workflow=False), 405

    @app.errorhandler(500)
    def handle_internal_error(err):
        app.logger.exception("Unhandled server error: %s", err)
        if _wants_json_response():
            return jsonify({"error": "Internal server error"}), 500
        return render_template("index.html", show_workflow=False), 500


def create_app(config_object: type[Config] | None = None) -> Flask:
    """Create and configure the Flask application instance."""
    app = Flask(__name__)
    cfg = config_object or get_config()
    app.config.from_object(cfg)

    _configure_logging(app.config.get("LOG_LEVEL", "INFO"))

    app.extensions["nse_market"] = NSEMarketService(
        bhavcopy_url=app.config["NSE_BHAVCOPY_MCP_URL"],
        cmmkt_url=app.config["NSE_CMMKT_MCP_URL"],
        timeout=app.config["NSE_MCP_TIMEOUT"],
        quote_ttl=app.config["NSE_QUOTE_CACHE_TTL"],
        history_ttl=app.config["NSE_HISTORY_CACHE_TTL"],
        enabled=app.config["NSE_MCP_ENABLED"],
    )

    app.register_blueprint(ui_bp)
    app.register_blueprint(api_v1_bp)
    app.register_blueprint(api_legacy_bp)
    _register_error_handlers(app)

    return app


app = create_app()


if __name__ == "__main__":
    app.run(
        host=app.config["HOST"],
        port=app.config["PORT"],
        debug=app.config["DEBUG"],
    )
