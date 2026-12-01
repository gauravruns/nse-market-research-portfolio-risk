"""Unit and integration tests for pricing engine, quant analytics, NSE MCP client, routes, and APIs."""

import math
import unittest

from app import create_app
from config import TestingConfig
from services.nse_client import NSEMarketService, StreamableMCPClient
from services.pricing import binomial_greeks, bsm_greeks, norm_cdf, put_call_parity
from services.quant_analytics import compute_volatility_and_risk


class DisabledMCPTestingConfig(TestingConfig):
    NSE_MCP_ENABLED = False


class TestPricingEngine(unittest.TestCase):
    def test_norm_cdf_symmetry_and_midpoint(self):
        self.assertAlmostEqual(norm_cdf(0.0), 0.5, places=10)
        self.assertAlmostEqual(norm_cdf(1.96) + norm_cdf(-1.96), 1.0, places=10)

    def test_bsm_satisfies_put_call_parity(self):
        S, K, T, r, sigma, q = 23750.0, 23800.0, 30 / 365.0, 0.0528, 0.22, 0.015
        res = bsm_greeks(S, K, T, r, sigma, q)
        c = res["call"]["price"]
        p = res["put"]["price"]
        lhs = S * math.exp(-q * T) - K * math.exp(-r * T)
        self.assertAlmostEqual(c - p, lhs, delta=0.05)

    def test_bsm_at_expiry_returns_intrinsic_value(self):
        itm = bsm_greeks(24000.0, 23750.0, 0.0, 0.05, 0.20)
        self.assertEqual(itm["call"]["price"], 250.0)
        self.assertEqual(itm["put"]["price"], 0.0)
        self.assertEqual(itm["call"]["delta"], 1.0)
        self.assertEqual(itm["put"]["delta"], 0.0)
        self.assertEqual(itm["call"]["gamma"], 0.0)

        otm = bsm_greeks(23500.0, 23750.0, 0.0, 0.05, 0.20)
        self.assertEqual(otm["call"]["price"], 0.0)
        self.assertEqual(otm["put"]["price"], 250.0)

    def test_bsm_zero_vol_deterministic(self):
        res = bsm_greeks(24000.0, 23000.0, 1.0, 0.05, 0.0, 0.0)
        expected_call = round(24000.0 - 23000.0 * math.exp(-0.05), 2)
        self.assertEqual(res["call"]["price"], expected_call)
        self.assertEqual(res["put"]["price"], 0.0)

    def test_bsm_rejects_negative_inputs(self):
        with self.assertRaises(ValueError):
            bsm_greeks(23750, 23800, -0.1, 0.05, 0.2)
        with self.assertRaises(ValueError):
            bsm_greeks(-100, 23800, 0.1, 0.05, 0.2)

    def test_binomial_converges_to_bsm_and_single_tree_greeks_match(self):
        S, K, T, r, sigma, q = 23750.0, 23800.0, 30 / 365.0, 0.0528, 0.22, 0.012
        bsm = bsm_greeks(S, K, T, r, sigma, q)
        for opt in ("call", "put"):
            binom = binomial_greeks(S, K, T, r, sigma, q, steps=200, option_type=opt)
            self.assertAlmostEqual(binom["price"], bsm[opt]["price"], delta=3.0)
            self.assertAlmostEqual(binom["delta"], bsm[opt]["delta"], delta=0.02)
            self.assertAlmostEqual(binom["gamma"], bsm[opt]["gamma"], delta=0.0001)
            self.assertAlmostEqual(binom["theta"], bsm[opt]["theta"], delta=1.0)
            self.assertAlmostEqual(binom["vega"], bsm[opt]["vega"], delta=1.5)

    def test_binomial_at_expiry_no_zero_division(self):
        res = binomial_greeks(24000.0, 23750.0, 0.0, 0.0528, 0.22, option_type="call")
        self.assertEqual(res["price"], 250.0)
        self.assertEqual(res["delta"], 1.0)
        self.assertEqual(res["gamma"], 0.0)

    def test_put_call_parity_both_prices_detects_arbitrage(self):
        res = put_call_parity(23750.0, 23800.0, 10 / 365.0, 0.0528, 0.0, call_price=350.0, put_price=300.0)
        self.assertEqual(res["call"], 350.0)
        self.assertEqual(res["put"], 300.0)
        self.assertNotAlmostEqual(res["call"] - res["put"], res["parity_lhs"], places=1)


