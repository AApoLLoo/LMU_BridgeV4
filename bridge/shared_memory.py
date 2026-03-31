"""SharedMemoryReader - wraps pyLMUSharedMemory for LMU Bridge V4"""

from __future__ import annotations

import logging

from pyLMUSharedMemory.lmu_data import LMUConstants, LMUObjectOut
from pyLMUSharedMemory.lmu_mmap import MMapControl

logger = logging.getLogger(__name__)


class SharedMemoryReader:
    """Reads LMU game data from shared memory via pyLMUSharedMemory.

    Uses copy-access mode (mode 0) which only refreshes the local buffer
    when both scoring and telemetry update events are firing and vehicle
    counts match — preventing data desync.
    """

    def __init__(self) -> None:
        self._mmap: MMapControl | None = None
        self._connected = False

    def connect(self) -> bool:
        """Open the shared memory file and verify the game is running.

        Returns True if game is detected (gameVersion > 0).
        """
        try:
            mmap = MMapControl(LMUConstants.LMU_SHARED_MEMORY_FILE, LMUObjectOut)
            mmap.create(access_mode=0)  # copy access — safe, no desync
            # gameVersion > 0 means the game process wrote to shared memory
            if mmap.data.generic.gameVersion > 0:
                self._mmap = mmap
                self._connected = True
                logger.info("Shared memory connected (gameVersion=%d)", mmap.data.generic.gameVersion)
                return True
            else:
                mmap.close()
                return False
        except Exception as e:
            logger.debug("Shared memory not available: %s", e)
            return False

    def update(self) -> None:
        """Refresh the local buffer copy from shared memory.

        MMapControl.__buffer_copy only copies when both scoring and telemetry
        are being updated and vehicle counts match.
        """
        if self._mmap and self._mmap.update:
            self._mmap.update()

    def close(self) -> None:
        """Close the shared memory mapping."""
        if self._mmap:
            try:
                self._mmap.close()
                logger.info("Shared memory closed")
            except Exception as e:
                logger.warning("Error closing shared memory: %s", e)
            self._mmap = None
        self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected and self._mmap is not None

    @property
    def data(self) -> LMUObjectOut | None:
        """The full LMUObjectOut struct with all game data."""
        if self._mmap:
            return self._mmap.data
        return None

    def get_player_index(self) -> int:
        """Return the player vehicle index, or -1 if not found.

        Uses playerVehicleIdx from telemetry header if playerHasVehicle is set,
        otherwise falls back to scanning scoring array for mIsPlayer.
        """
        if not self.is_connected:
            return -1
        data = self._mmap.data
        try:
            if data.telemetry.playerHasVehicle:
                return int(data.telemetry.playerVehicleIdx)
            # Fallback: scan scoring array
            num = data.scoring.scoringInfo.mNumVehicles
            for i in range(min(num, LMUConstants.MAX_MAPPED_VEHICLES)):
                if data.scoring.vehScoringInfo[i].mIsPlayer:
                    return i
        except Exception as e:
            logger.debug("get_player_index error: %s", e)
        return -1

    def is_player_driving(self) -> tuple[bool, int, str]:
        """Check if the local player is actively driving.

        Returns (is_driving, vehicle_index, driver_name).
        A player is driving when:
          - mInRealtime == 1 (in-game, not at the monitor)
          - mIsPlayer == 1
          - mControl == 0 (local player, not AI/remote)
        """
        if not self.is_connected:
            return False, -1, ""

        data = self._mmap.data
        try:
            idx = self.get_player_index()
            if idx < 0:
                return False, -1, ""

            scor_info = data.scoring.scoringInfo
            scor_veh = data.scoring.vehScoringInfo[idx]

            in_realtime = bool(scor_info.mInRealtime)
            is_player = bool(scor_veh.mIsPlayer)
            control = int(scor_veh.mControl)
            driver_name = scor_veh.mDriverName.split(b'\x00')[0].decode("utf-8", errors="replace").strip()

            is_driving = in_realtime and is_player and control == 0
            return is_driving, idx, driver_name
        except Exception as e:
            logger.debug("is_player_driving error: %s", e)
            return False, -1, ""
