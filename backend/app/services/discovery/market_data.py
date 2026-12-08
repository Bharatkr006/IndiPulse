from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd
import yfinance as yf

from app.core.logging import logger


INDEX_UNIVERSE = {
    "^NSEI": "Nifty 50",
    "^CRSLDX": "Nifty 500",
    "^INDIAVIX": "India VIX",
}


class MarketDataClient:
    """Fetches real Indian benchmark indices & listed IPO equity prices from Yahoo Finance."""

    @staticmethod
    def fetch_index_history(symbol: str, period: str = "6mo") -> pd.DataFrame:
        try:
            df = yf.Ticker(symbol).history(period=period, auto_adjust=False)
            if df is None or df.empty:
                return pd.DataFrame()
            df = df.reset_index()
            df["trade_date"] = pd.to_datetime(df["Date"]).dt.date
            return df
        except Exception as exc:
            logger.warning(f"Failed to fetch index {symbol}: {exc}")
            return pd.DataFrame()

    @classmethod
    def classify_regime(cls, ret_20d: Optional[float], ret_60d: Optional[float], vix: Optional[float] = None) -> str:
        if ret_20d is None and ret_60d is None:
            return "SIDEWAYS"
        r20 = ret_20d or 0.0
        r60 = ret_60d or 0.0
        if r20 >= 2.5 and r60 >= 3.0 and (vix is None or vix < 22.0):
            return "BULLISH"
        if r20 <= -2.5 or (r60 <= -4.0) or (vix is not None and vix >= 24.0):
            return "BEARISH"
        return "SIDEWAYS"

    @classmethod
    def fetch_market_snapshot(cls) -> Dict[str, Any]:
        snapshot: Dict[str, Any] = {
            "retrieved_at": datetime.now(timezone.utc),
            "indices": [],
            "regime": "SIDEWAYS",
            "nifty50_20d_ret_pct": None,
            "nifty500_20d_ret_pct": None,
            "india_vix": None,
        }
        vix_val: Optional[float] = None
        for sym, name in INDEX_UNIVERSE.items():
            df = cls.fetch_index_history(sym, period="6mo")
            if df.empty or len(df) < 2:
                continue
            closes = df["Close"].astype(float)
            latest = float(closes.iloc[-1])
            prev_1d = float(closes.iloc[-2])
            ret_1d = ((latest / prev_1d) - 1.0) * 100.0 if prev_1d else None
            ret_20d = ((latest / float(closes.iloc[-21])) - 1.0) * 100.0 if len(closes) > 20 else None
            ret_60d = ((latest / float(closes.iloc[-61])) - 1.0) * 100.0 if len(closes) > 60 else None
            rets = closes.pct_change().dropna()
            vol_20d = float(rets.tail(20).std() * np.sqrt(252) * 100.0) if len(rets) >= 10 else None
            if sym == "^INDIAVIX":
                vix_val = round(latest, 2)
                snapshot["india_vix"] = vix_val
            if sym == "^NSEI":
                snapshot["nifty50_20d_ret_pct"] = round(ret_20d, 2) if ret_20d is not None else None
            if sym == "^CRSLDX":
                snapshot["nifty500_20d_ret_pct"] = round(ret_20d, 2) if ret_20d is not None else None

            regime = cls.classify_regime(ret_20d, ret_60d, vix_val if sym != "^INDIAVIX" else latest)
            snapshot["indices"].append(
                {
                    "symbol": sym,
                    "name": name,
                    "trade_date": df["trade_date"].iloc[-1],
                    "close_value": round(latest, 2),
                    "return_1d_pct": round(ret_1d, 2) if ret_1d is not None else None,
                    "return_20d_pct": round(ret_20d, 2) if ret_20d is not None else None,
                    "return_60d_pct": round(ret_60d, 2) if ret_60d is not None else None,
                    "volatility_20d_pct": round(vol_20d, 2) if vol_20d is not None else None,
                    "regime": regime,
                }
            )

        n50 = next((i for i in snapshot["indices"] if i["symbol"] == "^NSEI"), None)
        if n50:
            snapshot["regime"] = cls.classify_regime(n50["return_20d_pct"], n50["return_60d_pct"], vix_val)
        return snapshot

    @staticmethod
    def fetch_listed_stock_performance(
        symbol: str,
        board_type: str,
        listing_date: Optional[date],
        issue_price: Optional[float],
    ) -> Optional[Dict[str, Any]]:
        if not symbol:
            return None
        candidates = [f"{symbol.upper()}.NS", f"{symbol.upper()}-SM.NS", f"{symbol.upper()}.BO"]
        if board_type == "SME":
            candidates = [f"{symbol.upper()}-SM.NS", f"{symbol.upper()}.NS", f"{symbol.upper()}.BO"]

        for ticker_sym in candidates:
            try:
                t = yf.Ticker(ticker_sym)
                start_dt = (listing_date - timedelta(days=3)) if listing_date else None
                df = t.history(start=start_dt.isoformat() if start_dt else None, period="2y" if not start_dt else None, auto_adjust=False)
                if df is None or df.empty:
                    continue
                df = df.reset_index()
                df["d"] = pd.to_datetime(df["Date"]).dt.date
                if listing_date:
                    after = df[df["d"] >= listing_date]
                    if not after.empty:
                        df = after.reset_index(drop=True)
                if df.empty:
                    continue

                open_p = float(df["Open"].iloc[0])
                close_p = float(df["Close"].iloc[0])
                curr_p = float(df["Close"].iloc[-1])
                actual_list_dt = df["d"].iloc[0]

                # Verify that the first available trading bar is genuinely near listing_date (<= 5 days).
                # Yahoo Finance often lacks historical bars for SME (-SM.NS) tickers and returns only today's bar.
                has_true_listing_bar = (
                    listing_date is None or abs((actual_list_dt - listing_date).days) <= 5
                )

                close_5d = float(df["Close"].iloc[min(4, len(df) - 1)]) if (has_true_listing_bar and len(df) >= 5) else None
                close_30d = float(df["Close"].iloc[min(21, len(df) - 1)]) if (has_true_listing_bar and len(df) >= 22) else None
                close_90d = float(df["Close"].iloc[min(62, len(df) - 1)]) if (has_true_listing_bar and len(df) >= 63) else None
                close_180d = float(df["Close"].iloc[min(125, len(df) - 1)]) if (has_true_listing_bar and len(df) >= 126) else None
                close_365d = float(df["Close"].iloc[min(251, len(df) - 1)]) if (has_true_listing_bar and len(df) >= 252) else None

                sector = None
                industry = None
                try:
                    full_info = t.info or {}
                    sector = full_info.get("sector")
                    industry = full_info.get("industry")
                except Exception:
                    pass

                def pct(val: Optional[float]) -> Optional[float]:
                    if val is None or not issue_price or issue_price <= 0:
                        return None
                    return round(((val / issue_price) - 1.0) * 100.0, 2)

                return {
                    "ticker_used": ticker_sym,
                    "listing_date": actual_list_dt if has_true_listing_bar else listing_date,
                    "listing_open_price": round(open_p, 2) if has_true_listing_bar else None,
                    "listing_close_price": round(close_p, 2) if has_true_listing_bar else None,
                    "listing_open_gain_pct": pct(open_p) if has_true_listing_bar else None,
                    "listing_close_gain_pct": pct(close_p) if has_true_listing_bar else None,
                    "return_5d_pct": pct(close_5d),
                    "return_30d_pct": pct(close_30d),
                    "return_90d_pct": pct(close_90d),
                    "return_180d_pct": pct(close_180d),
                    "return_365d_pct": pct(close_365d),
                    "current_price": round(curr_p, 2),
                    "current_return_pct": pct(curr_p),
                    "sector": sector,
                    "industry": industry,
                    "source": f"Yahoo Finance ({ticker_sym})",
                }
            except Exception:
                continue
        return None
