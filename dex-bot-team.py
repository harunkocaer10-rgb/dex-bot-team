import time
import streamlit as st
import pandas as pd
from bot_engine import load_state, save_state, run_full_cycle, get_today_pnl, DEFAULT_STATE

st.set_page_config(page_title="DEX Multi-Bot Command Center", layout="wide")
import streamlit.components.v1 as components

import streamlit.components.v1 as components

components.html(
    """
    <script>
    const doc = window.parent.document;
    let startY = 0;

    function isAtVeryTop() {
        if (window.parent.scrollY > 0 || doc.documentElement.scrollTop > 0 || doc.body.scrollTop > 0) {
            return false;
        }
        const containers = doc.querySelectorAll('[data-testid="stAppViewContainer"], [data-testid="stMain"], section.main');
        for (const el of containers) {
            if (el.scrollTop > 0) return false;
        }
        return true;
    }

    doc.addEventListener('touchstart', (e) => {
        const y = e.touches[0].clientY;
        if (isAtVeryTop() && y < 220) {
            startY = y;
        } else {
            startY = 0;
        }
    }, {passive: true});

    doc.addEventListener('touchmove', (e) => {
        if (!isAtVeryTop()) {
            startY = 0;
        }
    }, {passive: true});

    doc.addEventListener('touchend', (e) => {
        if (startY > 0 && isAtVeryTop() && (e.changedTouches[0].clientY - startY) > 120) {
            window.parent.location.reload();
        }
        startY = 0;
    }, {passive: true});
    </script>
    """,
    height=0,
)

st.title("🛡️ DEX Multi-Bot Command Center (Kapitalerhalt v2.0)")
st.caption("Scout (Momentum) -> Guardian (24h-Mindestalter, GoPlus Security & Liquidität) -> Trader (Trailing-Stop & Tages-Verluststopp)")

state = load_state()
cfg = state["settings"]

# --- Seitenleiste: Kapitalerhalt-Parameter ---
st.sidebar.header("⚙️ Kapitalerhalt-Einstellungen")
cfg["allowed_chains"] = st.sidebar.multiselect(
    "Aktive DEX-Chains",
    ["solana", "base", "ethereum", "bsc", "arbitrum"],
    default=cfg["allowed_chains"],
)
cfg["trade_size_usdt"] = st.sidebar.number_input("Einsatz pro Trade ($)", 10.0, 5000.0, float(cfg["trade_size_usdt"]), 10.0)
cfg["max_open_positions"] = st.sidebar.slider("Max. gleichzeitige Trades", 1, 10, int(cfg["max_open_positions"]))
cfg["min_liquidity_usd"] = st.sidebar.number_input("Min. Pool-Liquidität ($)", 10000.0, 2000000.0, float(cfg["min_liquidity_usd"]), 10000.0)
cfg["min_volume_1h_usd"] = st.sidebar.number_input("Min. 1h-Volumen ($)", 5000.0, 1000000.0, float(cfg["min_volume_1h_usd"]), 5000.0)
cfg["min_price_change_1h"] = st.sidebar.slider("Min. 1h-Ausbruch (%)", 2.0, 50.0, float(cfg["min_price_change_1h"]), 1.0)
cfg["min_pool_age_hours"] = st.sidebar.number_input("Min. Pool-Alter (Stunden)", 1.0, 720.0, float(cfg["min_pool_age_hours"]), 1.0)

st.sidebar.subheader("🛡️ Verkaufs- & Tages-Schutz")
unlimited_tp = st.sidebar.checkbox("♾️ Unendlicher Take-Profit (nur Trailing-Stop)", value=float(cfg["take_profit_pct"]) >= 9000.0)
if unlimited_tp:
    cfg["take_profit_pct"] = 999999.0
else:
    cfg["take_profit_pct"] = st.sidebar.number_input("Take-Profit (+%)", min_value=5.0, max_value=2000.0, value=min(float(cfg["take_profit_pct"]), 2000.0), step=0.1, format="%.1f")
cfg["trailing_stop_pct"] = st.sidebar.slider("Trailing-Stop (-% vom Hoch)", 2.0, 30.0, float(cfg["trailing_stop_pct"]), 1.0)
cfg["stop_loss_pct"] = st.sidebar.slider("Stop-Loss (-%)", -30.0, -2.0, float(cfg["stop_loss_pct"]), 1.0)
cfg["max_daily_loss_pct"] = st.sidebar.slider("Max. Tagesverlust-Stopp (%)", 1.0, 15.0, float(cfg["max_daily_loss_pct"]), 0.5)

if st.sidebar.button("💾 Einstellungen speichern"):
    save_state(state)
    st.sidebar.success("Kapitalerhalt-Werte gespeichert!")

if st.sidebar.button("🔄 Mit Kapitalerhalt-Profil neu starten ($1.000)"):
    save_state(DEFAULT_STATE)
    st.rerun()

# --- Steuerungsleiste ---
col_btn1, col_btn2, col_btn3 = st.columns(3)
with col_btn1:
    if st.button("▶️ 1x Bot-Zyklus ausführen", use_container_width=True):
        with st.spinner("Scout, Guardian und Trader prüfen den Markt..."):
            state = run_full_cycle()
        st.rerun()

with col_btn2:
    auto_pilot = st.toggle("🔁 Auto-Pilot (alle 45 Sek.)", value=False)

# --- Konto-Übersicht ---
open_value = sum(p["amount_tokens"] * p["current_price"] * 0.985 for p in state["positions"])
total_equity = state["balance_usdt"] + open_value
total_pnl = total_equity - state["initial_balance"]
today_pnl = get_today_pnl(state)

m1, m2, m3, m4 = st.columns(4)
m1.metric("Verfügbares Guthaben", f"${state['balance_usdt']:,.2f}")
m2.metric("In offenen Trades", f"${open_value:,.2f}")
m3.metric("Gesamtwert (Equity)", f"${total_equity:,.2f}", f"{total_pnl:+.2f} $")
m4.metric("Heutiger Gewinn/Verlust", f"${today_pnl:+.2f}", f"Limit: -{cfg['max_daily_loss_pct']:.1f}%")

# --- Offene Positionen ---
st.subheader("📈 Aktive Positionen (werden vom Trader-Bot überwacht)")
if state["positions"]:
    pos_df = pd.DataFrame(state["positions"])[
        ["symbol", "chain", "invested_usdt", "entry_price", "current_price", "pnl_pct", "opened_at", "dex_url"]
    ]
    st.dataframe(
        pos_df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "dex_url": st.column_config.LinkColumn("Chart", display_text="DexScreener"),
            "pnl_pct": st.column_config.NumberColumn("Gewinn/Verlust %", format="%.2f%%"),
        },
    )
else:
    st.info("Aktuell keine offenen Trades – der Guardian wartet auf ein sicheres Setup.")

# --- Live-Funkverkehr & Historie ---
col_left, col_right = st.columns(2)
with col_left:
    st.subheader("📡 Live-Protokoll der 3 Bots")
    log_text = "\n".join(reversed(state["logs"][-25:])) if state["logs"] else "Noch keine Aktivität."
    st.text_area("Funkverkehr (Scout / Guardian / Trader)", value=log_text, height=280)

with col_right:
    st.subheader("📜 Abgeschlossene Trades (Historie)")
    if state["trade_history"]:
        hist_df = pd.DataFrame(reversed(state["trade_history"]))
        st.dataframe(hist_df, use_container_width=True, hide_index=True)
    else:
        st.info("Noch keine verkauften Positionen.")

if auto_pilot:
    time.sleep(45)
    run_full_cycle()
    st.rerun()
