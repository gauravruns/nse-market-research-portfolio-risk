"""Versioned JSON API Blueprint (/api/v1) with /api compatibility mount."""

import logging
from typing import Any

from flask import Blueprint, current_app, jsonify, request

from services.arena_engine import start_arena_game, step_arena_game
from services.nse_client import NSEMarketService
from services.pricing import build_bsm_option_chain, compute_iv_rank, compute_theta_timing
from services.quant_analytics import compute_volatility_and_risk
from utils.helpers import parse_float, parse_int

logger = logging.getLogger(__name__)


def _get_json_body() -> dict[str, Any]:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("Request body must be a valid JSON object.")
    return data


def _get_nse_service() -> NSEMarketService:
    svc = current_app.extensions.get("nse_market")
    if svc is None:
        svc = NSEMarketService(
            bhavcopy_url=current_app.config["NSE_BHAVCOPY_MCP_URL"],
            cmmkt_url=current_app.config["NSE_CMMKT_MCP_URL"],
            timeout=current_app.config["NSE_MCP_TIMEOUT"],
            quote_ttl=current_app.config["NSE_QUOTE_CACHE_TTL"],
            history_ttl=current_app.config["NSE_HISTORY_CACHE_TTL"],
            enabled=current_app.config["NSE_MCP_ENABLED"],
        )
        current_app.extensions["nse_market"] = svc
    return svc


def _handle_health():
    return jsonify({"status": "ok", "version": "v1"}), 200


def _handle_iv_rank():
    try:
        data = _get_json_body()
        current_iv = parse_float(data, "current_iv")
        high_iv = parse_float(data, "high_iv")
        low_iv = parse_float(data, "low_iv")
        hv = parse_float(data, "hv", 0.0)
        days_below = parse_float(data, "days_below", 0.0)

        if current_iv is None or high_iv is None or low_iv is None:
            return jsonify({"error": "current_iv, high_iv, and low_iv are required numeric fields."}), 400

        result = compute_iv_rank(
            current_iv=current_iv,
            high_iv=high_iv,
            low_iv=low_iv,
            hv=hv if hv is not None else 0.0,
            days_below=days_below if days_below is not None else 0.0,
        )
        return jsonify(result), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


def _handle_theta_timing():
    try:
        data = _get_json_body()
        dte = parse_int(data, "dte", 4)
        premium = parse_float(data, "premium", 180.0)
        iv_rank = parse_float(data, "iv_rank", 50.0)
        event_flag = str(data.get("event_flag", "none"))

        result = compute_theta_timing(
            dte=dte if dte is not None else 4,
            premium=premium if premium is not None else 180.0,
            iv_rank=iv_rank if iv_rank is not None else 50.0,
            event_flag=event_flag,
        )
        return jsonify(result), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


def _handle_arena_start():
    try:
        data = request.get_json(silent=True)
        if data is None:
            data = {}
        if not isinstance(data, dict):
            return jsonify({"error": "Request body must be a JSON object."}), 400
        level = parse_int(data, "level", 1)
        default_rate = current_app.config["DEFAULT_RISK_FREE_RATE"]
        state = start_arena_game(level=level if level is not None else 1, default_rate_pct=default_rate)
        return jsonify(state), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


def _handle_arena_move():
    try:
        data = _get_json_body()
        state = step_arena_game(data)
        return jsonify(state), 200
    except (ValueError, TypeError, KeyError) as exc:
        return jsonify({"error": str(exc)}), 400


def _handle_market_symbols():
    svc = _get_nse_service()
    return jsonify({"symbols": svc.get_supported_symbols()}), 200


def _handle_market_search():
    q = request.args.get("q", "")
    svc = _get_nse_service()
    return jsonify(svc.search_symbols(q)), 200


def _handle_market_quote():
    symbol = request.args.get("symbol", "NIFTY")
    svc = _get_nse_service()
    quote = svc.get_quote(symbol)
    return jsonify(quote), 200


