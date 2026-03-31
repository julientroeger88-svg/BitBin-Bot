"""
Action scheduler and queue system.
Manages timed actions across MuMu Player instances with:
- Interval, daily-once, and scheduled time-window modes
- Slot-limited queue with staggered execution
- Persistent action definitions in actions.json
"""

import json
import os
import threading
import time
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ACTIONS_FILE = os.path.join(BASE_DIR, "actions.json")


class Action:
    """Represents a schedulable action with timing rules."""

    def __init__(self, data=None):
        data = data or {}
        self.id = data.get("id", "")
        self.name = data.get("name", "Unnamed Action")
        self.enabled = data.get("enabled", True)
        self.schedule = data.get("schedule", {
            "mode": "interval",
            "interval_minutes": 60,
            "days": [0, 1, 2, 3, 4, 5, 6],
            "time_ranges": [],
        })
        self.instances = data.get("instances", [])
        self.last_run = data.get("last_run", "")
        self.action_type = data.get("action_type", "placeholder")

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "enabled": self.enabled,
            "schedule": self.schedule,
            "instances": self.instances,
            "last_run": self.last_run,
            "action_type": self.action_type,
        }

    def is_due(self):
        """Check if this action should run now based on its schedule."""
        if not self.enabled:
            return False

        now = datetime.now()
        mode = self.schedule.get("mode", "interval")

        if mode == "interval":
            return self._check_interval(now)
        elif mode == "daily_once":
            return self._check_daily_once(now)
        elif mode == "scheduled":
            return self._check_scheduled(now)

        return False

    def _check_interval(self, now):
        """Check if enough time has passed since last run."""
        interval = self.schedule.get("interval_minutes", 60)
        if not self.last_run:
            return True
        try:
            last = datetime.fromisoformat(self.last_run)
            return (now - last) >= timedelta(minutes=interval)
        except ValueError:
            return True

    def _check_daily_once(self, now):
        """Check if action hasn't run today (on allowed days)."""
        days = self.schedule.get("days", [0, 1, 2, 3, 4, 5, 6])
        if now.weekday() not in days:
            return False
        if not self.last_run:
            return True
        try:
            last = datetime.fromisoformat(self.last_run)
            return last.date() < now.date()
        except ValueError:
            return True

    def _check_scheduled(self, now):
        """Check if current day/time falls within allowed windows."""
        days = self.schedule.get("days", [0, 1, 2, 3, 4, 5, 6])
        if now.weekday() not in days:
            return False

        time_ranges = self.schedule.get("time_ranges", [])
        if not time_ranges:
            # No time restriction — treat like interval
            return self._check_interval(now)

        current_time = now.strftime("%H:%M")
        in_window = False
        for tr in time_ranges:
            start = tr.get("start", "00:00")
            end = tr.get("end", "23:59")
            if start <= current_time <= end:
                in_window = True
                break

        if not in_window:
            return False

        return self._check_interval(now)

    def next_run_time(self):
        """Estimate the next time this action will run. Returns datetime or None."""
        if not self.enabled:
            return None

        now = datetime.now()
        mode = self.schedule.get("mode", "interval")

        if mode == "interval":
            interval = self.schedule.get("interval_minutes", 60)
            if not self.last_run:
                return now
            try:
                last = datetime.fromisoformat(self.last_run)
                return last + timedelta(minutes=interval)
            except ValueError:
                return now

        elif mode == "daily_once":
            days = self.schedule.get("days", [0, 1, 2, 3, 4, 5, 6])
            # Find next allowed day
            for offset in range(7):
                candidate = now + timedelta(days=offset)
                if candidate.weekday() in days:
                    if offset == 0 and self.last_run:
                        try:
                            last = datetime.fromisoformat(self.last_run)
                            if last.date() >= candidate.date():
                                continue
                        except ValueError:
                            pass
                    return candidate.replace(hour=0, minute=0, second=0, microsecond=0)
            return None

        elif mode == "scheduled":
            # Simplified: return next interval time if in a valid window
            return self.next_run_time.__wrapped__(self) if hasattr(self.next_run_time, '__wrapped__') else now

        return None


