import os
import time
import xml.etree.ElementTree as ET

import pandas as pd
import requests
import yfinance as yf

TOKEN = os.environ.get("TELEGRAM_TOKEN")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

# ---------- تنظیمات شما ----------
CAPITAL = 1000        # سرمایه به دلار
RISK = 0.01           # ریسک هر معامله: ۱٪
# فقط چیزهایی که خریده‌اید، با حد ضررشان. مثال: {"ETH-USD": 1430}
HOLDINGS = {}
# رویدادهای مهم (خودتان به‌روز کنید)
EVENTS = {
    "2027-01-18": "اجرای قانون استیبل‌کوین آمریکا",
    "2027-01-26": "ارتقای Glamsterdam اتریوم (برنامه‌ریزی‌شده)",
    "2027-01-27": "تصمیم نرخ بهره آمریکا (تاریخ را تأیید کنید)",
}

# نماد: (نام، کد اوپن اینترست، عبارت جستجوی خبر)
ASSETS = {
    "GC=F": ("🥇 طلا", None, "gold price"),
    "SI=F": ("🥈 نقره", None, "silver price"),
    "BTC-USD": ("₿ بیت‌کوین", "BTC", "bitcoin"),
    "DOGE-USD": ("🐕 دوج کوین", "DOGE", "dogecoin"),
    "XRP-USD": ("💧 ریپل", "XRP", "XRP Ripple"),
    "SOL-USD": ("☀️ سولانا", "SOL", "Solana"),
    "ETH-USD": ("💎 اتریوم", "ETH", "Ethereum"),
    "AVAX-USD": ("🏔️ آوالانچ", "AVAX", "Avalanche AVAX"),
}


def get_prices(ticker):
    data = yf.download(ticker, period="1y", interval="1d",
                       auto_adjust=False, progress=False)
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)
    df = data[["High", "Low", "Close", "Volume"]].dropna()
    if df.empty:
        raise ValueError("داده‌ای دریافت نشد")
    live = float(df["Close"].iloc[-1])
    # فقط کندل‌های بسته‌شده
    df = df[df.index.date < pd.Timestamp.now(tz="UTC").date()]
    if len(df) < 30:
        raise ValueError("داده کافی نیست")
    age = (pd.Timestamp.now(tz="UTC").date() - df.index[-1].date()).days
    if age > 5:
        raise ValueError("داده قدیمی است")
    return df, live


def okx(path, params):
    r = requests.get("https://www.okx.com" + path, params=params, timeout=15)
    r.raise_for_status()
    body = r.json()
    if body.get("code") != "0" or not body.get("data"):
        raise ValueError("no data")
    return body["data"]


def open_interest(ccy):
    """تغییر ۷ روزه اوپن اینترست و نرخ فاندینگ از صرافی OKX"""
    change = funding = None
    try:
        rows = okx("/api/v5/rubik/stat/contracts/open-interest-volume",
                   {"ccy": ccy, "period": "1D"})
        rows.sort(key=lambda x: int(x[0]), reverse=True)
        change = (float(rows[0][1]) / float(rows[7][1]) - 1) * 100
    except Exception:
        pass
    try:
        rows = okx("/api/v5/public/funding-rate",
                   {"instId": f"{ccy}-USDT-SWAP"})
        funding = float(rows[0]["fundingRate"]) * 100
    except Exception:
        pass
    return change, funding


def buy_pressure(ccy):
    """سهم خرید عجله‌ای از حجم آخرین روز بسته‌شده (صرافی Binance)"""
    try:
        r = requests.get("https://data-api.binance.vision/api/v3/klines",
                         params={"symbol": f"{ccy}USDT", "interval": "1d",
                                 "limit": 3}, timeout=15)
        r.raise_for_status()
        now = time.time() * 1000
        last = [k for k in r.json() if k[6] < now][-1]
        return float(last[9]) / float(last[5]) * 100
    except Exception:
        return None


def news(query):
    try:
        r = requests.get(
            "https://news.google.com/rss/search",
            params={"q": f"{query} when:2d", "hl": "en-US",
                    "gl": "US", "ceid": "US:en"},
            timeout=15)
        r.raise_for_status()
        items = ET.fromstring(r.content).findall(".//item")[:2]
        return [i.findtext("title", "") for i in items]
    except Exception:
        return ["(خبر دریافت نشد)"]


