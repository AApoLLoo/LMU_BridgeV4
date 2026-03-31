"""SocketClient - Socket.IO client with JWT authentication for LMU Bridge V4"""

from __future__ import annotations

import logging

import requests
import socketio

logger = logging.getLogger(__name__)


class SocketClient:
    """Socket.IO client that authenticates via JWT before connecting.

    Flow:
      1. login(username, password) → POST /api/auth/login → JWT token
      2. connect() → Socket.IO with auth={"token": token}
      3. send(payload) → emit "telemetry_data"
    """

    def __init__(self, server_url: str) -> None:
        # Normalize URL (strip trailing slash)
        self.base_url = server_url.rstrip("/")
        self.token: str | None = None
        self.is_connected = False

        self.sio = socketio.Client(
            reconnection=True,
            reconnection_attempts=0,  # infinite
            reconnection_delay=1,
            logger=False,
            engineio_logger=False,
        )
        self._register_events()

    def _register_events(self) -> None:
        @self.sio.event
        def connect():
            self.is_connected = True
            logger.info("Socket.IO connected to VPS")

        @self.sio.event
        def disconnect():
            self.is_connected = False
            logger.warning("Socket.IO disconnected from VPS")

        @self.sio.event
        def connect_error(data):
            logger.error("Socket.IO connection error: %s", data)

        @self.sio.event
        def access_denied(msg):
            logger.error("Access denied by server: %s — join the team on the website", msg)

        @self.sio.event
        def error(msg):
            logger.warning("Server error: %s", msg)

    def login(self, username: str, password: str) -> bool:
        """Authenticate against the API and store the JWT token.

        Returns True on success.
        """
        if not username or not password:
            logger.warning("No credentials provided — connection may be rejected")
            return False
        try:
            logger.info("Authenticating user '%s'...", username)
            resp = requests.post(
                f"{self.base_url}/api/auth/login",
                json={"username": username, "password": password},
                timeout=10,
            )
            if resp.status_code == 200:
                data = resp.json()
                self.token = data.get("token")
                if self.token:
                    logger.info("Authentication successful")
                    return True
                logger.error("Login response missing token: %s", data)
                return False
            else:
                logger.error("Authentication failed (HTTP %d): %s", resp.status_code, resp.text)
                return False
        except Exception as e:
            logger.error("Network error during login: %s", e)
            return False

    def connect(self) -> bool:
        """Establish the Socket.IO connection using the stored JWT token.

        Performs login first if no token is available.
        Returns True if connected after waiting.
        """
        if self.sio.connected:
            return True

        if not self.token:
            logger.warning("No token — attempting login before connect")
            self.login("", "")  # Will warn, may still try

        try:
            auth_payload = {"token": self.token} if self.token else {}
            logger.info("Connecting Socket.IO to %s...", self.base_url)
            self.sio.connect(
                self.base_url,
                auth=auth_payload,
                wait_timeout=10,
            )
            return self.is_connected
        except Exception as e:
            logger.error("Socket.IO connection failed: %s", e)
            return False

    def send(self, payload: dict) -> None:
        """Emit a telemetry_data event to the VPS server.

        Auto-reconnects if the socket is not currently connected.
        """
        if not self.sio.connected:
            try:
                self.connect()
                if not self.sio.connected:
                    return
            except Exception:
                return
        try:
            self.sio.emit("telemetry_data", payload)
        except Exception as e:
            logger.debug("Send error: %s", e)

    def disconnect(self) -> None:
        """Gracefully close the Socket.IO connection."""
        if self.sio.connected:
            try:
                self.sio.disconnect()
            except Exception:
                pass
