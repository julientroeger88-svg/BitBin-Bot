"""
Instance configuration and global settings persistence.
Stores instance names and global config in JSON files.
"""

import json
import os
import threading

# Base directory for all config/data files (same folder as this script)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INSTANCES_FILE = os.path.join(BASE_DIR, "instances.json")
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")

DEFAULT_CONFIG = {
    "mumu_path": "",
    "max_slots": 2,
    "stagger_delay_seconds": 30,
}


class InstanceConfig:
    """Manages per-instance configuration (names, etc.)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._data = {}
        self.load()

    def load(self):
        with self._lock:
            if os.path.isfile(INSTANCES_FILE):
                try:
                    with open(INSTANCES_FILE, "r", encoding="utf-8") as f:
                        self._data = json.load(f)
                except (json.JSONDecodeError, OSError):
                    self._data = {}
            else:
                self._data = {}

    def save(self):
        with self._lock:
            with open(INSTANCES_FILE, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2, ensure_ascii=False)

    def get_name(self, index):
        key = str(index)
        with self._lock:
            entry = self._data.get(key, {})
        if isinstance(entry, dict):
            return entry.get("name", f"Instance {index}")
        return f"Instance {index}"

    def set_name(self, index, name):
        key = str(index)
        with self._lock:
            if key not in self._data:
                self._data[key] = {}
            self._data[key]["name"] = name
        self.save()

    def get_all(self):
        """Return a copy of all instance configs."""
        with self._lock:
            return dict(self._data)


class GlobalConfig:
    """Manages global application settings."""

    def __init__(self):
        self._lock = threading.Lock()
        self._data = dict(DEFAULT_CONFIG)
        self.load()

    def load(self):
        with self._lock:
            if os.path.isfile(CONFIG_FILE):
                try:
                    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    # Merge with defaults so new keys are always present
                    merged = dict(DEFAULT_CONFIG)
                    merged.update(loaded)
                    self._data = merged
                except (json.JSONDecodeError, OSError):
                    self._data = dict(DEFAULT_CONFIG)
            else:
                self._data = dict(DEFAULT_CONFIG)

    def save(self):
        with self._lock:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2, ensure_ascii=False)

    def get(self, key, default=None):
        with self._lock:
            return self._data.get(key, default)

    def set(self, key, value):
        with self._lock:
            self._data[key] = value
        self.save()

    def get_all(self):
        with self._lock:
            return dict(self._data)
