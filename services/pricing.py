"""Core financial pricing models (BSM, CRR Binomial, Put-Call Parity) and analytics."""

import math
from typing import Any

SQRT_2 = math.sqrt(2.0)
SQRT_2PI = math.sqrt(2.0 * math.pi)
EPSILON = 1e-9

SCENARIOS = [
    {"label": "Base", "price_shock": 0, "iv_shock": 0},
    {"label": "Mild Drop", "price_shock": -2, "iv_shock": 2},
    {"label": "Crash", "price_shock": -6, "iv_shock": 10},
    {"label": "Big Rally", "price_shock": +5, "iv_shock": -3},
    {"label": "Vol Spike", "price_shock": 0, "iv_shock": 15},
    {"label": "Black Swan", "price_shock": -10, "iv_shock": 20},
]


def norm_cdf(x: float) -> float:
    """Standard normal cumulative distribution function using stdlib math.erf."""
    return 0.5 * (1.0 + math.erf(x / SQRT_2))


def norm_pdf(x: float) -> float:
    """Standard normal probability density function."""
    return math.exp(-0.5 * x * x) / SQRT_2PI


def _validate_market_inputs(S: float, K: float, T: float, sigma: float | None = None) -> None:
    if S <= 0 or K <= 0:
        raise ValueError("Spot (S) and Strike (K) must be positive.")
    if T < 0:
        raise ValueError("Time to expiry (T) cannot be negative.")
    if sigma is not None and sigma < 0:
        raise ValueError("Volatility (sigma) cannot be negative.")


def _boundary_greeks(S: float, K: float, T: float, r: float, q: float) -> dict[str, Any]:
    """Handle T == 0 (at expiry) or sigma == 0 (deterministic forward) safely."""
    if T <= EPSILON:
        call_price = max(S - K, 0.0)
        put_price = max(K - S, 0.0)
        delta_call = 1.0 if S > K else (0.5 if math.isclose(S, K) else 0.0)
        delta_put = delta_call - 1.0
        return {
            "d1": 0.0,
            "d2": 0.0,
            "call": {
                "price": round(call_price, 2),
                "delta": round(delta_call, 4),
                "gamma": 0.0,
                "theta": 0.0,
                "vega": 0.0,
                "rho": 0.0,
            },
            "put": {
                "price": round(put_price, 2),
                "delta": round(delta_put, 4),
                "gamma": 0.0,
                "theta": 0.0,
                "vega": 0.0,
                "rho": 0.0,
            },
        }

    # sigma == 0 with T > 0: deterministic discounted forward payoff
    disc = math.exp(-r * T)
    divsc = math.exp(-q * T)
    fwd = S * divsc
    pv_k = K * disc
    call_price = max(fwd - pv_k, 0.0)
    put_price = max(pv_k - fwd, 0.0)

    if fwd > pv_k:
        delta_call, delta_put = divsc, 0.0
        theta_call = (-r * pv_k + q * fwd) / 365.0
        theta_put = 0.0
        rho_call = K * T * disc / 100.0
        rho_put = 0.0
    elif fwd < pv_k:
        delta_call, delta_put = 0.0, -divsc
        theta_call = 0.0
        theta_put = (r * pv_k - q * fwd) / 365.0
        rho_call = 0.0
        rho_put = -K * T * disc / 100.0
    else:
        delta_call, delta_put = 0.5 * divsc, -0.5 * divsc
        theta_call = theta_put = 0.0
        rho_call = rho_put = 0.0

    return {
        "d1": 0.0,
        "d2": 0.0,
        "call": {
            "price": round(call_price, 2),
            "delta": round(delta_call, 4),
            "gamma": 0.0,
            "theta": round(theta_call, 2),
            "vega": 0.0,
            "rho": round(rho_call, 4),
        },
        "put": {
            "price": round(put_price, 2),
            "delta": round(delta_put, 4),
            "gamma": 0.0,
            "theta": round(theta_put, 2),
            "vega": 0.0,
            "rho": round(rho_put, 4),
        },
    }


