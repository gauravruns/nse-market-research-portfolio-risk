"""UI template routes Blueprint."""

import logging
import math
from typing import Any

from flask import Blueprint, current_app, render_template, request

from services.arena_engine import LEVEL_CONFIGS
from services.nse_client import SUPPORTED_SYMBOLS
from services.pricing import (
    binomial_greeks,
    bsm_greeks,
    compute_portfolio_risk,
    compute_scenarios,
    put_call_parity,
)
from services.quant_analytics import compute_volatility_and_risk
from utils.helpers import extract_indexed_rows, parse_float, parse_int

logger = logging.getLogger(__name__)

ui_bp = Blueprint("ui", __name__)


def _wrap_calculator_result(greeks: dict[str, Any], lots: float, spot: float, d1: Any = "—", d2: Any = "—") -> dict[str, Any]:
    """Attach portfolio-scaled metrics to per-contract Greeks."""
    return {
        "price": greeks["price"],
        "delta": greeks["delta"],
        "gamma": greeks["gamma"],
        "theta": greeks["theta"],
        "vega": greeks["vega"],
        "rho": greeks.get("rho", "—"),
        "port_delta": round(greeks["delta"] * lots, 2),
        "daily_theta": round(greeks["theta"] * lots, 2),
        "port_vega": round(greeks["vega"] * lots, 2),
        "dollar_delta": round(greeks["delta"] * spot * lots, 0),
        "d1": d1,
        "d2": d2,
    }


@ui_bp.route("/")
def index():
    return render_template("index.html", show_workflow=False)


@ui_bp.route("/study")
def study():
    return render_template("study.html", show_workflow=False)


@ui_bp.route("/volatility-engine")
def volatility_engine():
    """Module 3: IV Rank & Percentile Trading System."""
    return render_template("volatility_engine.html", show_workflow=True, workflow_step=1)


@ui_bp.route("/decay-optimizer")
def decay_optimizer():
    """Module 4: Weekly Options Decay Optimizer — Theta Timing Engine."""
    return render_template("decay_optimizer.html", show_workflow=True, workflow_step=2)


@ui_bp.route("/strategy-lab")
def strategy_lab():
    """Module 2: Strategy Lab."""
    return render_template("strategy_lab.html", show_workflow=True, workflow_step=3)


@ui_bp.route("/arena")
def arena():
    """Gamified Greek hedging campaigns."""
    return render_template("arena.html", levels=LEVEL_CONFIGS, show_workflow=True, workflow_step=5)


