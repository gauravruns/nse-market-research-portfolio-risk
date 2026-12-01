"""Flask Blueprints package."""

from routes.api import api_legacy_bp, api_v1_bp
from routes.ui import ui_bp

__all__ = ["ui_bp", "api_v1_bp", "api_legacy_bp"]