def bsm_greeks(S: float, K: float, T: float, r: float, sigma: float, q: float = 0.0) -> dict[str, Any]:
    """
    Black-Scholes-Merton pricing & Greeks for European Call and Put options.

    r, sigma, q are in decimal (e.g., 0.0528, 0.22, 0.015).
    At T == 0 or sigma == 0, returns intrinsic/deterministic values cleanly.
    """
    _validate_market_inputs(S, K, T, sigma)
    if T <= EPSILON or sigma <= EPSILON:
        return _boundary_greeks(S, K, T, r, q)

    sqrt_t = math.sqrt(T)
    vol_sqrt_t = sigma * sqrt_t
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / vol_sqrt_t
    d2 = d1 - vol_sqrt_t

    nd1_cdf = norm_cdf(d1)
    nd2_cdf = norm_cdf(d2)
    nd1_neg_cdf = norm_cdf(-d1)
    nd2_neg_cdf = norm_cdf(-d2)
    nd1_pdf = norm_pdf(d1)

    disc = math.exp(-r * T)
    divsc = math.exp(-q * T)

    call_price = S * divsc * nd1_cdf - K * disc * nd2_cdf
    put_price = K * disc * nd2_neg_cdf - S * divsc * nd1_neg_cdf

    delta_call = divsc * nd1_cdf
    delta_put = divsc * (nd1_cdf - 1.0)
    gamma = divsc * nd1_pdf / (S * vol_sqrt_t)

    theta_common = -S * divsc * nd1_pdf * sigma / (2.0 * sqrt_t)
    theta_call = (theta_common - r * K * disc * nd2_cdf + q * S * divsc * nd1_cdf) / 365.0
    theta_put = (theta_common + r * K * disc * nd2_neg_cdf - q * S * divsc * nd1_neg_cdf) / 365.0

    vega = S * divsc * sqrt_t * nd1_pdf / 100.0
    rho_call = K * T * disc * nd2_cdf / 100.0
    rho_put = -K * T * disc * nd2_neg_cdf / 100.0

    return {
        "d1": round(d1, 4),
        "d2": round(d2, 4),
        "call": {
            "price": round(call_price, 2),
            "delta": round(delta_call, 4),
            "gamma": round(gamma, 6),
            "theta": round(theta_call, 2),
            "vega": round(vega, 2),
            "rho": round(rho_call, 4),
        },
        "put": {
            "price": round(put_price, 2),
            "delta": round(delta_put, 4),
            "gamma": round(gamma, 6),
            "theta": round(theta_put, 2),
            "vega": round(vega, 2),
            "rho": round(rho_put, 4),
        },
    }


def _crr_tree_pass(
    S: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    q: float,
    steps: int,
    is_call: bool,
) -> tuple[float, tuple[float, float], tuple[float, float, float], float, float, float]:
    """
    Run a single Cox-Ross-Rubinstein binomial tree backward induction pass.

    Returns (price, v_step1, v_step2, u, d, dt) so delta, gamma, and theta
    are extracted directly from the inner nodes without rebuilding the tree.
    """
    dt = T / steps
    u = math.exp(sigma * math.sqrt(dt))
    d = 1.0 / u
    denom = u - d
    if abs(denom) < 1e-12:
        raise ValueError("Binomial tree up/down spread collapsed to zero.")

    p = (math.exp((r - q) * dt) - d) / denom
    p = max(0.0, min(1.0, p))
    disc = math.exp(-r * dt)
    one_minus_p = 1.0 - p

    values = [
        max(S * (u ** (steps - 2 * j)) - K, 0.0)
        if is_call
        else max(K - S * (u ** (steps - 2 * j)), 0.0)
        for j in range(steps + 1)
    ]

    v_step2: tuple[float, float, float] = (0.0, 0.0, 0.0)
    v_step1: tuple[float, float] = (0.0, 0.0)

    for i in range(steps - 1, -1, -1):
        for j in range(i + 1):
            values[j] = disc * (p * values[j] + one_minus_p * values[j + 1])
        if i == 2:
            v_step2 = (values[0], values[1], values[2])
        elif i == 1:
            v_step1 = (values[0], values[1])

    return values[0], v_step1, v_step2, u, d, dt


