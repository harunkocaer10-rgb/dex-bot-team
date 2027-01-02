import json
import os
import time
from datetime import datetime
import requests

TELEGRAM_TOKEN = "9186955980:AAEIr76AI9463-zPCzbYX84Dzhi8HlweCKc"
TELEGRAM_CHAT_ID = "6492540778"

def send_telegram(msg):
    if not TELEGRAM_TOKEN or "DEIN_BOT" in TELEGRAM_TOKEN:
        return
    try:
        tg_base = "https://api.telegram" + ".org/bot"
        requests.post(
            f"{tg_base}{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": msg, "parse_mode": "HTML"},
            timeout=5,
        )
    except Exception:
        pass

STATE_FILE = "bot_state.json"

DEFAULT_STATE = {
    "balance_usdt": 1000.0,
    "initial_balance": 1000.0,
    "positions": [],
    "trade_history": [],
    "logs": [],
    "settings": {
        "trade_size_usdt": 50.0,
        "max_open_positions": 4,
        "min_liquidity_usd": 30000.0,
        "min_volume_1h_usd": 12000.0,
        "min_price_change_1h": 3.5,
        "min_pool_age_hours": 1.0,
        "max_daily_loss_pct": 5.0,
        "take_profit_pct": 150.0,
        "stop_loss_pct": -11.0,
        "trailing_stop_pct": 12.0,
        "allowed_chains": ["solana", "base", "ethereum"],
    },
}

CHAIN_ID_MAP = {"ethereum": "1", "bsc": "56", "base": "8453", "arbitrum": "42161"}

BACKUP_FILE = "bot_state_backup.json"

def load_state():
    defaults = json.loads(json.dumps(DEFAULT_STATE))
    for path in (STATE_FILE, BACKUP_FILE):
        if os.path.exists(path):
            for _ in range(3):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, dict) and "balance_usdt" in data:
                        for k, v in defaults.items():
                            if k not in data:
                                data[k] = v
                        for k, v in defaults["settings"].items():
                            if k not in data["settings"]:
                                data["settings"][k] = v
                        return data
                except Exception:
                    time.sleep(0.05)
    save_state(defaults)
    return defaults

