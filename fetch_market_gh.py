import datetime
import json
import os
import re
import ssl
import time
import urllib.request
from typing import Any, Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_JSON_PATH = os.path.join(BASE_DIR, "data", "market_gh.json")
MAX_BARS = 80

# 默认种子池（若存在更长列表或已有 market_gh.json，会自动合并扩充）
DEFAULT_CODES: List[str] = [
    "603893",  # 瑞芯微
    "000831",  # 中国稀土
    "600559",  # 老白干酒
    "600601",  # 方正科技
    "000155",  # 川能动力
    "000159",  # 国际实业
    "000156",  # 华数传媒
    "002448",
    "605088",
    "603456",
    "603738",
    "002771",
    "603236",
    "600519",
    "300750",
    "601899",
    "600941",
    "510300",
]


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).replace(",", "").strip()
    if not s or s == "-":
        return default
    try:
        return float(s)
    except ValueError:
        return default


def _normalize_bar(item: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(item, dict):
        return None
    o_v = _safe_float(item.get("open"))
    c_v = _safe_float(item.get("close"))
    h_v = _safe_float(item.get("high"))
    l_v = _safe_float(item.get("low"))
    if o_v <= 0 or h_v <= 0 or l_v <= 0 or c_v <= 0:
        return None
    vol_v = max(0.0, _safe_float(item.get("volume", item.get("vol", item.get("amount", 0.0)))))
    return {
        "date": str(item.get("date") or item.get("day") or "").strip(),
        "open": o_v,
        "high": h_v,
        "low": l_v,
        "close": c_v,
        "volume": vol_v,
    }


def _normalize_bars(raw_bars: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw_bars, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in raw_bars:
        nb = _normalize_bar(item)
        if nb:
            out.append(nb)
    return out[-MAX_BARS:]


def _http_get_text(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 10.0) -> str:
    req = urllib.request.Request(
        url,
        headers=headers
        or {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Connection": "close",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.URLError as e:
        if "CERTIFICATE_VERIFY_FAILED" in str(e):
            ctx = ssl._create_unverified_context()
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                raw = resp.read()
        else:
            raise
    for enc in ("utf-8", "gb18030", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _to_pref_symbol(code: str) -> str:
    c = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(c) != 6:
        return ""
    if c.startswith(("6", "5", "9")):
        return f"sh{c}"
    if c.startswith(("4", "8", "92")):
        return f"bj{c}"
    return f"sz{c}"


def _fetch_spot(code: str) -> Dict[str, Any]:
    """获取最新现价/涨跌幅/名称（腾讯 -> 新浪 -> 东方财富）"""
    digits = "".join(ch for ch in str(code or "") if ch.isdigit())
    symbol = _to_pref_symbol(digits)
    if not symbol:
        return {}

    # 1. 腾讯
    try:
        raw = _http_get_text(
            f"https://qt.gtimg.cn/q={symbol}",
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/", "Connection": "close"},
            timeout=6.0,
        )
        m = re.search(r'="([^"]*)"', raw)
        if m and m.group(1).strip():
            f = m.group(1).split("~")
            if len(f) >= 33:
                name = f[1].strip()
                last_p = _safe_float(f[3])
                prev_c = _safe_float(f[4])
                if last_p <= 0 and prev_c > 0:
                    last_p = prev_c
                if last_p > 0:
                    pct = _safe_float(f[32], ((last_p - prev_c) / prev_c * 100.0) if prev_c > 0 else 0.0)
                    return {"name": name, "last_price": last_p, "pct_chg": round(pct, 2)}
    except Exception:
        pass

    # 2. 新浪
    try:
        raw = _http_get_text(
            f"https://hq.sinajs.cn/list={symbol}",
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/", "Connection": "close"},
            timeout=6.0,
        )
        m = re.search(r'="([^"]*)"', raw)
        if m and m.group(1).strip():
            f = m.group(1).split(",")
            if len(f) >= 4:
                name = f[0].strip()
                prev_c = _safe_float(f[2])
                last_p = _safe_float(f[3])
                if last_p <= 0 and prev_c > 0:
                    last_p = prev_c
                if last_p > 0:
                    pct = ((last_p - prev_c) / prev_c * 100.0) if prev_c > 0 else 0.0
                    return {"name": name, "last_price": last_p, "pct_chg": round(pct, 2)}
    except Exception:
        pass

    # 3. 东方财富
    market = "1" if digits.startswith(("5", "6", "9")) else "0"
    try:
        raw = _http_get_text(
            f"https://push2.eastmoney.com/api/qt/stock/get?secid={market}.{digits}&fields=f43,f58,f60,f170",
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/", "Connection": "close"},
            timeout=6.0,
        )
        d = ((json.loads(raw) or {}).get("data")) or {}
        raw_p = _safe_float(d.get("f43"))
        if raw_p > 0:
            price = raw_p / 100.0 if raw_p > 500 else raw_p
            raw_prev = _safe_float(d.get("f60"))
            prev_c = raw_prev / 100.0 if raw_prev > 500 else raw_prev
            raw_pct = d.get("f170")
            if raw_pct is not None and str(raw_pct) != "-":
                p_val = _safe_float(raw_pct)
                pct = p_val / 100.0 if abs(p_val) > 30 else p_val
            else:
                pct = ((price - prev_c) / prev_c * 100.0) if prev_c > 0 else 0.0
            return {
                "name": str(d.get("f58") or "").strip(),
                "last_price": round(price, 3),
                "pct_chg": round(pct, 2),
            }
    except Exception:
        pass

    return {}


def _fetch_daily_bars(code: str, limit: int = MAX_BARS) -> List[Dict[str, Any]]:
    """获取日线 K 线（含成交量 volume）：腾讯 fqkline -> 东方财富 push2his"""
    digits = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(digits) != 6:
        return []
    symbol = _to_pref_symbol(digits)

    # 1. 腾讯 fqkline
    if symbol:
        qq_url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,{limit},qfq"
        for attempt in range(2):
            try:
                raw = _http_get_text(
                    qq_url,
                    headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/", "Connection": "close"},
                    timeout=10.0,
                )
                payload = json.loads(raw)
                s_data = ((payload or {}).get("data") or {}).get(symbol) or {}
                rows = s_data.get("qfqday") or s_data.get("day") or []
                bars: List[Dict[str, Any]] = []
                for r in rows[-limit:]:
                    if not isinstance(r, (list, tuple)) or len(r) < 5:
                        continue
                    nb = _normalize_bar(
                        {
                            "date": str(r[0]).strip(),
                            "open": r[1],
                            "close": r[2],
                            "high": r[3],
                            "low": r[4],
                            "volume": r[5] if len(r) > 5 else 0.0,
                        }
                    )
                    if nb:
                        bars.append(nb)
                if bars:
                    return bars
                break
            except Exception:
                if attempt == 0:
                    time.sleep(1.0)

    # 2. 东方财富 push2his
    market = "1" if digits.startswith(("5", "6", "9")) else "0"
    em_url = (
        f"https://push2his.eastmoney.com/api/qt/stock/kline/get"
        f"?secid={market}.{digits}&fields1=f1,f2,f3,f4,f5,f6"
        f"&fields2=f