def analyze(ticker, name, ccy, query):
    df, live = get_prices(ticker)
    close, high, low = df["Close"], df["High"], df["Low"]
    prev = close.shift(1)
    tr = pd.concat([high - low, (high - prev).abs(), (low - prev).abs()],
                   axis=1).max(axis=1)
    atr = float(tr.rolling(14).mean().iloc[-1])
    high_20 = float(high.iloc[-21:-1].max())  # ۲۰ روز قبل از آخرین کندل
    exit_low = float(low.iloc[-10:].min())    # ۱۰ روز کامل اخیر
    last_close = float(close.iloc[-1])
    avg_vol = float(df["Volume"].iloc[-21:-1].mean())
    vol = float(df["Volume"].iloc[-1]) / avg_vol if avg_vol else None

    action = False
    change = funding = None
    week = (last_close / float(close.iloc[-8]) - 1) * 100
    lines = [f"{name}  |  قیمت: {live:,.6g}"]

    if ticker in HOLDINGS:
        stop = HOLDINGS[ticker]
        level = max(stop, exit_low)
        if live <= level:
            action = True
            lines.append(f"🔻 فروش! قیمت به سطح خروج {level:,.6g} رسیده")
        else:
            lines.append(f"🔵 نگه‌داری | فروش زیر {level:,.6g}")
    elif last_close > high_20:
        stop = live - 2 * atr
        if live <= high_20:
            lines.append("🟡 شکست برگشته؛ فعلاً نخرید")
        elif stop <= 0:
            lines.append("🟡 نوسان بیش از حد؛ نخرید")
        else:
            action = True
            size = min(CAPITAL, CAPITAL * RISK * live / (live - stop))
            lines.append("🟢 سیگنال خرید (تأیید با کندل بسته)")
            lines.append(f"حد ضرر: {stop:,.6g} | مقدار خرید: حدود {size:,.0f}$")
    else:
        distance = (high_20 / live - 1) * 100
        lines.append(f"🔴 صبر | سقف ۲۰ روزه: {high_20:,.6g} ({distance:+.1f}%)")

    # هشدارها: فقط اطلاعاتی، سیگنال را تغییر نمی‌دهند
    if vol is not None:
        lines.append(f"حجم: {vol:.1f} برابر میانگین" +
                     (" ⚠️ ضعیف" if vol < 1 else " ✅"))
    if ccy:
        change, funding = open_interest(ccy)
        if change is None:
            lines.append("اوپن اینترست: در دسترس نیست")
        else:
            if week > 0 and change > 0:
                note = "✅ ورود پول به قراردادها"
            elif week > 0:
                note = "⚠️ رشد بدون پشتوانه قوی"
            elif change > 0:
                note = "⚠️ ریزش همراه با قراردادهای تازه"
            else:
                note = "خروج از بازار"
            if change > 25:
                note += " | ⚠️ جهش شدید"
            lines.append(f"اوپن اینترست ۷ روزه: {change:+.1f}% | {note}")
        if funding is not None:
            warn = " ⚠️ غیرعادی" if abs(funding) > 0.05 else ""
            lines.append(f"فاندینگ: {funding:.3f}%{warn}")

    if vol is not None and week > 0 and vol < 0.7:
        lines.append("👉 قیمت بالا رفته، ولی خریدار زیادی پشتش نیست")
    if ccy:
        share = buy_pressure(ccy)
        if share is not None:
            side = ("خریدارها عجول‌ترند" if share > 52 else
                    "فروشنده‌ها عجول‌ترند" if share < 48 else "متعادل")
            lines.append(f"فشار خرید: {share:.0f}٪ ({side})")

    # مشکوک: حداقل دو نشانه هم‌زمان
    signs = [week > 15,
             change is not None and change > 25,
             funding is not None and funding > 0.05]
    suspicious = sum(signs) >= 2

    if ticker in HOLDINGS:
        tag = "🔻 فروش" if action else "🔵 نگه‌داری"
    else:
        tag = "🟢 خرید" if action else "🔴 صبر"
    detail = action or suspicious or ticker in HOLDINGS
    if suspicious:
        lines.insert(1, "⚠️ مشکوک: هجوم خریدارها، احتیاط کنید")
    if detail:
        lines.append("خبرها:")
        lines += [f"• {title}" for title in news(query)]
    text = "\n".join(lines) if detail else None
    return action, tag, suspicious, text


def send_telegram(blocks):
    if not TOKEN or not CHAT_ID:
        print("❌ توکن یا چت آیدی تنظیم نشده است.")
        print("\n\n".join(blocks))
        return
    # تقسیم به چند پیام (محدودیت طول تلگرام)
    messages, current = [], ""
    for block in blocks:
        if current and len(current) + len(block) > 3500:
            messages.append(current)
            current = ""
        current += block[:3500] + "\n\n"
    messages.append(current)

    for text in messages:
        try:
            r = requests.post(
                f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                json={"chat_id": CHAT_ID, "text": text,
                      "disable_web_page_preview": True},
                timeout=20)
            r.raise_for_status()
            print("✅ ارسال شد")
        except Exception as e:
            # متن خطا چاپ نمی‌شود چون توکن داخل آدرس است
            print(f"❌ خطا در ارسال: {type(e).__name__}")
        time.sleep(1)


def main():
    blocks, any_action = [], False
    groups = {k: [] for k in ["🟢 خرید", "🔻 فروش", "🔵 نگه‌داری",
                              "⚠️ مشکوک", "🔴 صبر", "❗ خطا"]}
    for ticker, (name, ccy, query) in ASSETS.items():
        try:
            action, tag, suspicious, text = analyze(ticker, name, ccy, query)
            any_action = any_action or action
            groups[tag].append(name)
            if suspicious:
                groups["⚠️ مشکوک"].append(name)
        except Exception as e:
            groups["❗ خطا"].append(name)
            text = f"⚠️ {name} | خطا: {e}"
            if ticker in HOLDINGS:
                text += "\nاین دارایی را دارید؛ دستی بررسی کنید!"
        if text:
            blocks.append(text)

    summary = ["📋 جمع‌بندی امروز"]
    summary += [f"{k}: {'، '.join(v)}" for k, v in groups.items() if v]
    summary.append("⏳ نوع روش: میان‌مدت (چند روز تا چند ماه)")
    blocks.insert(0, "\n".join(summary))

    today = pd.Timestamp.now(tz="UTC").date()
    upcoming = [f"• {d}: {t}" for d, t in EVENTS.items()
                if 0 <= (pd.Timestamp(d).date() - today).days <= 45]
    if upcoming:
        blocks.append("📅 رویدادهای پیش رو:\n" + "\n".join(upcoming))

    if any_action:
        blocks.insert(0, "🚨 سیگنال معامله")
    send_telegram(blocks)


if __name__ == "__main__":
    main()