def save_state(state):
    tmp_file = STATE_FILE + ".tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp_file, STATE_FILE)
    try:
        tmp_bak = BACKUP_FILE + ".tmp"
        with open(tmp_bak, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        os.replace(tmp_bak, BACKUP_FILE)
    except Exception:
        pass


def add_log(state, bot_name, msg):
    ts = datetime.now().strftime("%H:%M:%S")
    state["logs"].append(f"[{ts}] [{bot_name}] {msg}")

def get_today_pnl(state):
    today_str = datetime.now().strftime("%Y-%m-%d")
    return sum(
        t.get("profit_usd", 0.0)
        for t in state["trade_history"]
        if str(t.get("time", "")).startswith(today_str)
    )

def run_scout_bot(state):
    allowed_chains = state["settings"]["allowed_chains"]
    candidates = []
    seen = set()
    dex_api = "https://api.dexscreener" + ".com"
    gecko_api = "https://api.geckoterminal" + ".com/api/v2"
    gecko_map = {"solana": "solana", "base": "base", "ethereum": "eth", "bsc": "bsc", "arbitrum": "arbitrum"}

    for chain in allowed_chains:
        net = gecko_map.get(chain)
        if not net:
            continue
        for endpoint in [f"/networks/{net}/trending_pools", f"/networks/{net}/pools?sort=h1_volume_usd_desc"]:
            try:
                gr = requests.get(f"{gecko_api}{endpoint}", headers={"Accept": "application/json"}, timeout=10)
                if gr.status_code == 200:
                    for item in (gr.json().get("data") or [])[:15]:
                        rel = item.get("relationships") or {}
                        base_id = ((rel.get("base_token") or {}).get("data") or {}).get("id") or ""
                        addr = base_id.split("_")[-1] if "_" in base_id else ""
                        if not addr or addr in seen:
                            continue
                        seen.add(addr)
                        pr = requests.get(f"{dex_api}/latest/dex/tokens/{addr}", timeout=8)
                        if pr.status_code == 200:
                            pairs = pr.json().get("pairs") or []
                            if pairs:
                                best = max(pairs, key=lambda x: (x.get("liquidity") or {}).get("usd") or 0)
                                candidates.append(best)
            except Exception:
                continue

    try:
        r = requests.get(f"{dex_api}/token-boosts/top/v1", timeout=10)
        boosts = r.json() if r.status_code == 200 else []
        for item in boosts[:15]:
            chain = (item.get("chainId") or "").lower()
            addr = item.get("tokenAddress") or ""
            if chain not in allowed_chains or not addr or addr in seen:
                continue
            seen.add(addr)
            pr = requests.get(f"{dex_api}/latest/dex/tokens/{addr}", timeout=8)
            if pr.status_code == 200:
                pairs = pr.json().get("pairs") or []
                if pairs:
                    best = max(pairs, key=lambda x: (x.get("liquidity") or {}).get("usd") or 0)
                    candidates.append(best)
    except Exception:
        pass

    add_log(state, "SCOUT", f"{len(candidates)} liquide DEX-Pools gescannt.")
    return candidates
def check_goplus_security(chain, token_address):
    gp_api = "https://api.gopluslabs" + ".io/api/v1"
    if chain == "solana":
        try:
            res = requests.get(f"{gp_api}/solana/token_security?contract_addresses={token_address}", timeout=10)
            if res.status_code == 200:
                info = (res.json().get("result") or {}).get(token_address) or {}
                if info.get("non_transferable") == "1":
                    return False, "Nicht handelbar"
                if (info.get("freezable") or {}).get("status") == 1:
                    return False, "Freeze aktiv"
                if (info.get("mintable") or {}).get("status") == 1:
                    return False, "Minting aktiv"
            return True, "Solana OK"
        except Exception:
            return True, "Security-API Timeout"

    cid = CHAIN_ID_MAP.get(chain)
    if not cid:
        return True, "Chain OK"
    try:
        res = requests.get(f"{gp_api}/token_security/{cid}?contract_addresses={token_address}", timeout=10)
        if res.status_code == 200:
            info = (res.json().get("result") or {}).get(token_address.lower()) or {}
            if info.get("is_honeypot") == "1":
                return False, "HONEYPOT!"
            if info.get("cannot_sell_all") == "1":
                return False, "Verkaufssperre!"
            if float(info.get("sell_tax") or 0) > 0.08 or float(info.get("buy_tax") or 0) > 0.08:
                return False, "Zu hohe Steuer (>8%)"
        return True, "EVM OK"
    except Exception:
        return True, "Security-API Timeout"

def analyze_chart_fib_rsi(chain, pair_address):
    gecko_map = {"solana": "solana", "base": "base", "ethereum": "eth", "bsc": "bsc", "arbitrum": "arbitrum"}
    net = gecko_map.get(chain)
    if not net or not pair_address:
        return True, "Keine Chart-Daten"
    try:
        g_base = "https://api.geckoterminal" + ".com/api/v2/networks"
        url = f"{g_base}/{net}/pools/{pair_address}/ohlcv/hour?limit=168"
        r = requests.get(url, headers={"Accept": "application/json"}, timeout=8)
        if r.status_code != 200:
            return True, "Chart-API Limit"
        ohlcv = (((r.json().get("data") or {}).get("attributes") or {}).get("ohlcv_list")) or []
        if len(ohlcv) < 20:
            return True, "Zu jung fuer Chart-Historie"

        candles = list(reversed(ohlcv))
        highs = [float(c[2]) for c in candles]
        lows = [float(c[3]) for c in candles]
        closes = [float(c[4]) for c in candles]

        swing_high = max(highs)
        swing_low = min(lows)
        cur_close = closes[-1]

        if swing_high > swing_low:
            fib_pos = (cur_close - swing_low) / (swing_high - swing_low)
            if fib_pos > 0.78:
                return False, f"Zu nah am 7d-Top (Fib {fib_pos:.2f})"
            if fib_pos < 0.15:
                return False, f"Noch ohne Bodenbildung (Fib {fib_pos:.2f})"
        else:
            fib_pos = 0.5

        gains, losses = [], []
        for i in range(len(closes) - 14, len(closes)):
            diff = closes[i] - closes[i - 1]
            gains.append(max(diff, 0.0))
            losses.append(max(-diff, 0.0))
        avg_gain = sum(gains) / 14.0
        avg_loss = sum(losses) / 14.0
        rsi = 100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + (avg_gain / avg_loss)))

        if rsi > 68.0:
            return False, f"Chart ueberkauft (RSI {rsi:.0f})"
        if rsi < 32.0:
            return False, f"Chart im Abwaertssog (RSI {rsi:.0f})"

        return True, f"Fib {fib_pos:.2f} | RSI {rsi:.0f}"
    except Exception:
        return True, "Chart-Check uebersprungen"

