"""Streamable HTTP MCP client for NSE India (Bhavcopy & CM Market) with TTL cache and fallback."""

import json
import logging
import math
import random
import threading
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from typing import Any

logger = logging.getLogger(__name__)

# Curated NSE reference metadata for offline / sandboxed demos and ticker dropdowns
SUPPORTED_SYMBOLS: list[dict[str, Any]] = [
    {"symbol": "NIFTY", "name": "Nifty 50 Index", "lot_size": 65, "base_spot": 25893.25, "base_vol": 0.16, "div_yield": 1.25},
    {"symbol": "BANKNIFTY", "name": "Nifty Bank Index", "lot_size": 30, "base_spot": 53600.0, "base_vol": 0.20, "div_yield": 0.90},
    {"symbol": "RELIANCE", "name": "Reliance Industries Ltd", "lot_size": 250, "base_spot": 1369.1, "base_vol": 0.28, "div_yield": 0.35},
    {"symbol": "TCS", "name": "Tata Consultancy Services", "lot_size": 175, "base_spot": 4140.0, "base_vol": 0.21, "div_yield": 1.45},
    {"symbol": "HDFCBANK", "name": "HDFC Bank Ltd", "lot_size": 550, "base_spot": 1745.0, "base_vol": 0.20, "div_yield": 1.15},
    {"symbol": "INFY", "name": "Infosys Ltd", "lot_size": 400, "base_spot": 1860.0, "base_vol": 0.25, "div_yield": 2.10},
    {"symbol": "ICICIBANK", "name": "ICICI Bank Ltd", "lot_size": 700, "base_spot": 1285.0, "base_vol": 0.22, "div_yield": 0.80},
    {"symbol": "SBIN", "name": "State Bank of India", "lot_size": 750, "base_spot": 815.0, "base_vol": 0.27, "div_yield": 1.70},
    {"symbol": "ITC", "name": "ITC Ltd", "lot_size": 1600, "base_spot": 478.0, "base_vol": 0.19, "div_yield": 2.90},
]

_SYMBOL_META = {item["symbol"]: item for item in SUPPORTED_SYMBOLS}

# Official NSE index name mappings for cm_get_index_quote (cmmkt) and get_index_history (bhavcopy)
INDEX_MAPPINGS: dict[str, dict[str, str]] = {
    "NIFTY": {"cmmkt": "NIFTY 50", "bhavcopy": "Nifty 50", "display": "Nifty 50 Index"},
    "NIFTY 50": {"cmmkt": "NIFTY 50", "bhavcopy": "Nifty 50", "display": "Nifty 50 Index"},
    "NIFTY50": {"cmmkt": "NIFTY 50", "bhavcopy": "Nifty 50", "display": "Nifty 50 Index"},
    "BANKNIFTY": {"cmmkt": "NIFTY BANK", "bhavcopy": "Nifty Bank", "display": "Nifty Bank Index"},
    "NIFTY BANK": {"cmmkt": "NIFTY BANK", "bhavcopy": "Nifty Bank", "display": "Nifty Bank Index"},
    "FINNIFTY": {"cmmkt": "NIFTY FIN SERVICE", "bhavcopy": "Nifty Financial Services", "display": "Nifty Fin Service"},
    "NIFTY IT": {"cmmkt": "NIFTY IT", "bhavcopy": "Nifty IT", "display": "Nifty IT Index"},
    "INDIA VIX": {"cmmkt": "INDIA VIX", "bhavcopy": "India VIX", "display": "India VIX"},
    "INDIAVIX": {"cmmkt": "INDIA VIX", "bhavcopy": "India VIX", "display": "India VIX"},
}


