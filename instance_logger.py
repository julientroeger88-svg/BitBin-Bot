"""
Per-instance logging system.
Each MuMu Player instance gets its own log file under logs/.
"""

import os
import threading
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOGS_DIR = os.path.join(BASE_DIR, "logs")


class InstanceLogger:
    """Writes timestamped log entries to per-instance log files."""

    def __init__(self):
        self._lock = threading.Lock()
        os.makedirs(LOGS_DIR, exist_ok=True)

    def _log_path(self, index):
        return os.path.join(LOGS_DIR, f"instance_{index}.log")

    def log(self, index, message):
        """Append a timestamped message to the instance's log file."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{timestamp}] {message}\n"
        with self._lock:
            with open(self._log_path(index), "a", encoding="utf-8") as f:
                f.write(line)

    def get_log(self, index, last_n=100):
        """Return the last N lines from the instance's log file."""
        path = self._log_path(index)
        if not os.path.isfile(path):
            return []
        with self._lock:
            with open(path, "r", encoding="utf-8") as f:
                lines = f.readlines()
        return lines[-last_n:]

    def clear_log(self, index):
        """Clear an instance's log file."""
        path = self._log_path(index)
        with self._lock:
            if os.path.isfile(path):
                with open(path, "w", encoding="utf-8") as f:
                    f.write("")
