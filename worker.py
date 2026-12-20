import time
from bot_engine import run_full_cycle

print("24/7 DEX Multi-Bot Hintergrund-Worker gestartet...")
while True:
    try:
        run_full_cycle()
    except Exception as e:
        print(f"Fehler im Zyklus: {e}")
    time.sleep(45)
