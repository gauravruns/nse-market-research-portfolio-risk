"""Arena campaign game simulation engine."""

import random
from typing import Any

from services.pricing import bsm_greeks

LEVEL_CONFIGS: dict[int, dict[str, Any]] = {
    1: {
        "name": "Delta Rookie",
        "greek_focus": "Δ Delta",
        "badge": "Delta Initiate",
        "xp_reward": 100,
        "mission": "Keep portfolio delta between −20 and +20 for 8 moves.",
        "tip": "Buy futures to ADD delta. Sell futures to REDUCE delta.",
        "max_moves": 8,
        "win_score": 100,
        "spot_vol": 0.03,
        "iv_drift": 0.01,
        "delta_safe": 20,
        "delta_caution": 50,
        "pts_safe": 15,
        "pts_caution": 5,
        "pts_breach": -15,
        "start": {
            "spot": 23750,
            "strike": 23750,
            "iv": 20,
            "days": 5,
            "lot_size": 65,
            "lots": 1,
            "type": "call",
        },
        "color": "#4cba76",
    },
    2: {
        "name": "Delta Apprentice",
        "greek_focus": "Δ Delta",
        "badge": "Delta Master",
        "xp_reward": 200,
        "mission": "Manage 2 positions. Keep net delta between −50 and +50 for 10 moves.",
        "tip": "You have a long call AND short put. Net delta can swing fast — stay alert.",
        "max_moves": 10,
        "win_score": 120,
        "spot_vol": 0.04,
        "iv_drift": 0.015,
        "delta_safe": 50,
        "delta_caution": 80,
        "pts_safe": 12,
        "pts_caution": 4,
        "pts_breach": -18,
        "start": {
            "spot": 23750,
            "strike_call": 24000,
            "strike_put": 23500,
            "iv": 22,
            "days": 7,
            "lot_size": 65,
            "lots_call": 2,
            "lots_put": -2,
        },
        "color": "#3ec9c1",
    },
    3: {
        "name": "Gamma Guardian",
        "greek_focus": "Γ Gamma",
        "badge": "Gamma Guardian",
        "xp_reward": 300,
        "mission": "Near-expiry ATM options. Keep delta in ±30 AND don't let gamma spike breach.",
        "tip": "With 2 DTE, gamma is EXTREME. Even small spot moves cause huge delta swings. Rebalance faster.",
        "max_moves": 8,
        "win_score": 100,
        "spot_vol": 0.02,
        "iv_drift": 0.005,
        "delta_safe": 30,
        "delta_caution": 55,
        "pts_safe": 15,
        "pts_caution": 5,
        "pts_breach": -20,
        "start": {
            "spot": 23750,
            "strike": 23750,
            "iv": 20,
            "days": 2,
            "lot_size": 65,
            "lots": 1,
            "type": "call",
        },
        "color": "#d4a017",
    },
    4: {
        "name": "Theta Harvester",
        "greek_focus": "Θ Theta",
        "badge": "Time Collector",
        "xp_reward": 400,
        "mission": "You sold a strangle. Collect theta daily. Keep delta in ±60. Survive 10 moves.",
        "tip": "Short strangle = positive theta income every move. But a big spike will hurt fast.",
        "max_moves": 10,
        "win_score": 80,
        "spot_vol": 0.02,
        "iv_drift": 0.005,
        "delta_safe": 60,
        "delta_caution": 85,
        "pts_safe": 10,
        "pts_caution": 3,
        "pts_breach": -12,
        "start": {
            "spot": 23750,
            "strike_call": 24200,
            "strike_put": 23300,
            "iv": 18,
            "days": 7,
            "lot_size": 65,
            "lots_call": -3,
            "lots_put": -3,
        },
        "color": "#e08c3c",
    },
    5: {
        "name": "Vega Voyager",
        "greek_focus": "ν Vega",
        "badge": "Volatility Navigator",
        "xp_reward": 500,
        "mission": "IV will crush 2% per move. Manage your long vega before it destroys your P&L.",
        "tip": "You're long vega. IV is high (35%) and will collapse. Sell calls to reduce vega exposure.",
        "max_moves": 10,
        "win_score": 90,
        "spot_vol": 0.025,
        "iv_drift": -0.02,
        "delta_safe": 40,
        "delta_caution": 70,
        "pts_safe": 12,
        "pts_caution": 4,
        "pts_breach": -15,
        "start": {
            "spot": 23750,
            "strike": 23750,
            "iv": 35,
            "days": 10,
            "lot_size": 65,
            "lots": 2,
            "type": "call",
        },
        "color": "#7c5cbf",
    },
    6: {
        "name": "Greek Grandmaster",
        "greek_focus": "All Greeks",
        "badge": "Greek God",
        "xp_reward": 1000,
        "mission": "CRISIS MODE. Spot gapped −5%, IV spiked +20%, 3 DTE. All Greeks are red. Survive 12 moves.",
        "tip": "Reduce gross exposure FIRST before trying to hedge individual Greeks. Survive above all else.",
        "max_moves": 12,
        "win_score": 130,
        "spot_vol": 0.045,
        "iv_drift": 0.025,
        "delta_safe": 35,
        "delta_caution": 65,
        "pts_safe": 15,
        "pts_caution": 5,
        "pts_breach": -20,
        "start": {
            "spot": 22563,
            "strike_call": 23750,
            "strike_put": 23000,
            "iv": 40,
            "days": 3,
            "lot_size": 65,
            "lots_call": 2,
            "lots_put": -3,
        },
        "color": "#e05252",
    },
}