def run_guardian_bot(state, candidates):
    cfg = state["settings"]
    open_addrs = {pos["token_address"] for pos in state["positions"]}
    approved = []
    now_ms = time.time() * 1000
    stats = {"liq_vol": 0, "c1h": 0, "m5": 0, "buys": 0, "spam": 0, "cool": 0}

    blocked_symbols = set()
    for h in state["trade_history"][-60:]:
        try:
            t_closed = datetime.strptime(h["time"], "%Y-%m-%d %H:%M")
            age_sec = (datetime.now() - t_closed).total_seconds()
            cooldown_sec = 24 * 3600 if float(h.get("profit_usd") or 0) < 0 else 4 * 3600
            if age_sec < cooldown_sec:
                blocked_symbols.add(h["symbol"])
        except Exception:
            pass

    for pair in candidates:
        if len(state["positions"]) + len(approved) >= cfg["max_open_positions"]:
            break
        base = pair.get("baseToken") or {}
        symbol = base.get("symbol") or "UNKNOWN"
        addr = base.get("address") or ""
        chain = (pair.get("chainId") or "").lower()
        if not addr or addr in open_addrs:
            continue
        if symbol in blocked_symbols:
            stats["cool"] += 1
            continue

        created_ms = pair.get("pairCreatedAt")
        if created_ms:
            age_hours = (now_ms - float(created_ms)) / (1000 * 3600)
            if age_hours < cfg["min_pool_age_hours"]:
                continue

        liq = float((pair.get("liquidity") or {}).get("usd") or 0)
        fdv = float(pair.get("fdv") or 0)
        vol_1h = float((pair.get("volume") or {}).get("h1") or 0)
        vol_m5 = float((pair.get("volume") or {}).get("m5") or 0)
        pc = pair.get("priceChange") or {}
        c5m = float(pc.get("m5") or 0)
        c1h = float(pc.get("h1") or 0)
        c6h = float(pc.get("h6") or 0)
        c24h = float(pc.get("h24") or 0)

        tx5 = (pair.get("txns") or {}).get("m5") or {}
        buys5, sells5 = int(tx5.get("buys") or 0), int(tx5.get("sells") or 0)
        total_tx5 = buys5 + sells5

        tx1 = (pair.get("txns") or {}).get("h1") or {}
        total_tx1 = int(tx1.get("buys") or 0) + int(tx1.get("sells") or 0)
        price = float(pair.get("priceUsd") or 0)

        # 1. Liquiditaet, Volumen & gesunde Pool-Tiefe (mind. 2.5% der Market Cap)
        if price <= 0 or liq < cfg["min_liquidity_usd"] or vol_1h < cfg["min_volume_1h_usd"]:
            stats["liq_vol"] += 1
            continue
        if fdv > 0 and liq < (fdv * 0.025):
            stats["liq_vol"] += 1
            continue

        # 2. Anti-Volume-Bot (Durchschnitts-Order >= $30 in 5m, >= $25 in 1h)
        avg_order_5m = (vol_m5 / total_tx5) if total_tx5 > 0 else 0
        avg_order_1h = (vol_1h / total_tx1) if total_tx1 > 0 else 0
        if avg_order_5m < 30.0 or avg_order_1h < 25.0:
            stats["spam"] += 1
            continue

        # 3. Strenger Aufwaertstrend auf 1h, 6h und 24h gleichzeitig (unser Gewinner-Filter!)
        if c1h < 1.5 or c1h > 15.0 or c6h <= 0.0 or c24h < 5.0 or c24h > 150.0:
            stats["c1h"] += 1
            continue

        # 4. Starker 5m-Ausbruch (+3.5% bis +11% bei mind. $3.500 5m-Volumen)
        if c5m < 3.5 or c5m > 11.0 or vol_m5 < 3500.0:
            stats["m5"] += 1
            continue

        # 5. Deutlicher Kaeuferdruck (+60% mehr Kaeufe als Verkaeufe in 5m)
        if buys5 < 6 or buys5 <= sells5 * 1.6:
            stats["buys"] += 1
            continue


        safe, msg = check_goplus_security(chain, addr)
        if not safe:
            add_log(state, "GUARDIAN", f"BLOCKIERT {symbol}: {msg}")
            continue

        add_log(state, "GUARDIAN", f"TREND-EINSTIEG {symbol} ({chain}): 5m {c5m:+.1f}% | 1h {c1h:+.1f}% | 24h {c24h:+.1f}% | Liq ${liq:,.0f}")
        approved.append({
            "symbol": symbol,
            "name": base.get("name") or symbol,
            "chain": chain,
            "token_address": addr,
            "pair_address": pair.get("pairAddress") or "",
            "price_usd": price,
            "dex_url": pair.get("url") or "",
        })
        blocked_symbols.add(symbol)

    add_log(state, "GUARDIAN", f"Report: {len(approved)} OK | Bot-Spam: {stats['spam']} | <5m: {stats['m5']} | Trend-Filter: {stats['c1h']} | Cooldown: {stats['cool']}")
    return approved

