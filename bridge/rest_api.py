"""RestAPIClient - polls LMU game REST API on localhost:6397"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

import requests

logger = logging.getLogger(__name__)


@dataclass
class RestAPIData:
    """Data fetched from the game's REST API."""
    # Virtual energy (hybrid)
    current_virtual_energy: float = 0.0
    max_virtual_energy: float = 0.0

    # Brake wear per wheel (FL, FR, RL, RR) — 0.0-1.0
    brake_wear: tuple = (0.0, 0.0, 0.0, 0.0)

    # Damage
    aero_damage: float = 0.0
    suspension_damage: float = 0.0

    # Weather forecast nodes per session type
    # Each node: {start_percent, sky_type, temperature, rain_chance}
    forecast_practice: list = field(default_factory=list)
    forecast_qualify: list = field(default_factory=list)
    forecast_race: list = field(default_factory=list)

    # Pit stop time estimate (min/max seconds)
    pit_time_min: float = 0.0
    pit_time_max: float = 0.0
    fuel_to_add: float = 0.0

    # Penalty time (stop-go etc.)
    penalty_time: float = 0.0

    # Setup info
    steering_wheel_range: float = 0.0
    expected_fuel_consumption: float = 0.0
    expected_ve_consumption: float = 0.0

    # Available compounds for current car
    available_compounds: list = field(default_factory=list)


