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

def run_guardian_bot(state, candidates):
    cfg = state["settings"]
    open_addrs = {pos["token_address"] for pos in state["positions"]}
    approved = []
    now_ms = time.time() * 1000

    # 4-Stunden-Cooldown für kürzlich verkaufte Coins (verhindert Endlosschleifen!)
    recent_symbols = set()
    for h in state["trade_history"][-25:]:
        try:
            t_closed = datetime.strptime(h["time"], "%Y-%m-%d %H:%M")
            if (datetime.now() - t_closed).total_seconds() < 4 * 3600:
                recent_symbols.add(h["symbol"])
        except Exception:
            pass

    for pair in candidates:
        if len(state["positions"]) + len(approved) >= cfg["max_open_positions"]:
            break
        base = pair.get("baseToken") or {}
        symbol = base.get("symbol") or "UNKNOWN"
        addr = base.get("address") or ""
        chain = (pair.get("chainId") or "").lower()
        if not addr or addr in open_addrs or symbol in recent_symbols:
            continue

        created_ms = pair.get("pairCreatedAt")
        if created_ms:
            age_hours = (now_ms - float(created_ms)) / (1000 * 3600)
            if age_hours < cfg["min_pool_age_hours"]:
                continue

        liq = float((pair.get("liquidity") or {}).get("usd") or 0)
        vol_1h = float((pair.get("volume") or {}).get("h1") or 0)
        c1h = float((pair.get("priceChange") or {}).get("h1") or 0)
        c24h = float((pair.get("priceChange") or {}).get("h24") or 0)
        txns = (pair.get("txns") or {}).get("h1") or {}
        buys, sells = int(txns.get("buys") or 0), int(txns.get("sells") or 0)
        price = float(pair.get("priceUsd") or 0)

        if price <= 0 or liq < cfg["min_liquidity_usd"] or vol_1h < cfg["min_volume_1h_usd"] or c1h < cfg["min_price_change_1h"]:
            continue

        # Frühphasen-Korridor: zwischen -10% (frische Trendwende) und +95% (noch vor Überhitzung)
        if c24h < -10.0 or c24h > 95.0:
            continue

        if buys <= sells:
            continue

        safe, msg = check_goplus_security(chain, addr)
        if not safe:
            add_log(state, "GUARDIAN", f"BLOCKIERT {symbol}: {msg}")
            continue

        add_log(state, "GUARDIAN", f"FREIGEGEBEN {symbol} ({chain}): +{c1h:.1f}% (1h), {c24h:+.1f}% (24h), Liq ${liq:,.0f}")
        approved.append({
            "symbol": symbol,
            "name": base.get("name") or symbol,
            "chain": chain,
            "token_address": addr,
            "price_usd": price,
            "dex_url": pair.get("url") or "",
        })
        recent_symbols.add(symbol)
    return approved

def run_trader_bot(state, approved_tokens):
    cfg = state["settings"]
    dex_api = "https://api.dexscreener" + ".com"
    remaining = []

    for pos in state["positions"]:
        addr = pos["token_address"]
        cur_price = pos["current_price"]
        try:
            r = requests.get(f"{dex_api}/latest/dex/tokens/{addr}", timeout=10)
            if r.status_code == 200:
                pairs = r.json().get("pairs") or []
                if pairs:
                    best = max(pairs, key=lambda x: (x.get("liquidity") or {}).get("usd") or 0)
                    p_val = float(best.get("priceUsd") or 0)
                    if p_val > 0:
                        cur_price = p_val
        except Exception:
            pass

        pos["current_price"] = cur_price
        if cur_price > pos["highest_price"]:
            pos["highest_price"] = cur_price

        pnl = ((cur_price - pos["entry_price"]) / pos["entry_price"]) * 100
        drop = ((pos["highest_price"] - cur_price) / pos["highest_price"]) * 100
        pos["pnl_pct"] = round(pnl, 2)

        reason = None
        if pnl >= cfg["take_profit_pct"]:
            reason = f"Take-Profit (+{pnl:.1f}%)"
        elif pnl <= cfg["stop_loss_pct"]:
            reason = f"Stop-Loss ({pnl:.1f}%)"
        elif pnl >= 12.0 and drop >= cfg["trailing_stop_pct"]:
            reason = f"Trailing-Stop (-{drop:.1f}% vom Hoch)"

        if reason:
            net = pos["amount_tokens"] * cur_price * 0.985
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
        tokens = (size * 0.985) / tok["price_usd"]
        state["balance_usdt"] = round(state["balance_usdt"] - size, 2)
        state["positions"].append({
            "symbol": tok["symbol"],
            "name": tok["name"],
            "chain": tok["chain"],
            "token_address": tok["token_address"],
            "entry_price": tok["price_usd"],
            "current_price": tok["price_usd"],
            "highest_price": tok["price_usd"],
            "amount_tokens": tokens,
            "invested_usdt": size,
            "pnl_pct": -1.5,
            "opened_at": datetime.now().strftime("%H:%M:%S"),
            "dex_url": tok["dex_url"],
        })
        add_log(state, "TRADER", f"GEKAUFT {tok['symbol']} ({tok['chain']}) für ${size:.2f}")

def run_full_cycle():
    state = load_state()
    candidates = run_scout_bot(state)
    approved = run_guardian_bot(state, candidates)
    run_trader_bot(state, approved)
    save_state(state)
    return state
