"""Quantitative volatility & empirical tail-risk analytics computed from EOD prices."""

import math
import statistics
from typing import Any


def _quantile(sorted_vals: list[float], q: float) -> float:
    """Linear-interpolated quantile for q in [0.0, 1.0] on a pre-sorted non-empty list."""
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _annualized_hv(log_returns: list[float]) -> float:
    """Compute annualized realized volatility (%) from daily log returns."""
    if len(log_returns) < 2:
        return 0.0
    return statistics.stdev(log_returns) * math.sqrt(252.0) * 100.0


def compute_volatility_and_risk(
    history: list[dict[str, Any]],
    symbol: str,
    spot: float,
    source: str = "reference_fallback",
    is_live: bool = False,
    fallback_reason: str | None = None,
) -> dict[str, Any]:
    """
    Compute multi-horizon Historical Volatility, 52-week HV Rank/Percentile,
    Volatility Cone, Historical VaR / Expected Shortfall (CVaR), and empirical
    stress scenarios from chronological daily EOD bars.
    """
    if len(history) < 30:
        raise ValueError(f"Insufficient EOD history for {symbol}: need at least 30 sessions.")

    ordered = sorted(history, key=lambda row: row["date"])
    closes = [float(row["close"]) for row in ordered]
    dates = [str(row["date"]) for row in ordered]

    log_rets: list[float] = []
    pct_rets_1d: list[tuple[str, float]] = []
    for i in range(1, len(closes)):
        prev_c, curr_c = closes[i - 1], closes[i]
        if prev_c > 0 and curr_c > 0:
            log_rets.append(math.log(curr_c / prev_c))
            pct_rets_1d.append((dates[i], (curr_c / prev_c - 1.0) * 100.0))

    if len(log_rets) < 25:
        raise ValueError(f"Insufficient valid price transitions for {symbol}.")

    # Point-in-time HV across standard trading horizons
    hv_horizons = {}
    for w in (10, 20, 30, 60, 90, 252):
        slice_rets = log_rets[-w:] if len(log_rets) >= w else log_rets
        hv_horizons[f"hv_{w}d"] = round(_annualized_hv(slice_rets), 2)

    # Trailing 252-day rolling 20D HV for HV Rank / Percentile
    rolling_20: list[float] = []
    for idx in range(20, len(log_rets) + 1):
        rolling_20.append(_annualized_hv(log_rets[idx - 20 : idx]))

    trailing_1y = rolling_20[-252:] if len(rolling_20) >= 252 else rolling_20
    current_hv_20d = rolling_20[-1]
    hv_52w_high = max(trailing_1y)
    hv_52w_low = min(trailing_1y)
    hv_range = hv_52w_high - hv_52w_low
    hv_rank = round(((current_hv_20d - hv_52w_low) / hv_range) * 100.0, 1) if hv_range > 1e-6 else 50.0
    days_below_252 = sum(1 for v in trailing_1y if v < current_hv_20d)
    # Normalize to standard 252-day scale for the Volatility Engine input
    scaled_days_below = round(days_below_252 * (252.0 / len(trailing_1y)))
    hv_percentile = round((days_below_252 / len(trailing_1y)) * 100.0, 1)

    # Volatility Cone (min, p25, median, p75, max, current across horizons)
    cone = []
    for w in (10, 20, 60, 120):
        if len(log_rets) >= w + 5:
            series = [_annualized_hv(log_rets[i - w : i]) for i in range(w, len(log_rets) + 1)]
            sorted_s = sorted(series)
            curr = series[-1]
            pctl = round(sum(1 for v in series if v < curr) / len(series) * 100.0, 1)
            cone.append({
                "window": f"{w}D",
                "days": w,
                "current": round(curr, 2),
                "min": round(sorted_s[0], 2),
                "p25": round(_quantile(sorted_s, 0.25), 2),
                "median": round(_quantile(sorted_s, 0.50), 2),
                "p75": round(_quantile(sorted_s, 0.75), 2),
                "max": round(sorted_s[-1], 2),
                "percentile": pctl,
            })

    # Empirical 1-day & 5-day Historical VaR and Expected Shortfall (CVaR)
    rets_1d_vals = sorted(r for _, r in pct_rets_1d)
    var_95_1d = _quantile(rets_1d_vals, 0.05)
    var_99_1d = _quantile(rets_1d_vals, 0.01)
    tail_99_1d = [r for r in rets_1d_vals if r <= var_99_1d]
    cvar_99_1d = statistics.mean(tail_99_1d) if tail_99_1d else var_99_1d

    rets_5d: list[tuple[str, str, float]] = []
    for i in range(5, len(closes)):
        if closes[i - 5] > 0:
            rets_5d.append((dates[i - 5], dates[i], (closes[i] / closes[i - 5] - 1.0) * 100.0))
    rets_5d_vals = sorted(r for _, _, r in rets_5d)
    var_95_5d = _quantile(rets_5d_vals, 0.05)
    var_99_5d = _quantile(rets_5d_vals, 0.01)
    rally_99_5d = _quantile(rets_5d_vals, 0.99)
    tail_99_5d = [r for r in rets_5d_vals if r <= var_99_5d]
    cvar_99_5d = statistics.mean(tail_99_5d) if tail_99_5d else var_99_5d

    worst_1d_date, worst_1d_ret = min(pct_rets_1d, key=lambda x: x[1])
    best_1d_date, best_1d_ret = max(pct_rets_1d, key=lambda x: x[1])
    worst_5d_start, worst_5d_end, worst_5d_ret = min(rets_5d, key=lambda x: x[2])

    # Empirical stress scenarios calibrated for /scenarios
    vol_spread_max = max(round(hv_52w_high - current_hv_20d, 1), 6.0)
    empirical_scenarios = [
        {
            "label": "95% 5D VaR",
            "price_shock": round(var_95_5d, 2),
            "iv_shock": round(min(vol_spread_max * 0.4, 8.0), 1),
        },
        {
            "label": "99% 5D VaR",
            "price_shock": round(var_99_5d, 2),
            "iv_shock": round(min(vol_spread_max * 0.8, 16.0), 1),
        },
        {
            "label": f"Worst 5D ({worst_5d_end[:7]})",
            "price_shock": round(worst_5d_ret, 2),
            "iv_shock": round(min(vol_spread_max, 25.0), 1),
        },
        {
            "label": "99% 5D Rally",
            "price_shock": round(rally_99_5d, 2),
            "iv_shock": -3.0,
        },
    ]

    return {
        "symbol": symbol,
        "spot": round(spot, 2),
        "sessions_analyzed": len(ordered),
        "date_range": {"start": dates[0], "end": dates[-1]},
        "source": source,
        "is_live": is_live,
        "fallback_reason": fallback_reason,
        "volatility": {
            **hv_horizons,
            "hv_52w_high": round(hv_52w_high, 2),
            "hv_52w_low": round(hv_52w_low, 2),
            "hv_rank": hv_rank,
            "hv_percentile": hv_percentile,
            "days_below": scaled_days_below,
        },
        "volatility_cone": cone,
        "tail_risk": {
            "var_95_1d": round(var_95_1d, 2),
            "var_99_1d": round(var_99_1d, 2),
            "cvar_99_1d": round(cvar_99_1d, 2),
            "var_95_5d": round(var_95_5d, 2),
            "var_99_5d": round(var_99_5d, 2),
            "cvar_99_5d": round(cvar_99_5d, 2),
            "worst_1d": {"date": worst_1d_date, "return_pct": round(worst_1d_ret, 2)},
            "best_1d": {"date": best_1d_date, "return_pct": round(best_1d_ret, 2)},
            "worst_5d": {
                "start_date": worst_5d_start,
                "end_date": worst_5d_end,
                "return_pct": round(worst_5d_ret, 2),
            },
        },
        "empirical_scenarios": empirical_scenarios,
    }