class RestAPIClient:
    """Polls LMU's built-in REST API at localhost:6397 in a daemon thread.

    One-time fetches (session start): weather forecast, garage setup.
    Repeating fetches (every 200ms): VE, brake wear, pit estimate.
    """

    def __init__(self, host: str = "localhost", port: int = 6397,
                 timeout: float = 1.0, retry: int = 3) -> None:
        self._base = f"http://{host}:{port}"
        self._timeout = timeout
        self._retry = retry
        self._running = False
        self._thread: threading.Thread | None = None
        self.data = RestAPIData()

    def start(self) -> None:
        """Start the REST API polling thread."""
        self._running = True
        self._thread = threading.Thread(target=self._poll_loop, daemon=True, name="RestAPIPoller")
        self._thread.start()
        logger.info("REST API polling started (%s)", self._base)

    def stop(self) -> None:
        """Stop the polling thread."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None
        logger.info("REST API polling stopped")

    def _get(self, path: str) -> dict | list | None:
        """Perform a single GET request. Returns parsed JSON or None on failure."""
        try:
            resp = requests.get(f"{self._base}{path}", timeout=self._timeout)
            if resp.status_code == 200:
                return resp.json()
        except Exception as e:
            logger.debug("REST API GET %s failed: %s", path, e)
        return None

    def _get_with_retry(self, path: str) -> dict | list | None:
        """GET with retries for one-time fetches."""
        for attempt in range(self._retry):
            result = self._get(path)
            if result is not None:
                return result
            if attempt < self._retry - 1:
                time.sleep(1.0)
        return None

    def _fetch_weather(self) -> None:
        """One-time fetch of weather forecast nodes."""
        result = self._get_with_retry("/rest/sessions/weather")
        if not result:
            return
        try:
            def parse_nodes(nodes):
                out = []
                for n in (nodes or []):
                    out.append({
                        "start_percent": float(n.get("startPercent", n.get("start_percent", 0))),
                        "sky": int(n.get("skyType", n.get("sky_type", 0))),
                        "temp": float(n.get("temperature", n.get("temp", 20))),
                        "rain_chance": float(n.get("rainChance", n.get("rain_chance", 0))),
                    })
                return out

            # The API may nest forecast under session keys
            if isinstance(result, dict):
                self.data.forecast_practice = parse_nodes(result.get("practice", result.get("PRACTICE", [])))
                self.data.forecast_qualify = parse_nodes(result.get("qualify", result.get("QUALIFY", [])))
                self.data.forecast_race = parse_nodes(result.get("race", result.get("RACE", [])))
                # Sometimes all nodes are at top-level list (same for all sessions)
                if not any([self.data.forecast_practice, self.data.forecast_qualify, self.data.forecast_race]):
                    nodes = result.get("nodes", result.get("forecasts", []))
                    parsed = parse_nodes(nodes)
                    self.data.forecast_practice = parsed
                    self.data.forecast_qualify = parsed
                    self.data.forecast_race = parsed
            elif isinstance(result, list):
                parsed = parse_nodes(result)
                self.data.forecast_practice = parsed
                self.data.forecast_qualify = parsed
                self.data.forecast_race = parsed

            logger.debug("Weather forecast fetched: %d practice nodes", len(self.data.forecast_practice))
        except Exception as e:
            logger.debug("Weather parse error: %s", e)

    def _fetch_garage_setup(self) -> None:
        """One-time fetch of player garage data (steering range, expected consumption)."""
        result = self._get_with_retry("/rest/garage/getPlayerGarageData")
        if not result:
            return
        try:
            self.data.steering_wheel_range = float(result.get("steeringWheelRange", 0))
            self.data.expected_fuel_consumption = float(result.get("expectedFuelConsumption", 0))
            self.data.expected_ve_consumption = float(result.get("expectedVEConsumption", 0))
            compounds = result.get("availableCompounds", [])
            if isinstance(compounds, list):
                self.data.available_compounds = compounds
            logger.debug("Garage setup fetched")
        except Exception as e:
            logger.debug("Garage setup parse error: %s", e)

    def _fetch_repair_refuel(self) -> None:
        """Repeating fetch: VE, brake wear, aero damage, pit estimate."""
        result = self._get("/rest/garage/UIScreen/RepairAndRefuel")
        if not result:
            return
        try:
            # Virtual energy
            curr_ve = result.get("currentVirtualEnergy", result.get("virtualEnergyLevel", 0))
            max_ve = result.get("maxVirtualEnergy", result.get("virtualEnergyMax", 0))
            if curr_ve is not None:
                self.data.current_virtual_energy = float(curr_ve)
            if max_ve is not None:
                self.data.max_virtual_energy = float(max_ve)

            # Brake wear (list of 4 floats, 0.0-1.0)
            bw = result.get("brakeWear", result.get("brake_wear", [0, 0, 0, 0]))
            if isinstance(bw, (list, tuple)) and len(bw) >= 4:
                self.data.brake_wear = tuple(float(x) for x in bw[:4])

            # Damage
            self.data.aero_damage = float(result.get("aeroDamage", result.get("aero_damage", 0)))
            self.data.suspension_damage = float(result.get("suspDamage", result.get("susp_damage", 0)))

            # Pit estimate from same endpoint
            pit_min = result.get("pitTimeMin", result.get("minPitTime", 0))
            pit_max = result.get("pitTimeMax", result.get("maxPitTime", 0))
            if pit_min:
                self.data.pit_time_min = float(pit_min)
            if pit_max:
                self.data.pit_time_max = float(pit_max)

        except Exception as e:
            logger.debug("RepairRefuel parse error: %s", e)

    def _fetch_pit_estimate(self) -> None:
        """Repeating fetch: detailed pit stop time estimate."""
        result = self._get("/rest/strategy/pitstop-estimate")
        if not result:
            return
        try:
            self.data.penalty_time = float(result.get("penaltyTime", result.get("penalty_time", 0)))
            # Override pit times if more precise data available
            t_min = result.get("minPitTime", result.get("minTime", 0))
            t_max = result.get("maxPitTime", result.get("maxTime", 0))
            if t_min:
                self.data.pit_time_min = float(t_min)
            if t_max:
                self.data.pit_time_max = float(t_max)
        except Exception as e:
            logger.debug("Pit estimate parse error: %s", e)

    def _poll_loop(self) -> None:
        """Main polling loop: one-time fetches first, then repeating every 200ms."""
        # One-time fetches at startup
        self._fetch_weather()
        self._fetch_garage_setup()

        last_pit_check = 0.0

        while self._running:
            self._fetch_repair_refuel()

            # Pit estimate less frequently (every 1s)
            now = time.time()
            if now - last_pit_check >= 1.0:
                self._fetch_pit_estimate()
                last_pit_check = now

            time.sleep(0.2)
