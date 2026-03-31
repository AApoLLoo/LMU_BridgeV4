"""LMU Bridge V4 - Entry point"""

from __future__ import annotations

import argparse
import logging
import os
import sys

# Ensure project root is in path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from bridge.config import load_config


def _setup_logging(debug: bool = False) -> None:
    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # Silence noisy libs unless in debug mode
    if not debug:
        logging.getLogger("socketio").setLevel(logging.WARNING)
        logging.getLogger("engineio").setLevel(logging.WARNING)
        logging.getLogger("urllib3").setLevel(logging.WARNING)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="LMU Bridge V4 - Telemetry bridge for Le Mans Ultimate"
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Launch the graphical interface (requires customtkinter)",
    )
    parser.add_argument(
        "--config",
        default="config.json",
        metavar="PATH",
        help="Path to config JSON file (default: config.json)",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable DEBUG logging",
    )
    args = parser.parse_args()

    config = load_config(args.config)
    if args.debug:
        config["debug"] = True

    _setup_logging(config.get("debug", False))

    if args.gui:
        try:
            from gui.app import BridgeApp
            app = BridgeApp(config)
            app.mainloop()
        except ImportError as e:
            print(f"GUI requires customtkinter: pip install customtkinter\n{e}")
            sys.exit(1)
    else:
        from cli.runner import run_cli
        run_cli(config)


if __name__ == "__main__":
    main()
