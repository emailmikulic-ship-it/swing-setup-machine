#!/usr/bin/env python3
"""
S&P 500 (^GSPC) Market Pulse Analyzer nach Investor's Business Daily (IBD) Methodik.

Ruft historische Tagesdaten über yfinance ab, berechnet 21-EMA, 50-SMA und 200-SMA,
zählt IBD Distribution Days im rollierenden 25-Handelstage-Fenster, erkennt
Rallye-Versuche (Rally Attempts) sowie Follow-Through Days (FTD) und bestimmt den
aktuellen IBD-Trend-Status (Confirmed Uptrend, Uptrend Under Pressure, Market in Correction).
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf

TICKER = "^GSPC"
DISPLAY_TRADING_DAYS = 252  # ~12 Monate Handelstage
DIST_WINDOW_DAYS = 25       # IBD 25-Handelstage-Fenster für Distribution Days
DIST_MIN_DROP_PCT = -0.20   # Mindestens -0,20 % Tagesverlust bei höherem Volumen
DIST_EXPIRE_RALLY_PCT = 5.0 # IBD-Regel: +5 % Rallye über Schlusskurs löscht D-Day
FTD_MIN_DAY = 4             # Follow-Through Day frühestens ab Rallye-Tag 4
FTD_MIN_GAIN_PCT = 1.25     # Mindestens +1,25 % (stark ab +1,50 %) bei steigendem Volumen
FTD_STRONG_GAIN_PCT = 1.50


def safe_round(val: Any, digits: int = 2) -> float | None:
    if val is None:
        return None
    try:
        fval = float(val)
        if math.isnan(fval) or math.isinf(fval):
            return None
        return round(fval, digits)
    except (TypeError, ValueError):
        return None


def fetch_sp500_history() -> pd.DataFrame:
    """
    Lädt ca. 2 Jahre historische Tagesdaten für ^GSPC über yfinance, damit der
    200-SMA über den gesamten angezeigten 12-Monats-Zeitraum vollständig berechnet
    werden kann.
    """
    ticker = yf.Ticker(TICKER)
    df = ticker.history(period="2y", interval="1d", auto_adjust=False)

    if df is None or df.empty:
        df = yf.download(TICKER, period="2y", interval="1d", progress=False, auto_adjust=False)

    if df is None or df.empty:
        raise RuntimeError(f"Keine Daten von yfinance für {TICKER} erhalten.")

    # MultiIndex-Spalten (z. B. bei yf.download) normalisieren
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    required_cols = ["Open", "High", "Low", "Close", "Volume"]
    missing = [c for c in required_cols if c not in df.columns]
    if missing:
        raise RuntimeError(f"Fehlende Spalten in yfinance-Daten: {missing}")

    df = df[required_cols].copy()
    df = df.dropna(subset=["Close", "High", "Low"])
    df["Volume"] = df["Volume"].fillna(0).astype(float)
    df.index = pd.to_datetime(df.index).tz_localize(None)
    df = df.sort_index()
    return df


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Berechnet 21-EMA, 50-SMA, 200-SMA sowie Tagesveränderungen und Volumenvergleich."""
    data = df.copy()
    data["ema_21"] = data["Close"].ewm(span=21, adjust=False).mean()
    data["sma_50"] = data["Close"].rolling(window=50, min_periods=50).mean()
    data["sma_200"] = data["Close"].rolling(window=200, min_periods=200).mean()

    data["prev_close"] = data["Close"].shift(1)
    data["prev_volume"] = data["Volume"].shift(1)
    data["pct_change"] = (data["Close"] - data["prev_close"]) / data["prev_close"] * 100.0
    data["vol_change_pct"] = (
        (data["Volume"] - data["prev_volume"]) / data["prev_volume"].replace(0, pd.NA) * 100.0
    )
    data["higher_volume"] = (data["Volume"] > data["prev_volume"]) & (data["prev_volume"] > 0)

    # Roh-Kriterium für einen Distribution Day nach IBD:
    # Schlusskurs mindestens 0,2 % im Minus UND höheres Volumen als am Vortag
    data["is_dist_day_raw"] = (data["pct_change"] <= DIST_MIN_DROP_PCT) & data["higher_volume"]

    # Rollierendes 52-Wochen-Hoch (für Drawdown-Bewertung)
    data["rolling_high_252"] = data["High"].rolling(window=252, min_periods=20).max()
    data["drawdown_pct"] = (data["Close"] - data["rolling_high_252"]) / data["rolling_high_252"] * 100.0

    # Schlusskurs in oberer Hälfte der Tagesrange (wichtig für Rallye-Tag 1)
    day_range = (data["High"] - data["Low"]).replace(0, pd.NA)
    data["close_in_upper_half"] = (data["Close"] - data["Low"]) / day_range >= 0.5
    data["close_in_upper_half"] = data["close_in_upper_half"].fillna(False)

    return data


