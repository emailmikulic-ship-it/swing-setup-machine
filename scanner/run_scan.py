#!/usr/bin/env python3
"""
Swing-Trading Setup-Maschine – Automatisierter Markt-Scanner.
Lädt 1× zentral Kursdaten (2J Tag -> Woche lokal berechnet), führt alle 5 Swing-Scanner aus,
berechnet Setup-Score, Trade-Rahmen (Entry/Stop/Ziel/CRV), Earnings-Warnungen,
27 Sektoren/Märkte, US-Makrodaten (FRED), Fear & Greed, VIX und 14-Tage-Fahrplan
und schreibt docs/data/latest.json + docs/data/charts.json.
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import math
import os
import time
import urllib.parse
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests
import yfinance as yf

try:
    from market_pulse import fetch_market_pulse, generate_demo_market_pulse
except ImportError:
    from scanner.market_pulse import fetch_market_pulse, generate_demo_market_pulse

warnings.filterwarnings("ignore")
os.environ["PYTHONWARNINGS"] = "ignore"
logging.getLogger("yfinance").setLevel(logging.CRITICAL)

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "docs" / "data"

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    )
}

# 102 dauerhafte internationale Favoriten
CUSTOM_TICKERS = [
    # Bestehende persönliche Favoriten (59)
    "REGN", "VST", "URW.PA", "APH", "PGR", "PRU", "AEP", "FTNT", "PANW", "CRWD",
    "MCK", "ANET", "TSM", "AVGO", "AEM", "AXP", "AON", "AAPL", "ETN", "BRK-B",
    "RBC", "COST", "JNJ", "UNH", "V", "PEP", "MSFT", "GOOGL", "AMZN", "PG",
    "ENB", "SHEL", "UBER", "EIN.DE", "DWS.DE", "GLE.PA", "ACA.PA", "EL.PA",
    "VIE.PA", "ENGI.PA", "PRY.MI", "SIE.DE", "BNP.PA", "FGA.PA", "TRN.MI",
    "RWE.DE", "ALV.DE", "ASML.AS", "NDA-FI.HE", "FHZN.SW", "PROT.OL", "ZURN.SW",
    "AENA.MC", "MSBHF", "D05.SI", "005930.KS", "HTHIY", "AYA.TO", "P2G.V",
    # US Tech & Versicherer / Europa / UK / Norwegen / Japan Ergänzungen (13)
    "NVDA", "META", "TSLA",
    "MUV2.DE", "HNR1.DE", "CS.PA",
    "AV.L", "LGEN.L", "ADM.L", "PRU.L",
    "GJF.OL", "STB.OL", "8058.T",
    # Japan (10)
    "7203.T", "6758.T", "8035.T", "6861.T", "7974.T",
    "8306.T", "9983.T", "4063.T", "6367.T", "6098.T",
    # Kanada (5)
    "RY.TO", "SHOP.TO", "CSU.TO", "CNR.TO", "BN.TO",
    # Singapur (5)
    "O39.SI", "U11.SI", "Z74.SI", "C6L.SI", "BN4.SI",
    # Südkorea (5)
    "000660.KS", "005380.KS", "035420.KS", "000270.KS", "105560.KS",
    # China / Hongkong (5)
    "2318.HK", "0700.HK", "9988.HK", "1211.HK", "1810.HK",
]

KNOWN_COMPANY_NAMES = {
    "REGN": "Regeneron Pharmaceuticals", "VST": "Vistra Corp.", "URW.PA": "Unibail-Rodamco-Westfield",
    "APH": "Amphenol", "PGR": "Progressive Corp.", "PRU": "Prudential Financial (US)",
    "AEP": "American Electric Power", "FTNT": "Fortinet", "PANW": "Palo Alto Networks",
    "CRWD": "CrowdStrike", "MCK": "McKesson", "ANET": "Arista Networks",
    "TSM": "TSMC", "AVGO": "Broadcom", "AEM": "Agnico Eagle Mines",
    "AXP": "American Express", "AON": "Aon", "AAPL": "Apple", "ETN": "Eaton",
    "BRK-B": "Berkshire Hathaway", "RBC": "RBC Bearings", "COST": "Costco Wholesale",
    "JNJ": "Johnson & Johnson", "UNH": "UnitedHealth Group", "V": "Visa",
    "PEP": "PepsiCo", "MSFT": "Microsoft", "GOOGL": "Alphabet (Google)", "AMZN": "Amazon",
    "PG": "Procter & Gamble", "ENB": "Enbridge", "SHEL": "Shell", "UBER": "Uber Technologies",
    "EIN.DE": "Einhell Germany", "DWS.DE": "DWS Group", "GLE.PA": "Société Générale",
    "ACA.PA": "Crédit Agricole", "EL.PA": "EssilorLuxottica", "VIE.PA": "Veolia",
    "ENGI.PA": "Engie", "PRY.MI": "Prysmian", "SIE.DE": "Siemens", "BNP.PA": "BNP Paribas",
    "FGA.PA": "Figeac Aéro", "TRN.MI": "Terna", "RWE.DE": "RWE", "ALV.DE": "Allianz",
    "ASML.AS": "ASML Holding", "NDA-FI.HE": "Nordea Bank", "FHZN.SW": "Flughafen Zürich",
    "PROT.OL": "Protector Forsikring", "ZURN.SW": "Zurich Insurance", "AENA.MC": "Aena",
    "MSBHF": "Mitsubishi Corp. (ADR)", "D05.SI": "DBS Group", "005930.KS": "Samsung Electronics",
    "HTHIY": "Hitachi (ADR)", "AYA.TO": "Aya Gold & Silver", "P2G.V": "P2 Gold",
    "MUV2.DE": "Münchener Rück (Munich Re)", "HNR1.DE": "Hannover Rück", "CS.PA": "AXA",
    "AV.L": "Aviva", "LGEN.L": "Legal & General", "ADM.L": "Admiral Group",
    "PRU.L": "Prudential plc (UK)", "GJF.OL": "Gjensidige Forsikring", "STB.OL": "Storebrand",
    "8058.T": "Mitsubishi Corp. (Tokio)",
    "7203.T": "Toyota Motor", "6758.T": "Sony Group", "8035.T": "Tokyo Electron",
    "6861.T": "Keyence", "7974.T": "Nintendo", "8306.T": "Mitsubishi UFJ Financial",
    "9983.T": "Fast Retailing (Uniqlo)", "4063.T": "Shin-Etsu Chemical",
    "6367.T": "Daikin Industries", "6098.T": "Recruit Holdings",
    "RY.TO": "Royal Bank of Canada", "SHOP.TO": "Shopify", "CSU.TO": "Constellation Software",
    "CNR.TO": "Canadian National Railway", "BN.TO": "Brookfield Corp.",
    "O39.SI": "OCBC Bank", "U11.SI": "United Overseas Bank", "Z74.SI": "Singtel",
    "C6L.SI": "Singapore Airlines", "BN4.SI": "Keppel Ltd.",
    "000660.KS": "SK Hynix", "005380.KS": "Hyundai Motor", "035420.KS": "NAVER",
    "000270.KS": "Kia Corp.", "105560.KS": "KB Financial Group",
    "2318.HK": "Ping An Insurance", "0700.HK": "Tencent Holdings", "9988.HK": "Alibaba Group",
    "1211.HK": "BYD Company", "1810.HK": "Xiaomi Corp.",
    "NVDA": "NVIDIA", "META": "Meta Platforms", "TSLA": "Tesla",
    "SAP.DE": "SAP", "DTE.DE": "Deutsche Telekom", "MBG.DE": "Mercedes-Benz Group",
    "BMW.DE": "BMW", "BAS.DE": "BASF", "VOW3.DE": "Volkswagen", "DTG.DE": "Daimler Truck",
    "OR.PA": "L'Oréal", "MC.PA": "LVMH", "TTE.PA": "TotalEnergies",
    "SAN.PA": "Sanofi", "AIR.PA": "Airbus", "DG.PA": "Vinci",
}

SEARCH_ALIASES: dict[str, list[str]] = {
    "GOOGL": ["Google", "Alphabet", "GOOG"],
    "PROT.OL": ["Protektor", "Protector", "Protector Forsikring"],
    "MUV2.DE": ["Munich Re", "Münchener Rück", "Muenchner Rueck"],
    "HNR1.DE": ["Hannover Re", "Hannover Rück", "Hannover Rueck"],
    "ALV.DE": ["Allianz"],
    "CS.PA": ["AXA"],
    "AV.L": ["Aviva"],
    "LGEN.L": ["Legal & General", "L&G", "Legal and General"],
    "ADM.L": ["Admiral", "Admiral Group"],
    "PRU.L": ["Prudential UK", "Prudential London", "Prudential plc"],
    "PRU": ["Prudential US", "Prudential Financial"],
    "PGR": ["Progressive"],
    "GJF.OL": ["Gjensidige", "Gjensidige Forsikring"],
    "STB.OL": ["Storebrand"],
    "8058.T": ["Mitsubishi", "Mitsubishi Corp", "Mitsubishi Tokio"],
    "MSBHF": ["Mitsubishi ADR", "Mitsubishi Corp ADR"],
    "META": ["Facebook", "Meta"],
    "BRK-B": ["Berkshire", "Buffett"],
    "ZURN.SW": ["Zürich", "Zurich"],
    "FHZN.SW": ["Flughafen Zürich", "Zurich Airport"],
    "EIN.DE": ["Einhell"],
    "005930.KS": ["Samsung"],
    "0700.HK": ["Tencent"],
    "9988.HK": ["Alibaba"],
    "1211.HK": ["BYD"],
    "1810.HK": ["Xiaomi"],
}

FALLBACK_SP500 = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "BRK-B", "UNH", "JNJ", "PG"]
FALLBACK_DAX = ["SIE.DE", "ALV.DE", "MUV2.DE", "HNR1.DE", "SAP.DE", "RWE.DE", "DTE.DE", "MBG.DE", "BMW.DE", "BAS.DE", "VOW3.DE", "DTG.DE"]
FALLBACK_CAC = ["OR.PA", "MC.PA", "TTE.PA", "SAN.PA", "AIR.PA", "CS.PA", "EL.PA", "VIE.PA", "DG.PA", "GLE.PA", "BNP.PA"]

SECTOR_GROUPS = [
    (
        "US-Sektoren & Schlüsselbranchen",
        [
            ("SMH", "Semiconductors / Halbleiter"),
            ("XLK", "Technologie"),
            ("ITA", "Rüstung / Defense"),
            ("XLE", "Energy / Energie"),
            ("XLV", "Healthcare / Gesundheit"),
            ("XBI", "Biotech"),
            ("XLU", "Utilities / Versorger"),
            ("XLF", "Finanzen / Banken"),
            ("XLI", "Industrie"),
            ("XLY", "Zyklischer Konsum"),
            ("XLP", "Basiskonsum (Defensiv)"),
            ("XLC", "Kommunikation"),
            ("XLB", "Rohstoffe / Materials"),
            ("XLRE", "Immobilien (REITs)"),
        ],
    ),
    (
        "Edelmetalle, Rohstoffe & Makro-Treiber",
        [
            ("GLD", "Gold"),
            ("SLV", "Silber"),
            ("COPX", "Kupfer (Copper)"),
            ("URA", "Uran / Nuclear"),
            ("USO", "Rohöl (WTI)"),
            ("DX-Y.NYB", "US-Dollar Index (DXY)"),
            ("TLT", "US-Anleihen (20J)"),
            ("BTC-USD", "Bitcoin"),
        ],
    ),
    (
        "Welt-Leitindizes",
        [
            ("^GSPC", "S&P 500 (USA)"),
            ("^NDX", "Nasdaq 100 (Tech)"),
            ("^GDAXI", "DAX 40 (Deutschland)"),
            ("^N225", "Nikkei 225 (Japan)"),
            ("^HSI", "Hang Seng (China/HK)"),
        ],
    ),
]

FOMC_DECISION_DATES = {
    date(2025, 1, 29): False, date(2025, 3, 19): True, date(2025, 5, 7): False,
    date(2025, 6, 18): True, date(2025, 7, 30): False, date(2025, 9, 17): True,
    date(2025, 10, 29): False, date(2025, 12, 10): True,
    date(2026, 1, 28): False, date(2026, 3, 18): True, date(2026, 4, 29): False,
    date(2026, 6, 17): True, date(2026, 7, 29): False, date(2026, 9, 16): True,
    date(2026, 10, 28): False, date(2026, 12, 9): True,
    date(2027, 1, 27): False, date(2027, 3, 17): True, date(2027, 4, 28): False,
    date(2027, 6, 16): True, date(2027, 7, 28): False, date(2027, 9, 15): True,
    date(2027, 10, 27): False, date(2027, 12, 8): True,
}

US_CPI_DATES_2026 = {
    date(2026, 1, 13), date(2026, 2, 11), date(2026, 3, 11), date(2026, 4, 10),
    date(2026, 5, 12), date(2026, 6, 10), date(2026, 7, 14), date(2026, 8, 12),
    date(2026, 9, 11), date(2026, 10, 14), date(2026, 11, 12), date(2026, 12, 10),
}

WEEKDAY_DE = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


def _clean_float(val, digits=2):
    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return None
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, digits)
    except Exception:
        return None


def tradingview_symbol(ticker: str) -> str:
    t = ticker.strip().upper()
    special_map = {
        "^GSPC": "SP:SPX",
        "^NDX": "NASDAQ:NDX",
        "^GDAXI": "XETR:DAX",
        "^N225": "TSE:NI225",
        "^HSI": "HSI:HSI",
        "DX-Y.NYB": "TVC:DXY",
        "BTC-USD": "BITSTAMP:BTCUSD",
    }
    if t in special_map:
        return special_map[t]
    exchange_map = {
        ".DE": "XETR", ".PA": "EURONEXT", ".AS": "EURONEXT", ".BR": "EURONEXT",
        ".MI": "MIL", ".MC": "BME", ".SW": "SIX", ".HE": "OMXHEX", ".OL": "OSL",
        ".TO": "TSX", ".V": "TSXV", ".SI": "SGX", ".KS": "KRX", ".L": "LSE",
        ".T": "TSE", ".HK": "HKEX",
    }
    for suffix, exch in exchange_map.items():
        if t.endswith(suffix):
            base = t[: -len(suffix)].replace("-", "_")
            if suffix == ".HK":
                base = base.lstrip("0") or base
            return f"{exch}:{base}"
    return t.replace("-", ".")


def tradingview_url(ticker: str) -> str:
    tv_sym = tradingview_symbol(ticker)
    return f"https://www.tradingview.com/chart/?symbol={urllib.parse.quote(tv_sym, safe='')}"


def infer_currency(ticker: str, explicit_currency: str | None = None) -> str:
    if explicit_currency:
        raw = str(explicit_currency).strip()
        if raw in ("GBp", "GBX", "GBx") or raw.upper() == "GBX":
            return "GBp"
        cur = raw.upper()
        if cur in ("EUR", "USD", "CHF", "NOK", "CAD", "SGD", "KRW", "GBP", "JPY", "HKD"):
            return cur
    t = ticker.upper()
    if any(t.endswith(ext) for ext in (".DE", ".PA", ".AS", ".MI", ".MC", ".HE", ".BR", ".VI")):
        return "EUR"
    if t.endswith(".SW"):
        return "CHF"
    if t.endswith(".OL"):
        return "NOK"
    if t.endswith(".TO") or t.endswith(".V"):
        return "CAD"
    if t.endswith(".SI"):
        return "SGD"
    if t.endswith(".KS") or t.endswith(".KQ"):
        return "KRW"
    if t.endswith(".L"):
        # London Stock Exchange Aktien (z.B. AV.L, LGEN.L, ADM.L, PRU.L) notieren bei Yahoo in Pence (GBp)
        return "GBp"
    if t.endswith(".T"):
        return "JPY"
    if t.endswith(".HK"):
        return "HKD"
    return "USD"


def get_eur_rate(currency: str, fx_rates: dict[str, float]) -> float:
    if currency in ("GBp", "GBX", "GBx"):
        return fx_rates.get("GBp", fx_rates.get("GBP", 1.18) / 100.0)
    return fx_rates.get(currency, fx_rates.get("USD", 0.92))


def extract_ticker_df(data: pd.DataFrame | None, ticker: str) -> pd.DataFrame | None:
    if data is None or data.empty:
        return None
    if isinstance(data.columns, pd.MultiIndex):
        lvl0 = data.columns.get_level_values(0)
        lvl1 = data.columns.get_level_values(1)
        if ticker in lvl0:
            sub = data[ticker]
        elif ticker in lvl1:
            sub = data.xs(ticker, axis=1, level=1)
        else:
            t_up = str(ticker).upper()
            m0 = next((x for x in lvl0.unique() if str(x).upper() == t_up), None)
            m1 = next((x for x in lvl1.unique() if str(x).upper() == t_up), None)
            if m0 is not None:
                sub = data[m0]
            elif m1 is not None:
                sub = data.xs(m1, axis=1, level=1)
            elif len(lvl1.unique()) == 1 and "Close" in lvl0:
                sub = data.droplevel(1, axis=1)
            elif len(lvl0.unique()) == 1 and "Close" in lvl1:
                sub = data.droplevel(0, axis=1)
            else:
                return None
        return None if isinstance(sub, pd.Series) else sub
    return data if "Close" in data.columns else None


# ------------------------------------------------------------------------------
# Indikatoren
# ------------------------------------------------------------------------------
def calc_ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False).mean()


def calc_rsi(close: pd.Series, length: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.where(delta > 0, 0.0).rolling(window=length).mean()
    loss = (-delta.where(delta < 0, 0.0)).rolling(window=length).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100.0 - (100.0 / (1.0 + rs))


def calc_atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    high, low, close = df["High"], df["Low"], df["Close"]
    tr = pd.concat(
        [high - low, (high - close.shift(1)).abs(), (low - close.shift(1)).abs()],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / length, adjust=False).mean()


def calc_adx(df: pd.DataFrame, length: int = 14) -> pd.Series:
    high, low, close = df["High"], df["Low"], df["Close"]
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=df.index)
    tr = pd.concat(
        [high - low, (high - close.shift(1)).abs(), (low - close.shift(1)).abs()],
        axis=1,
    ).max(axis=1)
    atr = tr.ewm(alpha=1.0 / length, adjust=False).mean().replace(0, np.nan)
    plus_di = 100.0 * plus_dm.ewm(alpha=1.0 / length, adjust=False).mean() / atr
    minus_di = 100.0 * minus_dm.ewm(alpha=1.0 / length, adjust=False).mean() / atr
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.ewm(alpha=1.0 / length, adjust=False).mean()


def calc_willr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    high_max = df["High"].rolling(length).max()
    low_min = df["Low"].rolling(length).min()
    return -100.0 * ((high_max - df["Close"]) / (high_max - low_min).replace(0, np.nan))


def resample_weekly(df_d: pd.DataFrame) -> pd.DataFrame:
    agg = {"Open": "first", "High": "max", "Low": "min", "Close": "last"}
    if "Volume" in df_d.columns:
        agg["Volume"] = "sum"
    return df_d.resample("W-FRI").agg(agg).dropna(subset=["High", "Low", "Close"])


# ------------------------------------------------------------------------------
# Ticker-Universum
# ------------------------------------------------------------------------------
def fetch_universe() -> tuple[list[str], dict[str, list[str]], dict[str, str], dict[str, str]]:
    names = dict(KNOWN_COMPANY_NAMES)
    sectors: dict[str, str] = {}

    def _sp500():
        try:
            resp = requests.get("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies", headers=HTTP_HEADERS, timeout=15)
            for tbl in pd.read_html(io.StringIO(resp.text)):
                if "Symbol" in tbl.columns and len(tbl) >= 400:
                    out = set()
                    for _, row in tbl.iterrows():
                        raw_t = row.get("Symbol")
                        if pd.isna(raw_t):
                            continue
                        t = str(raw_t).strip().replace(".", "-")
                        if not t:
                            continue
                        out.add(t)
                        if "Security" in tbl.columns and pd.notna(row.get("Security")):
                            names.setdefault(t, str(row["Security"]).strip())
                        if "GICS Sector" in tbl.columns and pd.notna(row.get("GICS Sector")):
                            sectors.setdefault(t, str(row["GICS Sector"]).strip())
                    return sorted(out)
        except Exception:
            pass
        return FALLBACK_SP500

    def _dax():
        try:
            resp = requests.get("https://en.wikipedia.org/wiki/DAX", headers=HTTP_HEADERS, timeout=15)
            for tbl in pd.read_html(io.StringIO(resp.text)):
                for col in ("Ticker", "Ticker symbol", "Symbol"):
                    if col in tbl.columns and 30 <= len(tbl) <= 50:
                        name_col = next((c for c in ("Company", "Name", "Security") if c in tbl.columns), None)
                        out = []
                        for _, row in tbl.iterrows():
                            raw_t = row.get(col)
                            if pd.isna(raw_t):
                                continue
                            v = str(raw_t).strip()
                            if not v or v == "nan":
                                continue
                            t = v if "." in v else f"{v}.DE"
                            out.append(t)
                            if name_col and pd.notna(row.get(name_col)):
                                names.setdefault(t, str(row[name_col]).strip())
                        if any(x.endswith(".DE") for x in out):
                            return sorted(set(out))
        except Exception:
            pass
        return FALLBACK_DAX

    def _cac():
        try:
            resp = requests.get("https://en.wikipedia.org/wiki/CAC_40", headers=HTTP_HEADERS, timeout=15)
            for tbl in pd.read_html(io.StringIO(resp.text)):
                for col in ("Ticker", "Ticker symbol", "Symbol"):
                    if col in tbl.columns and 30 <= len(tbl) <= 50:
                        name_col = next((c for c in ("Company", "Name", "Security") if c in tbl.columns), None)
                        out = []
                        for _, row in tbl.iterrows():
                            raw_t = row.get(col)
                            if pd.isna(raw_t):
                                continue
                            v = str(raw_t).strip()
                            if not v or v == "nan":
                                continue
                            t = v if "." in v else f"{v}.PA"
                            out.append(t)
                            if name_col and pd.notna(row.get(name_col)):
                                names.setdefault(t, str(row[name_col]).strip())
                        if any(x.endswith(".PA") for x in out):
                            return sorted(set(out))
        except Exception:
            pass
        return FALLBACK_CAC

    sp500 = _sp500()
    dax = _dax()
    cac = _cac()
    custom = sorted(set(CUSTOM_TICKERS))

    membership: dict[str, list[str]] = {}
    for label, lst in [("S&P 500", sp500), ("DAX 40", dax), ("CAC 40", cac), ("Favorit", custom)]:
        for t in lst:
            membership.setdefault(t, []).append(label)

    return sorted(membership.keys()), membership, names, sectors


def fetch_fx_rates() -> dict[str, float]:
    defaults = {
        "EUR": 1.0, "USD": 0.92, "CHF": 1.06, "NOK": 0.085, "CAD": 0.67,
        "SGD": 0.69, "KRW": 0.00067, "GBP": 1.18, "GBp": 0.0118, "JPY": 0.0061, "HKD": 0.118,
    }
    pairs = {
        "USD": "EURUSD=X", "CHF": "EURCHF=X", "NOK": "EURNOK=X",
        "CAD": "EURCAD=X", "SGD": "EURSGD=X", "KRW": "EURKRW=X",
        "GBP": "EURGBP=X", "JPY": "EURJPY=X", "HKD": "EURHKD=X",
    }
    rates = dict(defaults)
    try:
        fx_df = yf.download(list(pairs.values()), period="5d", interval="1d", group_by="ticker", progress=False)
        for cur, sym in pairs.items():
            sub = extract_ticker_df(fx_df, sym)
            if sub is not None and not sub["Close"].dropna().empty:
                val = float(sub["Close"].dropna().iloc[-1])
                if val > 0:
                    rates[cur] = 1.0 / val
    except Exception:
        pass
    rates["GBp"] = rates["GBP"] / 100.0
    return rates


def download_daily_chunked(tickers: list[str], chunk_size: int = 120) -> dict[str, pd.DataFrame]:
    """Lädt 2 Jahre Tagesdaten robust in Chunks herunter -> 1 Download reicht für Tag, Woche & SMA 200."""
    out: dict[str, pd.DataFrame] = {}
    for i in range(0, len(tickers), chunk_size):
        chunk = tickers[i : i + chunk_size]
        print(f"  Lade Kursdaten Chunk {i // chunk_size + 1}/{(len(tickers) - 1) // chunk_size + 1} ({len(chunk)} Ticker)...")
        try:
            raw = yf.download(chunk, period="2y", interval="1d", group_by="ticker", progress=False, threads=True)
            for t in chunk:
                sub = extract_ticker_df(raw, t)
                if sub is not None and not sub.empty:
                    clean = sub.dropna(subset=["Open", "High", "Low", "Close"]).copy()
                    if len(clean) >= 60:
                        out[t] = clean
        except Exception as e:
            print(f"  Warnung Chunk {i}: {e}")
    return out


# ------------------------------------------------------------------------------
# Swing-Analyse (Auto-Fibo, Offene Gaps, Fokuszonen, Trendkanal)
# ------------------------------------------------------------------------------
def analyze_swing_zones(df_d: pd.DataFrame, df_w: pd.DataFrame | None, lookback: int = 120, zone_tol_pct: float = 2.0):
    if df_d is None or len(df_d) < 45:
        return None
    win = df_d.iloc[-min(lookback, len(df_d)) :]
    last_close = float(df_d["Close"].iloc[-1])
    swing_high = float(win["High"].max())
    swing_low = float(win["Low"].min())
    idx_high = win["High"].idxmax()
    idx_low = win["Low"].idxmin()
    span = swing_high - swing_low
    if swing_low <= 0 or (span / swing_low) < 0.08:
        return None

    direction = "up" if idx_low < idx_high else "down"
    if direction == "up":
        fibos = {
            "38,2%": swing_high - 0.382 * span,
            "50,0%": swing_high - 0.500 * span,
            "61,8%": swing_high - 0.618 * span,
            "78,6%": swing_high - 0.786 * span,
        }
        extensions = {
            "127,2%": swing_low + 1.272 * span,
            "161,8%": swing_low + 1.618 * span,
        }
    else:
        fibos = {
            "38,2%": swing_low + 0.382 * span,
            "50,0%": swing_low + 0.500 * span,
            "61,8%": swing_low + 0.618 * span,
            "78,6%": swing_low + 0.786 * span,
        }
        extensions = {
            "127,2%": max(0.01, swing_high - 1.272 * span),
            "161,8%": max(0.01, swing_high - 1.618 * span),
        }

    # Offene Tages-Gaps (>= 1.0%)
    open_gaps = []
    highs = win["High"].to_numpy(dtype=float)
    lows = win["Low"].to_numpy(dtype=float)
    dates = win.index
    n_w = len(win)
    for i in range(1, n_w):
        if lows[i] > highs[i - 1] and ((lows[i] - highs[i - 1]) / highs[i - 1]) >= 0.01:
            sub_min = float(lows[i + 1 :].min()) if i + 1 < n_w else lows[i]
            rem_top = min(lows[i], sub_min)
            if rem_top > highs[i - 1] * 1.001:
                open_gaps.append({"type": "up", "low": float(highs[i - 1]), "high": float(rem_top), "date": pd.Timestamp(dates[i]).strftime("%Y-%m-%d")})
        elif highs[i] < lows[i - 1] and ((lows[i - 1] - highs[i]) / lows[i - 1]) >= 0.01:
            sub_max = float(highs[i + 1 :].max()) if i + 1 < n_w else highs[i]
            rem_bot = max(highs[i], sub_max)
            if rem_bot < lows[i - 1] * 0.999:
                open_gaps.append({"type": "down", "low": float(rem_bot), "high": float(lows[i - 1]), "date": pd.Timestamp(dates[i]).strftime("%Y-%m-%d")})
    open_gaps = open_gaps[-3:]

    sma200_val = float(df_d["Close"].rolling(200).mean().iloc[-1]) if len(df_d) >= 200 else None
    ema50_d_val = float(calc_ema(df_d["Close"], 50).iloc[-1]) if len(df_d) >= 50 else None
    ema50_w_val = None
    weekly_pivots = []
    if df_w is not None and len(df_w) >= 20:
        ema50_w_val = float(calc_ema(df_w["Close"], 50).iloc[-1])
        w_sub = df_w.iloc[-min(65, len(df_w)) :]
        if len(w_sub) >= 7:
            rmin = w_sub["Low"].rolling(5, center=True).min()
            rmax = w_sub["High"].rolling(5, center=True).max()
            weekly_pivots = [float(x) for x in (w_sub.loc[w_sub["Low"] == rmin, "Low"].dropna().tolist()[-4:] + w_sub.loc[w_sub["High"] == rmax, "High"].dropna().tolist()[-4:])]

    # Linearer Regressions-Trendkanal (60T)
    ch_len = min(60, len(df_d))
    ch_df = df_d.iloc[-ch_len:]
    x = np.arange(ch_len, dtype=float)
    y = ch_df["Close"].to_numpy(dtype=float)
    slope, intercept = np.polyfit(x, y, 1)
    mid = slope * x + intercept
    sd = float(np.std(y - mid))
    upper = mid + 2.0 * sd
    lower = mid - 2.0 * sd

    def _near(level):
        return level is not None and not pd.isna(level) and level > 0 and (abs(last_close - level) / last_close) * 100.0 <= zone_tol_pct

    signals = []
    zone_levels = []
    for lbl, lvl in fibos.items():
        if _near(lvl):
            signals.append(f"⭐ Fibo {lbl}" if lbl == "61,8%" else f"Fibo {lbl}")
            zone_levels.append(lvl)
    if _near(sma200_val):
        signals.append("SMA 200")
        zone_levels.append(sma200_val)
    if _near(ema50_w_val):
        signals.append("Wochen-EMA 50")
        zone_levels.append(ema50_w_val)
    if _near(ema50_d_val):
        signals.append("Tages-EMA 50")
        zone_levels.append(ema50_d_val)
    near_piv = [p for p in weekly_pivots if _near(p)]
    if near_piv:
        signals.append("Wochen-Support")
        zone_levels.append(float(np.mean(near_piv)))
    for g in open_gaps:
        tol_abs = last_close * (zone_tol_pct / 100.0)
        if (g["low"] - tol_abs) <= last_close <= (g["high"] + tol_abs):
            lbl = "Offenes Up-Gap" if g["type"] == "up" else "Offenes Down-Gap"
            if lbl not in signals:
                signals.append(lbl)
                zone_levels.append((g["low"] + g["high"]) / 2.0)
    if slope > 0 and _near(float(lower[-1])):
        signals.append("Trendkanal-Unterkante")
        zone_levels.append(float(lower[-1]))

    focus_band = None
    if zone_levels:
        ctr = float(np.mean(zone_levels))
        focus_band = [min(min(zone_levels), ctr * 0.99), max(max(zone_levels), ctr * 1.01)]

    return {
        "direction": direction,
        "swing_high": swing_high,
        "swing_low": swing_low,
        "fibos": fibos,
        "extensions": extensions,
        "open_gaps": open_gaps,
        "channel": {
            "start_date": pd.Timestamp(ch_df.index[0]).strftime("%Y-%m-%d"),
            "end_date": pd.Timestamp(ch_df.index[-1]).strftime("%Y-%m-%d"),
            "upper_start": float(upper[0]),
            "upper_end": float(upper[-1]),
            "lower_start": float(lower[0]),
            "lower_end": float(lower[-1]),
            "slope": float(slope),
        },
        "signals": signals,
        "focus_band": focus_band,
        "score": len(signals),
    }


# ------------------------------------------------------------------------------
# Bullische Chartformationen (Doppelboden W, Bullenflagge, Inverse SKS)
# ------------------------------------------------------------------------------
def _dedup_line_points(points: list[dict]) -> list[dict]:
    """Sortiert Linienpunkte chronologisch und entfernt doppelte Daten (für Lightweight Charts)."""
    by_t: dict[str, float] = {}
    for pt in points:
        t = pt.get("t")
        v = pt.get("v")
        if t and v is not None and not (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
            by_t[t] = float(v)
    return [{"t": t, "v": by_t[t]} for t in sorted(by_t.keys())]


def _find_pivots(arr: np.ndarray, order: int = 3, mode: str = "low") -> list[int]:
    n = len(arr)
    pivots: list[int] = []
    for i in range(order, n - order):
        win = arr[i - order : i + order + 1]
        if mode == "low":
            if int(np.argmin(win)) == order:
                pivots.append(i)
        else:
            if int(np.argmax(win)) == order:
                pivots.append(i)
    return pivots


def detect_double_bottom(df_d: pd.DataFrame) -> dict | None:
    if df_d is None or len(df_d) < 45:
        return None
    win = df_d.iloc[-min(110, len(df_d)) :]
    n = len(win)
    highs = win["High"].to_numpy(dtype=float)
    lows = win["Low"].to_numpy(dtype=float)
    closes = win["Close"].to_numpy(dtype=float)
    dates = [pd.Timestamp(d).strftime("%Y-%m-%d") for d in win.index]
    last_close = float(closes[-1])

    piv_lows = _find_pivots(lows, order=3, mode="low")
    if len(piv_lows) < 2:
        return None

    best = None
    best_rank = (-1, -1.0)
    for idx_a in range(len(piv_lows)):
        i1 = piv_lows[idx_a]
        for idx_b in range(idx_a + 1, len(piv_lows)):
            i2 = piv_lows[idx_b]
            span_bars = i2 - i1
            if span_bars < 10 or span_bars > 58:
                continue
            if (n - 1 - i2) > 28:
                continue
            low1, low2 = float(lows[i1]), float(lows[i2])
            min_low = min(low1, low2)
            if min_low <= 0:
                continue
            sym_diff = abs(low2 - low1) / min_low
            if sym_diff > 0.045:
                continue

            # Vorheriger Rückgang in Boden 1
            pre_start = max(0, i1 - 25)
            pre_rel = int(np.argmax(highs[pre_start : i1 + 1]))
            pre_i = pre_start + pre_rel
            pre_high = float(highs[pre_i])
            if pre_high < low1 * 1.06:
                continue

            # Zwischenhoch (Nackenlinie) zwischen i1 und i2
            if i2 - i1 < 3:
                continue
            im = i1 + 1 + int(np.argmax(highs[i1 + 1 : i2]))
            peak = float(highs[im])
            if peak <= max(low1, low2) or (peak - min_low) / min_low < 0.06:
                continue

            # Kein deutlicher Bruch unter den Doppelboden nach i2
            if float(closes[i2:].min()) < min_low * 0.98:
                continue
            if i2 - i1 > 6 and float(lows[i1 + 3 : i2 - 2].min()) < min_low * 0.985:
                continue

            # Aktueller Kurs steigt Richtung Nackenlinie oder bricht gerade aus
            if last_close < min_low + 0.55 * (peak - min_low):
                continue
            if last_close > peak * 1.08:
                continue

            confirmed = bool(last_close >= peak * 0.995)
            rank = (1 if confirmed else 0, i2 - sym_diff * 100.0)
            if rank > best_rank:
                best_rank = rank
                contour_pts = [
                    {"t": dates[pre_i], "v": pre_high},
                    {"t": dates[i1], "v": low1},
                    {"t": dates[im], "v": peak},
                    {"t": dates[i2], "v": low2},
                    {"t": dates[-1], "v": last_close},
                ]
                best = {
                    "code": "double_bottom",
                    "label": "Doppelboden (W)",
                    "confirmed": confirmed,
                    "status": "Ausbruch" if confirmed else "Nah an Nackenlinie",
                    "neckline_price": peak,
                    "neckline": _dedup_line_points([
                        {"t": dates[i1], "v": peak},
                        {"t": dates[-1], "v": peak},
                    ]),
                    "contour": _dedup_line_points(contour_pts),
                    "target": peak + (peak - min_low),
                }
    return best


def detect_bull_flag(df_d: pd.DataFrame) -> dict | None:
    if df_d is None or len(df_d) < 35:
        return None
    win = df_d.iloc[-min(55, len(df_d)) :]
    n = len(win)
    highs = win["High"].to_numpy(dtype=float)
    lows = win["Low"].to_numpy(dtype=float)
    closes = win["Close"].to_numpy(dtype=float)
    dates = [pd.Timestamp(d).strftime("%Y-%m-%d") for d in win.index]
    last_close = float(closes[-1])

    best = None
    best_score = -1.0
    for flag_len in range(6, 21):
        f_start = n - flag_len
        if f_start < 10:
            continue
        # Fahnenmast-Hoch rund um f_start
        peak_lo = max(5, f_start - 2)
        peak_hi = min(n - 5, f_start + 2)
        if peak_hi <= peak_lo:
            continue
        pole_high_i = peak_lo + int(np.argmax(highs[peak_lo : peak_hi + 1]))
        pole_win_start = max(0, pole_high_i - 22)
        if pole_high_i - pole_win_start < 5:
            continue
        pole_low_i = pole_win_start + int(np.argmin(lows[pole_win_start:pole_high_i]))
        if pole_high_i - pole_low_i < 4:
            continue

        pole_low = float(lows[pole_low_i])
        pole_high = float(highs[pole_high_i])
        if pole_low <= 0:
            continue
        pole_gain = (pole_high - pole_low) / pole_low
        if pole_gain < 0.09:
            continue

        fl_start = pole_high_i
        fl_end = n - 1
        fl_len = fl_end - fl_start + 1
        if fl_len < 6 or fl_len > 22:
            continue

        # Flaggen-Kanal auf Bars ohne evtl. frischen Ausbruchstag schätzen
        fit_len = fl_len - 1 if fl_len >= 7 else fl_len
        fx = np.arange(fit_len, dtype=float)
        fh = highs[fl_start : fl_start + fit_len]
        fl = lows[fl_start : fl_start + fit_len]
        fc = closes[fl_start : fl_start + fit_len]
        slope, intercept = np.polyfit(fx, fc, 1)
        norm_slope = slope / pole_high
        if not (-0.012 <= norm_slope <= 0.0025):
            continue

        mid_fit = slope * fx + intercept
        up_off = float(np.max(fh - mid_fit))
        lo_off = float(np.min(fl - mid_fit))
        up_0 = float(intercept + up_off)
        up_end = float(slope * (fl_len - 1) + intercept + up_off)
        lo_0 = float(intercept + lo_off)
        lo_end = float(slope * (fl_len - 1) + intercept + lo_off)

        flag_min = float(lows[fl_start:].min())
        retrace = (pole_high - flag_min) / max(1e-9, pole_high - pole_low)
        if retrace > 0.50 or (pole_high - flag_min) / pole_high < 0.018:
            continue

        chan_width = (up_end - lo_end) / pole_high
        if chan_width <= 0.005 or chan_width > 0.11:
            continue

        # Schlusskurs muss innerhalb oberer Hälfte der Flagge oder im Ausbruch liegen
        if last_close < lo_end * 0.995 or last_close > pole_high * 1.06:
            continue
        if last_close < lo_end + 0.45 * max(0.01, up_end - lo_end):
            continue

        confirmed = bool(last_close >= up_end * 0.998)
        cand_score = (2.0 if confirmed else 0.0) + pole_gain * 5.0 - chan_width * 10.0 - abs(norm_slope + 0.003) * 50.0
        if cand_score > best_score:
            best_score = cand_score
            best = {
                "code": "bull_flag",
                "label": "Bullenflagge",
                "confirmed": confirmed,
                "status": "Ausbruch" if confirmed else "Flagge aktiv",
                "neckline_price": up_end,
                "neckline": _dedup_line_points([
                    {"t": dates[fl_start], "v": up_0},
                    {"t": dates[fl_end], "v": up_end},
                ]),
                "lower_line": _dedup_line_points([
                    {"t": dates[fl_start], "v": lo_0},
                    {"t": dates[fl_end], "v": lo_end},
                ]),
                "contour": _dedup_line_points([
                    {"t": dates[pole_low_i], "v": pole_low},
                    {"t": dates[pole_high_i], "v": pole_high},
                ]),
                "target": up_end + (pole_high - pole_low),
            }
    return best


def detect_inverse_hs(df_d: pd.DataFrame) -> dict | None:
    if df_d is None or len(df_d) < 55:
        return None
    win = df_d.iloc[-min(130, len(df_d)) :]
    n = len(win)
    highs = win["High"].to_numpy(dtype=float)
    lows = win["Low"].to_numpy(dtype=float)
    closes = win["Close"].to_numpy(dtype=float)
    dates = [pd.Timestamp(d).strftime("%Y-%m-%d") for d in win.index]
    last_close = float(closes[-1])

    piv_lows = _find_pivots(lows, order=3, mode="low")
    if len(piv_lows) < 3:
        return None

    best = None
    best_rank = (-1, -1.0)
    for a in range(len(piv_lows)):
        ls_i = piv_lows[a]
        for b in range(a + 1, len(piv_lows)):
            h_i = piv_lows[b]
            if not (6 <= h_i - ls_i <= 45):
                continue
            for c in range(b + 1, len(piv_lows)):
                rs_i = piv_lows[c]
                if not (6 <= rs_i - h_i <= 45):
                    continue
                if (rs_i - ls_i) > 95 or (n - 1 - rs_i) > 26:
                    continue

                ls_low, h_low, rs_low = float(lows[ls_i]), float(lows[h_i]), float(lows[rs_i])
                if h_low <= 0 or min(ls_low, rs_low) <= 0:
                    continue
                # Kopf muss deutlich tiefer sein als beide Schultern
                if not (h_low < ls_low * 0.965 and h_low < rs_low * 0.965):
                    continue
                sh_diff = abs(ls_low - rs_low) / min(ls_low, rs_low)
                if sh_diff > 0.08:
                    continue

                # Nackenlinien-Hochs zwischen linker Schulter/Kopf und Kopf/rechter Schulter
                p1_i = ls_i + 1 + int(np.argmax(highs[ls_i + 1 : h_i]))
                p2_i = h_i + 1 + int(np.argmax(highs[h_i + 1 : rs_i]))
                p1, p2 = float(highs[p1_i]), float(highs[p2_i])
                if min(p1, p2) <= max(ls_low, rs_low):
                    continue
                if abs(p2 - p1) / min(p1, p2) > 0.07:
                    continue

                avg_neck = 0.5 * (p1 + p2)
                if (avg_neck - h_low) / h_low < 0.08:
                    continue

                slope = (p2 - p1) / max(1, p2_i - p1_i)
                neck_now = p2 + slope * ((n - 1) - p2_i)
                if neck_now <= rs_low * 1.02:
                    continue

                # Kein Bruch unter die rechte Schulter
                if float(closes[rs_i:].min()) < rs_low * 0.98:
                    continue

                if last_close < rs_low + 0.40 * (neck_now - rs_low):
                    continue
                if last_close > neck_now * 1.07:
                    continue

                confirmed = bool(last_close >= neck_now * 0.995)
                rank = (1 if confirmed else 0, rs_i - sh_diff * 100.0)
                if rank > best_rank:
                    best_rank = rank
                    best = {
                        "code": "inv_hs",
                        "label": "Inverse SKS",
                        "confirmed": confirmed,
                        "status": "Ausbruch" if confirmed else "Nah an Nackenlinie",
                        "neckline_price": float(neck_now),
                        "neckline": _dedup_line_points([
                            {"t": dates[p1_i], "v": p1},
                            {"t": dates[p2_i], "v": p2},
                            {"t": dates[-1], "v": float(neck_now)},
                        ]),
                        "contour": _dedup_line_points([
                            {"t": dates[ls_i], "v": ls_low},
                            {"t": dates[p1_i], "v": p1},
                            {"t": dates[h_i], "v": h_low},
                            {"t": dates[p2_i], "v": p2},
                            {"t": dates[rs_i], "v": rs_low},
                            {"t": dates[-1], "v": last_close},
                        ]),
                        "target": float(neck_now + (avg_neck - h_low)),
                    }
    return best


def detect_bullish_patterns(df_d: pd.DataFrame) -> list[dict]:
    """Erkennt ausschließlich bullische Chartformationen (Doppelboden W, Bullenflagge, Inverse SKS)."""
    found: list[dict] = []
    for detector in (detect_inverse_hs, detect_double_bottom, detect_bull_flag):
        try:
            res = detector(df_d)
            if res:
                found.append(res)
        except Exception:
            pass
    return found


def fetch_fundamental_and_earnings(ticker: str, fallback_name: str, fallback_sector: str = "") -> dict:
    """Holt ROE, Gewinnmarge, Währung (inkl. GBp), Name, Sektor & nächstes Earnings-Datum."""
    rec = {
        "roe": None,
        "profit_margin": None,
        "currency": None,
        "name": fallback_name,
        "sector": fallback_sector,
        "earnings_date": None,
        "earnings_days": None,
    }
    try:
        t_obj = yf.Ticker(ticker)
        info = t_obj.info or {}
        if info.get("returnOnEquity") is not None:
            rec["roe"] = round(float(info["returnOnEquity"]) * 100.0, 1)
        if info.get("profitMargins") is not None:
            rec["profit_margin"] = round(float(info["profitMargins"]) * 100.0, 1)
        if info.get("currency"):
            raw_cur = str(info["currency"]).strip()
            rec["currency"] = "GBp" if raw_cur in ("GBp", "GBX", "GBx") or raw_cur.upper() == "GBX" else raw_cur.upper()
        if info.get("shortName") and ticker not in KNOWN_COMPANY_NAMES:
            rec["name"] = str(info["shortName"])
        if info.get("sector"):
            rec["sector"] = str(info["sector"])

        # Earnings-Datum (aus earningsTimestampStart / earningsTimestamp)
        today_d = date.today()
        for ts_key in ("earningsTimestampStart", "earningsTimestamp"):
            ts_val = info.get(ts_key)
            if ts_val:
                try:
                    ed = datetime.fromtimestamp(float(ts_val), tz=timezone.utc).date()
                    delta = (ed - today_d).days
                    if 0 <= delta <= 45:
                        rec["earnings_date"] = ed.strftime("%d.%m.%Y")
                        rec["earnings_days"] = delta
                        break
                except Exception:
                    pass
    except Exception:
        pass
    return rec


def _compute_trade_frame(
    df_d: pd.DataFrame,
    last_close: float,
    atr14: float,
    swing: dict | None,
    rate: float,
) -> dict:
    entry_eur = last_close * rate
    atr_eur = atr14 * rate
    recent_low_eur = float(df_d["Low"].iloc[-15:].min()) * rate
    tech_stop = recent_low_eur * 0.988
    if swing and swing.get("focus_band"):
        tech_stop = min(tech_stop, swing["focus_band"][0] * rate * 0.985)
    min_stop = entry_eur - 2.5 * atr_eur
    max_stop = entry_eur - 1.2 * atr_eur
    stop_eur = max(min_stop, min(max_stop, tech_stop))
    stop_eur = max(0.01, stop_eur)
    risk_eur = max(0.01, entry_eur - stop_eur)

    target1_eur = entry_eur + 2.5 * atr_eur
    target2_eur = entry_eur + 4.2 * atr_eur
    if swing and swing["direction"] == "up":
        sh_eur = swing["swing_high"] * rate
        ext127_eur = swing["extensions"]["127,2%"] * rate
        if sh_eur >= entry_eur + 1.4 * atr_eur:
            target1_eur = sh_eur
        if ext127_eur > target1_eur * 1.03:
            target2_eur = ext127_eur

    crv = round((target1_eur - entry_eur) / risk_eur, 1)
    risk_pct = round((risk_eur / entry_eur) * 100.0, 1) if entry_eur > 0 else 0.0
    reward_pct = round(((target1_eur - entry_eur) / entry_eur) * 100.0, 1) if entry_eur > 0 else 0.0
    return {
        "entry_eur": entry_eur,
        "stop_eur": stop_eur,
        "target1_eur": target1_eur,
        "target2_eur": target2_eur,
        "crv": crv,
        "risk_pct": risk_pct,
        "reward_pct": reward_pct,
    }


def _scale_patterns_for_chart(patterns: list[dict], rate: float, min_date: str) -> list[dict]:
    out = []
    for p in patterns:
        neck = [{"t": pt["t"], "v": round(pt["v"] * rate, 2)} for pt in p.get("neckline", []) if pt["t"] >= min_date]
        cont = [{"t": pt["t"], "v": round(pt["v"] * rate, 2)} for pt in p.get("contour", []) if pt["t"] >= min_date]
        lo = [{"t": pt["t"], "v": round(pt["v"] * rate, 2)} for pt in p.get("lower_line", []) if pt["t"] >= min_date]
        item = {
            "code": p["code"],
            "label": p["label"],
            "confirmed": bool(p["confirmed"]),
            "status": p["status"],
            "neckline_eur": round(float(p["neckline_price"]) * rate, 2),
            "target_eur": round(float(p["target"]) * rate, 2),
            "neckline": neck,
            "contour": cont,
        }
        if lo:
            item["lower_line"] = lo
        out.append(item)
    return out


# ------------------------------------------------------------------------------
# Setup-Maschine: Alle 5 Scanner + Bullische Formationen + Score + Charts + Katalog
# ------------------------------------------------------------------------------
def build_all_setups(
    daily_map: dict[str, pd.DataFrame],
    membership: dict[str, list[str]],
    names: dict[str, str],
    sectors: dict[str, str],
    fx_rates: dict[str, float],
    fetch_fundamentals: bool = True,
) -> tuple[list[dict], dict[str, dict], list[dict]]:
    raw_hits: dict[str, dict] = {}
    weekly_map: dict[str, pd.DataFrame] = {}
    base_metrics: dict[str, dict] = {}
    fav_set = set(CUSTOM_TICKERS)

    for sym, df_d in daily_map.items():
        if len(df_d) < 60:
            continue
        df_w = resample_weekly(df_d)
        weekly_map[sym] = df_w

        close = df_d["Close"]
        last_close = float(close.iloc[-1])
        prev_close = float(close.iloc[-2]) if len(close) >= 2 else last_close
        day_chg = ((last_close - prev_close) / prev_close) * 100.0 if prev_close > 0 else 0.0

        # Basis-Indikatoren
        sma200 = float(close.rolling(200).mean().iloc[-1]) if len(close) >= 200 else None
        dist_sma200 = ((last_close - sma200) / sma200) * 100.0 if (sma200 and sma200 > 0) else None
        rsi14 = float(calc_rsi(close, 14).iloc[-1]) if len(close) >= 16 else 50.0
        if pd.isna(rsi14):
            rsi14 = 50.0
        atr14 = float(calc_atr(df_d, 14).iloc[-1]) if len(df_d) >= 16 else last_close * 0.02
        if pd.isna(atr14) or atr14 <= 0:
            atr14 = last_close * 0.02

        vol_series = df_d["Volume"] if "Volume" in df_d.columns else pd.Series(0.0, index=df_d.index)
        vol_avg = float(vol_series.iloc[-21:-1].mean()) if len(vol_series) >= 22 else float(vol_series.mean())
        last_vol = float(vol_series.iloc[-1])
        vol_ratio = (last_vol / vol_avg) if (vol_avg and vol_avg > 0) else 1.0

        scanners_hit = []
        details = {}

        # 1. 200 SMA ±5% (technischer Vor-Filter; Qualitätsfilter kommt nach Fundamental-Abruf!)
        sma_candidate = dist_sma200 is not None and abs(dist_sma200) <= 5.0

        # 2. Bollinger Squeeze
        if len(close) >= 120:
            bb_m = close.rolling(20).mean()
            bb_std = close.rolling(20).std()
            bw = (((bb_m + 2.0 * bb_std) - (bb_m - 2.0 * bb_std)) / bb_m.replace(0, np.nan)) * 100.0
            bw_sma = bw.rolling(20).mean()
            if not bw.empty and pd.notna(bw.iloc[-1]):
                last_bw = float(bw.iloc[-1])
                last_bw_sma = float(bw_sma.iloc[-1]) if pd.notna(bw_sma.iloc[-1]) else last_bw
                sq_ratio = (last_bw / last_bw_sma) if last_bw_sma > 0 else 1.0
                if sq_ratio <= 0.70 and last_bw <= 8.0:
                    scanners_hit.append("bollinger")
                    details["bb_bw"] = round(last_bw, 2)
                    details["bb_comp_pct"] = round((1.0 - sq_ratio) * 100.0, 1)

        # 3. Trendrichtung (Woche EMA50 + Tag EMA20 + Wochen-ADX > 20)
        w_up = False
        d_up = False
        w_adx_val = 0.0
        willr_val = -50.0
        if len(df_w) >= 50 and len(df_d) >= 50:
            ema50_w = float(calc_ema(df_w["Close"], 50).iloc[-1])
            ema20_d = float(calc_ema(close, 20).iloc[-1])
            adx_w_s = calc_adx(df_w, 14)
            willr_s = calc_willr(df_d, 14)
            w_adx_val = float(adx_w_s.iloc[-1]) if pd.notna(adx_w_s.iloc[-1]) else 0.0
            willr_val = float(willr_s.iloc[-1]) if pd.notna(willr_s.iloc[-1]) else -50.0
            w_up = last_close > ema50_w
            d_up = last_close > ema20_d
            if w_up and d_up and w_adx_val > 20.0:
                scanners_hit.append("trend")
                details["w_adx"] = round(w_adx_val, 1)
                details["willr"] = round(willr_val, 1)

        # 4. Volume Pop (Tagesbasis: >= +2.0% & >= 1.8x Volumen)
        if day_chg >= 2.0 and vol_ratio >= 1.8:
            scanners_hit.append("volpop")
            details["vol_pop_factor"] = round(vol_ratio, 1)
            details["day_chg"] = round(day_chg, 2)

        # 5. Fokuszonen (Aufwärts-Swing, Konfluenz >= 2)
        swing = analyze_swing_zones(df_d, df_w, lookback=120, zone_tol_pct=2.0)
        if swing is not None and swing["direction"] == "up" and swing["score"] >= 2:
            scanners_hit.append("focus")
            details["focus_score"] = swing["score"]
            details["focus_signals"] = swing["signals"]

        # 6. Bullische Chartformationen (ODER-Logik: Doppelboden W, Bullenflagge, Inverse SKS)
        patterns = detect_bullish_patterns(df_d)
        if patterns:
            scanners_hit.append("pattern")
            details["patterns"] = patterns

        base_metrics[sym] = {
            "last_close": last_close,
            "day_chg": round(day_chg, 2),
            "sma200": sma200,
            "dist_sma200": round(dist_sma200, 1) if dist_sma200 is not None else None,
            "rsi14": round(rsi14, 1),
            "atr14": atr14,
            "swing": swing,
            "patterns": patterns,
        }

        if not scanners_hit and not sma_candidate:
            continue

        raw_hits[sym] = {
            "symbol": sym,
            "last_close": last_close,
            "day_chg": round(day_chg, 2),
            "sma200": sma200,
            "dist_sma200": round(dist_sma200, 1) if dist_sma200 is not None else None,
            "rsi14": round(rsi14, 1),
            "atr14": atr14,
            "vol_ratio": round(vol_ratio, 1),
            "w_up": w_up,
            "d_up": d_up,
            "w_adx": round(w_adx_val, 1),
            "willr": round(willr_val, 1),
            "sma_candidate": sma_candidate,
            "scanners": scanners_hit,
            "details": details,
            "swing": swing,
            "patterns": patterns,
        }

    # Fundamentaldaten & Earnings-Warnungen parallel für alle Kandidaten abrufen
    fundamentals: dict[str, dict] = {}
    if fetch_fundamentals and raw_hits:
        print(f"  Prüfe Fundamentaldaten & Earnings für {len(raw_hits)} Setup-Kandidaten...")
        with ThreadPoolExecutor(max_workers=10) as ex:
            futs = {
                sym: ex.submit(
                    fetch_fundamental_and_earnings,
                    sym,
                    names.get(sym, sym),
                    sectors.get(sym, ""),
                )
                for sym in raw_hits
            }
            for sym, fut in futs.items():
                fundamentals[sym] = fut.result()
    else:
        for sym in raw_hits:
            fundamentals[sym] = {
                "roe": 18.0,
                "profit_margin": 12.0,
                "currency": infer_currency(sym),
                "name": names.get(sym, sym),
                "sector": sectors.get(sym, ""),
                "earnings_date": None,
                "earnings_days": None,
            }

    # Finale Setup-Objekte + Setup-Score + Trade-Rahmen (Entry/Stop/Ziel/CRV)
    setups: list[dict] = []
    for sym, h in raw_hits.items():
        f = fundamentals[sym]
        roe = f.get("roe")
        margin = f.get("profit_margin")
        is_quality = (roe is not None and roe >= 12.0) or (margin is not None and margin >= 8.0)

        scanners = list(h["scanners"])
        if h["sma_candidate"] and is_quality:
            scanners.insert(0, "sma200")

        if not scanners:
            continue

        cur = infer_currency(sym, f.get("currency"))
        rate = get_eur_rate(cur, fx_rates)
        df_d = daily_map[sym]
        swing = h["swing"]
        patterns = h["patterns"]

        tf = _compute_trade_frame(df_d, h["last_close"], h["atr14"], swing, rate)
        entry_eur = tf["entry_eur"]
        stop_eur = tf["stop_eur"]
        target1_eur = tf["target1_eur"]
        target2_eur = tf["target2_eur"]
        crv = tf["crv"]
        risk_pct = tf["risk_pct"]
        reward_pct = tf["reward_pct"]

        # Einheitlicher Setup-Score (0–100) mit sanftem Formations-Bonus (+6 / +9 Punkte)
        core_scanners = [k for k in scanners if k != "pattern"]
        score = 22
        if core_scanners:
            score += min(32, len(core_scanners) * 14)                 # Mehrfach-Bestätigung
        else:
            score += 14                                               # Reine Chartformation (ODER-Logik)
        if patterns:
            any_confirmed = any(p["confirmed"] for p in patterns)
            score += 9 if (any_confirmed or len(patterns) >= 2) else 6
        if "focus" in scanners:
            f_sc = h["details"].get("focus_score", 2)
            score += min(16, f_sc * 5)
            if any("61,8%" in s for s in h["details"].get("focus_signals", [])):
                score += 6
        if h["w_up"] and h["d_up"]:
            score += 10
            if 20 <= h["w_adx"] <= 42:
                score += 5
        if h["rsi14"] <= 40 or h["willr"] <= -80:
            score += 7
        if h["vol_ratio"] >= 1.2:
            score += 4
        if is_quality:
            score += 6
        if crv >= 2.0:
            score += 6
        elif crv < 1.3:
            score -= 8
        if f.get("earnings_days") is not None and f["earnings_days"] <= 7:
            score -= 10
        score = max(25, min(99, int(round(score))))

        # Setup-Headline (kurz & prägnant)
        if len(scanners) >= 2:
            setup_type = f"Mehrfach ({len(scanners)}×)"
        elif "focus" in scanners:
            setup_type = f"Fokuszone ({h['details'].get('focus_score', 2)}×)"
        elif "pattern" in scanners and patterns:
            setup_type = patterns[0]["label"]
        elif "sma200" in scanners:
            setup_type = "200 SMA Qualität"
        elif "bollinger" in scanners:
            setup_type = "Bollinger Squeeze"
        elif "volpop" in scanners:
            setup_type = "Volume Pop"
        else:
            setup_type = "Trend-Momentum"

        pattern_summary = [
            {
                "code": p["code"],
                "label": p["label"],
                "status": p["status"],
                "confirmed": bool(p["confirmed"]),
                "neckline_eur": round(float(p["neckline_price"]) * rate, 2),
                "target_eur": round(float(p["target"]) * rate, 2),
            }
            for p in patterns
        ]

        setups.append({
            "symbol": sym,
            "name": f["name"],
            "aliases": SEARCH_ALIASES.get(sym, []),
            "sector": f["sector"],
            "indices": membership.get(sym, []),
            "price_eur": round(entry_eur, 2),
            "day_chg": h["day_chg"],
            "score": score,
            "setup_type": setup_type,
            "scanners": scanners,
            "sma200_eur": round(h["sma200"] * rate, 2) if h["sma200"] else None,
            "dist_sma200": h["dist_sma200"],
            "rsi14": h["rsi14"],
            "vol_ratio": h["vol_ratio"],
            "w_adx": h["w_adx"],
            "willr": h["willr"],
            "roe": roe,
            "profit_margin": margin,
            "bb_bw": h["details"].get("bb_bw"),
            "bb_comp_pct": h["details"].get("bb_comp_pct"),
            "focus_score": h["details"].get("focus_score"),
            "focus_signals": h["details"].get("focus_signals", []),
            "patterns": pattern_summary,
            "stop_eur": round(stop_eur, 2),
            "target1_eur": round(target1_eur, 2),
            "target2_eur": round(target2_eur, 2),
            "risk_pct": risk_pct,
            "reward_pct": reward_pct,
            "crv": crv,
            "earnings_date": f["earnings_date"],
            "earnings_days": f["earnings_days"],
            "tv_url": tradingview_url(sym),
            "tv_symbol": tradingview_symbol(sym),
            "has_chart": False,
        })

    # Sortieren nach höchstem Setup-Score, dann Mehrfach-Anzahl, dann CRV
    setups.sort(key=lambda s: (s["score"], len(s["scanners"]), s["crv"]), reverse=True)

    # Kompakte Chart-Daten für Top 140 Setups + GARANTIERT alle 102 Favoriten (auch ohne Scanner-Signal)
    priority_syms: list[str] = []
    seen_p: set[str] = set()
    for s in setups:
        if len(s["scanners"]) >= 2 or any(k in s["scanners"] for k in ("focus", "sma200", "bollinger", "volpop", "pattern")):
            if s["symbol"] not in seen_p:
                priority_syms.append(s["symbol"])
                seen_p.add(s["symbol"])
    for s in setups:
        if len(priority_syms) >= 140:
            break
        if s["symbol"] not in seen_p:
            priority_syms.append(s["symbol"])
            seen_p.add(s["symbol"])

    # Alle 102 Favoriten immer mit in charts.json aufnehmen (sofern Kursdaten vorliegen)
    for fav_sym in CUSTOM_TICKERS:
        if fav_sym in daily_map and fav_sym in base_metrics and fav_sym not in seen_p:
            priority_syms.append(fav_sym)
            seen_p.add(fav_sym)

    setup_by_sym = {s["symbol"]: s for s in setups}
    charts: dict[str, dict] = {}
    catalog_by_sym: dict[str, dict] = {}

    for sym in priority_syms:
        s = setup_by_sym.get(sym)
        bm = base_metrics[sym]
        df_d = daily_map[sym]
        df_w = weekly_map[sym]
        f = fundamentals.get(sym, {
            "currency": None,
            "name": names.get(sym, sym),
            "sector": sectors.get(sym, ""),
            "earnings_date": None,
            "earnings_days": None,
        })
        cur = infer_currency(sym, f.get("currency"))
        rate = get_eur_rate(cur, fx_rates)

        view_d = df_d.iloc[-min(160, len(df_d)) :]
        min_date = pd.Timestamp(view_d.index[0]).strftime("%Y-%m-%d")
        sma200_s = (df_d["Close"].rolling(200).mean() * rate).reindex(view_d.index)
        ema50d_s = (calc_ema(df_d["Close"], 50) * rate).reindex(view_d.index)
        ema50w_s = (calc_ema(df_w["Close"], 50) * rate).reindex(view_d.index, method="ffill") if len(df_w) >= 20 else pd.Series(np.nan, index=view_d.index)

        candles = []
        sma200_pts = []
        ema50d_pts = []
        ema50w_pts = []
        for idx_dt, row in view_d.iterrows():
            dt_str = pd.Timestamp(idx_dt).strftime("%Y-%m-%d")
            candles.append({
                "t": dt_str,
                "o": round(float(row["Open"]) * rate, 2),
                "h": round(float(row["High"]) * rate, 2),
                "l": round(float(row["Low"]) * rate, 2),
                "c": round(float(row["Close"]) * rate, 2),
                "v": int(row["Volume"]) if "Volume" in view_d.columns and pd.notna(row["Volume"]) else 0,
            })
            v200 = sma200_s.loc[idx_dt]
            if pd.notna(v200):
                sma200_pts.append({"t": dt_str, "v": round(float(v200), 2)})
            v50d = ema50d_s.loc[idx_dt]
            if pd.notna(v50d):
                ema50d_pts.append({"t": dt_str, "v": round(float(v50d), 2)})
            v50w = ema50w_s.loc[idx_dt]
            if pd.notna(v50w):
                ema50w_pts.append({"t": dt_str, "v": round(float(v50w), 2)})

        sw = bm["swing"]
        if s is not None:
            stop_eur = s["stop_eur"]
            target1_eur = s["target1_eur"]
            target2_eur = s["target2_eur"]
            price_eur = s["price_eur"]
            risk_pct = s["risk_pct"]
            reward_pct = s["reward_pct"]
            crv = s["crv"]
        else:
            tf = _compute_trade_frame(df_d, bm["last_close"], bm["atr14"], sw, rate)
            price_eur = round(tf["entry_eur"], 2)
            stop_eur = round(tf["stop_eur"], 2)
            target1_eur = round(tf["target1_eur"], 2)
            target2_eur = round(tf["target2_eur"], 2)
            risk_pct = tf["risk_pct"]
            reward_pct = tf["reward_pct"]
            crv = tf["crv"]

        chart_patterns = _scale_patterns_for_chart(bm["patterns"], rate, min_date)
        chart_obj = {
            "symbol": sym,
            "candles": candles,
            "sma200": sma200_pts,
            "ema50d": ema50d_pts,
            "ema50w": ema50w_pts,
            "stop": stop_eur,
            "target1": target1_eur,
            "target2": target2_eur,
            "fibos": {},
            "swing_high": None,
            "swing_low": None,
            "open_gaps": [],
            "focus_band": None,
            "channel": None,
            "patterns": chart_patterns,
        }
        if sw:
            chart_obj["fibos"] = {k: round(v * rate, 2) for k, v in sw["fibos"].items()}
            chart_obj["swing_high"] = round(sw["swing_high"] * rate, 2)
            chart_obj["swing_low"] = round(sw["swing_low"] * rate, 2)
            chart_obj["open_gaps"] = [
                {"type": g["type"], "low": round(g["low"] * rate, 2), "high": round(g["high"] * rate, 2), "date": g["date"]}
                for g in sw["open_gaps"]
            ]
            if sw["focus_band"]:
                chart_obj["focus_band"] = [round(sw["focus_band"][0] * rate, 2), round(sw["focus_band"][1] * rate, 2)]
            ch = sw["channel"]
            chart_obj["channel"] = {
                "start_date": ch["start_date"],
                "end_date": ch["end_date"],
                "upper_start": round(ch["upper_start"] * rate, 2),
                "upper_end": round(ch["upper_end"] * rate, 2),
                "lower_start": round(ch["lower_start"] * rate, 2),
                "lower_end": round(ch["lower_end"] * rate, 2),
            }

        charts[sym] = chart_obj
        if s is not None:
            s["has_chart"] = True

        catalog_by_sym[sym] = {
            "symbol": sym,
            "name": s["name"] if s else f["name"],
            "aliases": SEARCH_ALIASES.get(sym, []),
            "sector": s["sector"] if s else f["sector"],
            "indices": membership.get(sym, ["Favorit"] if sym in fav_set else []),
            "is_favorite": sym in fav_set,
            "has_setup": s is not None,
            "has_chart": True,
            "score": s["score"] if s else None,
            "setup_type": s["setup_type"] if s else "Favorit (kein Signal)",
            "price_eur": price_eur,
            "day_chg": bm["day_chg"],
            "dist_sma200": bm["dist_sma200"],
            "rsi14": bm["rsi14"],
            "stop_eur": stop_eur,
            "target1_eur": target1_eur,
            "target2_eur": target2_eur,
            "risk_pct": risk_pct,
            "reward_pct": reward_pct,
            "crv": crv,
            "focus_signals": s["focus_signals"] if s else (sw["signals"] if sw else []),
            "patterns": s["patterns"] if s else [
                {
                    "code": cp["code"],
                    "label": cp["label"],
                    "status": cp["status"],
                    "confirmed": cp["confirmed"],
                    "neckline_eur": cp["neckline_eur"],
                    "target_eur": cp["target_eur"],
                }
                for cp in chart_patterns
            ],
            "earnings_date": s["earnings_date"] if s else None,
            "earnings_days": s["earnings_days"] if s else None,
            "tv_url": tradingview_url(sym),
            "tv_symbol": tradingview_symbol(sym),
        }

    # Auch Favoriten ohne lokale Kursdaten (z.B. Demo oder kurzfristiger API-Ausfall) im Katalog aufführen (TradingView-Fallback)
    for fav_sym in CUSTOM_TICKERS:
        if fav_sym not in catalog_by_sym:
            catalog_by_sym[fav_sym] = {
                "symbol": fav_sym,
                "name": names.get(fav_sym, KNOWN_COMPANY_NAMES.get(fav_sym, fav_sym)),
                "aliases": SEARCH_ALIASES.get(fav_sym, []),
                "sector": sectors.get(fav_sym, ""),
                "indices": membership.get(fav_sym, ["Favorit"]),
                "is_favorite": True,
                "has_setup": False,
                "has_chart": False,
                "score": None,
                "setup_type": "Favorit (TradingView)",
                "price_eur": None,
                "day_chg": None,
                "dist_sma200": None,
                "rsi14": None,
                "stop_eur": None,
                "target1_eur": None,
                "target2_eur": None,
                "risk_pct": None,
                "reward_pct": None,
                "crv": None,
                "focus_signals": [],
                "patterns": [],
                "earnings_date": None,
                "earnings_days": None,
                "tv_url": tradingview_url(fav_sym),
                "tv_symbol": tradingview_symbol(fav_sym),
            }

    # Sortierung des Chart-Katalogs: aktive Setups (nach Score) zuerst, dann Favoriten mit Chart, dann alphabetisch
    chart_catalog = sorted(
        catalog_by_sym.values(),
        key=lambda x: (
            0 if x["has_setup"] else 1,
            -(x["score"] or 0),
            0 if x["has_chart"] else 1,
            x["name"].lower(),
        ),
    )

    return setups, charts, chart_catalog


# ------------------------------------------------------------------------------
# Sektoren (27 Märkte) & Makro (FRED, Fear & Greed, VIX, 14-Tage-Fahrplan)
# ------------------------------------------------------------------------------
def fetch_sectors() -> dict:
    all_syms = [sym for _, grp in SECTOR_GROUPS for sym, _ in grp]
    raw = None
    try:
        raw = yf.download(all_syms, period="4mo", interval="1d", group_by="ticker", progress=False, threads=True)
    except Exception:
        pass

    groups_out = []
    by_sym = {}
    for gname, grp in SECTOR_GROUPS:
        rows = []
        for sym, label in grp:
            rec = {
                "symbol": sym, "label": label, "group": gname,
                "last": None, "chg_1d": None, "chg_1w": None, "chg_1m": None,
                "above_sma50": None, "tv_url": tradingview_url(sym),
            }
            df = extract_ticker_df(raw, sym)
            if df is not None and "Close" in df.columns:
                c = df["Close"].dropna()
                if len(c) >= 2:
                    rec["last"] = _clean_float(c.iloc[-1], 2)
                    rec["chg_1d"] = _clean_float(((float(c.iloc[-1]) / float(c.iloc[-2])) - 1.0) * 100.0, 2)
                if len(c) >= 6:
                    rec["chg_1w"] = _clean_float(((float(c.iloc[-1]) / float(c.iloc[-6])) - 1.0) * 100.0, 2)
                if len(c) >= 22:
                    rec["chg_1m"] = _clean_float(((float(c.iloc[-1]) / float(c.iloc[-22])) - 1.0) * 100.0, 2)
                if len(c) >= 50:
                    rec["above_sma50"] = bool(float(c.iloc[-1]) > float(c.rolling(50).mean().iloc[-1]))
            rows.append(rec)
            by_sym[sym] = rec
        groups_out.append({"name": gname, "items": rows})

    off = [by_sym[s]["chg_1w"] for s in ("SMH", "XLK", "XLY", "XLI") if by_sym.get(s, {}).get("chg_1w") is not None]
    dfn = [by_sym[s]["chg_1w"] for s in ("XLU", "XLP", "XLV", "GLD", "TLT") if by_sym.get(s, {}).get("chg_1w") is not None]
    regime = {"code": "mixed", "label": "Ausgeglichen / Rotation", "detail": "Selektive Sektor-Rotation ohne Extrem."}
    if off and dfn:
        oa, da = float(np.mean(off)), float(np.mean(dfn))
        if oa - da >= 0.8:
            regime = {"code": "risk_on", "label": "Risk-On (Angriff / Zykliker führen)", "detail": f"Offensiv ({oa:+.1f}% 1W) schlägt Defensiv ({da:+.1f}% 1W)."}
        elif da - oa >= 0.8:
            regime = {"code": "defensive", "label": "Defensiv / Schutz (Utilities & Gold gefragt)", "detail": f"Defensiv ({da:+.1f}% 1W) schlägt Offensiv ({oa:+.1f}% 1W)."}
        else:
            regime = {"code": "mixed", "label": "Rotation / Ausgeglichen", "detail": f"Offensiv {oa:+.1f}% vs. Defensiv {da:+.1f}% (1W)."}

    pool = [r for r in by_sym.values() if r["group"] != "Welt-Leitindizes" and r["chg_1w"] is not None]
    pool.sort(key=lambda x: x["chg_1w"], reverse=True)
    return {
        "regime": regime,
        "top3": pool[:3],
        "flop3": list(reversed(pool[-3:])) if len(pool) >= 3 else [],
        "gold": by_sym.get("GLD"),
        "dxy": by_sym.get("DX-Y.NYB"),
        "groups": groups_out,
    }


def _fetch_fred_series(series_id: str, timeout: int = 20, retries: int = 3) -> pd.Series | None:
    """Lädt eine FRED-Zeitreihe robust mit 20s Timeout, Retry-Backoff & kompaktem Zeitfenster."""
    cosd = (date.today() - timedelta(days=1100)).isoformat()
    urls = [
        f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}&cosd={cosd}",
        f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}&cosd={cosd}",
        f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}",
    ]
    hdrs = {
        **HTTP_HEADERS,
        "Accept": "text/csv,text/plain;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    for attempt in range(retries):
        url = urls[min(attempt, len(urls) - 1)]
        try:
            resp = requests.get(url, headers=hdrs, timeout=timeout)
            if resp.status_code == 200 and resp.text and not resp.text.lstrip().startswith("<"):
                df = pd.read_csv(io.StringIO(resp.text))
                if df.shape[1] >= 2:
                    dcol, vcol = df.columns[0], df.columns[1]
                    df[vcol] = pd.to_numeric(df[vcol], errors="coerce")
                    df = df.dropna(subset=[vcol])
                    if not df.empty:
                        df[dcol] = pd.to_datetime(df[dcol], errors="coerce")
                        df = df.dropna(subset=[dcol])
                        if not df.empty:
                            return df.set_index(dcol)[vcol].sort_index()
        except Exception:
            pass
        if attempt < retries - 1:
            time.sleep(1.5 * (attempt + 1))
    return None


def _fg_rating_de(score: float | None) -> str:
    if score is None:
        return "Nicht verfügbar"
    if score <= 24:
        return "Extreme Angst"
    if score <= 44:
        return "Angst"
    if score <= 55:
        return "Neutral"
    if score <= 74:
        return "Gier"
    return "Extreme Gier"


def _fetch_fear_and_greed(vix_val: float | None, sp50_pct: float | None) -> dict | None:
    try:
        hdrs = {**HTTP_HEADERS, "Accept": "application/json", "Referer": "https://edition.cnn.com/markets/fear-and-greed"}
        resp = requests.get("https://production.dataviz.cnn.io/index/fearandgreed/graphdata", headers=hdrs, timeout=12)
        if resp.status_code == 200:
            fg = resp.json().get("fear_and_greed", {})
            if fg.get("score") is not None:
                sc = round(float(fg["score"]), 1)
                return {
                    "score": sc,
                    "rating_de": _fg_rating_de(sc),
                    "prev_close": _clean_float(fg.get("previous_close"), 1),
                    "prev_week": _clean_float(fg.get("previous_1_week"), 1),
                    "source": "CNN Live",
                }
    except Exception:
        pass
    if vix_val is not None:
        vix_sc = max(0.0, min(100.0, 100.0 - ((vix_val - 12.0) / 23.0) * 100.0))
        mom_sc = max(0.0, min(100.0, 50.0 + (sp50_pct or 0.0) * 8.0))
        sc = round(0.6 * vix_sc + 0.4 * mom_sc, 1)
        return {"score": sc, "rating_de": _fg_rating_de(sc), "prev_close": None, "prev_week": None, "source": "Näherung (VIX & S&P 500)"}
    return None


def _first_weekday_of_month(year: int, month: int, wd: int) -> date:
    d = date(year, month, 1)
    return d + timedelta(days=(wd - d.weekday()) % 7)


def _nth_business_day(year: int, month: int, n: int) -> date:
    d = date(year, month, 1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    c = 1
    while c < n:
        d += timedelta(days=1)
        if d.weekday() < 5:
            c += 1
    return d


def _is_us_cpi_date(d: date) -> bool:
    if d.year == 2026:
        return d in US_CPI_DATES_2026
    w2 = _first_weekday_of_month(d.year, d.month, 2) + timedelta(days=7)
    if w2.day < 10:
        w2 += timedelta(days=7)
    return d == w2


def build_macro_schedule(start_date: date | None = None) -> list[dict]:
    today = start_date or date.today()
    workdays = []
    cur = today
    while len(workdays) < 10:
        if cur.weekday() < 5:
            events = []
            phase = "green"
            prio = 0
            bd1 = _nth_business_day(cur.year, cur.month, 1)
            bd3 = _nth_business_day(cur.year, cur.month, 3)
            fri1 = _first_weekday_of_month(cur.year, cur.month, 4)
            adp_wed = fri1 - timedelta(days=2)

            if cur == bd1:
                events.extend(["11:00 Eurozone Inflation (Flash)", "16:00 US ISM Industrie"])
            if cur == bd3:
                events.append("16:00 US ISM Dienste")
            if cur == adp_wed:
                events.append("14:15 US ADP-Jobdaten")
                phase, prio = "caution", max(prio, 2)
            if cur == fri1:
                events.append("14:30 US-Arbeitsmarktdaten (NFP), Quote & Löhne")
                phase, prio = "danger", max(prio, 4)
            if cur.weekday() == 3:
                events.append("14:30 US Erstanträge Arbeitslosenhilfe")
                if cur + timedelta(days=1) == fri1 and prio < 2:
                    phase, prio = "caution", 2
            if _is_us_cpi_date(cur):
                events.append("14:30 US-Inflation (CPI)")
                phase, prio = "danger", max(prio, 4)
            elif _is_us_cpi_date(cur + timedelta(days=1)) and prio < 2:
                phase, prio = "caution", 2
            if cur in FOMC_DECISION_DATES:
                dot = " + Dot Plots" if FOMC_DECISION_DATES[cur] else ""
                events.append(f"20:00 Fed-Zinsentscheid{dot} (20:30 PK)")
                phase, prio = "danger", max(prio, 5)
            else:
                for delta in (1, 2):
                    if (cur + timedelta(days=delta)) in FOMC_DECISION_DATES:
                        events.append("Fed-Blackout-Phase" if delta == 2 else "Start zweitägige FOMC-Sitzung")
                        if prio < 3:
                            phase, prio = "drift", 3
            nxt = cur + timedelta(days=1)
            while nxt.weekday() >= 5:
                nxt += timedelta(days=1)
            if nxt.month != cur.month and not events:
                events.append("Monatsultimo-Zuflüsse (Rebalancing)")
            workdays.append({"date": cur, "events": events, "phase": phase})
        cur += timedelta(days=1)

    blocks = []
    for wd in workdays:
        if blocks and blocks[-1]["phase"] == wd["phase"] and len(blocks[-1]["days"]) < 2:
            if (wd["date"] - blocks[-1]["days"][-1]["date"]).days == 1:
                blocks[-1]["days"].append(wd)
                continue
        blocks.append({"phase": wd["phase"], "days": [wd]})

    danger_idx = 0
    rows = []
    for blk in blocks:
        ds, ph = blk["days"], blk["phase"]
        if len(ds) == 1:
            d0 = ds[0]["date"]
            dlbl = f"{WEEKDAY_DE[d0.weekday()]}, {d0.strftime('%d.%m.')}"
        else:
            d0, d1 = ds[0]["date"], ds[-1]["date"]
            sep = " & " if ph == "danger" else " – "
            dlbl = f"{WEEKDAY_DE[d0.weekday()]}, {d0.strftime('%d.%m.')}{sep}{WEEKDAY_DE[d1.weekday()]}, {d1.strftime('%d.%m.')}"

        ev_parts = []
        for item in ds:
            wname = WEEKDAY_DE[item["date"].weekday()]
            for e in item["events"]:
                ev_parts.append(f"{wname} {e}" if len(ds) > 1 else e)
        ev_str = "; ".join(ev_parts) if ev_parts else "Keine großen Makro-Termine (ruhige Handelsphase)"

        tags = []
        if "Arbeitsmarktdaten" in ev_str:
            tags.append("NFP")
        if "Fed-Zinsentscheid" in ev_str:
            tags.append("Fed")
        if "US-Inflation" in ev_str:
            tags.append("US-CPI")

        if ph == "danger":
            danger_idx += 1
            if "Fed" in tags and "US-CPI" in tags:
                model = f"Gefahren-Termin {danger_idx}: „Sell the News“ rund um Fed & Absicherung vor CPI."
                tactic = "Haupt-Zukauf-Fenster (nach dem ersten Schock gestaffelt in Qualität einsammeln)."
            elif "Fed" in tags:
                model = f"Gefahren-Termin {danger_idx}: Hohe Volatilität ab 20:00 MEZ (Fed-Zinspfad & PK)."
                tactic = "Haupt-Zukauf-Fenster (nach 20:30 PK / Folgetag bei Rücksetzer)."
            elif "US-CPI" in tags:
                model = f"Gefahren-Termin {danger_idx}: Inflations-Stresstest ab 14:30 MEZ."
                tactic = "Zukauf-Fenster (gestaffelte Limit-Orders bei scharfem Rücksetzer)."
            else:
                model = f"Gefahren-Termin {danger_idx}: Hohe Volatilität ab 14:30 MEZ – entscheidet über Zinsfantasie."
                tactic = "1. Zukauf-Fenster (Limit-Orders an Fokuszonen legen)."
        elif ph == "drift":
            model = "2–3 grüne Tage: Typischer „Pre-FOMC-Drift“ (Short-Covering vor der Fed)."
            tactic = "Nicht hinterherlaufen – Mittwochabend wird ruppig."
        elif ph == "caution":
            model = "Eintrübung / De-Risking: Institutionelle sichern Positionen vor großen Daten ab."
            tactic = "Vorsicht – beobachten, ob die kleine Delle greift; Cash bereithalten."
        else:
            model = "Grüne Tage / Ruhig: Freundliche Tendenz durch reguläre Liquiditätszuflüsse."
            tactic = "Abwarten – nicht in grüne Eröffnungen hineinkaufen."

        rows.append({
            "date_label": dlbl,
            "first_date": ds[0]["date"].isoformat(),
            "events": ev_str,
            "model": model,
            "tactic": tactic,
            "phase": ph,
            "danger_tags": tags,
        })
    return rows


def compute_traffic_light(macro: dict, schedule: list[dict], today_d: date | None = None) -> dict:
    today = today_d or date.today()
    fg = (macro.get("fear_greed") or {}).get("score")
    vix = (macro.get("market") or {}).get("vix")
    next_d = next((r for r in schedule if r["phase"] == "danger" and date.fromisoformat(r["first_date"]) >= today), None)
    days_to = (date.fromisoformat(next_d["first_date"]) - today).days if next_d else 99

    if days_to <= 1:
        return {
            "level": "red",
            "title": f"Gefahren-Termin steht an ({next_d['date_label']})",
            "text": "Hohe Volatilität erwartet – keine voreiligen Käufe vor den Zahlen, gestaffelte Limit-Orders für Rücksetzer vorbereiten.",
        }
    if (fg is not None and fg <= 35) or (vix is not None and vix >= 24):
        return {
            "level": "green",
            "title": "Attraktives Zukauf-Umfeld (Angst im Markt)",
            "text": "Gedrückte Stimmung / erhöhter VIX – historisch beste Phase für gestaffelte Zukäufe an Fokuszonen & 200 SMA.",
        }
    if (fg is not None and fg >= 70) or (vix is not None and vix < 13.5):
        return {
            "level": "orange",
            "title": "Markt überhitzt (Gier / tiefer VIX)",
            "text": "Nicht in grüne Kurse hinterherlaufen – Gewinne laufen lassen, Stopps nachziehen und auf Rücksetzer warten.",
        }
    if days_to <= 4:
        return {
            "level": "yellow",
            "title": f"Vorsicht & De-Risking (Termin am {next_d['date_label']})",
            "text": f"In {days_to} Tagen steht ein großer US-Makro-Termin an – Pulver trocken halten und auf das Zukauf-Fenster warten.",
        }
    return {
        "level": "green",
        "title": "Ruhiges Swing-Umfeld (Neutral)",
        "text": "Kein unmittelbarer Gefahren-Termin, ausgeglichene Stimmung – selektive Swing-Einstiege an sauberen Rücksetzern.",
    }


def _load_previous_live_indicators() -> dict:
    """Liest vorhandene Live-Makro-Indikatoren als Notfall-Fallback bei temporärem FRED-Ausfall."""
    try:
        lp = DATA_DIR / "latest.json"
        if lp.exists():
            prev = json.loads(lp.read_text(encoding="utf-8"))
            if not prev.get("is_demo"):
                ind = (prev.get("macro") or {}).get("indicators")
                if isinstance(ind, dict):
                    return ind
    except Exception:
        pass
    return {}


def fetch_macro() -> dict:
    market = {"vix": None, "vix_chg": None, "us10y": None, "sp500": None, "sp500_sma50_pct": None, "sp500_sma200_pct": None}
    irx_series: pd.Series | None = None
    try:
        m = yf.download(["^VIX", "^TNX", "^IRX", "^GSPC"], period="1y", interval="1d", group_by="ticker", progress=False)
        v_df = extract_ticker_df(m, "^VIX")
        if v_df is not None and len(v_df["Close"].dropna()) >= 2:
            vc = v_df["Close"].dropna()
            market["vix"] = _clean_float(vc.iloc[-1], 2)
            market["vix_chg"] = _clean_float(((float(vc.iloc[-1]) / float(vc.iloc[-2])) - 1.0) * 100.0, 1)
        t_df = extract_ticker_df(m, "^TNX")
        if t_df is not None and not t_df["Close"].dropna().empty:
            market["us10y"] = _clean_float(t_df["Close"].dropna().iloc[-1], 2)
        irx_df = extract_ticker_df(m, "^IRX")
        if irx_df is not None and not irx_df["Close"].dropna().empty:
            irx_series = irx_df["Close"].dropna()
        s_df = extract_ticker_df(m, "^GSPC")
        if s_df is not None and not s_df["Close"].dropna().empty:
            sc = s_df["Close"].dropna()
            last_sp = float(sc.iloc[-1])
            market["sp500"] = _clean_float(last_sp, 1)
            if len(sc) >= 50:
                s50 = float(sc.rolling(50).mean().iloc[-1])
                market["sp500_sma50_pct"] = _clean_float(((last_sp - s50) / s50) * 100.0, 1)
            if len(sc) >= 200:
                s200 = float(sc.rolling(200).mean().iloc[-1])
                market["sp500_sma200_pct"] = _clean_float(((last_sp - s200) / s200) * 100.0, 1)
    except Exception:
        pass

    fred_ids = ["CPIAUCSL", "CPILFESL", "UNRATE", "PAYEMS", "ICSA", "FEDFUNDS"]
    fred_res = {}
    # Moderater Thread-Pool (3 Worker), damit FRED nicht drosselt, mit 20s Timeout + Retry
    with ThreadPoolExecutor(max_workers=3) as ex:
        fut_fg = ex.submit(_fetch_fear_and_greed, market["vix"], market["sp500_sma50_pct"])
        futs = {sid: ex.submit(_fetch_fred_series, sid, 20, 3) for sid in fred_ids}
        fg = fut_fg.result()
        for sid, fut in futs.items():
            fred_res[sid] = fut.result()

    def _yoy(s):
        if s is None or len(s) < 14:
            return None
        c = ((float(s.iloc[-1]) / float(s.iloc[-13])) - 1.0) * 100.0
        p = ((float(s.iloc[-2]) / float(s.iloc[-14])) - 1.0) * 100.0
        return {"val": round(c, 2), "prev": round(p, 2), "diff": round(c - p, 2), "date": s.index[-1].strftime("%m/%Y")}

    def _latest(s, scale=1.0, fmt="%m/%Y"):
        if s is None or len(s) < 2:
            return None
        c, p = float(s.iloc[-1]) * scale, float(s.iloc[-2]) * scale
        return {"val": round(c, 2), "prev": round(p, 2), "diff": round(c - p, 2), "date": s.index[-1].strftime(fmt)}

    nfp = None
    pay = fred_res.get("PAYEMS")
    if pay is not None and len(pay) >= 3:
        c = float(pay.iloc[-1]) - float(pay.iloc[-2])
        p = float(pay.iloc[-2]) - float(pay.iloc[-3])
        nfp = {"val": int(round(c)), "prev": int(round(p)), "diff": int(round(c - p)), "date": pay.index[-1].strftime("%m/%Y")}

    # ^IRX Fallback für US-Leitzins, falls FRED FEDFUNDS nicht erreichbar war
    fedfunds = _latest(fred_res.get("FEDFUNDS"))
    if fedfunds is None and irx_series is not None and len(irx_series) >= 2:
        c = float(irx_series.iloc[-1])
        p = float(irx_series.iloc[-2])
        if c > 20.0:
            c /= 10.0
            p /= 10.0
        fedfunds = {
            "val": round(c, 2),
            "prev": round(p, 2),
            "diff": round(c - p, 2),
            "date": f"{pd.Timestamp(irx_series.index[-1]).strftime('%d.%m.%y')} (^IRX)",
        }

    prev_ind = _load_previous_live_indicators()
    indicators = {
        "cpi_yoy": _yoy(fred_res.get("CPIAUCSL")) or prev_ind.get("cpi_yoy"),
        "core_cpi_yoy": _yoy(fred_res.get("CPILFESL")) or prev_ind.get("core_cpi_yoy"),
        "unrate": _latest(fred_res.get("UNRATE")) or prev_ind.get("unrate"),
        "nfp": nfp or prev_ind.get("nfp"),
        "icsa": _latest(fred_res.get("ICSA"), scale=0.001, fmt="%d.%m.%y") or prev_ind.get("icsa"),
        "fedfunds": fedfunds or prev_ind.get("fedfunds"),
    }

    schedule = build_macro_schedule()
    macro_obj = {
        "market": market,
        "fear_greed": fg,
        "indicators": indicators,
        "schedule": schedule,
    }
    macro_obj["traffic_light"] = compute_traffic_light(macro_obj, schedule)
    return macro_obj


# ------------------------------------------------------------------------------
# Demo-Generator (für sofortige lokale Tests ohne externe API-Abhängigkeit)
# ------------------------------------------------------------------------------
def generate_demo_data() -> tuple[dict, dict]:
    rng = np.random.default_rng(42)
    dates = pd.date_range(end=pd.Timestamp(date.today()), periods=480, freq="B")
    # (sym, name, sector, indices, start_price, mode, squeeze, spike)
    # mode: "pullback" | "double_bottom" | "bull_flag" | "inv_hs" | "quiet" | "trend"
    demo_specs = [
        ("AAPL", "Apple", "Information Technology", ["S&P 500", "Favorit"], 180.0, "pullback", False, True),
        ("NVDA", "NVIDIA", "Information Technology", ["S&P 500", "Favorit"], 110.0, "bull_flag", False, True),
        ("MUV2.DE", "Münchener Rück (Munich Re)", "Financials", ["DAX 40", "Favorit"], 480.0, "double_bottom", False, False),
        ("AV.L", "Aviva", "Financials", ["Favorit"], 490.0, "inv_hs", False, False),
        ("LGEN.L", "Legal & General", "Financials", ["Favorit"], 235.0, "quiet", False, False),
        ("GOOGL", "Alphabet (Google)", "Communication Services", ["S&P 500", "Favorit"], 175.0, "quiet", False, False),
        ("PROT.OL", "Protector Forsikring", "Financials", ["Favorit"], 295.0, "quiet", False, False),
        ("8058.T", "Mitsubishi Corp. (Tokio)", "Industrials", ["Favorit"], 2850.0, "pullback", False, False),
        ("SAP.DE", "SAP", "Information Technology", ["DAX 40"], 205.0, "pullback", True, False),
        ("7203.T", "Toyota Motor", "Consumer Discretionary", ["Favorit"], 2900.0, "pullback", False, True),
        ("2318.HK", "Ping An Insurance", "Financials", ["Favorit"], 48.0, "pullback", False, False),
        ("ASML.AS", "ASML Holding", "Information Technology", ["Favorit"], 740.0, "trend", True, True),
        ("000660.KS", "SK Hynix", "Information Technology", ["Favorit"], 195000.0, "pullback", False, True),
        ("RY.TO", "Royal Bank of Canada", "Financials", ["Favorit"], 165.0, "trend", True, False),
        ("MC.PA", "LVMH", "Consumer Discretionary", ["CAC 40"], 680.0, "pullback", False, False),
    ]
    daily_map, membership, names, sectors = {}, {}, {}, {}
    for sym, nm, sec, idx, start, mode, squeeze, spike in demo_specs:
        base = start * np.cumprod(1 + rng.normal(0.0004, 0.009, 360))
        a = float(base[-1])
        if mode == "pullback":
            leg1 = np.linspace(a, a * 1.15, 40)
            leg2 = np.linspace(a * 1.21, a * 1.50, 45)
            leg3 = np.linspace(a * 1.48, a * 1.19, 35)
            tail = np.concatenate([leg1, leg2, leg3]) + rng.normal(0, a * 0.004, 120)
        elif mode == "double_bottom":
            # Klassisches W-Muster: Abstieg -> Boden 1 -> Nackenlinie -> Boden 2 -> Ausbruch an Nackenlinie
            s1 = np.linspace(a * 1.14, a * 0.94, 30)
            s2 = np.linspace(a * 0.94, a * 1.08, 25)
            s3 = np.linspace(a * 1.08, a * 0.95, 25)
            s4 = np.linspace(a * 0.95, a * 1.095, 20)
            pre = np.linspace(a, a * 1.14, 20)
            tail = np.concatenate([pre, s1, s2, s3, s4]) + rng.normal(0, a * 0.0025, 120)
        elif mode == "bull_flag":
            # Starker Aufwärtsimpuls (Mast) + enger leicht abfallender Flaggenkanal + frischer Ausbruch
            pre = np.linspace(a, a * 1.02, 85) + rng.normal(0, a * 0.006, 85)
            pole = np.linspace(a * 1.02, a * 1.22, 18) + rng.normal(0, a * 0.003, 18)
            flag = np.linspace(a * 1.215, a * 1.165, 16) + rng.normal(0, a * 0.004, 16)
            brk = np.array([a * 1.212])
            tail = np.concatenate([pre, pole, flag, brk])
        elif mode == "inv_hs":
            # Linke Schulter -> Nackenlinie 1 -> tiefer Kopf -> Nackenlinie 2 -> Rechte Schulter -> Ausbruch
            pre = np.linspace(a * 1.05, a * 1.12, 18)
            ls = np.linspace(a * 1.12, a * 0.95, 16)
            n1 = np.linspace(a * 0.95, a * 1.06, 15)
            hd = np.linspace(a * 1.06, a * 0.84, 18)
            n2 = np.linspace(a * 0.84, a * 1.065, 18)
            rs = np.linspace(a * 1.065, a * 0.96, 16)
            up = np.linspace(a * 0.96, a * 1.075, 19)
            tail = np.concatenate([pre, ls, n1, hd, n2, rs, up]) + rng.normal(0, a * 0.0025, 120)
        elif mode == "quiet":
            # Favorit ohne aktives Scanner-Signal (leicht abwärts unter EMA50/SMA200, kein Squeeze, kein Muster)
            tail = np.linspace(a * 1.12, a * 0.88, 120) + rng.normal(0, a * 0.015, 120)
        else:
            tail = a * np.cumprod(1 + rng.normal(0.002, 0.002 if squeeze else 0.01, 120))
        c = np.concatenate([base, tail])
        if spike:
            c[-1] = c[-2] * 1.035
        o = np.roll(c, 1); o[0] = c[0]
        h = np.maximum(o, c) * 1.007
        l = np.minimum(o, c) * 0.993
        if mode == "pullback":
            h[399] = a * 1.155
            l[400] = a * 1.20
        v = rng.integers(800_000, 1_800_000, len(c)).astype(float)
        if spike:
            v[-1] = v[-21:-1].mean() * 2.4
        daily_map[sym] = pd.DataFrame({"Open": o, "High": h, "Low": l, "Close": c, "Volume": v}, index=dates)
        membership[sym] = idx
        names[sym] = nm
        sectors[sym] = sec

    fx = {
        "EUR": 1.0, "USD": 0.92, "CHF": 1.06, "NOK": 0.085, "CAD": 0.67,
        "SGD": 0.69, "KRW": 0.00067, "GBP": 1.18, "GBp": 0.0118, "JPY": 0.0061, "HKD": 0.118,
    }
    setups, charts, chart_catalog = build_all_setups(daily_map, membership, names, sectors, fx, fetch_fundamentals=False)
    if setups:
        setups[0]["earnings_date"] = (date.today() + timedelta(days=5)).strftime("%d.%m.%Y")
        setups[0]["earnings_days"] = 5

    # Demo Sektoren
    groups_out, by_sym = [], {}
    for gname, grp in SECTOR_GROUPS:
        rows = []
        for sym, lbl in grp:
            d1 = round(float(rng.normal(0.4, 1.1)), 2)
            w1 = round(float(rng.normal(1.0, 2.2)), 2)
            m1 = round(float(rng.normal(2.5, 4.0)), 2)
            rec = {"symbol": sym, "label": lbl, "group": gname, "last": 100.0, "chg_1d": d1, "chg_1w": w1, "chg_1m": m1, "above_sma50": w1 > -0.5, "tv_url": tradingview_url(sym)}
            rows.append(rec)
            by_sym[sym] = rec
        groups_out.append({"name": gname, "items": rows})
    pool = sorted([r for r in by_sym.values() if r["group"] != "Welt-Leitindizes"], key=lambda x: x["chg_1w"], reverse=True)
    sectors_obj = {
        "regime": {"code": "risk_on", "label": "Risk-On (Angriff / Zykliker führen)", "detail": "Demo-Vorschau bis zum ersten GitHub-Actions-Live-Scan."},
        "top3": pool[:3], "flop3": list(reversed(pool[-3:])),
        "gold": by_sym.get("GLD"), "dxy": by_sym.get("DX-Y.NYB"), "groups": groups_out,
    }
    sched = build_macro_schedule()
    macro_obj = {
        "market": {"vix": 17.2, "vix_chg": -2.4, "us10y": 4.24, "sp500": 6028.5, "sp500_sma50_pct": 2.3, "sp500_sma200_pct": 8.1},
        "fear_greed": {"score": 52.5, "rating_de": "Neutral", "prev_close": 50.2, "prev_week": 44.8, "source": "Demo-Vorschau"},
        "indicators": {
            "cpi_yoy": {"val": 2.6, "prev": 2.7, "diff": -0.1, "date": "10/2026"},
            "core_cpi_yoy": {"val": 3.1, "prev": 3.2, "diff": -0.1, "date": "10/2026"},
            "unrate": {"val": 4.1, "prev": 4.1, "diff": 0.0, "date": "10/2026"},
            "nfp": {"val": 178, "prev": 162, "diff": 16, "date": "10/2026"},
            "icsa": {"val": 218.0, "prev": 221.0, "diff": -3.0, "date": "21.11.26"},
            "fedfunds": {"val": 4.25, "prev": 4.5, "diff": -0.25, "date": "11/2026"},
        },
        "schedule": sched,
    }
    macro_obj["traffic_light"] = compute_traffic_light(macro_obj, sched)
    latest = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "is_demo": True,
        "universe_count": len(daily_map),
        "favorites_count": len(CUSTOM_TICKERS),
        "eurusd": round(1.0 / fx["USD"], 4),
        "counts": {
            "total": len(setups),
            "multi": sum(1 for s in setups if len(s["scanners"]) >= 2),
            "focus": sum(1 for s in setups if "focus" in s["scanners"]),
            "pattern": sum(1 for s in setups if "pattern" in s["scanners"]),
            "sma200": sum(1 for s in setups if "sma200" in s["scanners"]),
            "bollinger": sum(1 for s in setups if "bollinger" in s["scanners"]),
            "trend": sum(1 for s in setups if "trend" in s["scanners"]),
            "volpop": sum(1 for s in setups if "volpop" in s["scanners"]),
        },
        "setups": setups,
        "chart_catalog": chart_catalog,
        "sectors": sectors_obj,
        "macro": macro_obj,
        "market_pulse": generate_demo_market_pulse(),
    }
    return latest, charts


def main():
    parser = argparse.ArgumentParser(description="Swing-Trading Setup-Maschine Scanner")
    parser.add_argument("--demo", action="store_true", help="Erzeugt lokale Demo-Daten für Tests")
    args = parser.parse_args()

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    latest_path = DATA_DIR / "latest.json"
    charts_path = DATA_DIR / "charts.json"

    if args.demo:
        print("Erzeuge Demo-Datensatz...")
        latest, charts = generate_demo_data()
    else:
        print(f"1. Lade Aktien-Universum (S&P 500, DAX 40, CAC 40 + {len(CUSTOM_TICKERS)} Favoriten)...")
        tickers, membership, names, sectors = fetch_universe()
        print(f"   -> {len(tickers)} eindeutige Ticker erfasst.")

        print("2. Lade Wechselkurse (EUR inkl. GBp/100), Sektoren (27), US-Makro & S&P 500 IBD Market Pulse...")
        with ThreadPoolExecutor(max_workers=4) as ex:
            f_fx = ex.submit(fetch_fx_rates)
            f_sec = ex.submit(fetch_sectors)
            f_mac = ex.submit(fetch_macro)
            f_mp = ex.submit(fetch_market_pulse)
            fx_rates = f_fx.result()
            sectors_obj = f_sec.result()
            macro_obj = f_mac.result()
            market_pulse_obj = f_mp.result()

        if market_pulse_obj is None and latest_path.exists():
            try:
                prev_latest = json.loads(latest_path.read_text(encoding="utf-8"))
                market_pulse_obj = prev_latest.get("market_pulse")
                if market_pulse_obj:
                    print("   -> Verwende vorhandenen IBD Market Pulse aus letzter latest.json als Fallback.")
            except Exception:
                pass

        print("3. Lade historische 2J-Tagesdaten in Chunks...")
        daily_map = download_daily_chunked(tickers, chunk_size=120)
        print(f"   -> Kursdaten für {len(daily_map)} Aktien geladen.")

        print("4. Berechne alle Swing-Scanner, bullische Formationen, Setup-Scores, Trade-Rahmen & Charts...")
        setups, charts, chart_catalog = build_all_setups(daily_map, membership, names, sectors, fx_rates, fetch_fundamentals=True)
        print(f"   -> {len(setups)} Setups gefunden, {len(charts)} Charts & {len(chart_catalog)} Katalog-Einträge vorbereitet.")

        latest = {
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "is_demo": False,
            "universe_count": len(daily_map),
            "favorites_count": len(CUSTOM_TICKERS),
            "eurusd": round(1.0 / fx_rates.get("USD", 0.92), 4),
            "counts": {
                "total": len(setups),
                "multi": sum(1 for s in setups if len(s["scanners"]) >= 2),
                "focus": sum(1 for s in setups if "focus" in s["scanners"]),
                "pattern": sum(1 for s in setups if "pattern" in s["scanners"]),
                "sma200": sum(1 for s in setups if "sma200" in s["scanners"]),
                "bollinger": sum(1 for s in setups if "bollinger" in s["scanners"]),
                "trend": sum(1 for s in setups if "trend" in s["scanners"]),
                "volpop": sum(1 for s in setups if "volpop" in s["scanners"]),
            },
            "setups": setups,
            "chart_catalog": chart_catalog,
            "sectors": sectors_obj,
            "macro": macro_obj,
            "market_pulse": market_pulse_obj,
        }

    latest_path.write_text(json.dumps(latest, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    charts_path.write_text(json.dumps(charts, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"✅ Fertig: {latest_path.name} ({latest_path.stat().st_size:,} B), {charts_path.name} ({charts_path.stat().st_size:,} B)")


if __name__ == "__main__":
    main()