def run_trader_bot(state, approved_tokens):
    cfg = state["settings"]
    dex_api = "https://api.dexscreener" + ".com"
    remaining = []
    fee_factor = 0.975

    for pos in state["positions"]:
        addr = pos["token_address"]
        pair_addr = pos.get("pair_address") or ""
        cur_price = pos["current_price"]
        try:
        url = f"{dex_api}/latest/dex/pairs/{pos['chain']}/{pair_addr}" if pair_addr else f"{dex_api}/latest/dex/tokens/{addr}"
        cur_price = pos["current_price"]
        vol_m5_now = 0.0
        liq_now = 0.0
        c5m_now = 0.0
        buys5_now = 0
        sells5_now = 0

        try:
            url = f"{dex_api}/latest/dex/pairs/{pos['chain']}/{pair_addr}" if pair_addr else f"{dex_api}/latest/dex/tokens/{addr}"
            r = requests.get(url, timeout=8)
            if r.status_code == 200:
                pairs = r.json().get("pairs") or []
                if pairs:
                    best = pairs[0] if pair_addr else max(pairs, key=lambda x: (x.get("liquidity") or {}).get("usd") or 0)
                    p_val = float(best.get("priceUsd") or 0)
                    liq_now = float((best.get("liquidity") or {}).get("usd") or 0)
                    vol_m5_now = float((best.get("volume") or {}).get("m5") or 0)
                    c5m_now = float((best.get("priceChange") or {}).get("m5") or 0)
                    tx5_now = (best.get("txns") or {}).get("m5") or {}
                    buys5_now = int(tx5_now.get("buys") or 0)
                    sells5_now = int(tx5_now.get("sells") or 0)
                    jump_ratio = (p_val / cur_price) if cur_price > 0 else 1.0
                    if p_val > 0 and liq_now >= 10000.0 and 0.3 <= jump_ratio <= 1.8:
                        cur_price = p_val
        except Exception:
            pass

        pos["current_price"] = cur_price
        if cur_price > pos["highest_price"]:
            pos["highest_price"] = cur_price

        pnl = ((cur_price - pos["entry_price"]) / pos["entry_price"]) * 100
        peak_pnl = ((pos["highest_price"] - pos["entry_price"]) / pos["entry_price"]) * 100
        drop = ((pos["highest_price"] - cur_price) / pos["highest_price"]) * 100
        pos["pnl_pct"] = round(pnl, 2)

        # MEGA-RUN-DETEKTOR: Extremes 5m-Volumen + Kaeuferansturm -> Take-Profit aufheben!
        if not pos.get("mega_run") and pnl >= 12.0:
            is_vol_explosion = (vol_m5_now >= 150000.0) or (liq_now > 0 and vol_m5_now >= liq_now * 1.5)
            is_buyer_frenzy = (buys5_now >= 40 and buys5_now >= sells5_now * 2.2 and c5m_now >= 8.0)
            if is_vol_explosion and is_buyer_frenzy:
                pos["mega_run"] = True
                add_log(state, "TRADER", f"MEGA-RUN ERKANNT {pos['symbol']}: 5m-Vol ${vol_m5_now:,.0f} | {buys5_now} Kaeufe -> TP aufgehoben!")
                send_telegram(f"🔥 <b>MEGA-RUN ERKANNT: {pos['symbol']}</b> ({pos['chain']})\n5m-Volumen: <b>${vol_m5_now:,.0f}</b> | Käufe (5m): <b>{buys5_now}</b>\nTake-Profit deaktiviert – läuft jetzt frei mit Trailing-Stop!")

        # VERKAUFS-LOGIK: Exakt +$5.00 Netto-TP (+15.7%) ODER freier Lauf bei Mega-Run
        reason = None
        if not pos.get("mega_run") and pnl >= cfg["take_profit_pct"]:
            reason = f"Take-Profit (+{pnl:.1f}% | +$5.00 Ziel)"
        elif pnl <= cfg["stop_loss_pct"]:
            reason = f"Stop-Loss ({pnl:.1f}%)"
        elif peak_pnl >= 14.0 and drop >= cfg["trailing_stop_pct"]:
            reason = f"Trailing-Stop (-{drop:.1f}% vom Hoch +{peak_pnl:.1f}%)"
        else:
            try:
                t_open = datetime.strptime(pos["opened_at"], "%H:%M:%S").replace(year=datetime.now().year, month=datetime.now().month, day=datetime.now().day)
                mins_open = (datetime.now() - t_open).total_seconds() / 60.0
                net_now = pos["amount_tokens"] * cur_price * fee_factor
                if 90.0 <= mins_open <= 360.0 and net_now >= pos["invested_usdt"] * 1.005:
                    reason = f"Zeit-Stopp 90m (Netto +${net_now - pos['invested_usdt']:.2f})"
            except Exception:
                pass

        if reason:
            net = pos["amount_tokens"] * cur_price * fee_factor
            profit = net - pos["invested_usdt"]
            state["balance_usdt"] = round(state["balance_usdt"] + net, 2)
            state["trade_history"].append({
                "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "symbol": pos["symbol"],
                "chain": pos["chain"],
                "invested": pos["invested_usdt"],
                "returned": round(net, 2),
                "profit_usd": round(profit, 2),
                "pnl_pct": round(pnl, 2),
                "reason": reason,
            })
            add_log(state, "TRADER", f"VERKAUFT {pos['symbol']}: {reason} | ${profit:+.2f}")
            emoji = "🟢" if profit >= 0 else "🔴"
            send_telegram(f"{emoji} <b>VERKAUFT: {pos['symbol']}</b> ({pos['chain']})\nGrund: {reason}\nErgebnis: <b>${profit:+.2f}</b> | Kontostand: ${state['balance_usdt']:.2f}")

        else:
            remaining.append(pos)

    state["positions"] = remaining

    today_pnl = get_today_pnl(state)
    max_daily_loss_usd = -(state["initial_balance"] * (cfg["max_daily_loss_pct"] / 100.0))
    if today_pnl <= max_daily_loss_usd:
        return

    for tok in approved_tokens:
        size = cfg["trade_size_usdt"]
        if state["balance_usdt"] < size or len(state["positions"]) >= cfg["max_open_positions"]:
            break
        tokens = (size * fee_factor) / tok["price_usd"]
        state["balance_usdt"] = round(state["balance_usdt"] - size, 2)
        state["positions"].append({
            "symbol": tok["symbol"],
            "name": tok["name"],
            "chain": tok["chain"],
            "token_address": tok["token_address"],
            "pair_address": tok.get("pair_address") or "",
            "entry_price": tok["price_usd"],
            "current_price": tok["price_usd"],
            "highest_price": tok["price_usd"],
            "amount_tokens": tokens,
            "invested_usdt": size,
            "pnl_pct": -2.5,
            "opened_at": datetime.now().strftime("%H:%M:%S"),
            "dex_url": tok["dex_url"],
        })
        add_log(state, "TRADER", f"GEKAUFT {tok['symbol']} ({tok['chain']}) für ${size:.2f}")
        send_telegram(f"🚀 <b>NEUER KAUF: {tok['symbol']}</b> ({tok['chain']})\nEinsatz: ${size:.2f} | Preis: ${tok['price_usd']:.6f}\n{tok['dex_url']}")


def run_fast_monitor():
    state = load_state()
    if state["positions"]:
        run_trader_bot(state, [])
        save_state(state)
    return state

def run_full_cycle():
    state = load_state()
    candidates = run_scout_bot(state)
    approved = run_guardian_bot(state, candidates)
    run_trader_bot(state, approved)
    save_state(state)
    return state