def binomial_greeks(
    S: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    q: float = 0.0,
    steps: int = 200,
    option_type: str = "call",
) -> dict[str, float]:
    """
    Cox-Ross-Rubinstein binomial tree pricer.

    Computes price, delta, gamma, and theta in a single tree pass from inner
    nodes (i=1, i=2), and vega with one bumped-volatility pass (+1% IV).
    """
    _validate_market_inputs(S, K, T, sigma)
    if steps < 2:
        raise ValueError("Binomial tree requires at least 2 steps.")
    if option_type not in ("call", "put"):
        raise ValueError("option_type must be 'call' or 'put'.")

    if T <= EPSILON or sigma <= EPSILON:
        boundary = _boundary_greeks(S, K, T, r, q)[option_type]
        return {
            "price": boundary["price"],
            "delta": boundary["delta"],
            "gamma": boundary["gamma"],
            "theta": boundary["theta"],
            "vega": boundary["vega"],
        }

    is_call = option_type == "call"
    price, v1, v2, u, d, dt = _crr_tree_pass(S, K, T, r, sigma, q, steps, is_call)

    delta = (v1[0] - v1[1]) / (S * (u - d))
    delta_up = (v2[0] - v2[1]) / (S * u * u - S)
    delta_down = (v2[1] - v2[2]) / (S - S * d * d)
    gamma = (delta_up - delta_down) / (0.5 * S * (u * u - d * d))
    theta = ((v2[1] - price) / (2.0 * dt)) / 365.0

    # Single bumped-IV pass (+1% absolute volatility) for Vega
    price_vega_up, *_ = _crr_tree_pass(S, K, T, r, sigma + 0.01, q, steps, is_call)
    vega = price_vega_up - price

    return {
        "price": round(price, 2),
        "delta": round(delta, 4),
        "gamma": round(gamma, 6),
        "theta": round(theta, 2),
        "vega": round(vega, 2),
    }


def put_call_parity(
    S: float,
    K: float,
    T: float,
    r: float,
    q: float = 0.0,
    call_price: float | None = None,
    put_price: float | None = None,
) -> dict[str, float]:
    """
    European Put-Call Parity: C - P = S * e^(-qT) - K * e^(-rT).

    If one option price is provided, solves for the implied counterpart.
    If both are provided, preserves both market prices so arbitrage spread
    can be checked accurately.
    """
    _validate_market_inputs(S, K, T)
    lhs = S * math.exp(-q * T) - K * math.exp(-r * T)

    if call_price is not None and put_price is not None:
        return {
            "call": round(call_price, 2),
            "put": round(put_price, 2),
            "implied_call": round(put_price + lhs, 2),
            "implied_put": round(call_price - lhs, 2),
            "parity_lhs": round(lhs, 4),
        }
    if call_price is not None:
        implied_put = call_price - lhs
        return {
            "call": round(call_price, 2),
            "put": round(implied_put, 2),
            "parity_lhs": round(lhs, 4),
        }
    if put_price is not None:
        implied_call = put_price + lhs
        return {
            "call": round(implied_call, 2),
            "put": round(put_price, 2),
            "parity_lhs": round(lhs, 4),
        }
    return {"parity_lhs": round(lhs, 4)}


def compute_iv_rank(
    current_iv: float,
    high_iv: float,
    low_iv: float,
    hv: float,
    days_below: float,
) -> dict[str, Any]:
    """Compute IV Rank, IV Percentile, IV-HV spread, and volatility regime."""
    if high_iv <= low_iv:
        raise ValueError("52-week high IV must exceed low IV.")
    if days_below < 0 or days_below > 252:
        raise ValueError("days_below must be between 0 and 252.")

    iv_rank = round((current_iv - low_iv) / (high_iv - low_iv) * 100.0, 1)
    iv_percentile = round(days_below / 252.0 * 100.0, 1)
    iv_hv_spread = round(current_iv - hv, 2)

    if iv_rank >= 50 or iv_percentile >= 50:
        regime, signal = "high", "sell_premium"
    elif iv_rank < 30 and iv_percentile < 40:
        regime, signal = "low", "buy_premium"
    else:
        regime, signal = "neutral", "neutral"

    return {
        "iv_rank": iv_rank,
        "iv_percentile": iv_percentile,
        "iv_hv_spread": iv_hv_spread,
        "regime": regime,
        "signal": signal,
        "current_iv": current_iv,
        "hv": hv,
    }