class _TTLCache:
    """Thread-safe in-memory TTL cache."""

    def __init__(self) -> None:
        self._store: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> Any | None:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if not entry:
                return None
            expires_at, value = entry
            if now >= expires_at:
                del self._store[key]
                return None
            return value

    def set(self, key: str, value: Any, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            return
        with self._lock:
            self._store[key] = (time.monotonic() + ttl_seconds, value)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


class StreamableMCPClient:
    """Minimal pure-Python client for MCP Streamable HTTP (spec 2025-03-26)."""

    def __init__(self, endpoint_url: str, timeout: float = 6.0) -> None:
        self.endpoint_url = endpoint_url
        self.timeout = timeout
        self._session_id: str | None = None
        self._tools_cache: list[dict[str, Any]] | None = None
        self._req_id = 0
        self._lock = threading.Lock()

    def _next_id(self) -> int:
        with self._lock:
            self._req_id += 1
            return self._req_id

    def _post_jsonrpc(self, payload: dict[str, Any], expect_response: bool = True) -> dict[str, Any] | None:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "GreekGodsTradingArena-MCPClient/1.0",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id

        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.endpoint_url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            sid = resp.headers.get("Mcp-Session-Id")
            if sid:
                self._session_id = sid
            if not expect_response or resp.status == 202:
                return None
            raw = resp.read().decode("utf-8", errors="replace")
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "text/event-stream" in ctype:
                return self._parse_sse(raw)
            return json.loads(raw)

    @staticmethod
    def _parse_sse(raw: str) -> dict[str, Any]:
        last_msg: dict[str, Any] = {}
        for line in raw.splitlines():
            line = line.strip()
            if line.startswith("data:"):
                payload = line[5:].strip()
                if payload and payload != "[DONE]":
                    try:
                        parsed = json.loads(payload)
                        if isinstance(parsed, dict):
                            last_msg = parsed
                    except json.JSONDecodeError:
                        continue
        if not last_msg:
            raise ValueError("Empty SSE stream received from MCP server.")
        return last_msg

    def ensure_initialized(self) -> None:
        if self._session_id is not None and self._tools_cache is not None:
            return
        init_payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "greek-gods-trading-arena", "version": "2.1.0"},
            },
        }
        res = self._post_jsonrpc(init_payload)
        if res and "error" in res:
            raise RuntimeError(f"MCP initialize failed: {res['error']}")

        try:
            self._post_jsonrpc(
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                expect_response=False,
            )
        except Exception:
            pass

    def list_tools(self) -> list[dict[str, Any]]:
        if self._tools_cache is not None:
            return self._tools_cache
        self.ensure_initialized()
        res = self._post_jsonrpc({"jsonrpc": "2.0", "id": self._next_id(), "method": "tools/list", "params": {}})
        if not res or "error" in res:
            raise RuntimeError(f"MCP tools/list failed: {res}")
        tools = res.get("result", {}).get("tools", [])
        self._tools_cache = tools
        return tools

    def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        self.ensure_initialized()
        res = self._post_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": arguments},
            }
        )
        if not res:
            raise RuntimeError("Empty response from MCP tools/call.")
        if "error" in res:
            raise RuntimeError(f"MCP tool '{tool_name}' error: {res['error']}")
        result = res.get("result", {})
        if isinstance(result, dict):
            if "structuredContent" in result and result["structuredContent"] is not None:
                return result["structuredContent"]
            content = result.get("content", [])
            if isinstance(content, list):
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "text":
                        text = item.get("text", "")
                        try:
                            return json.loads(text)
                        except json.JSONDecodeError:
                            return text
        return result