_PUBLIC_CFG_KEYS = (
    "delta_safe",
    "delta_caution",
    "pts_safe",
    "pts_caution",
    "pts_breach",
    "greek_focus",
    "badge",
    "xp_reward",
    "color",
    "mission",
    "name",
    "win_score",
    "max_moves",
)


def _public_cfg(cfg: dict[str, Any]) -> dict[str, Any]:
    return {k: cfg[k] for k in _PUBLIC_CFG_KEYS}


def _evaluate_positions(
    spot: float,
    rate: float,
    positions: list[dict[str, Any]],
    iv_override: float | None = None,
    days_override: float | None = None,
) -> tuple[float, list[dict[str, Any]], float]:
    """Compute portfolio option delta, primary position Greeks, and net daily theta."""
    port_delta = 0.0
    net_theta = 0.0
    evaluated: list[dict[str, Any]] = []

    for pos in positions:
        opt_type = pos.get("type", "call")
        iv_dec = iv_override if iv_override is not None else float(pos["iv"]) / 100.0
        dte = days_override if days_override is not None else float(pos["days"])
        T = max(dte / 365.0, 0.001)

        res = bsm_greeks(spot, float(pos["strike"]), T, rate, max(iv_dec, 0.01))
        g = res["call"] if opt_type == "call" else res["put"]
        ps = int(pos["lot_size"]) * int(pos["lots"])
        port_delta += g["delta"] * ps
        net_theta += g["theta"] * ps
        evaluated.append({**pos, **g, "ps": ps})

    return round(port_delta, 2), evaluated, net_theta


def start_arena_game(level: int, default_rate_pct: float = 5.28) -> dict[str, Any]:
    """Initialize state for an Arena level."""
    cfg = LEVEL_CONFIGS.get(level, LEVEL_CONFIGS[1])
    s = cfg["start"]
    rate = default_rate_pct / 100.0

    if "strike_call" in s and "strike_put" in s:
        positions = [
            {
                "strike": s["strike_call"],
                "iv": s["iv"],
                "days": s["days"],
                "lot_size": s["lot_size"],
                "lots": s.get("lots_call", 1),
                "type": "call",
            },
            {
                "strike": s["strike_put"],
                "iv": s["iv"],
                "days": s["days"],
                "lot_size": s["lot_size"],
                "lots": s.get("lots_put", -1),
                "type": "put",
            },
        ]
    else:
        positions = [
            {
                "strike": s["strike"],
                "iv": s["iv"],
                "days": s["days"],
                "lot_size": s["lot_size"],
                "lots": s.get("lots", 1),
                "type": s.get("type", "call"),
            },
        ]

    spot = float(s["spot"])
    port_delta, pos_list, _ = _evaluate_positions(spot, rate, positions)
    primary = pos_list[0] if pos_list else {}

    return {
        "level": level if level in LEVEL_CONFIGS else 1,
        "spot": spot,
        "rate": round(rate * 100.0, 4),
        "iv": s["iv"],
        "days": s["days"],
        "futures_held": 0,
        "positions": positions,
        "port_delta": port_delta,
        "delta": primary.get("delta", 0.5),
        "gamma": primary.get("gamma", 0.001),
        "theta": primary.get("theta", -10),
        "vega": primary.get("vega", 10),
        "option_price": primary.get("price", 200),
        "score": 100,
        "xp": 0,
        "move": 0,
        "max_moves": cfg["max_moves"],
        "win_score": cfg["win_score"],
        "log": [
            f"🎮 Level {level}: {cfg['name']} — {cfg['mission']}",
            f"💡 {cfg['tip']}",
            f"📊 Starting portfolio delta: {port_delta:+.1f}",
        ],
        "game_over": False,
        "won": False,
        "lot_size": s["lot_size"],
        "cfg": _public_cfg(cfg),
    }


