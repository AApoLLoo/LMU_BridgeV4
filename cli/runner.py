"""CLI runner - headless mode for LMU Bridge V4"""

from __future__ import annotations

import getpass
import logging
import signal
import sys
import time

logger = logging.getLogger(__name__)

COLORS = {
    "reset": "\033[0m",
    "green": "\033[92m",
    "yellow": "\033[93m",
    "red": "\033[91m",
    "cyan": "\033[96m",
    "dim": "\033[2m",
}


def run_cli(config: dict) -> None:
    """Start the bridge in headless CLI mode.

    Reads credentials interactively if not present in config.
    Blocks until Ctrl+C or bridge stops.
    """
    from bridge.bridge_core import BridgeCore

    # Collect credentials
    lineup_name = config.get("lineup_name", "").strip()
    driver_pseudo = config.get("driver_pseudo", "").strip()

    if not lineup_name:
        lineup_name = input("ID LineUp (nom team): ").strip()
    if not driver_pseudo:
        driver_pseudo = input("Pseudo (compte): ").strip()

    password = getpass.getpass("Mot de passe: ")

    if not lineup_name or not driver_pseudo or not password:
        print(f"{COLORS['red']}Champs requis manquants.{COLORS['reset']}")
        sys.exit(1)

    analysis_enabled = config.get("enable_analysis", False)

    def log_callback(msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        print(f"{COLORS['dim']}[{ts}]{COLORS['reset']} {msg}")

    def status_callback(text: str, color: str) -> None:
        print(f"{COLORS['cyan']}STATUS:{COLORS['reset']} {text}")

    bridge = BridgeCore(config, log_callback=log_callback, status_callback=status_callback)

    # Graceful shutdown on Ctrl+C
    def _handle_sigint(sig, frame):
        print(f"\n{COLORS['yellow']}Arret en cours...{COLORS['reset']}")
        bridge.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, _handle_sigint)

    # Authenticate
    if not bridge.authenticate(driver_pseudo, password):
        print(f"{COLORS['red']}Echec authentification.{COLORS['reset']}")
        sys.exit(1)

    bridge.start(lineup_name, driver_pseudo, analysis_enabled)

    # Block main thread
    try:
        while bridge.running:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        bridge.stop()
