"""Application configuration loaded from environment variables with safe defaults."""

import os


def _env_bool(name: str, default: bool = False) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    val = os.environ.get(name)
    if val is None:
        return default
    try:
        return int(val)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    val = os.environ.get(name)
    if val is None:
        return default
    try:
        return float(val)
    except ValueError:
        return default


class Config:
    """Base application configuration."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-greek-gods-arena-change-in-prod")
    DEBUG = _env_bool("FLASK_DEBUG", False)
    TESTING = False

    HOST = os.environ.get("FLASK_HOST", "127.0.0.1")
    PORT = _env_int("FLASK_PORT", 5000)
    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()

    DEFAULT_RISK_FREE_RATE = _env_float("DEFAULT_RISK_FREE_RATE", 5.28)
    DEFAULT_LOT_SIZE = _env_int("DEFAULT_LOT_SIZE", 65)
    BINOMIAL_STEPS = _env_int("BINOMIAL_STEPS", 200)

    PORTFOLIO_LIMITS = {
        "delta": _env_float("LIMIT_DELTA", 500.0),
        "gamma": _env_float("LIMIT_GAMMA", 50.0),
        "vega": _env_float("LIMIT_VEGA", 200000.0),
        "theta": _env_float("LIMIT_THETA", 50000.0),
    }

    NSE_MCP_ENABLED = _env_bool("NSE_MCP_ENABLED", True)
    NSE_BHAVCOPY_MCP_URL = os.environ.get(
        "NSE_BHAVCOPY_MCP_URL", "https://mcp.nseindia.in/bhavcopy/cm/mcp"
    )
    NSE_CMMKT_MCP_URL = os.environ.get(
        "NSE_CMMKT_MCP_URL", "https://mcp.nseindia.in/cmmkt/mcp"
    )
    NSE_MCP_TIMEOUT = _env_float("NSE_MCP_TIMEOUT", 6.0)
    NSE_QUOTE_CACHE_TTL = _env_int("NSE_QUOTE_CACHE_TTL", 60)
    NSE_HISTORY_CACHE_TTL = _env_int("NSE_HISTORY_CACHE_TTL", 21600)


class DevelopmentConfig(Config):
    """Local development configuration."""

    DEBUG = _env_bool("FLASK_DEBUG", True)


class ProductionConfig(Config):
    """Production configuration."""

    DEBUG = False


class TestingConfig(Config):
    """Automated test suite configuration."""

    TESTING = True
    DEBUG = False


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}


def get_config(env_name: str | None = None) -> type[Config]:
    """Return the Config class matching FLASK_ENV / APP_ENV."""
    key = (env_name or os.environ.get("APP_ENV") or os.environ.get("FLASK_ENV") or "development").lower()
    return CONFIG_MAP.get(key, DevelopmentConfig)
