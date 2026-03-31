"""SessionManager - detects session type changes and generates session IDs"""

from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)

# Maps LMUScoringInfo.mSession values to human-readable names
_SESSION_MAP = {
    0: "TEST",
    1: "PRACTICE", 2: "PRACTICE", 3: "PRACTICE", 4: "PRACTICE",
    5: "QUALIFY", 6: "QUALIFY", 7: "QUALIFY", 8: "QUALIFY",
    9: "WARMUP",
    10: "RACE", 11: "RACE", 12: "RACE", 13: "RACE",
}


class SessionManager:
    """Tracks session type and generates unique session IDs on session change."""

    def __init__(self, team_id: str) -> None:
        self.team_id = team_id
        self.session_type: int = -1
        self.session_name: str = "WAITING"
        self.session_id: str = f"{team_id}_WAITING"

    def update(self, raw_session_type: int) -> bool:
        """Update session state. Returns True if session changed.

        Args:
            raw_session_type: value of LMUScoringInfo.mSession
        """
        if raw_session_type == self.session_type:
            return False

        self.session_type = raw_session_type
        self.session_name = _SESSION_MAP.get(raw_session_type, "RACE")
        self.session_id = f"{self.team_id}_{self.session_name}_{int(time.time())}"
        logger.info("Session changed: %s (type=%d) → id=%s",
                    self.session_name, raw_session_type, self.session_id)
        return True

    @property
    def forecast_key(self) -> str:
        """Key for selecting the right weather forecast list."""
        if self.session_type in range(1, 5):
            return "practice"
        elif self.session_type in range(5, 9):
            return "qualify"
        return "race"