class QueueItem:
    """Represents a single instance-action pair in the execution queue."""

    def __init__(self, action, instance_index):
        self.action = action
        self.instance_index = instance_index
        self.status = "waiting"  # waiting | starting | running | completed | failed
        self.started_at = None
        self.finished_at = None


class ActionQueue:
    """FIFO queue that respects the slot limit for concurrent execution."""

    def __init__(self):
        self._lock = threading.Lock()
        self._items = []

    def add(self, action, instance_index):
        item = QueueItem(action, instance_index)
        with self._lock:
            self._items.append(item)
        return item

    def add_batch(self, action, instance_indices):
        """Add multiple instances for the same action."""
        items = []
        with self._lock:
            for idx in instance_indices:
                item = QueueItem(action, idx)
                self._items.append(item)
                items.append(item)
        return items

    def get_waiting(self):
        with self._lock:
            return [i for i in self._items if i.status == "waiting"]

    def get_active(self):
        with self._lock:
            return [i for i in self._items if i.status in ("starting", "running")]

    def get_all(self):
        with self._lock:
            return list(self._items)

    def count_by_status(self):
        with self._lock:
            counts = {"waiting": 0, "starting": 0, "running": 0,
                       "completed": 0, "failed": 0}
            for item in self._items:
                counts[item.status] = counts.get(item.status, 0) + 1
            return counts

    def clear_completed(self):
        with self._lock:
            self._items = [i for i in self._items if i.status not in ("completed", "failed")]

    def clear_all(self):
        with self._lock:
            self._items.clear()