def analyze_ibd_market_pulse(data: pd.DataFrame) -> dict[str, Any]:
    """
    Führt die vollständige IBD-Market-Pulse-Logik Tag für Tag aus:
    - Aktive Distribution Days innerhalb der letzten 25 Handelstage (inkl. 5-%-Rallye-Verfall)
    - Rallye-Versuche (Rally Attempts) während Korrekturen
    - Follow-Through Days (ab Tag 4 einer Rallye mit >= +1,25 % bei steigendem Volumen)
    - Trend-Status: Confirmed Uptrend / Uptrend Under Pressure / Market in Correction
    """
    n = len(data)
    dates = [idx.strftime("%Y-%m-%d") for idx in data.index]
    opens = data["Open"].tolist()
    highs = data["High"].tolist()
    lows = data["Low"].tolist()
    closes = data["Close"].tolist()
    volumes = data["Volume"].tolist()
    prev_volumes = data["prev_volume"].tolist()
    pct_changes = data["pct_change"].tolist()
    vol_changes = data["vol_change_pct"].tolist()
    higher_vols = data["higher_volume"].tolist()
    raw_dist = data["is_dist_day_raw"].tolist()
    ema21s = data["ema_21"].tolist()
    sma50s = data["sma_50"].tolist()
    sma200s = data["sma_200"].tolist()
    drawdowns = data["drawdown_pct"].tolist()
    upper_half = data["close_in_upper_half"].tolist()

    # Liste aller Distribution Days (Tracking für 25-Tage-Fenster & 5-%-Verfall)
    all_dist_records: list[dict[str, Any]] = []
    # Historische Events für Rally Attempts & Follow-Through Days
    rally_events: list[dict[str, Any]] = []
    ftd_events: list[dict[str, Any]] = []
    status_transitions: list[dict[str, Any]] = []

    # Startzustand bestimmen (erste ~200 Tage dienen zum Einschwingen der Indikatoren)
    status = "Confirmed Uptrend"
    rally_active = False
    rally_day = 0
    rally_start_idx: int | None = None
    rally_low: float | None = None
    correction_low: float | None = None
    last_ftd_idx: int | None = None
    last_ftd_low: float | None = None
    uptrend_start_idx: int = 0

    daily_records: list[dict[str, Any]] = []

    for i in range(n):
        c = closes[i]
        h = highs[i]
        l = lows[i]
        o = opens[i]
        v = volumes[i]
        pv = prev_volumes[i]
        pct = pct_changes[i] if pct_changes[i] is not None and not pd.isna(pct_changes[i]) else 0.0
        vchg = vol_changes[i] if vol_changes[i] is not None and not pd.isna(vol_changes[i]) else None
        hvol = bool(higher_vols[i])
        ema21 = ema21s[i] if not pd.isna(ema21s[i]) else None
        sma50 = sma50s[i] if not pd.isna(sma50s[i]) else None
        sma200 = sma200s[i] if not pd.isna(sma200s[i]) else None
        dd = drawdowns[i] if not pd.isna(drawdowns[i]) else 0.0

        # 1. Distribution Day prüfen und bestehende Distribution Days auf 5-%-Verfall aktualisieren
        for rec in all_dist_records:
            if not rec["expired_by_rally"] and (i - rec["idx"]) <= DIST_WINDOW_DAYS:
                rally_from_close = (h - rec["close"]) / rec["close"] * 100.0
                if rally_from_close >= DIST_EXPIRE_RALLY_PCT:
                    rec["expired_by_rally"] = True
                    rec["expired_rally_date"] = dates[i]

        is_today_dist = bool(raw_dist[i])
        if is_today_dist:
            all_dist_records.append(
                {
                    "idx": i,
                    "date": dates[i],
                    "close": round(c, 2),
                    "pct_change": round(pct, 2),
                    "volume": int(v),
                    "prev_volume": int(pv) if pv is not None and not pd.isna(pv) else 0,
                    "vol_change_pct": safe_round(vchg, 1),
                    "expired_by_rally": False,
                    "expired_rally_date": None,
                }
            )

        # Aktive Distribution Days im 25-Handelstage-Fenster zählen
        window_start = max(0, i - DIST_WINDOW_DAYS + 1)
        effective_start = max(window_start, uptrend_start_idx) if status != "Market in Correction" else window_start
        raw_25d = [r for r in all_dist_records if r["idx"] >= window_start]
        active_25d = [r for r in all_dist_records if r["idx"] >= effective_start and not r["expired_by_rally"]]
        active_dist_count = len(active_25d)
        raw_dist_count = len(raw_25d)

        # Erst ab vorhandenem 50-SMA valide IBD-Zustandsmaschine laufen lassen
        prev_status = status
        is_rally_day1 = False
        is_ftd = False
        ftd_strength = None

        if sma50 is not None and ema21 is not None:
            above_21 = c >= ema21
            above_50 = c >= sma50
            above_200 = (c >= sma200) if sma200 is not None else True

            if status == "Market in Correction":
                if correction_low is None or l < correction_low:
                    correction_low = l

                if not rally_active:
                    if pct > 0 or (l <= correction_low and upper_half[i]):
                        rally_active = True
                        rally_day = 1
                        rally_start_idx = i
                        rally_low = min(l, correction_low)
                        is_rally_day1 = True
                        rally_events.append(
                            {
                                "idx": i,
                                "start_date": dates[i],
                                "rally_low": round(rally_low, 2),
                                "status": "Aktiv",
                                "days_lasted": 1,
                                "ftd_date": None,
                                "failed_date": None,
                            }
                        )
                else:
                    if rally_low is not None and l < rally_low:
                        if rally_events:
                            rally_events[-1]["status"] = "Gescheitert (Tief unterschritten)"
                            rally_events[-1]["failed_date"] = dates[i]
                        rally_active = False
                        rally_day = 0
                        correction_low = l

                        if upper_half[i]:
                            rally_active = True
                            rally_day = 1
                            rally_start_idx = i
                            rally_low = l
                            is_rally_day1 = True
                            rally_events.append(
                                {
                                    "idx": i,
                                    "start_date": dates[i],
                                    "rally_low": round(rally_low, 2),
                                    "status": "Aktiv",
                                    "days_lasted": 1,
                                    "ftd_date": None,
                                    "failed_date": None,
                                }
                            )
                    else:
                        rally_day += 1
                        if rally_events:
                            rally_events[-1]["days_lasted"] = rally_day

                        if rally_day >= FTD_MIN_DAY and pct >= FTD_MIN_GAIN_PCT and hvol:
                            is_ftd = True
                            ftd_strength = (
                                "Stark (>= 1,50 %)" if pct >= FTD_STRONG_GAIN_PCT else "Bestätigt (>= 1,25 %)"
                            )
                            last_ftd_idx = i
                            last_ftd_low = l
                            uptrend_start_idx = i
                            active_dist_count = 0
                            status = "Confirmed Uptrend"
                            rally_active = False
                            if rally_events:
                                rally_events[-1]["status"] = f"Follow-Through Day (Tag {rally_day})"
                                rally_events[-1]["ftd_date"] = dates[i]
                            ftd_events.append(
                                {
                                    "idx": i,
                                    "date": dates[i],
                                    "rally_day": rally_day,
                                    "close": round(c, 2),
                                    "pct_change": round(pct, 2),
                                    "volume": int(v),
                                    "vol_change_pct": safe_round(vchg, 1),
                                    "strength": ftd_strength,
                                    "rally_start_date": dates[rally_start_idx] if rally_start_idx is not None else None,
                                }
                            )
                        elif above_21 and above_50 and above_200 and dd > -2.0 and active_dist_count <= 2:
                            status = "Confirmed Uptrend"
                            uptrend_start_idx = i
                            rally_active = False
                            if rally_events:
                                rally_events[-1]["status"] = "Erholung über Trendlinien"

            else:
                ftd_failed = (
                    last_ftd_idx is not None
                    and last_ftd_low is not None
                    and (i - last_ftd_idx) <= 10
                    and c < last_ftd_low
                )

                enter_correction = (
                    ftd_failed
                    or (active_dist_count >= 6 and not above_21)
                    or (active_dist_count >= 5 and not above_50)
                    or (not above_50 and not above_200 and dd <= -5.0)
                    or (dd <= -10.0 and not above_50)
                )

                if enter_correction:
                    status = "Market in Correction"
                    correction_low = l
                    rally_active = False
                    rally_day = 0
                    rally_low = None
                    last_ftd_idx = None
                    last_ftd_low = None
                else:
                    under_pressure = (
                        active_dist_count >= 4
                        or (not above_50 and active_dist_count >= 2)
                        or (not above_21 and active_dist_count >= 3)
                        or (not above_50 and not above_21)
                    )
                    if under_pressure:
                        status = "Uptrend Under Pressure"
                    elif active_dist_count <= 3 and above_21 and above_50:
                        status = "Confirmed Uptrend"

        if status != prev_status and i >= max(0, n - DISPLAY_TRADING_DAYS):
            status_transitions.append(
                {
                    "date": dates[i],
                    "from": prev_status,
                    "to": status,
                    "close": round(c, 2),
                    "active_dist_days": active_dist_count,
                }
            )

        daily_records.append(
            {
                "date": dates[i],
                "open": round(o, 2),
                "high": round(h, 2),
                "low": round(l, 2),
                "close": round(c, 2),
                "volume": int(v),
                "pct_change": safe_round(pct, 2),
                "vol_change_pct": safe_round(vchg, 1),
                "higher_volume": hvol,
                "ema_21": safe_round(ema21, 2),
                "sma_50": safe_round(sma50, 2),
                "sma_200": safe_round(sma200, 2),
                "is_distribution_day": is_today_dist,
                "active_dist_count_25d": active_dist_count,
                "raw_dist_count_25d": raw_dist_count,
                "is_rally_day1": is_rally_day1,
                "rally_day": rally_day if status == "Market in Correction" and rally_active else 0,
                "is_ftd": is_ftd,
                "ftd_strength": ftd_strength,
                "trend_status": status,
                "drawdown_pct": safe_round(dd, 2),
            }
        )

    display_start_idx = max(0, n - DISPLAY_TRADING_DAYS)
    history_12m = daily_records[display_start_idx:]

    latest = daily_records[-1]
    prev_day = daily_records[-2] if len(daily_records) >= 2 else latest

    last_idx = n - 1
    current_window_start = max(0, last_idx - DIST_WINDOW_DAYS + 1)
    effective_export_start = (
        max(current_window_start, uptrend_start_idx)
        if latest["trend_status"] != "Market in Correction"
        else current_window_start
    )
    current_window_dist = []
    for r in all_dist_records:
        if r["idx"] >= current_window_start:
            age = last_idx - r["idx"]
            days_remaining = max(0, DIST_WINDOW_DAYS - age)
            is_active = (not r["expired_by_rally"]) and (r["idx"] >= effective_export_start)
            current_window_dist.append(
                {
                    "date": r["date"],
                    "close": r["close"],
                    "pct_change": r["pct_change"],
                    "volume": r["volume"],
                    "prev_volume": r["prev_volume"],
                    "vol_change_pct": r["vol_change_pct"],
                    "sessions_ago": age,
                    "sessions_until_expiry": days_remaining,
                    "active": is_active,
                    "expired_by_rally": r["expired_by_rally"],
                    "expired_rally_date": r["expired_rally_date"],
                }
            )
    current_window_dist.sort(key=lambda x: x["date"], reverse=True)

    active_dist_list = [d for d in current_window_dist if d["active"]]
    active_dist_count = len(active_dist_list)
    raw_dist_count = len(current_window_dist)

    recent_rallies = [
        {k: v for k, v in ev.items() if k != "idx"}
        for ev in rally_events
        if ev["idx"] >= display_start_idx
    ]
    recent_rallies.reverse()

    recent_ftds = [
        {k: v for k, v in ev.items() if k != "idx"}
        for ev in ftd_events
        if ev["idx"] >= display_start_idx
    ]
    recent_ftds.reverse()

    def ma_summary(ma_val: float | None) -> dict[str, Any]:
        if ma_val is None or ma_val == 0:
            return {"value": None, "diff_pct": None, "above": None}
        diff = (latest["close"] - ma_val) / ma_val * 100.0
        return {
            "value": round(ma_val, 2),
            "diff_pct": round(diff, 2),
            "above": latest["close"] >= ma_val,
        }

    ema21_info = ma_summary(latest["ema_21"])
    sma50_info = ma_summary(latest["sma_50"])
    sma200_info = ma_summary(latest["sma_200"])

    current_status = latest["trend_status"]
    base_score = 45 if current_status == "Confirmed Uptrend" else (25 if current_status == "Uptrend Under Pressure" else 5)
    ma_points = (12 if ema21_info["above"] else 0) + (14 if sma50_info["above"] else 0) + (14 if sma200_info["above"] else 0)
    dist_points = max(0, 15 - active_dist_count * 3)
    rally_bonus = 5 if (current_status == "Market in Correction" and rally_active) else 0
    score = max(0, min(100, int(round(base_score + ma_points + dist_points + rally_bonus))))

    if current_status == "Confirmed Uptrend":
        traffic_light = "green"
        beginner_verdict = "GRÜNES LICHT — Aktienstrom positiv"
        beginner_subtitle = "Der Aufwärtstrend ist intakt. Du darfst selektiv investieren."
        beginner_advice = (
            "Großanleger stützen den Markt und die Verkaufsdruck-Tage sind im grünen Bereich. "
            "Neue Swing-Käufe in starke Setups sind nach IBD-Methodik grundsätzlich erlaubt. "
            "Achte trotzdem immer auf sauberes Risikomanagement."
        )
        recommended_exposure = "80 – 100 %"
        stay_away = False
    elif current_status == "Uptrend Under Pressure":
        traffic_light = "yellow"
        beginner_verdict = "VORSICHT — Aktienstrom schwächelt"
        beginner_subtitle = "Gelbe Ampel: Der Trend steht unter Druck. Jetzt defensiv bleiben!"
        beginner_advice = (
            "Es häufen sich Verkäufe durch Großanleger (Distribution Days) oder wichtige Trendlinien "
            "wurden verletzt. Keine aggressiven Neukäufe, Gewinne absichern, "
            "Cash-Quote erhöhen und beobachten, ob sich der Markt stabilisiert."
        )
        recommended_exposure = "30 – 60 %"
        stay_away = False
    else:
        traffic_light = "red"
        beginner_verdict = "FINGER WEG! — Aktienstrom negativ"
        beginner_subtitle = "Rote Ampel: Markt in Korrektur. Kapital schützen und abwarten!"
        beginner_advice = (
            "Der S&P 500 befindet sich laut IBD Market Pulse in einer Korrektur. Institutionelle "
            "Anleger ziehen Geld ab — 3 von 4 Aktien fallen in dieser Phase mit dem Markt. "
            "Lass die Finger von neuen Swing-Käufen, halte Cash bereit und warte auf einen "
            "bestätigten Follow-Through Day (ab Rallye-Tag 4 mit mindestens +1,25 % bei höherem Volumen)."
        )
        recommended_exposure = "0 – 20 % (Cash schützen)"
        stay_away = True

    current_rally = {
        "in_correction": current_status == "Market in Correction",
        "attempt_active": bool(current_status == "Market in Correction" and rally_active),
        "rally_day": rally_day if (current_status == "Market in Correction" and rally_active) else 0,
        "rally_start_date": (
            dates[rally_start_idx]
            if (current_status == "Market in Correction" and rally_active and rally_start_idx is not None)
            else None
        ),
        "rally_low": (
            round(rally_low, 2)
            if (current_status == "Market in Correction" and rally_active and rally_low is not None)
            else None
        ),
        "ftd_window_open": bool(
            current_status == "Market in Correction" and rally_active and rally_day >= FTD_MIN_DAY
        ),
        "last_ftd": recent_ftds[0] if recent_ftds else None,
    }

    checklist = [
        {
            "id": "trend",
            "title": "IBD Trend-Status",
            "value": current_status,
            "state": traffic_light,
            "explanation": (
                "Aufwärtstrend bestätigt"
                if current_status == "Confirmed Uptrend"
                else "Trend wackelt – Vorsicht geboten"
                if current_status == "Uptrend Under Pressure"
                else "Negativer Aktienstrom – Korrektur aktiv"
            ),
        },
        {
            "id": "distribution",
            "title": "Distribution Days (25 Tage)",
            "value": f"{active_dist_count} aktiv",
            "state": "green" if active_dist_count <= 2 else ("yellow" if active_dist_count <= 4 else "red"),
            "explanation": (
                "Kaum Verkaufsdruck durch Großanleger"
                if active_dist_count <= 2
                else "Erhöhter Verkaufsdruck – Warnsignal!"
                if active_dist_count <= 4
                else "Hoher Verkaufsdruck (5+ Tage) – Gefahr!"
            ),
        },
        {
            "id": "moving_averages",
            "title": "Kurs vs. Trendlinien",
            "value": f"{sum(bool(x['above']) for x in [ema21_info, sma50_info, sma200_info])} / 3 positiv",
            "state": (
                "green"
                if ema21_info["above"] and sma50_info["above"] and sma200_info["above"]
                else ("red" if not sma50_info["above"] and not sma200_info["above"] else "yellow")
            ),
            "explanation": (
                "Über 21-EMA, 50-SMA & 200-SMA – gesunder Aufwärtstrend"
                if ema21_info["above"] and sma50_info["above"] and sma200_info["above"]
                else "Unter 50-SMA & 200-SMA – deutlicher Abwärtstrend"
                if not sma50_info["above"] and not sma200_info["above"]
                else "Gemischtes Bild – kurz- oder mittelfristiger Trend angeschlagen"
            ),
        },
        {
            "id": "ftd",
            "title": "Rallye / Follow-Through Day",
            "value": (
                f"Rallye-Tag {current_rally['rally_day']}"
                if current_rally["attempt_active"]
                else (
                    f"Letzter FTD: {current_rally['last_ftd']['date']}"
                    if current_rally["last_ftd"]
                    else "Kein FTD nötig (Aufwärtstrend)"
                )
            ),
            "state": (
                "yellow"
                if current_rally["attempt_active"]
                else ("red" if current_status == "Market in Correction" else "green")
            ),
            "explanation": (
                "Warte auf FTD (>= +1,25 % bei höherem Volumen ab Tag 4)"
                if current_rally["attempt_active"]
                else (
                    "Noch kein Rallye-Versuch gestartet – weiter abwarten"
                    if current_status == "Market in Correction"
                    else "Kein Bodenbildungs-Signal erforderlich"
                )
            ),
        },
    ]

    high_12m = max(d["high"] for d in history_12m)
    low_12m = min(d["low"] for d in history_12m)
    first_close_12m = history_12m[0]["close"]
    perf_12m = (latest["close"] - first_close_12m) / first_close_12m * 100.0

    return {
        "meta": {
            "ticker": TICKER,
            "name": "S&P 500 Index",
            "methodology": "Investor's Business Daily (IBD) Market Pulse",
            "updated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "last_trading_date": latest["date"],
            "history_start_date": history_12m[0]["date"],
            "trading_days_count": len(history_12m),
            "source": "Yahoo Finance (yfinance)",
        },
        "market_pulse": {
            "trend_status": current_status,
            "traffic_light": traffic_light,
            "stay_away": stay_away,
            "health_score": score,
            "beginner_verdict": beginner_verdict,
            "beginner_subtitle": beginner_subtitle,
            "beginner_advice": beginner_advice,
            "recommended_exposure": recommended_exposure,
            "checklist": checklist,
        },
        "latest": {
            "date": latest["date"],
            "open": latest["open"],
            "high": latest["high"],
            "low": latest["low"],
            "close": latest["close"],
            "prev_close": prev_day["close"],
            "change_points": round(latest["close"] - prev_day["close"], 2),
            "pct_change": latest["pct_change"],
            "volume": latest["volume"],
            "vol_change_pct": latest["vol_change_pct"],
            "higher_volume": latest["higher_volume"],
            "drawdown_from_high_pct": latest["drawdown_pct"],
            "high_12m": round(high_12m, 2),
            "low_12m": round(low_12m, 2),
            "perf_12m_pct": round(perf_12m, 2),
        },
        "moving_averages": {
            "ema_21": ema21_info,
            "sma_50": sma50_info,
            "sma_200": sma200_info,
        },
        "distribution_days": {
            "window_days": DIST_WINDOW_DAYS,
            "min_drop_pct": DIST_MIN_DROP_PCT,
            "active_count": active_dist_count,
            "raw_count": raw_dist_count,
            "warning_threshold": 4,
            "danger_threshold": 5,
            "items": current_window_dist,
        },
        "rally_and_ftd": {
            "ftd_min_day": FTD_MIN_DAY,
            "ftd_min_gain_pct": FTD_MIN_GAIN_PCT,
            "ftd_strong_gain_pct": FTD_STRONG_GAIN_PCT,
            "current_rally": current_rally,
            "recent_ftds": recent_ftds,
            "recent_rallies": recent_rallies[:8],
        },
        "status_transitions": list(reversed(status_transitions[-10:])),
        "history": history_12m,
    }