class TestQuantAnalyticsAndNSEClient(unittest.TestCase):
    def test_nse_fallback_and_quant_analytics_invariants(self):
        svc = NSEMarketService(enabled=False)
        quote = svc.get_quote("RELIANCE")
        self.assertFalse(quote["is_live"])
        self.assertEqual(quote["source"], "reference_fallback")
        self.assertGreater(quote["spot"], 0)

        hist = svc.get_history("RELIANCE")
        analytics = compute_volatility_and_risk(
            history=hist["history"],
            symbol="RELIANCE",
            spot=quote["spot"],
            source=hist["source"],
            is_live=hist["is_live"],
            fallback_reason=hist["fallback_reason"],
        )
        vol = analytics["volatility"]
        self.assertGreater(vol["hv_20d"], 0)
        self.assertGreaterEqual(vol["hv_52w_high"], vol["hv_52w_low"])
        self.assertGreaterEqual(vol["days_below"], 0)
        self.assertLessEqual(vol["days_below"], 252)

        for row in analytics["volatility_cone"]:
            self.assertLessEqual(row["min"], row["p25"])
            self.assertLessEqual(row["p25"], row["median"])
            self.assertLessEqual(row["median"], row["p75"])
            self.assertLessEqual(row["p75"], row["max"])

        tr = analytics["tail_risk"]
        self.assertLessEqual(tr["cvar_99_1d"], tr["var_99_1d"])
        self.assertLessEqual(tr["var_99_1d"], tr["var_95_1d"])
        self.assertLessEqual(tr["cvar_99_5d"], tr["var_99_5d"])
        self.assertLessEqual(tr["var_99_5d"], tr["var_95_5d"])
        self.assertEqual(len(analytics["empirical_scenarios"]), 4)

    def test_sse_streamable_parser_and_payload_normalizer(self):
        sse_raw = 'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"content":[{"type":"text","text":"{\\"lastPrice\\": 1310.5, \\"previousClose\\": 1300.0}"}]}}\n\n'
        parsed = StreamableMCPClient._parse_sse(sse_raw)
        self.assertEqual(parsed["id"], 1)

        stock_quote = NSEMarketService._normalize_quote_payload(
            "RELIANCE",
            {"stock": {"symbol": "RELIANCE", "lastTradedPrice": 1369.1, "preClosePrice": 1383.4, "perChange": -1.03}},
        )
        self.assertTrue(stock_quote["is_live"])
        self.assertEqual(stock_quote["spot"], 1369.1)
        self.assertEqual(stock_quote["change_pct"], -1.03)
        self.assertEqual(stock_quote["source"], "nse_mcp_live")

        idx_quote = NSEMarketService._normalize_quote_payload(
            "NIFTY",
            {"nseTimestamp": "01-Dec-2026 15:30:00", "index": {"indexName": "NIFTY 50", "last": 25893.25, "previousClose": 26150.55, "percChange": -0.98}},
        )
        self.assertTrue(idx_quote["is_live"])
        self.assertEqual(idx_quote["spot"], 25893.25)