class ActionScheduler:
    """
    Background scheduler that:
    1. Checks action schedules every 30 seconds
    2. Enqueues due actions into the ActionQueue
    3. Processes queue items respecting slot limits
    4. Manages instance lifecycle: start -> ready -> execute -> shutdown
    """

    CHECK_INTERVAL = 30  # seconds between schedule checks

    def __init__(self, mumu_manager, config, logger, timeline=None):
        self.mumu = mumu_manager
        self.config = config  # GlobalConfig
        self.logger = logger  # InstanceLogger
        self.timeline = timeline  # TimelineStore (optional)
        self.queue = ActionQueue()
        self.actions = []
        self._stop_event = threading.Event()
        self._thread = None
        self._process_thread = None
        self._callbacks = []  # list of callback(event_type, data) functions
        self.load_actions()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def load_actions(self):
        if os.path.isfile(ACTIONS_FILE):
            try:
                with open(ACTIONS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.actions = [Action(a) for a in data.get("actions", [])]
            except (json.JSONDecodeError, OSError):
                self.actions = []
        else:
            self.actions = []

    def save_actions(self):
        data = {"actions": [a.to_dict() for a in self.actions]}
        with open(ACTIONS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    # ------------------------------------------------------------------
    # Action CRUD
    # ------------------------------------------------------------------

    def add_action(self, action_data):
        """Add a new action from dict data."""
        action = Action(action_data)
        if not action.id:
            action.id = f"action_{int(time.time() * 1000)}"
        self.actions.append(action)
        self.save_actions()
        return action

    def update_action(self, action_id, action_data):
        """Update an existing action."""
        for i, a in enumerate(self.actions):
            if a.id == action_id:
                action_data["id"] = action_id
                self.actions[i] = Action(action_data)
                self.save_actions()
                return self.actions[i]
        return None

    def delete_action(self, action_id):
        """Delete an action by ID."""
        self.actions = [a for a in self.actions if a.id != action_id]
        self.save_actions()

    def get_action(self, action_id):
        for a in self.actions:
            if a.id == action_id:
                return a
        return None

    # ------------------------------------------------------------------
    # Scheduler loop
    # ------------------------------------------------------------------

    def start(self):
        """Start the scheduler background threads."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._schedule_loop, daemon=True)
        self._thread.start()
        self._process_thread = threading.Thread(target=self._process_loop, daemon=True)
        self._process_thread.start()

    def stop(self):
        """Stop the scheduler."""
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)
        if self._process_thread:
            self._process_thread.join(timeout=5)

    @property
    def is_running(self):
        return self._thread is not None and self._thread.is_alive()

    def add_callback(self, cb):
        """Register a callback: cb(event_type, data)."""
        self._callbacks.append(cb)

    def _notify(self, event_type, data=None):
        for cb in self._callbacks:
            try:
                cb(event_type, data)
            except Exception:
                pass

    def _schedule_loop(self):
        """Periodically check which actions are due and enqueue them."""
        while not self._stop_event.is_set():
            for action in self.actions:
                if action.is_due() and action.instances:
                    # Check if this action is already queued
                    already_queued = any(
                        item.action.id == action.id and item.status in ("waiting", "starting", "running")
                        for item in self.queue.get_all()
                    )
                    if not already_queued:
                        self.queue.add_batch(action, action.instances)
                        action.last_run = datetime.now().isoformat()
                        self.save_actions()
                        self._notify("action_queued", {"action": action.name, "instances": action.instances})

            # Wait before next check
            for _ in range(self.CHECK_INTERVAL):
                if self._stop_event.is_set():
                    return
                time.sleep(1)

    def _process_loop(self):
        """Process the queue: start instances, execute actions, shutdown."""
        while not self._stop_event.is_set():
            max_slots = self.config.get("max_slots", 2)
            stagger_delay = self.config.get("stagger_delay_seconds", 30)

            active = self.queue.get_active()
            waiting = self.queue.get_waiting()

            # Start new items if slots available
            available_slots = max_slots - len(active)
            for item in waiting[:available_slots]:
                if self._stop_event.is_set():
                    return
                self._start_queue_item(item, stagger_delay)

            # Clean up old completed items periodically
            counts = self.queue.count_by_status()
            if counts.get("completed", 0) > 50:
                self.queue.clear_completed()

            time.sleep(2)

    def _start_queue_item(self, item, stagger_delay):
        """Launch an instance, wait for ready, execute action, shutdown."""
        t = threading.Thread(
            target=self._execute_queue_item,
            args=(item,),
            daemon=True,
        )
        t.start()
        # Stagger delay before allowing next start
        for _ in range(stagger_delay):
            if self._stop_event.is_set():
                return
            time.sleep(1)

    def _execute_queue_item(self, item):
        """Full lifecycle for a single queue item."""
        idx = item.instance_index
        action_name = item.action.name

        try:
            # 1. Start instance
            item.status = "starting"
            item.started_at = datetime.now().isoformat()
            self._notify("item_starting", {"instance": idx, "action": action_name})

            if self.timeline:
                self.timeline.add_event(idx, action_name, "starting")

            self.mumu.launch_instance(idx)

            # 2. Wait for ready
            state = self.mumu.wait_for_ready(
                idx,
                callback=lambda i, s: self._notify("item_state", {"instance": i, "state": s}),
                stop_event=self._stop_event,
            )

            if state != "ready":
                item.status = "failed"
                item.finished_at = datetime.now().isoformat()
                self._notify("item_failed", {"instance": idx, "action": action_name, "reason": state})
                if self.timeline:
                    self.timeline.finish_event(idx, action_name, "failed")
                return

            # 3. Execute action (placeholder — game logic will be added later)
            item.status = "running"
            self._notify("item_running", {"instance": idx, "action": action_name})
            if self.timeline:
                self.timeline.finish_event(idx, action_name, "running")
                self.timeline.add_event(idx, action_name, "running")

            if self.logger:
                self.logger.log(idx, f"Executing action: {action_name}")

            # TODO: Replace with actual game action execution
            self._execute_action(item.action, idx)

            # 4. Shutdown instance
            item.status = "completed"
            item.finished_at = datetime.now().isoformat()
            self.mumu.shutdown_instance(idx)
            self._notify("item_completed", {"instance": idx, "action": action_name})

            if self.timeline:
                self.timeline.finish_event(idx, action_name, "completed")

            if self.logger:
                self.logger.log(idx, f"Action completed: {action_name}")

        except Exception as e:
            item.status = "failed"
            item.finished_at = datetime.now().isoformat()
            if self.logger:
                self.logger.log(idx, f"Action failed: {action_name} — {e}")
            if self.timeline:
                self.timeline.finish_event(idx, action_name, "failed")

    def _execute_action(self, action, instance_index):
        """
        Placeholder for actual action execution.
        Override or extend this for game-specific logic.
        """
        if self.logger:
            self.logger.log(instance_index,
                            f"Action '{action.name}' executed (placeholder — no game logic yet)")
