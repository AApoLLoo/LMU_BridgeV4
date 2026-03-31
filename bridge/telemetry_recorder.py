"""TelemetryRecorder - records sample-by-sample lap data and POSTs per lap"""

from __future__ import annotations

import logging
import math
import threading

import requests

from .utils import infnan_to_zero as rmnan, bytes_to_str

logger = logging.getLogger(__name__)

MIN_SAMPLES_TO_FLUSH = 50
MIN_DISTANCE_DELTA_M = 2.0
MIN_SPEED_KMH = 1.0


class TelemetryRecorder:
    """Buffers telemetry samples during a lap and flushes to the VPS on lap completion.

    Recording is keyed by distance traveled (min 2m interval) and only when
    the car is moving (speed > 1 km/h).

    Flush is a fire-and-forget HTTP POST in a daemon thread.
    """

    def __init__(self, api_url: str, session_id: str) -> None:
        self.api_url = api_url
        self.session_id = session_id
        self.driver_name: str = "Unknown"
        self.track_name: str = "Unknown"

        self._buffer: list[dict] = []
        self._current_lap: int = -1
        self._last_dist: float = -1.0

    def update(self, lap_number: int, tele, scor_veh) -> None:
        """Process one telemetry tick.

        Args:
            lap_number: current lap number from telemetry
            tele: LMUVehicleTelemetry ctypes struct for the player
            scor_veh: LMUVehicleScoring ctypes struct for the player
        """
        # Lap change → flush previous lap and reset buffer
        if self._current_lap != -1 and lap_number > self._current_lap:
            last_lap_time = rmnan(scor_veh.mLastLapTime)
            self._flush_lap(self._current_lap, last_lap_time)
            self._buffer = []
            self._last_dist = -1.0

        self._current_lap = lap_number

        # Distance: prefer scoring lap distance (more stable than position)
        dist = rmnan(scor_veh.mLapDist)

        # Speed in km/h
        vel = tele.mLocalVel
        speed_kmh = math.sqrt(
            rmnan(vel.x) ** 2 + rmnan(vel.y) ** 2 + rmnan(vel.z) ** 2
        ) * 3.6

        if speed_kmh < MIN_SPEED_KMH:
            return
        if self._last_dist != -1.0 and abs(dist - self._last_dist) < MIN_DISTANCE_DELTA_M:
            return

        # Wheels shorthand
        w = tele.mWheels
        sample = {
            "d": round(dist, 1),
            "s": round(speed_kmh, 1),
            "t": round(rmnan(tele.mFilteredThrottle) * 100, 0),
            "b": round(rmnan(tele.mFilteredBrake) * 100, 0),
            "g": int(tele.mGear),
            "ut": round(rmnan(tele.mUnfilteredThrottle) * 100, 0),
            "ub": round(rmnan(tele.mUnfilteredBrake) * 100, 0),
            "uc": round(rmnan(tele.mUnfilteredClutch) * 100, 0),
            "w": round(rmnan(tele.mFilteredSteering), 2),
            "f": round(rmnan(tele.mFuel), 2),
            "r": round(rmnan(tele.mEngineRPM), 0),
            "ve": 0.0,  # populated from REST API by caller if available
            "tw": round(rmnan(w[0].mWear), 4),  # front-left wear (reference)
            "drag": round(rmnan(tele.mDrag), 1),
            "df_f": round(rmnan(tele.mFrontDownforce), 1),
            "df_r": round(rmnan(tele.mRearDownforce), 1),
            "susp_def": [round(rmnan(w[i].mSuspensionDeflection), 4) for i in range(4)],
            "rh": [round(rmnan(w[i].mRideHeight), 4) for i in range(4)],
            "susp_f": [round(rmnan(w[i].mSuspForce), 0) for i in range(4)],
            "brk_tmp": [round(rmnan(w[i].mBrakeTemp) - 273.15, 1) for i in range(4)],
            "brk_prs": [round(rmnan(w[i].mBrakePressure), 3) for i in range(4)],
            "lat_f": [round(rmnan(w[i].mLateralForce), 0) for i in range(4)],
            "long_f": [round(rmnan(w[i].mLongitudinalForce), 0) for i in range(4)],
            "t_load": [round(rmnan(w[i].mTireLoad), 0) for i in range(4)],
            "t_temp_c": [round(rmnan(w[i].mTireCarcassTemperature) - 273.15, 1) for i in range(4)],
            "t_temp_i": [
                round(sum(rmnan(t) for t in w[i].mTireInnerLayerTemperature) / 3.0 - 273.15, 1)
                for i in range(4)
            ],
        }
        self._buffer.append(sample)
        self._last_dist = dist

    def set_ve(self, ve_value: float) -> None:
        """Update the virtual energy field of the last recorded sample."""
        if self._buffer:
            self._buffer[-1]["ve"] = round(ve_value, 1)

    def _flush_lap(self, lap_num: int, lap_time: float) -> None:
        """POST the buffered samples to the VPS. Fire-and-forget in a daemon thread."""
        if len(self._buffer) < MIN_SAMPLES_TO_FLUSH:
            logger.debug("Lap %d skipped flush (only %d samples)", lap_num, len(self._buffer))
            return

        payload = {
            "sessionId": self.session_id,
            "lapNumber": lap_num,
            "driver": self.driver_name,
            "lapTime": lap_time,
            "samples": list(self._buffer),  # copy
        }

        def _send():
            try:
                requests.post(
                    f"{self.api_url}/api/telemetry/lap",
                    json=payload,
                    headers={"Content-Type": "application/json"},
                    timeout=10,
                )
                logger.debug("Lap %d flushed (%d samples)", lap_num, len(payload["samples"]))
            except Exception as e:
                logger.debug("Lap flush failed: %s", e)

        threading.Thread(target=_send, daemon=True).start()
