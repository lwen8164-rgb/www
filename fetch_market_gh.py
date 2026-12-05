import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone


DEFAULT_CODES = [
    "603893",
    "002448",
    "605088",
    "603456",
    "002300",
    "603738",
    "600006",
    "000559",
]


def _http_json(url: str, headers: dict, timeout: float = 10.0) -> dict:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="ignore")
    return json.loads(raw)


def _resolve_if_name(token: str) -> str:
    t = (token or "").strip()
    m6 = re.search(r"\b(\d{6})\b", t)
    if m6:
        return m6.group(1)
    zh = re.findall(r"[\u4e00-\u9fa5\*]{2,8}", t)
    if not zh:
        return ""
    kw = zh[0]
    url = (
        "https://searchapi.eastmoney.com/api/suggest/get"
        f"?input={urllib.parse.quote(kw)}&type=14&token=D43BF722C8E33BDC906FB84D85E326E8&count=3"
    )
    try:
        data = _http_json(
            url,
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"},
        )
        rows = (((data or {}).get("QuotationCodeTable") or {}).get("Data")) or []
        for r in rows:
            c6 = str(r.get("Code") or "").strip()
            if re.fullmatch(r"\d{6}", c6) and not c6.startswith("399") and c6 != "000001":
                return c6
    except Exception:
        pass
    return ""


def _parse_codes(raw_codes: str) -> list[str]:
    if not (raw_codes or "").strip():
        return list(DEFAULT_CODES)
    parts = re.split(r"[\s,;；，、]+", raw_codes.strip())
    out: list[str] = []
    seen = set()
    for p in parts:
        c6 = _resolve_if_name(p)
        if c6 and c6 not in seen:
            seen.add(c6)
            out.append(c6)
    return out or list(DEFAULT_CODES)


def fetch_stock_60(code6: str) -> dict | None:
    secid = f"1.{code6}" if code6.startswith(("5", "6", "9")) else f"0.{code6}"
    kline_url = (
        "https://push2his.eastmoney.com/api/qt/stock/kline/get"
        f"?secid={secid}&fields1=f1,f2,f3,f4,f5,f6"
        "&fields2=f51,f52,f53,f54,f55,f56&klt=101&fqt=1&end=20500101&lmt=60"
    )
    info_url = f"https://push2.eastmoney.com/api/qt/stock/get?secid={secid}&fields=f58,f43,f60,f170"

    name = ""
    try:
        info_data = _http_json(
            info_url,
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"},
        )
        name = str((((info_data or {}).get("data") or {}).get("f58")) or "").strip()
    except Exception:
        pass

    k_data = _http_json(
        kline_url,
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"},
    )
    klines = (((k_data or {}).get("data") or {}).get("klines")) or []
    bars = []
    for line in klines[-60:]:
        parts = str(line).split(",")
        if len(parts) < 6:
            continue
        o_v = float(parts[1])
        c_v = float(parts[2])
        h_v = float(parts[3])
        l_v = float(parts[4])
        vol_v = float(parts[5])
        if o_v > 0 and h_v > 0 and l_v > 0 and c_v > 0:
            bars.append(
                {
                    "date": parts[0].strip(),
                    "open": o_v,
                    "close": c_v,
                    "high": h_v,
                    "low": l_v,
                    "volume": max(0.0, vol_v),
                }
            )
    if not bars:
        return None

    last_b = bars[-1]
    prev_c = bars[-2]["close"] if len(bars) >= 2 else last_b["open"]
    pct_chg = ((last_b["close"] - prev_c) / prev_c * 100.0) if prev_c > 0 else 0.0
    return {
        "code": code6,
        "name": name or code6,
        "last_price": last_b["close"],
        "pct_chg": round(pct_chg, 2),
        "bars": bars,
    }


def main() -> None:
    raw_codes = os.getenv("MANUAL_CODES", "")
    codes = _parse_codes(raw_codes)

    os.makedirs("data", exist_ok=True)
    out_path = os.path.join("data", "market_gh.json")

    existing_stocks = {}
    if os.path.exists(out_path):
        try:
            with open(out_path, "r", encoding="utf-8") as f:
                old_payload = json.load(f) or {}
            existing_stocks = dict(old_payload.get("stocks") or {})
        except Exception:
            existing_stocks = {}

    for c6 in codes:
        try:
            item = fetch_stock_60(c6)
            if item:
                existing_stocks[c6] = item
                print(f"[OK] {c6} {item['name']} bars={len(item['bars'])} last={item['last_price']}")
            else:
                print(f"[SKIP] {c6} 无有效K线")
        except Exception as e:
            print(f"[ERR] {c6}: {e}")

    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "stocks": existing_stocks,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