@ui_bp.route("/calculator", methods=["GET", "POST"])
def calculator():
    default_rate = current_app.config["DEFAULT_RISK_FREE_RATE"]
    default_lot_size = current_app.config["DEFAULT_LOT_SIZE"]
    binomial_steps = current_app.config["BINOMIAL_STEPS"]

    form: dict[str, Any] = {}
    result_call = result_put = None
    pcp_result = None
    model = "bsm"
    error = None

    if request.method == "POST":
        model = request.form.get("model", "bsm")
        S = parse_float(request.form, "spot")
        K = parse_float(request.form, "strike")
        days = parse_float(request.form, "days")
        r_pct = parse_float(request.form, "rate", default_rate)
        q_pct = parse_float(request.form, "dividend", 0.0)

        if model in ("bsm", "binomial"):
            iv_pct = parse_float(request.form, "iv")
            lot_size = parse_float(request.form, "lot_size", float(default_lot_size))
            contracts = parse_float(request.form, "contracts", 1.0)

            form = {
                "spot": S,
                "strike": K,
                "days": days,
                "rate": r_pct,
                "iv": iv_pct,
                "dividend": q_pct,
                "lot_size": lot_size,
                "contracts": contracts,
                "model": model,
            }

            if S is None or K is None or days is None or iv_pct is None:
                error = "Please fill Spot, Strike, Days, and IV."
            else:
                T = days / 365.0
                r = (r_pct if r_pct is not None else default_rate) / 100.0
                sigma = iv_pct / 100.0
                q = (q_pct or 0.0) / 100.0
                lots = (lot_size if lot_size is not None else default_lot_size) * (
                    contracts if contracts is not None else 1.0
                )

                try:
                    if model == "bsm":
                        res = bsm_greeks(S, K, T, r, sigma, q)
                        result_call = _wrap_calculator_result(res["call"], lots, S, res["d1"], res["d2"])
                        result_put = _wrap_calculator_result(res["put"], lots, S, res["d1"], res["d2"])
                    else:
                        bc = binomial_greeks(S, K, T, r, sigma, q, steps=binomial_steps, option_type="call")
                        bp = binomial_greeks(S, K, T, r, sigma, q, steps=binomial_steps, option_type="put")
                        result_call = _wrap_calculator_result(bc, lots, S)
                        result_put = _wrap_calculator_result(bp, lots, S)
                except ValueError as exc:
                    result_call = {"error": str(exc)}
                except Exception:
                    logger.exception("Unexpected error in calculator route (model=%s)", model)
                    error = "An unexpected calculation error occurred."

        elif model == "pcp":
            call_inp = parse_float(request.form, "pcp_call")
            put_inp = parse_float(request.form, "pcp_put")
            form = {
                "spot": S,
                "strike": K,
                "days": days,
                "rate": r_pct,
                "dividend": q_pct,
                "pcp_call": call_inp,
                "pcp_put": put_inp,
                "model": model,
            }

            if S is None or K is None or days is None:
                error = "Please fill Spot, Strike, and Days."
            elif call_inp is None and put_inp is None:
                error = "Please provide either a Call price or a Put price."
            else:
                T = days / 365.0
                r = (r_pct if r_pct is not None else default_rate) / 100.0
                q = (q_pct or 0.0) / 100.0
                try:
                    pcp_result = put_call_parity(S, K, T, r, q, call_price=call_inp, put_price=put_inp)
                    pcp_result["S"] = S
                    pcp_result["K"] = K
                    pcp_result["T"] = round(T, 4)
                    pcp_result["r"] = r_pct
                    pcp_result["q"] = q_pct or 0
                    pcp_result["disc_K"] = round(K * math.exp(-r * T), 2)
                    pcp_result["fwd_S"] = round(S * math.exp(-q * T), 2)
                    pcp_result["arb_diff"] = round(
                        pcp_result["call"] - pcp_result["put"] - pcp_result["parity_lhs"], 4
                    )
                except ValueError as exc:
                    error = str(exc)
                except Exception:
                    logger.exception("Unexpected error in Put-Call Parity calculation")
                    error = "An unexpected calculation error occurred."

    return render_template(
        "calculator.html",
        form=form,
        model=model,
        result_call=result_call,
        result_put=result_put,
        pcp_result=pcp_result,
        error=error,
        symbols=SUPPORTED_SYMBOLS,
        show_workflow=False,
    )