def _handle_market_analytics():
    symbol = request.args.get("symbol", "NIFTY")
    days = parse_int(request.args, "days", 7) or 7
    svc = _get_nse_service()
    try:
        quote = svc.get_quote(symbol)
        hist = svc.get_history(symbol)
        is_live = bool(quote.get("is_live") and hist.get("is_live"))
        source = "nse_mcp_live" if is_live else "reference_fallback"
        reason = hist.get("fallback_reason") or quote.get("fallback_reason")
        analytics = compute_volatility_and_risk(
            history=hist["history"],
            symbol=quote["symbol"],
            spot=quote["spot"],
            source=source,
            is_live=is_live,
            fallback_reason=reason,
        )
        analytics["quote"] = quote

        # Attach India VIX context for Nifty / BankNifty if live
        india_vix = None
        if quote["symbol"] in ("NIFTY", "BANKNIFTY"):
            india_vix = svc.get_india_vix_summary()
        analytics["india_vix"] = india_vix

        # Attach BSM theoretical option chain (ATM +- 5 strikes) using live spot & HV/VIX
        baseline_iv = india_vix["current"] if india_vix else analytics["volatility"]["hv_20d"]
        analytics["option_chain"] = build_bsm_option_chain(
            spot=quote["spot"],
            iv_pct=baseline_iv,
            rate_pct=current_app.config["DEFAULT_RISK_FREE_RATE"],
            div_pct=float(quote.get("div_yield") or 0.0),
            days=max(1, min(90, days)),
            num_strikes=5,
        )
        return jsonify(analytics), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


def _handle_market_option_chain():
    symbol = request.args.get("symbol", "NIFTY")
    days = parse_int(request.args, "days", 7) or 7
    iv_override = parse_float(request.args, "iv")
    svc = _get_nse_service()
    try:
        quote = svc.get_quote(symbol)
        if iv_override is not None and iv_override > 0:
            iv_pct = iv_override
        else:
            hist = svc.get_history(symbol)
            analytics = compute_volatility_and_risk(
                history=hist["history"],
                symbol=quote["symbol"],
                spot=quote["spot"],
                source=hist["source"],
                is_live=hist["is_live"],
            )
            iv_pct = analytics["volatility"]["hv_20d"]
        chain = build_bsm_option_chain(
            spot=quote["spot"],
            iv_pct=iv_pct,
            rate_pct=current_app.config["DEFAULT_RISK_FREE_RATE"],
            div_pct=float(quote.get("div_yield") or 0.0),
            days=max(1, min(90, days)),
            num_strikes=5,
        )
        chain["symbol"] = quote["symbol"]
        chain["is_live"] = quote["is_live"]
        chain["source"] = quote["source"]
        return jsonify(chain), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


def _handle_market_mcp_status():
    svc = _get_nse_service()
    return jsonify(svc.check_mcp_status()), 200


def _register_api_routes(bp: Blueprint) -> None:
    bp.add_url_rule("/health", view_func=_handle_health, methods=["GET"])
    bp.add_url_rule("/iv-rank", view_func=_handle_iv_rank, methods=["POST"])
    bp.add_url_rule("/theta-timing", view_func=_handle_theta_timing, methods=["POST"])
    bp.add_url_rule("/arena/start", view_func=_handle_arena_start, methods=["POST"])
    bp.add_url_rule("/arena/move", view_func=_handle_arena_move, methods=["POST"])
    bp.add_url_rule("/market/symbols", view_func=_handle_market_symbols, methods=["GET"])
    bp.add_url_rule("/market/search", view_func=_handle_market_search, methods=["GET"])
    bp.add_url_rule("/market/quote", view_func=_handle_market_quote, methods=["GET"])
    bp.add_url_rule("/market/analytics", view_func=_handle_market_analytics, methods=["GET"])
    bp.add_url_rule("/market/option-chain", view_func=_handle_market_option_chain, methods=["GET"])
    bp.add_url_rule("/market/mcp-status", view_func=_handle_market_mcp_status, methods=["GET"])


api_v1_bp = Blueprint("api_v1", __name__, url_prefix="/api/v1")
api_legacy_bp = Blueprint("api_legacy", __name__, url_prefix="/api")

_register_api_routes(api_v1_bp)
_register_api_routes(api_legacy_bp)
