"""BridgeCore - main orchestrator for LMU Bridge V4"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

import requests

from .consumption_tracker import ConsumptionTracker
from .payload_builder import build_payload
from .rest_api import RestAPIClient
from .session_manager import SessionManager
from .shared_memory import SharedMemoryReader
from .socket_client import SocketClient
from .telemetry_recorder import TelemetryRecorder
from .utils import normalize_id, safe_int

logger = logging.getLogger(__name__)

GAME_DETECT_INTERVAL = 5.0   # seconds between game detection attempts
UPDATE_RATE = 0.05            # seconds between telemetry sends (50ms = 20 Hz)


class BridgeCore:
    """Orchestrates all bridge components.

    Usage:
        bridge = BridgeCore(config, log_callback=print, status_callback=lambda t, c: None)
        ok = bridge.authenticate("myuser", "mypassword")
        if ok:
            bridge.start("MyTeam", "myuser", analysis_enabled=False)
        ...
        bridge.stop()
    """

    def __init__(
        self,
        config: dict,
        log_callback: Callable[[str], None] | None = None,
        status_callback: Callable[[str, str], None] | None = None,
    ) -> None:
        self.config = config
        self._log = log_callback or (lambda msg: logger.info(msg))
        self._set_status = status_callback or (lambda text, color: None)

        self.running = False
        self._thread: threading.Thread | None = None

        # Component instances (created on start)
        self._socket: SocketClient | None = None
        self._shmem: SharedMemoryReader | None = None
        self._rest: RestAPIClient | None = None
        self._tracker = ConsumptionTracker()
        self._recorder: TelemetryRecorder | None = None
        self._session_mgr: SessionManager | None = None

        # Session state
        self._team_id = ""
        self._driver_pseudo = ""
        self._analysis_enabled = False
        self._session_counter = 0  # invalidates stale threads

    # ──────────────────────────────────────────────
    # Public API
    # ──────────────────────────────────────────────

    def authenticate(self, username: str, password: str) -> bool:
        """Login to VPS and open Socket.IO connection.

        Returns True if both login and socket connection succeeded.
        """
        if self._socket:
            self._socket.disconnect()

        server_url = self.config.get("server_url", "https://api.racetelemetrybyfbt.com")
        self._socket = SocketClient(server_url)

        self._log("Authentification en cours...")
        if not self._socket.login(username, password):
            self._log("ECHEC AUTHENTIFICATION")
            return False

        if not self._socket.connect():
            self._log("ECHEC CONNEXION SOCKET")
            return False

        # Brief wait for socket confirmation
        time.sleep(2)
        if not self._socket.is_connected:
            self._log("SOCKET NON CONNECTE")
            return False

        self._log("IDENTIFICATION OK")
        return True

    def start(self, lineup_name: str, driver_pseudo: str,
              analysis_enabled: bool = False) -> None:
        """Start the telemetry bridge loop in a daemon thread."""
        self._session_counter += 1
        current_session = self._session_counter

        self._team_id = normalize_id(lineup_name)
        self._driver_pseudo = driver_pseudo
        self._analysis_enabled = analysis_enabled
        self._tracker.reset()
        self.running = True

        self._log(f"Analyse: {'ON' if analysis_enabled else 'OFF'}")
        self._thread = threading.Thread(
            target=self._run,
            args=(current_session,),
            daemon=True,
            name="BridgeLoop",
        )
        self._thread.start()

    def stop(self) -> None:
        """Gracefully stop all bridge components."""
        self.running = False
        self._session_counter += 1  # invalidate running thread

        try:
            if self._shmem:
                self._shmem.close()
        except Exception:
            pass

        try:
            if self._rest:
                self._rest.stop()
        except Exception:
            pass

        try:
            if self._socket:
                self._socket.disconnect()
        except Exception:
            pass

        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None

        self._shmem = None
        self._rest = None
        self._set_status("OFFLINE", "#64748B")
        self._log("Bridge arrete.")

    # ──────────────────────────────────────────────
    # Main loop
    # ──────────────────────────────────────────────

    def _run(self, my_session: int) -> None:
        """Background daemon thread — main bridge loop."""
        self._log("En attente du jeu...")
        self._set_status("WAITING GAME...", "#F59E0B")

        session_mgr = SessionManager(self._team_id)
        self._session_mgr = session_mgr
        recorder = TelemetryRecorder(
            api_url=self.config.get("server_url", ""),
            session_id=session_mgr.session_id,
        )
        self._recorder = recorder
        vehicle_trackers: dict = {}
        last_game_check = 0.0
        last_update = 0.0
        last_session_type = -1

        while self.running and self._session_counter == my_session:
            now = time.time()

            # ── Phase 1: Wait for game ──────────────────────────
            if self._shmem is None:
                if now - last_game_check >= GAME_DETECT_INTERVAL:
                    shmem = SharedMemoryReader()
                    if shmem.connect():
                        self._shmem = shmem

                        # Start REST API polling
                        rest = RestAPIClient(
                            host=self.config.get("game_rest_api_host", "localhost"),
                            port=self.config.get("game_rest_api_port", 6397),
                            timeout=self.config.get("rest_api_timeout_s", 1.0),
                            retry=self.config.get("rest_api_retry", 3),
                        )
                        rest.start()
                        self._rest = rest

                        self._tracker.reset()
                        vehicle_trackers = {}
                        self._log("Jeu connecte !")
                        self._set_status("CONNECTED", "#10B981")
                    last_game_check = now
                time.sleep(0.1)
                continue

            # ── Phase 2: Main update tick ───────────────────────
            try:
                self._shmem.update()

                if not self._shmem.is_connected:
                    raise RuntimeError("Shared memory lost connection")

                data = self._shmem.data
                rest_data = self._rest.data if self._rest else None

                # Session change detection
                raw_session = safe_int(data.scoring.scoringInfo.mSession)
                if session_mgr.update(raw_session):
                    self._log(f"Session: {session_mgr.session_name}")
                    vehicle_trackers = {}
                    recorder.session_id = session_mgr.session_id

                    if self._analysis_enabled:
                        self._notify_session_start(session_mgr, data)

                is_driving, idx, driver_name = self._shmem.is_player_driving()
                recorder.driver_name = driver_name

                if not is_driving:
                    self._set_status("EN ATTENTE (PIT / SPECTATE)", "#64748B")
                    time.sleep(0.5)
                    continue

                if now - last_update < UPDATE_RATE:
                    time.sleep(0.01)
                    continue

                # ── Telemetry update ──────────────────────────
                tele = data.telemetry.telemInfo[idx]
                scor_veh = data.scoring.vehScoringInfo[idx]

                curr_fuel = float(tele.mFuel)
                curr_ve = float(tele.mStateOfCharge)
                if rest_data and rest_data.max_virtual_energy > 0:
                    curr_ve = (rest_data.current_virtual_energy / rest_data.max_virtual_energy) * 100.0
                in_pits = bool(scor_veh.mInPits)

                self._tracker.update(int(tele.mLapNumber), curr_fuel, curr_ve, in_pits)

                if self._analysis_enabled:
                    try:
                        recorder.update(int(tele.mLapNumber), tele, scor_veh)
                        if rest_data:
                            recorder.set_ve(curr_ve)
                    except Exception as e:
                        logger.debug("Recorder error: %s", e)

                consumption_stats = self._tracker.get_stats()

                payload = build_payload(
                    team_id=self._team_id,
                    driver_pseudo=self._driver_pseudo,
                    driver_name=driver_name,
                    player_idx=idx,
                    shmem_data=data,
                    rest_data=rest_data or type("EmptyRest", (), {
                        "brake_wear": (0, 0, 0, 0),
                        "current_virtual_energy": 0.0,
                        "max_virtual_energy": 0.0,
                        "pit_time_min": 0.0, "pit_time_max": 0.0,
                        "fuel_to_add": 0.0, "penalty_time": 0.0,
                        "forecast_practice": [], "forecast_qualify": [], "forecast_race": [],
                    })(),
                    consumption_stats=consumption_stats,
                    session_mgr=session_mgr,
                    vehicle_trackers=vehicle_trackers,
                )

                if self._socket:
                    self._socket.send(payload)

                my_pos = payload["telemetry"]["position"]
                self._set_status(
                    f"LIVE | P{my_pos} | {driver_name}",
                    "#6366F1",
                )
                last_update = now

            except Exception as e:
                if self.running and self._session_counter == my_session:
                    self._log(f"Erreur: {e}")
                    logger.exception("Bridge loop error")
                    try:
                        if self._shmem:
                            self._shmem.close()
                    except Exception:
                        pass
                    self._shmem = None
                    if self._rest:
                        try:
                            self._rest.stop()
                        except Exception:
                            pass
                        self._rest = None
                    self._set_status("RECONNECTING...", "#F59E0B")
                    last_game_check = 0.0
                else:
                    break

            time.sleep(0.01)

    def _notify_session_start(self, session_mgr: SessionManager, data) -> None:
        """POST session start event to VPS API (fire-and-forget)."""
        server_url = self.config.get("server_url", "")
        if not server_url:
            return

        payload = {
            "sessionId": session_mgr.session_id,
            "driver": self._driver_pseudo,
            "circuit": data.scoring.scoringInfo.mTrackName.split(b'\x00')[0].decode("utf-8", errors="replace").strip(),
        }

        def _post():
            try:
                requests.post(f"{server_url}/api/sessions/start", json=payload, timeout=2)
            except Exception:
                pass

        threading.Thread(target=_post, daemon=True).start()