def fetch_market_pulse() -> dict[str, Any] | None:
    """Lädt ^GSPC und berechnet den kompletten IBD Market Pulse. Bei Fehler -> None."""
    try:
        df = fetch_sp500_history()
        enriched = compute_indicators(df)
        payload = analyze_ibd_market_pulse(enriched)
        print(
            f"   -> IBD Market Pulse (^GSPC, {payload['meta']['last_trading_date']}): "
            f"{payload['market_pulse']['trend_status']} | "
            f"D-Days (25T): {payload['distribution_days']['active_count']}"
        )
        return payload
    except Exception as exc:
        print(f"   ⚠️ IBD Market Pulse konnte nicht geladen werden: {exc}")
        return None


def generate_demo_market_pulse(seed: int = 42) -> dict[str, Any]:
    """Erzeugt realistische synthetische ^GSPC-Daten für den --demo Modus."""
    rng = np.random.default_rng(seed)
    n_days = 460
    end_dt = datetime.now(timezone.utc).date()
    dates = pd.bdate_range(end=end_dt, periods=n_days)

    prices = [5200.0]
    for i in range(1, n_days):
        drift = 0.0005 if i < 360 or i > 395 else -0.0028
        ret = rng.normal(drift, 0.0085)
        prices.append(max(3500.0, prices[-1] * (1.0 + ret)))

    closes = np.array(prices)
    opens = closes * (1.0 + rng.normal(0.0, 0.0025, size=n_days))
    highs = np.maximum(opens, closes) * (1.0 + np.abs(rng.normal(0.003, 0.0025, size=n_days)))
    lows = np.minimum(opens, closes) * (1.0 - np.abs(rng.normal(0.003, 0.0025, size=n_days)))
    vols = rng.integers(3_100_000_000, 5_400_000_000, size=n_days).astype(float)

    df = pd.DataFrame(
        {"Open": opens, "High": highs, "Low": lows, "Close": closes, "Volume": vols},
        index=dates,
    )
    enriched = compute_indicators(df)
    payload = analyze_ibd_market_pulse(enriched)
    payload["meta"]["source"] = "Demo-Vorschau (synthetisch)"
    return payload