def _generate_reference_history(symbol: str, sessions: int = 252) -> list[dict[str, Any]]:
    """
    Generate deterministic, realistic daily OHLCV bars with volatility clustering
    and fat-tail shocks for offline / sandboxed fallback demos.
    """
    meta = _SYMBOL_META.get(
        symbol,
        {"symbol": symbol, "base_spot": 1500.0, "base_vol": 0.24},
    )
    rng = random.Random(f"ggta-ref-{symbol}")
    target_spot = float(meta["base_spot"])
    base_sigma_daily = float(meta["base_vol"]) / math.sqrt(252.0)

    returns: list[float] = []
    var_t = base_sigma_daily ** 2
    base_var = base_sigma_daily ** 2
    for step in range(sessions):
        z = rng.gauss(0.0, 1.0)
        if step in (48, 122, 205):
            z = -3.0
        elif step in (80, 175):
            z = 2.5
        var_t = 0.08 * base_var + 0.84 * var_t + 0.08 * (z * z * var_t)
        vol_t = math.sqrt(var_t)
        daily_ret = 0.00035 + vol_t * z
        returns.append(daily_ret)

    prices_rev = [target_spot]
    for ret in reversed(returns):
        prices_rev.append(prices_rev[-1] / math.exp(ret))
    closes = list(reversed(prices_rev[:-1]))

    cur = date.today()
    while cur.weekday() >= 5:
        cur -= timedelta(days=1)
    trading_dates: list[date] = []
    while len(trading_dates) < sessions:
        if cur.weekday() < 5:
            trading_dates.append(cur)
        cur -= timedelta(days=1)
    trading_dates.reverse()

    bars: list[dict[str, Any]] = []
    for idx, dt in enumerate(trading_dates):
        close_px = round(closes[idx], 2)
        prev_px = closes[idx - 1] if idx > 0 else close_px
        intraday_span = abs(close_px - prev_px) + close_px * base_sigma_daily * 0.65
        open_px = round((prev_px + close_px) * 0.5, 2)
        high_px = round(max(open_px, close_px) + intraday_span * 0.45, 2)
        low_px = round(max(1.0, min(open_px, close_px) - intraday_span * 0.45), 2)
        bars.append({
            "date": dt.isoformat(),
            "open": open_px,
            "high": high_px,
            "low": low_px,
            "close": close_px,
            "volume": rng.randint(1_500_000, 12_000_000),
        })
    return bars