def compute_theta_timing(
    dte: int,
    premium: float,
    iv_rank: float,
    event_flag: str = "none",
) -> dict[str, Any]:
    """Compute weekly options theta decay timing signal and exit thresholds."""
    clamped_dte = max(0, min(7, int(dte)))
    if premium < 0:
        raise ValueError("Premium cannot be negative.")

    tv_remaining = round(premium * math.sqrt(clamped_dte / 7.0))
    daily_theta = (
        round(premium * (math.sqrt(clamped_dte / 7.0) - math.sqrt(max(0, clamped_dte - 1) / 7.0)))
        if clamped_dte > 0
        else round(premium)
    )
    gamma_score = (
        95 if clamped_dte <= 1
        else 72 if clamped_dte <= 2
        else 48 if clamped_dte <= 3
        else 25 if clamped_dte <= 4
        else 12
    )
    target_exit = round(premium * 0.5)
    stop_loss = round(premium * 2.0)

    if event_flag in ("major", "earnings"):
        signal = "avoid_event"
        strategy = "Skip week — wait for post-event IV crush"
    elif clamped_dte >= 6:
        signal = "too_early"
        strategy = "Observe — wait for 4-5 DTE window"
    elif clamped_dte >= 4:
        signal = "optimal"
        strategy = "Iron Condor (defined risk) — enter now"
    elif clamped_dte == 3:
        signal = "aggressive"
        strategy = "Iron Condor at reduced size — aggressive entry"
    else:
        signal = "avoid_gamma"
        strategy = "Avoid fresh entry — gamma risk too high"

    return {
        "dte": clamped_dte,
        "signal": signal,
        "gamma_score": gamma_score,
        "daily_theta": daily_theta,
        "tv_remaining": tv_remaining,
        "target_exit": target_exit,
        "stop_loss_trigger": stop_loss,
        "recommended_strategy": strategy,
        "iv_rank": iv_rank,
        "event_flag": event_flag,
    }


