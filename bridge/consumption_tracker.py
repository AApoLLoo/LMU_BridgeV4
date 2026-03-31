"""ConsumptionTracker - tracks fuel and virtual energy consumption per lap"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class ConsumptionTracker:
    """Tracks fuel and virtual energy consumption lap by lap.

    Uses a cumulative average: avg = avg + (delta - avg) / n
    Skips pit laps to avoid counting refuel as consumption.
    """

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.last_lap: int = -1
        self.fuel_start: float = -1.0
        self.ve_start: float = -1.0
        self.fuel_last: float = 0.0
        self.fuel_avg: float = 0.0
        self.fuel_samples: int = 0
        self.ve_last: float = 0.0
        self.ve_avg: float = 0.0
        self.ve_samples: int = 0

    def update(self, current_lap: int, current_fuel: float,
               current_ve: float, in_pits: bool) -> None:
        """Called each tick with current telemetry values.

        Args:
            current_lap: current lap number from telemetry
            current_fuel: fuel level in liters
            current_ve: virtual energy level (0-100%)
            in_pits: whether the car is currently in the pits
        """
        # First call or lap reset (e.g. new session)
        if self.last_lap == -1 or current_lap < self.last_lap:
            self.last_lap = current_lap
            self.fuel_start = current_fuel
            self.ve_start = current_ve
            return

        # Lap completed
        if current_lap > self.last_lap:
            fuel_delta = self.fuel_start - current_fuel
            ve_delta = self.ve_start - current_ve

            if not in_pits and fuel_delta > 0.01:
                self.fuel_last = fuel_delta
                self.fuel_samples += 1
                self.fuel_avg += (fuel_delta - self.fuel_avg) / self.fuel_samples
                logger.debug("Lap %d done | Fuel: %.2fL | Avg: %.2fL", self.last_lap, fuel_delta, self.fuel_avg)

                if ve_delta > 0.01:
                    self.ve_last = ve_delta
                    self.ve_samples += 1
                    self.ve_avg += (ve_delta - self.ve_avg) / self.ve_samples

            self.last_lap = current_lap
            self.fuel_start = current_fuel
            self.ve_start = current_ve

    def get_stats(self) -> dict:
        """Return consumption stats for the current payload."""
        return {
            "lastLapFuelConsumption": round(self.fuel_last, 2),
            "averageConsumptionFuel": round(self.fuel_avg, 2),
            "lastLapVEConsumption": round(self.ve_last, 2),
            "averageConsumptionVE": round(self.ve_avg, 2),
        }