@ui_bp.route("/scenarios", methods=["GET", "POST"])
def scenarios():
    default_rate = current_app.config["DEFAULT_RISK_FREE_RATE"]
    default_lot_size = current_app.config["DEFAULT_LOT_SIZE"]
    form: dict[str, Any] = {}
    results: list[dict[str, Any]] = []
    error = None
    empirical_meta: dict[str, Any] | None = None

    if request.method == "POST":
        S = parse_float(request.form, "spot")
        K = parse_float(request.form, "strike")
        days = parse_int(request.form, "days")
        r_pct = parse_float(request.form, "rate", default_rate)
        iv_pct = parse_float(request.form, "iv")
        q_pct = parse_float(request.form, "dividend", 0.0)
        opt = request.form.get("option_type", "call")
        lot_size = parse_int(request.form, "lot_size", default_lot_size)
        contracts = parse_int(request.form, "contracts", 1)
        nse_symbol = (request.form.get("nse_symbol") or "").strip().upper()
        include_empirical = request.form.get("include_empirical") == "1"

        form = {
            "spot": S,
            "strike": K,
            "days": days,
            "rate": r_pct,
            "iv": iv_pct,
            "dividend": q_pct,
            "option_type": opt,
            "lot_size": lot_size,
            "contracts": contracts,
            "nse_symbol": nse_symbol or "NIFTY",
            "include_empirical": include_empirical,
        }

        if S is not None and K is not None and days is not None and iv_pct is not None:
            extra_scenarios = None
            if include_empirical and nse_symbol:
                nse_svc = current_app.extensions.get("nse_market")
                if nse_svc is not None:
                    try:
                        hist = nse_svc.get_history(nse_symbol)
                        analytics = compute_volatility_and_risk(
                            history=hist["history"],
                            symbol=nse_symbol,
                            spot=S,
                            source=hist["source"],
                            is_live=hist["is_live"],
                            fallback_reason=hist.get("fallback_reason"),
                        )
                        extra_scenarios = analytics["empirical_scenarios"]
                        empirical_meta = {
                            "symbol": nse_symbol,
                            "is_live": analytics["is_live"],
                            "source": analytics["source"],
                            "tail_risk": analytics["tail_risk"],
                        }
                    except Exception:
                        logger.exception("Failed computing empirical scenarios for %s", nse_symbol)

            try:
                results = compute_scenarios(
                    spot=S,
                    strike=K,
                    days=days,
                    rate_pct=r_pct if r_pct is not None else default_rate,
                    iv_pct=iv_pct,
                    dividend_pct=q_pct or 0.0,
                    option_type=opt if opt in ("call", "put") else "call",
                    lot_size=lot_size if lot_size is not None else default_lot_size,
                    contracts=contracts if contracts is not None else 1,
                    extra_scenarios=extra_scenarios,
                )
            except ValueError as exc:
                error = str(exc)
            except Exception:
                logger.exception("Unexpected error running scenarios")
                error = "Failed to evaluate scenarios."

    return render_template(
        "scenarios.html",
        form=form,
        results=results,
        error=error,
        symbols=SUPPORTED_SYMBOLS,
        empirical_meta=empirical_meta,
        show_workflow=False,
    )


@ui_bp.route("/portfolio", methods=["GET", "POST"])
def portfolio():
    limits = current_app.config["PORTFOLIO_LIMITS"]
    default_rate = current_app.config["DEFAULT_RISK_FREE_RATE"]
    default_lot_size = current_app.config["DEFAULT_LOT_SIZE"]

    positions: list[dict[str, Any]] = []
    portfolio_totals = None
    gauges: dict[str, Any] = {}
    recs: list[str] = []

    if request.method == "POST":
        S = parse_float(request.form, "spot")
        r_pct = parse_float(request.form, "rate", default_rate)
        q_pct = parse_float(request.form, "dividend", 0.0)

        raw_positions = []
        for idx in extract_indexed_rows(request.form, prefix="name_"):
            name = (request.form.get(f"name_{idx}") or "").strip()
            strike = parse_float(request.form, f"strike_{idx}")
            iv_pct = parse_float(request.form, f"iv_{idx}")
            days = parse_int(request.form, f"days_{idx}")
            lots = parse_int(request.form, f"lots_{idx}")
            lot_size = parse_int(request.form, f"lot_size_{idx}", default_lot_size)
            opt_type = request.form.get(f"type_{idx}", "call")

            if (
                S is not None
                and S > 0
                and strike is not None
                and strike > 0
                and iv_pct is not None
                and iv_pct >= 0
                and days is not None
                and days >= 0
                and lots is not None
                and lots != 0
                and lot_size is not None
                and lot_size > 0
            ):
                raw_positions.append({
                    "name": name,
                    "type": opt_type if opt_type in ("call", "put") else "call",
                    "strike": strike,
                    "iv": iv_pct,
                    "days": days,
                    "lots": lots,
                    "lot_size": lot_size,
                })

        if raw_positions and S is not None:
            try:
                positions, portfolio_totals, gauges, recs = compute_portfolio_risk(
                    spot=S,
                    rate_pct=r_pct if r_pct is not None else default_rate,
                    dividend_pct=q_pct or 0.0,
                    raw_positions=raw_positions,
                    limits=limits,
                )
            except Exception:
                logger.exception("Unexpected error evaluating portfolio risk")

    return render_template(
        "portfolio.html",
        positions=positions,
        portfolio=portfolio_totals,
        gauges=gauges,
        recs=recs,
        limits=limits,
        symbols=SUPPORTED_SYMBOLS,
        show_workflow=True,
        workflow_step=4,
    )