def compute_scenarios(
    spot: float,
    strike: float,
    days: int,
    rate_pct: float,
    iv_pct: float,
    dividend_pct: float,
    option_type: str,
    lot_size: int,
    contracts: int,
    extra_scenarios: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Run standard (and optional empirical) market shock scenarios using BSM pricing."""
    lots = lot_size * contracts
    r = rate_pct / 100.0
    q = dividend_pct / 100.0
    T = days / 365.0

    scenario_list = list(SCENARIOS)
    if extra_scenarios:
        scenario_list.extend(extra_scenarios)

    results = []
    base_price = None
    for sc in scenario_list:
        new_spot = spot * (1.0 + sc["price_shock"] / 100.0)
        new_iv = max(iv_pct + sc["iv_shock"], 0.5)
        sigma = new_iv / 100.0

        res = bsm_greeks(new_spot, strike, T, r, sigma, q)
        g = res["call"] if option_type == "call" else res["put"]
        price = g["price"]

        if base_price is None:
            base_price = price
        pnl = round((price - base_price) * lots, 0)

        results.append({
            "label": sc["label"],
            "price_shock": sc["price_shock"],
            "iv_shock": sc["iv_shock"],
            "new_spot": round(new_spot, 0),
            "new_iv": round(new_iv, 1),
            "price": price,
            "pnl": pnl,
            "delta": g["delta"],
            "gamma": g["gamma"],
            "theta": g["theta"],
            "vega": g["vega"],
            "port_delta": round(g["delta"] * lots, 2),
        })
    return results


def compute_portfolio_risk(
    spot: float,
    rate_pct: float,
    dividend_pct: float,
    raw_positions: list[dict[str, Any]],
    limits: dict[str, float],
) -> tuple[list[dict[str, Any]], dict[str, float] | None, dict[str, dict[str, Any]], list[str]]:
    """Aggregate portfolio Greeks, compute limit gauges, and generate risk guidance."""
    r = rate_pct / 100.0
    q = dividend_pct / 100.0

    positions: list[dict[str, Any]] = []
    for idx, pos in enumerate(raw_positions):
        T = pos["days"] / 365.0
        sigma = pos["iv"] / 100.0
        mult = pos["lots"] * pos["lot_size"]
        res = bsm_greeks(spot, pos["strike"], T, r, sigma, q)
        g = res["call"] if pos["type"] == "call" else res["put"]
        positions.append({
            "name": pos["name"] or f"Pos {idx + 1}",
            "type": pos["type"],
            "strike": pos["strike"],
            "iv": pos["iv"],
            "days": pos["days"],
            "lots": pos["lots"],
            "lot_size": pos["lot_size"],
            "price": g["price"],
            "p_delta": round(g["delta"] * mult, 2),
            "p_gamma": round(g["gamma"] * mult, 4),
            "p_theta": round(g["theta"] * mult, 2),
            "p_vega": round(g["vega"] * mult, 2),
        })

    if not positions:
        return [], None, {}, []

    tot_delta = sum(p["p_delta"] for p in positions)
    tot_gamma = sum(p["p_gamma"] for p in positions)
    tot_theta = sum(p["p_theta"] for p in positions)
    tot_vega = sum(p["p_vega"] for p in positions)

    portfolio_totals = {
        "delta": round(tot_delta, 2),
        "gamma": round(tot_gamma, 4),
        "theta": round(tot_theta, 2),
        "vega": round(tot_vega, 2),
        "dollar_delta": round(tot_delta * spot, 0),
    }

    def _gauge(value: float, limit: float) -> dict[str, Any]:
        pct = min(round(abs(value) / limit * 100.0, 1), 999.0) if limit > 0 else 0.0
        zone = "breach" if pct >= 100 else "caution" if pct >= 70 else "safe"
        return {"value": round(value, 2), "limit": limit, "pct": pct, "zone": zone}

    gauges = {
        "delta": _gauge(tot_delta, limits["delta"]),
        "gamma": _gauge(tot_gamma * 1000.0, limits["gamma"]),
        "vega": _gauge(tot_vega, limits["vega"]),
        "theta": _gauge(tot_theta, limits["theta"]),
    }

    recs: list[str] = []
    if abs(tot_delta) > limits["delta"]:
        recs.append(
            f"🔴 Delta {round(tot_delta, 1)} exceeds ±{limits['delta']} limit — hedge with futures or offsetting options."
        )
    elif abs(tot_delta) > limits["delta"] * 0.7:
        recs.append(f"🟡 Delta {round(tot_delta, 1)} approaching limit — consider delta hedge.")
    else:
        recs.append(f"🟢 Delta {round(tot_delta, 1)} within safe range.")

    if abs(tot_gamma * 1000.0) > limits["gamma"]:
        recs.append("🔴 Gamma exposure high — large spot moves will cause rapid delta change.")
    elif abs(tot_gamma * 1000.0) > limits["gamma"] * 0.7:
        recs.append("🟡 Gamma approaching limit — be alert near expiry and large moves.")

    if abs(tot_vega) > limits["vega"]:
        recs.append(f"🔴 Vega ₹{round(tot_vega, 0)} breached — portfolio highly sensitive to IV changes.")
    elif abs(tot_vega) > limits["vega"] * 0.7:
        recs.append("🟡 Vega elevated — an IV spike could materially impact P&L.")
    else:
        recs.append(f"🟢 Vega ₹{round(tot_vega, 0)} within limits.")

    if tot_theta < -limits["theta"]:
        recs.append(f"🔴 Theta ₹{round(tot_theta, 0)}/day — heavy time decay. Reconsider net long options.")
    elif tot_theta < -limits["theta"] * 0.7:
        recs.append(f"🟡 Theta ₹{round(tot_theta, 0)}/day — meaningful daily bleed.")
    elif tot_theta > 0:
        recs.append(f"🟢 Theta ₹{round(tot_theta, 0)}/day — net theta positive (premium seller).")

    return positions, portfolio_totals, gauges, recs


def build_bsm_option_chain(
    spot: float,
    iv_pct: float,
    rate_pct: float = 5.28,
    div_pct: float = 0.0,
    days: int = 7,
    num_strikes: int = 5,
) -> dict[str, Any]:
    """
    Generate a theoretical ATM ± N strike option chain priced via BSM
    using the underlying's live spot price and realized/implied volatility.
    """
    if spot <= 0:
        raise ValueError("Spot price must be positive.")
    sigma = max(iv_pct, 1.0) / 100.0
    r = rate_pct / 100.0
    q = div_pct / 100.0
    T = max(days, 1) / 365.0

    # Choose realistic NSE-style strike interval based on spot magnitude
    if spot >= 40000:
        step = 100
    elif spot >= 15000:
        step = 50
    elif spot >= 3000:
        step = 50
    elif spot >= 1000:
        step = 20
    elif spot >= 400:
        step = 10
    else:
        step = 5

    atm_strike = round(spot / step) * step
    rows: list[dict[str, Any]] = []
    for offset in range(-num_strikes, num_strikes + 1):
        strike = atm_strike + offset * step
        if strike <= 0:
            continue
        res = bsm_greeks(spot, float(strike), T, r, sigma, q)
        rows.append({
            "strike": strike,
            "is_atm": offset == 0,
            "call": {
                "price": res["call"]["price"],
                "delta": res["call"]["delta"],
                "theta": res["call"]["theta"],
            },
            "put": {
                "price": res["put"]["price"],
                "delta": res["put"]["delta"],
                "theta": res["put"]["theta"],
            },
            "gamma": res["call"]["gamma"],
            "vega": res["call"]["vega"],
        })

    return {
        "spot": round(spot, 2),
        "atm_strike": atm_strike,
        "step": step,
        "days": max(days, 1),
        "iv_pct": round(iv_pct, 2),
        "rate_pct": rate_pct,
        "div_pct": div_pct,
        "chain_type": "bsm_theoretical_from_cm",
        "rows": rows,
    }
