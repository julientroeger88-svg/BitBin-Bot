"""
MuMu Player 12 backend manager.
Handles: auto-detection of install path, instance listing,
start/stop/status, ready-detection, staggered start with slot system.
"""

import os
import re
import subprocess
import string
import threading
import time

try:
    import winreg
except ImportError:
    winreg = None  # Not on Windows — allow import for development


class MuMuManager:
    """Controls MuMu Player 12 instances via MuMuManager.exe CLI."""

    # Known default installation paths (checked in order)
    DEFAULT_PATHS = [
        r"C:\Program Files\Netease\MuMu Player 12",
        r"D:\Program Files\Netease\MuMu Player 12",
        r"C:\Program Files\Netease\MuMuPlayer-12.0",
        r"D:\Program Files\Netease\MuMuPlayer-12.0",
    ]

    # Registry keys where MuMu might store its install path
    REGISTRY_KEYS = [
        (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\MuMuPlayer-12.0", "InstallLocation"),
        (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\MuMuPlayer-12.0", "UninstallString"),
        (r"SOFTWARE\Netease\MuMu Player 12", "InstallPath"),
    ]

    READY_POLL_INTERVAL = 2  # seconds between ready-detection polls
    READY_TIMEOUT = 120  # seconds before giving up on ready-detection

    def __init__(self, logger=None):
        self.manager_exe = ""  # Full path to MuMuManager.exe
        self.install_dir = ""  # MuMu Player installation directory
        self.logger = logger
        self._instance_states = {}  # index -> state string
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Path detection
    # ------------------------------------------------------------------

    def find_installation(self, saved_path=""):
        """
        Try to locate MuMuManager.exe automatically.
        Priority: saved_path > registry > default paths > drive scan.
        Returns True if found.
        """
        # 1. Saved / user-provided path
        if saved_path:
            exe = self._check_path(saved_path)
            if exe:
                return True

        # 2. Windows Registry
        exe = self._find_via_registry()
        if exe:
            return True

        # 3. Known default paths
        for base in self.DEFAULT_PATHS:
            exe = self._check_path(base)
            if exe:
                return True

        # 4. Scan all drive letters
        exe = self._scan_drives()
        if exe:
            return True

        return False

    def _check_path(self, base_dir):
        """Check if MuMuManager.exe exists under base_dir/shell/."""
        if not base_dir:
            return None
        # Handle both the install dir and direct exe path
        if base_dir.lower().endswith("mumumanager.exe"):
            if os.path.isfile(base_dir):
                self.manager_exe = base_dir
                self.install_dir = os.path.dirname(os.path.dirname(base_dir))
                return base_dir
            return None

        exe = os.path.join(base_dir, "shell", "MuMuManager.exe")
        if os.path.isfile(exe):
            self.manager_exe = exe
            self.install_dir = base_dir
            return exe
        return None

    def _find_via_registry(self):
        """Search Windows registry for MuMu Player install location."""
        if winreg is None:
            return None
        for key_path, value_name in self.REGISTRY_KEYS:
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, key_path) as key:
                        value, _ = winreg.QueryValueEx(key, value_name)
                        if value:
                            # UninstallString may contain quotes and args
                            path = value.strip('"').split('"')[0]
                            path = os.path.dirname(path) if path.lower().endswith(".exe") else path
                            exe = self._check_path(path)
                            if exe:
                                return exe
                except OSError:
                    continue
        return None

    def _scan_drives(self):
        """Scan all available drive letters for MuMu Player installation."""
        for letter in string.ascii_uppercase:
            drive = f"{letter}:\\"
            if not os.path.isdir(drive):
                continue
            for sub in ("Program Files", "Program Files (x86)"):
                netease_dir = os.path.join(drive, sub, "Netease")
                if not os.path.isdir(netease_dir):
                    continue
                try:
                    for folder in os.listdir(netease_dir):
                        if "mumu" in folder.lower() and "12" in folder:
                            exe = self._check_path(os.path.join(netease_dir, folder))
                            if exe:
                                return exe
                except OSError:
                    continue
        return None

    def set_path(self, path):
        """Manually set the MuMu Player path. Returns True if valid."""
        return self._check_path(path) is not None

    # ------------------------------------------------------------------
    # MuMuManager.exe command execution
    # ------------------------------------------------------------------

    def _run_cmd(self, *args, timeout=15):
        """
        Run MuMuManager.exe with given arguments.
        Returns (return_code, stdout, stderr).
        """
        if not self.manager_exe:
            return (-1, "", "MuMuManager.exe path not set")
        cmd = [self.manager_exe] + list(args)
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return (result.returncode, result.stdout.strip(), result.stderr.strip())
        except FileNotFoundError:
            return (-1, "", f"File not found: {self.manager_exe}")
        except subprocess.TimeoutExpired:
            return (-1, "", "Command timed out")
        except OSError as e:
            return (-1, "", str(e))

    # ------------------------------------------------------------------
    # Instance discovery
    # ------------------------------------------------------------------

    def list_instances(self):
        """
        Discover instances by scanning the vms/ directory.
        Returns list of dicts: [{"index": 0, "folder": "...", "state": "..."}, ...]
        """
        instances = []
        vms_dir = os.path.join(self.install_dir, "vms")
        if not os.path.isdir(vms_dir):
            return instances

        pattern = re.compile(r"MuMuPlayer.*?-(\d+)$", re.IGNORECASE)
        try:
            for entry in sorted(os.listdir(vms_dir)):
                full = os.path.join(vms_dir, entry)
                if not os.path.isdir(full):
                    continue
                match = pattern.search(entry)
                if match:
                    idx = int(match.group(1))
                    instances.append({
                        "index": idx,
                        "folder": entry,
                    })
        except OSError:
            pass

        return instances

    def get_state(self, index):
        """
        Query the state of an instance.
        Returns one of: "stopped", "starting", "running", "unknown".
        """
        rc, out, err = self._run_cmd("api", "-v", str(index), "player_state")
        if rc != 0:
            return "unknown"
        # MuMuManager returns state info in stdout
        lower = out.lower()
        if "start" in lower and "ing" in lower:
            return "starting"
        if "run" in lower or "playing" in lower:
            return "running"
        if "stop" in lower or "close" in lower or "not" in lower:
            return "stopped"
        # Try to parse numeric state codes
        for token in out.split():
            if token.isdigit():
                code = int(token)
                if code == 0:
                    return "stopped"
                elif code == 1:
                    return "starting"
                elif code == 2:
                    return "running"
        return "unknown"

    def get_adb_port(self, index):
        """Query the ADB port for an instance. Returns port string or empty."""
        rc, out, _err = self._run_cmd("adb", "-v", str(index))
        if rc != 0:
            return ""
        # Extract port number from output
        for token in out.split():
            if token.isdigit() and int(token) > 1000:
                return token
        # Fallback: calculate expected port
        return str(16384 + index * 32)

    # ------------------------------------------------------------------
    # Instance control
    # ------------------------------------------------------------------

    def launch_instance(self, index):
        """Start an instance. Returns (success: bool, message: str)."""
        if self.logger:
            self.logger.log(index, "Launching instance...")
        rc, out, err = self._run_cmd("api", "-v", str(index), "launch_player")
        success = rc == 0
        msg = out or err or ("OK" if success else "Failed")
        if self.logger:
            self.logger.log(index, f"Launch result: {msg}")
        return success, msg

    def shutdown_instance(self, index):
        """Stop an instance. Returns (success: bool, message: str)."""
        if self.logger:
            self.logger.log(index, "Shutting down instance...")
        rc, out, err = self._run_cmd("api", "-v", str(index), "shutdown_player")
        success = rc == 0
        msg = out or err or ("OK" if success else "Failed")
        if self.logger:
            self.logger.log(index, f"Shutdown result: {msg}")
        return success, msg

    def create_instance(self):
        """
        Open the MuMu Multi-Instance Manager to create a new instance.
        Returns (success: bool, message: str).
        """
        multi_exe = os.path.join(self.install_dir, "MuMuMultiPlayer.exe")
        if not os.path.isfile(multi_exe):
            # Try alternative name
            multi_exe = os.path.join(self.install_dir, "shell", "MuMuMultiPlayer.exe")
        if not os.path.isfile(multi_exe):
            return False, "MuMuMultiPlayer.exe not found"

        try:
            subprocess.Popen(
                [multi_exe],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return True, "Multi-Instance Manager opened"
        except OSError as e:
            return False, str(e)

    # ------------------------------------------------------------------
    # Ready-detection
    # ------------------------------------------------------------------

    def wait_for_ready(self, index, callback=None, stop_event=None):
        """
        Poll until the instance is fully booted and ready.
        Calls callback(index, state) on state changes.
        Returns final state: "ready" or "timeout".
        """
        if self.logger:
            self.logger.log(index, "Waiting for instance to become ready...")

        start_time = time.time()
        last_state = None

        while True:
            if stop_event and stop_event.is_set():
                if self.logger:
                    self.logger.log(index, "Ready-detection cancelled.")
                return "cancelled"

            elapsed = time.time() - start_time
            if elapsed > self.READY_TIMEOUT:
                if self.logger:
                    self.logger.log(index, f"Ready-detection timed out after {self.READY_TIMEOUT}s.")
                if callback:
                    callback(index, "timeout")
                return "timeout"

            state = self.get_state(index)

            # Also try ADB boot_completed check when state is "running"
            if state == "running":
                if self._check_adb_ready(index):
                    state = "ready"

            if state != last_state:
                last_state = state
                if self.logger:
                    self.logger.log(index, f"State changed: {state}")
                if callback:
                    callback(index, state)

            if state == "ready":
                if self.logger:
                    self.logger.log(index, f"Instance ready after {elapsed:.1f}s.")
                return "ready"

            time.sleep(self.READY_POLL_INTERVAL)

    def _check_adb_ready(self, index):
        """Check if Android has finished booting via ADB."""
        port = self.get_adb_port(index)
        if not port:
            return False

        # Find adb.exe in the MuMu shell directory
        adb_exe = os.path.join(os.path.dirname(self.manager_exe), "adb.exe")
        if not os.path.isfile(adb_exe):
            # Fallback: use system adb
            adb_exe = "adb"

        try:
            # Connect to the instance
            subprocess.run(
                [adb_exe, "connect", f"127.0.0.1:{port}"],
                capture_output=True, text=True, timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            # Check boot_completed property
            result = subprocess.run(
                [adb_exe, "-s", f"127.0.0.1:{port}", "shell",
                 "getprop", "sys.boot_completed"],
                capture_output=True, text=True, timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return result.stdout.strip() == "1"
        except (subprocess.TimeoutExpired, OSError):
            return False

    # ------------------------------------------------------------------
    # Staggered start with slot system
    # ------------------------------------------------------------------

    def staggered_start(self, indices, delay_seconds=30, max_slots=2,
                        callback=None, stop_event=None):
        """
        Start instances one-by-one with a delay, respecting the slot limit.
        - indices: list of instance indices to start
        - delay_seconds: wait time between starting instances
        - max_slots: max instances in "starting"/"running-not-ready" state
        - callback(index, state): called on each state change
        - stop_event: threading.Event to cancel the operation

        Runs in the calling thread (call from a background thread).
        """
        if self.logger:
            for idx in indices:
                self.logger.log(idx, f"Queued for staggered start (slots={max_slots}, delay={delay_seconds}s)")

        pending = list(indices)
        starting = {}  # index -> threading.Thread (ready-detection)
        ready_set = set()
        stop = stop_event or threading.Event()

        def on_ready(idx, state):
            if state == "ready":
                ready_set.add(idx)
            if callback:
                callback(idx, state)

        while pending or starting:
            if stop.is_set():
                break

            # Clean up finished ready-detection threads
            done = [idx for idx, t in starting.items() if not t.is_alive()]
            for idx in done:
                del starting[idx]

            # Start new instances if slots available
            while pending and len(starting) < max_slots:
                if stop.is_set():
                    break
                idx = pending.pop(0)
                self.launch_instance(idx)
                if callback:
                    callback(idx, "starting")

                # Start ready-detection in a thread
                t = threading.Thread(
                    target=self.wait_for_ready,
                    args=(idx,),
                    kwargs={"callback": on_ready, "stop_event": stop},
                    daemon=True,
                )
                t.start()
                starting[idx] = t

                # Delay before starting the next one
                if pending:
                    for _ in range(int(delay_seconds)):
                        if stop.is_set():
                            break
                        time.sleep(1)

            time.sleep(1)

        if self.logger:
            for idx in indices:
                state = "ready" if idx in ready_set else "unknown"
                self.logger.log(idx, f"Staggered start finished — final state: {state}")