def step_arena_game(data: dict[str, Any]) -> dict[str, Any]:
    """Advance an active Arena game by one move."""
    required = ("spot", "rate", "iv", "days", "futures_held", "score", "xp", "move", "max_moves")
    missing = [k for k in required if k not in data]
    if missing:
        raise ValueError(f"Missing required game state fields: {', '.join(missing)}")

    level = int(data.get("level", 1))
    cfg = LEVEL_CONFIGS.get(level, LEVEL_CONFIGS[1])
    spot = float(data["spot"])
    rate = float(data["rate"]) / 100.0
    iv = float(data["iv"]) / 100.0
    days = max(float(data["days"]) - 1.0, 0.5)
    futures_held = int(data["futures_held"])
    action = str(data.get("action", "hold"))
    score = int(data["score"])
    xp = int(data["xp"])
    move = int(data["move"]) + 1
    max_moves = int(data["max_moves"])
    log = list(data.get("log", []))
    lot_size = int(data.get("lot_size", 65))
    positions = list(data.get("positions", []))

    if level == 4 and random.random() > 0.25:
        move_pct = random.uniform(-0.015, 0.015)
    else:
        move_pct = random.uniform(-cfg["spot_vol"], cfg["spot_vol"])

    iv_change = cfg["iv_drift"] + random.uniform(-0.005, 0.005)
    new_iv = max(iv + iv_change, 0.05)
    new_spot = round(spot * (1.0 + move_pct), 2)

    if action == "buy_future":
        futures_held += lot_size
        action_desc = f"📈 Bought futures (+{lot_size} Δ)"
        score -= 2
    elif action == "sell_future":
        futures_held -= lot_size
        action_desc = f"📉 Sold futures (−{lot_size} Δ)"
        score -= 2
    else:
        action_desc = "⏸ Held"

    opt_delta, evaluated, net_theta = _evaluate_positions(
        new_spot, rate, positions, iv_override=new_iv, days_override=days
    )
    port_delta = round(futures_held + opt_delta, 2)
    g_display = evaluated[0] if evaluated else {"delta": 0.5, "gamma": 0.001, "theta": -10, "vega": 10, "price": 200}

    if level == 4 and evaluated:
        score += int(abs(net_theta) * 0.5)

    direction = "▲" if move_pct > 0 else "▼"
    chg = round(abs(new_spot - spot), 0)
    entry = f"Move {move}: Nifty {direction}₹{chg:.0f} → ₹{new_spot:,.0f}. {action_desc}."

    if abs(port_delta) <= cfg["delta_safe"]:
        score += cfg["pts_safe"]
        xp += 20
        entry += f" ✅ Δ={port_delta:+.1f} — safe! +{cfg['pts_safe']}pts"
    elif abs(port_delta) <= cfg["delta_caution"]:
        score += cfg["pts_caution"]
        xp += 8
        entry += f" 🟡 Δ={port_delta:+.1f} — caution. +{cfg['pts_caution']}pts"
    else:
        score -= abs(cfg["pts_breach"])
        entry += f" 🔴 Δ={port_delta:+.1f} — BREACH! {cfg['pts_breach']}pts"

    score = max(0, score)
    log.append(entry)

    game_over = move >= max_moves
    won = game_over and score >= cfg["win_score"]
    if game_over:
        if won:
            xp += cfg["xp_reward"]
            log.append(
                f"🏆 LEVEL {level} COMPLETE! Score: {score}. {cfg['badge']} badge earned! +{cfg['xp_reward']} XP"
            )
        else:
            log.append(
                f"⚠️ Level ended. Score: {score}/{cfg['max_moves'] * cfg['pts_safe'] + 100}. Need {cfg['win_score']}+ to pass."
            )

    return {
        "level": level,
        "spot": new_spot,
        "rate": round(rate * 100.0, 4),
        "iv": round(new_iv * 100.0, 2),
        "days": days,
        "positions": positions,
        "futures_held": futures_held,
        "port_delta": port_delta,
        "lot_size": lot_size,
        "delta": g_display.get("delta", 0.5),
        "gamma": g_display.get("gamma", 0.001),
        "theta": g_display.get("theta", -10),
        "vega": g_display.get("vega", 10),
        "option_price": g_display.get("price", 200),
        "score": score,
        "xp": xp,
        "move": move,
        "max_moves": max_moves,
        "win_score": cfg["win_score"],
        "log": log,
        "game_over": game_over,
        "won": won,
        "cfg": _public_cfg(cfg),
    }