class TestRoutesAndAPI(unittest.TestCase):
    def setUp(self):
        self.app = create_app(DisabledMCPTestingConfig)
        self.client = self.app.test_client()

    def test_all_ui_pages_render(self):
        paths = [
            "/",
            "/study",
            "/calculator",
            "/scenarios",
            "/portfolio",
            "/arena",
            "/strategy-lab",
            "/volatility-engine",
            "/decay-optimizer",
        ]
        for path in paths:
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200, f"Expected 200 for {path}")

    def test_calculator_bsm_at_expiry_works(self):
        resp = self.client.post(
            "/calculator",
            data={
                "model": "bsm",
                "spot": "24000",
                "strike": "23750",
                "days": "0",
                "rate": "5.28",
                "iv": "20",
                "dividend": "0",
                "lot_size": "65",
                "contracts": "1",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"250.0", resp.data)

    def test_calculator_pcp_retains_market_input_labels(self):
        resp = self.client.post(
            "/calculator",
            data={
                "model": "pcp",
                "spot": "23750",
                "strike": "23800",
                "days": "10",
                "rate": "5.28",
                "dividend": "0",
                "pcp_call": "350",
                "pcp_put": "300",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Market Input", resp.data)

    def test_portfolio_handles_non_contiguous_rows(self):
        resp = self.client.post(
            "/portfolio",
            data={
                "spot": "23750",
                "rate": "5.28",
                "dividend": "0",
                "name_2": "Nifty 23800 CE",
                "type_2": "call",
                "strike_2": "23800",
                "iv_2": "20",
                "days_2": "5",
                "lots_2": "2",
                "lot_size_2": "65",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Nifty 23800 CE", resp.data)

    def test_scenarios_post_with_empirical_var_shocks(self):
        resp = self.client.post(
            "/scenarios",
            data={
                "spot": "23750",
                "strike": "23750",
                "days": "5",
                "rate": "5.28",
                "iv": "22",
                "dividend": "0",
                "option_type": "call",
                "lot_size": "65",
                "contracts": "1",
                "nse_symbol": "NIFTY",
                "include_empirical": "1",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Black Swan", resp.data)
        self.assertIn(b"99% 5D VaR", resp.data)

    def test_api_v1_and_legacy_iv_rank(self):
        payload = {"current_iv": 24, "high_iv": 35, "low_iv": 12, "hv": 18, "days_below": 180}
        for prefix in ("/api/v1", "/api"):
            resp = self.client.post(f"{prefix}/iv-rank", json=payload)
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["regime"], "high")
            self.assertEqual(body["signal"], "sell_premium")

        bad = self.client.post("/api/v1/iv-rank", json={"current_iv": 20, "high_iv": 15, "low_iv": 20})
        self.assertEqual(bad.status_code, 400)

    def test_api_v1_and_legacy_theta_timing(self):
        payload = {"dte": 4, "premium": 180, "iv_rank": 60, "event_flag": "none"}
        for prefix in ("/api/v1", "/api"):
            resp = self.client.post(f"{prefix}/theta-timing", json=payload)
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["signal"], "optimal")

    def test_market_api_endpoints(self):
        for prefix in ("/api/v1", "/api"):
            sym_resp = self.client.get(f"{prefix}/market/symbols")
            self.assertEqual(sym_resp.status_code, 200)
            self.assertTrue(len(sym_resp.get_json()["symbols"]) >= 5)

            q_resp = self.client.get(f"{prefix}/market/quote?symbol=TCS")
            self.assertEqual(q_resp.status_code, 200)
            self.assertEqual(q_resp.get_json()["symbol"], "TCS")

            a_resp = self.client.get(f"{prefix}/market/analytics?symbol=RELIANCE")
            self.assertEqual(a_resp.status_code, 200)
            a_body = a_resp.get_json()
            self.assertEqual(a_body["symbol"], "RELIANCE")
            self.assertIn("volatility_cone", a_body)
            self.assertIn("tail_risk", a_body)
            self.assertIn("option_chain", a_body)
            self.assertEqual(len(a_body["option_chain"]["rows"]), 11)

            sr_resp = self.client.get(f"{prefix}/market/search?q=RELIANCE")
            self.assertEqual(sr_resp.status_code, 200)
            self.assertGreaterEqual(len(sr_resp.get_json()["results"]), 1)

            oc_resp = self.client.get(f"{prefix}/market/option-chain?symbol=NIFTY&days=7")
            self.assertEqual(oc_resp.status_code, 200)
            self.assertEqual(len(oc_resp.get_json()["rows"]), 11)

            s_resp = self.client.get(f"{prefix}/market/mcp-status")
            self.assertEqual(s_resp.status_code, 200)
            self.assertIn("servers", s_resp.get_json())

    def test_arena_start_and_move_flow(self):
        start_resp = self.client.post("/api/arena/start", json={"level": 1})
        self.assertEqual(start_resp.status_code, 200)
        state = start_resp.get_json()
        self.assertEqual(state["level"], 1)
        self.assertEqual(state["move"], 0)

        move_resp = self.client.post("/api/v1/arena/move", json={**state, "action": "sell_future"})
        self.assertEqual(move_resp.status_code, 200)
        next_state = move_resp.get_json()
        self.assertEqual(next_state["move"], 1)
        self.assertEqual(next_state["futures_held"], -65)

    def test_api_error_handlers(self):
        resp_404 = self.client.get("/api/v1/does-not-exist")
        self.assertEqual(resp_404.status_code, 404)
        self.assertIn("error", resp_404.get_json())

        resp_health = self.client.get("/api/v1/health")
        self.assertEqual(resp_health.status_code, 200)
        self.assertEqual(resp_health.get_json()["status"], "ok")


if __name__ == "__main__":
    unittest.main()
