import time
from bot_engine import run_full_cycle, run_fast_monitor

print("24/7 DEX-Bot-Worker gestartet (10s Live-Schutz + 50s Markt-Scout)...")
tick = 0

while True:
    try:
        if tick % 5 == 0:
            run_full_cycle()
        else:
            run_fast_monitor()
    except Exception as e:
        print(f"Fehler im Zyklus: {e}")
    tick += 1
    time.sleep(10)