class NSEMarketService:
    """Coordinates live NSE MCP queries, TTL caching, and explicit fallback data."""

    def __init__(
        self,
        bhavcopy_url: str = "https://mcp.nseindia.in/bhavcopy/cm/mcp",
        cmmkt_url: str = "https://mcp.nseindia.in/cmmkt/mcp",
        timeout: float = 6.0,
        quote_ttl: int = 60,
        history_ttl: int = 21600,
        enabled: bool = True,
    ) -> None:
        self.enabled = enabled
        self.quote_ttl = quote_ttl
        self.history_ttl = history_ttl
        self.bhavcopy_client = StreamableMCPClient(bhavcopy_url, timeout=timeout)
        self.cmmkt_client = StreamableMCPClient(cmmkt_url, timeout=timeout)
        self._cache = _TTLCache()

    @staticmethod
    def normalize_symbol(symbol: str | None) -> str:
        clean = (symbol or "NIFTY").strip().upper()
        aliases = {
            "NIFTY 50": "NIFTY",
            "NIFTY50": "NIFTY",
            "NIFTY BANK": "BANKNIFTY",
            "INDIAVIX": "INDIA VIX",
        }
        return aliases.get(clean, clean)

    def get_supported_symbols(self) -> list[dict[str, Any]]:
        return SUPPORTED_SYMBOLS

    def search_symbols(self, query: str) -> dict[str, Any]:
        """Search NSE equities and indices by partial name or symbol."""
        q = (query or "").strip()
        if not q:
            return {"query": q, "results": SUPPORTED_SYMBOLS[:6], "is_live": False, "source": "curated"}

        q_upper = q.upper()
        cache_key = f"search:{q_upper}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        # Include matching indices first
        index_matches: list[dict[str, Any]] = []
        seen: set[str] = set()
        for key, mapping in INDEX_MAPPINGS.items():
            canonical = "NIFTY" if "50" in key else "BANKNIFTY" if "BANK" in key else key
            if canonical in seen:
                continue
            if q_upper in key or q_upper in mapping["display"].upper():
                seen.add(canonical)
                meta = _SYMBOL_META.get(canonical, {})
                index_matches.append({
                    "symbol": canonical,
                    "name": mapping["display"],
                    "kind": "index",
                    "last_close": meta.get("base_spot"),
                    "pct_change": None,
                })

        if self.enabled:
            try:
                raw = self.bhavcopy_client.call_tool("search_symbols", {"query": q})
                rows = raw.get("results", []) if isinstance(raw, dict) else []
                equity_matches = []
                for row in rows[:15]:
                    if isinstance(row, dict) and row.get("symbol"):
                        sym = str(row["symbol"]).upper()
                        if sym in seen:
                            continue
                        seen.add(sym)
                        equity_matches.append({
                            "symbol": sym,
                            "name": _SYMBOL_META.get(sym, {}).get("name", f"{sym} (NSE Equity)"),
                            "kind": "equity",
                            "last_close": row.get("last_close"),
                            "pct_change": row.get("pct_change"),
                            "last_date": row.get("last_date"),
                        })
                result = {
                    "query": q,
                    "results": index_matches + equity_matches,
                    "is_live": True,
                    "source": "nse_mcp_live",
                }
                self._cache.set(cache_key, result, 300)
                return result
            except Exception as exc:
                logger.info("Live NSE search_symbols failed for %s: %s", q, exc)

        # Offline fallback filter
        fallback_matches = list(index_matches)
        for item in SUPPORTED_SYMBOLS:
            if item["symbol"] in seen:
                continue
            if q_upper in item["symbol"] or q_upper in item["name"].upper():
                seen.add(item["symbol"])
                fallback_matches.append({
                    "symbol": item["symbol"],
                    "name": item["name"],
                    "kind": "equity",
                    "last_close": item["base_spot"],
                    "pct_change": 0.0,
                })
        return {
            "query": q,
            "results": fallback_matches,
            "is_live": False,
            "source": "reference_fallback",
        }

    def get_quote(self, symbol: str) -> dict[str, Any]:
        sym = self.normalize_symbol(symbol)
        cache_key = f"quote:{sym}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        fallback_reason: str | None = None
        if self.enabled:
            try:
                idx_map = INDEX_MAPPINGS.get(sym)
                if idx_map:
                    raw = self.cmmkt_client.call_tool("cm_get_index_quote", {"indexName": idx_map["cmmkt"]})
                else:
                    raw = self.cmmkt_client.call_tool("cm_get_stock_quote", {"symbol": sym})

                parsed = self._normalize_quote_payload(sym, raw)
                if parsed is not None:
                    self._cache.set(cache_key, parsed, self.quote_ttl)
                    return parsed
                fallback_reason = "Live quote payload missing spot price."
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, Exception) as exc:
                fallback_reason = f"Live NSE CM Market MCP unreachable ({exc})"
                logger.info("Using fallback quote for %s: %s", sym, fallback_reason)
        else:
            fallback_reason = "NSE MCP integration disabled via NSE_MCP_ENABLED=false."

        hist_bundle = self.get_history(sym)
        bars = hist_bundle["history"]
        latest = bars[-1]
        prev = bars[-2] if len(bars) > 1 else latest
        meta = _SYMBOL_META.get(sym, {"name": sym, "lot_size": 1, "div_yield": 0.0})
        chg_pct = round(((latest["close"] / prev["close"]) - 1.0) * 100.0, 2) if prev["close"] else 0.0

        quote = {
            "symbol": sym,
            "name": meta.get("name", sym),
            "spot": latest["close"],
            "prev_close": prev["close"],
            "change_pct": chg_pct,
            "day_high": latest["high"],
            "day_low": latest["low"],
            "week_52_high": max(b["high"] for b in bars),
            "week_52_low": min(b["low"] for b in bars),
            "lot_size": meta.get("lot_size", 1),
            "div_yield": meta.get("div_yield", 0.0),
            "as_of": latest["date"],
            "source": "reference_fallback",
            "is_live": False,
            "fallback_reason": fallback_reason,
        }
        self._cache.set(cache_key, quote, self.quote_ttl)
        return quote

    def get_history(self, symbol: str) -> dict[str, Any]:
        sym = self.normalize_symbol(symbol)
        cache_key = f"history:{sym}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        fallback_reason: str | None = None
        if self.enabled:
            try:
                idx_map = INDEX_MAPPINGS.get(sym)
                bars: list[dict[str, Any]] = []
                if idx_map:
                    raw = self.bhavcopy_client.call_tool(
                        "get_index_history",
                        {"indexName": idx_map["bhavcopy"], "months": 12, "endDate": "today"},
                    )
                    bars = self._normalize_history_payload(raw)
                else:
                    # Chain up to 4 x 3-month chunks (~1 year / ~245 trading days)
                    end_date = "today"
                    seen_dates: set[str] = set()
                    for _ in range(4):
                        raw = self.bhavcopy_client.call_tool(
                            "get_stock_history",
                            {"symbol": sym, "months": 3, "endDate": end_date},
                        )
                        chunk = self._normalize_history_payload(raw)
                        for b in chunk:
                            if b["date"] not in seen_dates:
                                seen_dates.add(b["date"])
                                bars.append(b)
                        next_end = raw.get("next_end_date") if isinstance(raw, dict) else None
                        if not next_end or not chunk:
                            break
                        end_date = str(next_end)

                if len(bars) >= 30:
                    bars.sort(key=lambda b: b["date"])
                    result = {
                        "symbol": sym,
                        "history": bars,
                        "source": "nse_mcp_live",
                        "is_live": True,
                        "fallback_reason": None,
                    }
                    self._cache.set(cache_key, result, self.history_ttl)
                    return result
                fallback_reason = f"Insufficient EOD history returned by Bhavcopy MCP for {sym}."
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, Exception) as exc:
                fallback_reason = f"Live NSE Bhavcopy MCP unreachable ({exc})"
                logger.info("Using fallback history for %s: %s", sym, fallback_reason)
        else:
            fallback_reason = "NSE MCP integration disabled via NSE_MCP_ENABLED=false."

        result = {
            "symbol": sym,
            "history": _generate_reference_history(sym),
            "source": "reference_fallback",
            "is_live": False,
            "fallback_reason": fallback_reason,
        }
        self._cache.set(cache_key, result, self.history_ttl)
        return result

    def get_india_vix_summary(self) -> dict[str, Any] | None:
        """Fetch live India VIX snapshot + 1-year range when available."""
        cache_key = "india_vix_summary"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        if not self.enabled:
            return None
        try:
            hist_raw = self.bhavcopy_client.call_tool(
                "get_index_history",
                {"indexName": "India VIX", "months": 12, "endDate": "today"},
            )
            bars = self._normalize_history_payload(hist_raw)
            if not bars:
                return None
            closes = [b["close"] for b in bars]
            current = closes[-1]
            hi = max(closes)
            lo = min(closes)
            days_below = round(sum(1 for c in closes if c < current) * (252.0 / len(closes)))
            summary = {
                "current": round(current, 2),
                "high_52w": round(hi, 2),
                "low_52w": round(lo, 2),
                "days_below": days_below,
                "as_of": bars[-1]["date"],
            }
            self._cache.set(cache_key, summary, 300)
            return summary
        except Exception as exc:
            logger.info("Could not fetch India VIX summary: %s", exc)
            return None

    def check_mcp_status(self) -> dict[str, Any]:
        """Probe both configured NSE MCP endpoints and report connection/tool status."""
        status: dict[str, Any] = {"enabled": self.enabled, "servers": {}}
        for name, client in (("nse-bhavcopy", self.bhavcopy_client), ("nse-cmmkt", self.cmmkt_client)):
            if not self.enabled:
                status["servers"][name] = {"url": client.endpoint_url, "connected": False, "reason": "Disabled"}
                continue
            try:
                tools = client.list_tools()
                status["servers"][name] = {
                    "url": client.endpoint_url,
                    "connected": True,
                    "tool_count": len(tools),
                    "tools": [t.get("name") for t in tools],
                }
            except Exception as exc:
                status["servers"][name] = {
                    "url": client.endpoint_url,
                    "connected": False,
                    "reason": str(exc),
                }
        return status

    @staticmethod
    def _normalize_quote_payload(symbol: str, raw: Any) -> dict[str, Any] | None:
        record = raw
        top_ts = None
        if isinstance(raw, dict):
            top_ts = raw.get("nseTimestamp") or raw.get("updatedAt")
            for wrapper in ("stock", "index", "data", "quote", "result"):
                if isinstance(raw.get(wrapper), (dict, list)):
                    record = raw[wrapper]
                    break
        if isinstance(record, list) and record:
            record = record[0]
        if not isinstance(record, dict):
            return None

        spot_val = None
        for key in ("lastTradedPrice", "lastPrice", "last", "ltp", "close", "price", "closePrice"):
            if key in record and record[key] is not None:
                try:
                    spot_val = float(record[key])
                    break
                except (TypeError, ValueError):
                    continue
        if spot_val is None or spot_val <= 0:
            return None

        meta = _SYMBOL_META.get(symbol, {"name": f"{symbol} (NSE)", "lot_size": 1, "div_yield": 0.0})
        prev_close = spot_val
        for key in ("preClosePrice", "previousClose", "prevClose"):
            if record.get(key) is not None:
                try:
                    prev_close = float(record[key])
                    break
                except (TypeError, ValueError):
                    pass

        chg_pct = None
        for key in ("perChange", "percChange", "pChange"):
            if record.get(key) is not None:
                try:
                    chg_pct = float(record[key])
                    break
                except (TypeError, ValueError):
                    pass
        if chg_pct is None:
            chg_pct = ((spot_val / prev_close) - 1.0) * 100.0 if prev_close else 0.0

        day_high = float(record.get("highPrice") or record.get("dayHigh") or record.get("high") or spot_val)
        day_low = float(record.get("lowPrice") or record.get("dayLow") or record.get("low") or spot_val)
        w52_hi = float(record.get("fiftyTwoWeekHigh") or record.get("yearHigh") or day_high)
        w52_lo = float(record.get("fiftyTwoWeekLow") or record.get("yearLow") or day_low)
        as_of = str(record.get("latestTimestamp") or record.get("timeVal") or top_ts or date.today().isoformat())

        return {
            "symbol": symbol,
            "name": meta.get("name", symbol),
            "spot": round(spot_val, 2),
            "prev_close": round(prev_close, 2),
            "change_pct": round(chg_pct, 2),
            "day_high": round(day_high, 2),
            "day_low": round(day_low, 2),
            "week_52_high": round(w52_hi, 2),
            "week_52_low": round(w52_lo, 2),
            "lot_size": meta.get("lot_size", 1),
            "div_yield": meta.get("div_yield", 0.0),
            "as_of": as_of,
            "source": "nse_mcp_live",
            "is_live": True,
            "fallback_reason": None,
        }

    @staticmethod
    def _normalize_history_payload(raw: Any) -> list[dict[str, Any]]:
        rows = raw
        if isinstance(raw, dict):
            for key in ("data", "history", "records", "rows", "items"):
                if isinstance(raw.get(key), list):
                    rows = raw[key]
                    break
        if not isinstance(rows, list):
            return []

        bars: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            dt_val = row.get("date") or row.get("TIMESTAMP") or row.get("CH_TIMESTAMP") or row.get("trade_date")
            close_val = row.get("close") or row.get("CLOSE") or row.get("CH_CLOSING_PRICE") or row.get("closePrice")
            if dt_val is None or close_val is None:
                continue
            try:
                close_f = float(close_val)
            except (TypeError, ValueError):
                continue
            if close_f <= 0:
                continue
            bars.append({
                "date": str(dt_val)[:10],
                "open": float(row.get("open") or row.get("OPEN") or close_f),
                "high": float(row.get("high") or row.get("HIGH") or close_f),
                "low": float(row.get("low") or row.get("LOW") or close_f),
                "close": round(close_f, 2),
                "volume": int(float(row.get("volume") or row.get("TOTTRDQTY") or 0)),
            })
        return bars
