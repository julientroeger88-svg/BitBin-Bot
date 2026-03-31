"""
Timeline event storage and tkinter Canvas widget.
Tracks what each instance did and when, with a visual Gantt-chart style display.
"""

import json
import os
import threading
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TIMELINE_FILE = os.path.join(BASE_DIR, "timeline_events.json")

# How many days of history to keep
MAX_HISTORY_DAYS = 7

# Colors for each status
STATUS_COLORS = {
    "starting": "#FFC107",   # amber/yellow
    "running": "#4CAF50",    # green
    "completed": "#2196F3",  # blue
    "failed": "#F44336",     # red
    "timeout": "#FF5722",    # deep orange
    "planned": "#90CAF9",    # light blue (dashed)
    "stopped": "#9E9E9E",    # grey
}


class TimelineEvent:
    """A single event in the timeline."""

    def __init__(self, data=None):
        data = data or {}
        self.instance = data.get("instance", 0)
        self.action = data.get("action", "")
        self.start = data.get("start", datetime.now().isoformat())
        self.end = data.get("end", "")
        self.status = data.get("status", "running")

    def to_dict(self):
        return {
            "instance": self.instance,
            "action": self.action,
            "start": self.start,
            "end": self.end,
            "status": self.status,
        }

    @property
    def start_dt(self):
        try:
            return datetime.fromisoformat(self.start)
        except ValueError:
            return datetime.now()

    @property
    def end_dt(self):
        if self.end:
            try:
                return datetime.fromisoformat(self.end)
            except ValueError:
                pass
        return None

    @property
    def duration_str(self):
        end = self.end_dt or datetime.now()
        delta = end - self.start_dt
        total_secs = int(delta.total_seconds())
        if total_secs < 60:
            return f"{total_secs}s"
        mins = total_secs // 60
        secs = total_secs % 60
        if mins < 60:
            return f"{mins}m {secs}s"
        hours = mins // 60
        mins = mins % 60
        return f"{hours}h {mins}m"


class TimelineStore:
    """Persistent storage for timeline events."""

    def __init__(self):
        self._lock = threading.Lock()
        self._events = []
        self.load()

    def load(self):
        with self._lock:
            if os.path.isfile(TIMELINE_FILE):
                try:
                    with open(TIMELINE_FILE, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    self._events = [TimelineEvent(e) for e in data.get("events", [])]
                except (json.JSONDecodeError, OSError):
                    self._events = []
            else:
                self._events = []

    def save(self):
        with self._lock:
            data = {"events": [e.to_dict() for e in self._events]}
            with open(TIMELINE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)

    def add_event(self, instance, action, status="running"):
        """Add a new event (start of an action)."""
        event = TimelineEvent({
            "instance": instance,
            "action": action,
            "start": datetime.now().isoformat(),
            "end": "",
            "status": status,
        })
        with self._lock:
            self._events.append(event)
        self.save()
        return event

    def finish_event(self, instance, action, status="completed"):
        """Mark the most recent open event for this instance+action as finished."""
        now = datetime.now().isoformat()
        with self._lock:
            for event in reversed(self._events):
                if (event.instance == instance and event.action == action
                        and not event.end):
                    event.end = now
                    event.status = status
                    break
        self.save()

    def get_events(self, hours=24, instance=None):
        """Get events within the last N hours, optionally filtered by instance."""
        cutoff = datetime.now() - timedelta(hours=hours)
        with self._lock:
            results = []
            for e in self._events:
                if e.start_dt < cutoff:
                    continue
                if instance is not None and e.instance != instance:
                    continue
                results.append(e)
        return results

    def get_all_instances(self):
        """Get sorted list of all instance indices that have events."""
        with self._lock:
            return sorted(set(e.instance for e in self._events))

    def cleanup_old(self):
        """Remove events older than MAX_HISTORY_DAYS."""
        cutoff = datetime.now() - timedelta(days=MAX_HISTORY_DAYS)
        with self._lock:
            self._events = [e for e in self._events if e.start_dt >= cutoff]
        self.save()

    def clear_all(self):
        with self._lock:
            self._events.clear()
        self.save()


try:
    import tkinter as tk
except ImportError:
    tk = None


class TimelineCanvas:
    """
    Tkinter Canvas widget that draws a Gantt-chart style timeline.
    X-axis = time, Y-axis = instances.
    """

    ROW_HEIGHT = 30
    HEADER_HEIGHT = 40
    LEFT_MARGIN = 120  # space for instance names
    TOOLTIP_DELAY = 500  # ms

    def __init__(self, parent, timeline_store, instance_config=None):
        if tk is None:
            raise RuntimeError("tkinter not available")

        self.store = timeline_store
        self.instance_config = instance_config
        self.zoom_hours = 6  # default view span

        # Main frame
        self.frame = tk.Frame(parent)
        self.frame.pack(fill=tk.BOTH, expand=True)

        # Toolbar
        toolbar = tk.Frame(self.frame)
        toolbar.pack(fill=tk.X, padx=5, pady=2)

        tk.Label(toolbar, text="Zoom:").pack(side=tk.LEFT)
        for hours in (1, 6, 12, 24):
            btn = tk.Button(toolbar, text=f"{hours}h",
                            command=lambda h=hours: self.set_zoom(h))
            btn.pack(side=tk.LEFT, padx=2)

        tk.Button(toolbar, text="<< Earlier", command=self.scroll_left).pack(side=tk.LEFT, padx=10)
        tk.Button(toolbar, text="Now >>", command=self.scroll_to_now).pack(side=tk.LEFT)
        tk.Button(toolbar, text="Later >>", command=self.scroll_right).pack(side=tk.LEFT, padx=10)
        tk.Button(toolbar, text="Refresh", command=self.redraw).pack(side=tk.RIGHT, padx=5)

        # Canvas with scrollbar
        canvas_frame = tk.Frame(self.frame)
        canvas_frame.pack(fill=tk.BOTH, expand=True)

        self.v_scroll = tk.Scrollbar(canvas_frame, orient=tk.VERTICAL)
        self.v_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.canvas = tk.Canvas(canvas_frame, bg="white",
                                yscrollcommand=self.v_scroll.set)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.v_scroll.config(command=self.canvas.yview)

        # Time offset (for scrolling through time)
        self._time_offset_hours = 0  # 0 = now is at right edge

        # Tooltip
        self._tooltip = None
        self._tooltip_after_id = None
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Leave>", self._hide_tooltip)

        # Store drawn rectangles for tooltip lookup
        self._rects = []  # list of (x1, y1, x2, y2, event)

    def set_zoom(self, hours):
        self.zoom_hours = hours
        self.redraw()

    def scroll_left(self):
        self._time_offset_hours += self.zoom_hours // 2
        self.redraw()

    def scroll_right(self):
        self._time_offset_hours = max(0, self._time_offset_hours - self.zoom_hours // 2)
        self.redraw()

    def scroll_to_now(self):
        self._time_offset_hours = 0
        self.redraw()

    def redraw(self):
        """Redraw the entire timeline canvas."""
        self.canvas.delete("all")
        self._rects.clear()

        width = self.canvas.winfo_width() or 800
        draw_width = width - self.LEFT_MARGIN

        # Time range
        now = datetime.now()
        end_time = now - timedelta(hours=self._time_offset_hours)
        start_time = end_time - timedelta(hours=self.zoom_hours)

        # Get events in this time range (with some margin)
        events = self.store.get_events(
            hours=self.zoom_hours + self._time_offset_hours + 1
        )

        # Determine instance rows
        instance_indices = sorted(set(
            [e.instance for e in events] +
            self.store.get_all_instances()
        ))
        if not instance_indices:
            instance_indices = [0]

        total_height = self.HEADER_HEIGHT + len(instance_indices) * self.ROW_HEIGHT + 20
        self.canvas.config(scrollregion=(0, 0, width, total_height))

        # Draw time axis header
        self._draw_time_axis(start_time, end_time, draw_width)

        # Draw instance rows
        for row, idx in enumerate(instance_indices):
            y = self.HEADER_HEIGHT + row * self.ROW_HEIGHT

            # Instance label
            name = f"#{idx}"
            if self.instance_config:
                name = f"#{idx} {self.instance_config.get_name(idx)}"
            self.canvas.create_text(
                5, y + self.ROW_HEIGHT // 2,
                text=name, anchor=tk.W, font=("Segoe UI", 9)
            )

            # Row background (alternating)
            bg_color = "#F5F5F5" if row % 2 == 0 else "#FFFFFF"
            self.canvas.create_rectangle(
                self.LEFT_MARGIN, y, width, y + self.ROW_HEIGHT,
                fill=bg_color, outline="#E0E0E0"
            )

            # Draw events for this instance
            for event in events:
                if event.instance != idx:
                    continue
                self._draw_event(event, start_time, end_time, draw_width, y)

    def _draw_time_axis(self, start_time, end_time, draw_width):
        """Draw the time axis with tick marks."""
        total_seconds = (end_time - start_time).total_seconds()
        if total_seconds <= 0:
            return

        # Determine tick interval based on zoom
        if self.zoom_hours <= 1:
            tick_minutes = 10
        elif self.zoom_hours <= 6:
            tick_minutes = 30
        elif self.zoom_hours <= 12:
            tick_minutes = 60
        else:
            tick_minutes = 120

        # Draw ticks
        t = start_time.replace(second=0, microsecond=0)
        # Round up to next tick
        mins = t.minute
        t = t.replace(minute=(mins // tick_minutes) * tick_minutes)
        t += timedelta(minutes=tick_minutes)

        while t <= end_time:
            frac = (t - start_time).total_seconds() / total_seconds
            x = self.LEFT_MARGIN + frac * draw_width

            self.canvas.create_line(x, 0, x, self.HEADER_HEIGHT, fill="#BDBDBD")
            self.canvas.create_text(
                x, 5, text=t.strftime("%H:%M"), anchor=tk.N,
                font=("Segoe UI", 8), fill="#616161"
            )
            t += timedelta(minutes=tick_minutes)

        # Draw "now" line
        now = datetime.now()
        if start_time <= now <= end_time:
            frac = (now - start_time).total_seconds() / total_seconds
            x = self.LEFT_MARGIN + frac * draw_width
            self.canvas.create_line(x, 0, x, 2000, fill="#F44336", width=2, dash=(4, 2))

    def _draw_event(self, event, start_time, end_time, draw_width, y):
        """Draw a single event rectangle."""
        total_seconds = (end_time - start_time).total_seconds()
        if total_seconds <= 0:
            return

        evt_start = max(event.start_dt, start_time)
        evt_end = event.end_dt or datetime.now()
        evt_end = min(evt_end, end_time)

        if evt_end <= start_time or evt_start >= end_time:
            return

        x1 = self.LEFT_MARGIN + (evt_start - start_time).total_seconds() / total_seconds * draw_width
        x2 = self.LEFT_MARGIN + (evt_end - start_time).total_seconds() / total_seconds * draw_width
        x2 = max(x2, x1 + 3)  # minimum width

        color = STATUS_COLORS.get(event.status, "#9E9E9E")
        padding = 4
        ry1 = y + padding
        ry2 = y + self.ROW_HEIGHT - padding

        if event.status == "planned":
            self.canvas.create_rectangle(x1, ry1, x2, ry2,
                                         outline=color, dash=(4, 4), width=2)
        else:
            self.canvas.create_rectangle(x1, ry1, x2, ry2,
                                         fill=color, outline="")

        # Draw action name if block is wide enough
        if x2 - x1 > 50:
            self.canvas.create_text(
                (x1 + x2) / 2, (ry1 + ry2) / 2,
                text=event.action[:15], fill="white",
                font=("Segoe UI", 7), anchor=tk.CENTER
            )

        self._rects.append((x1, ry1, x2, ry2, event))

    # ------------------------------------------------------------------
    # Tooltips
    # ------------------------------------------------------------------

    def _on_motion(self, event):
        self._hide_tooltip()
        self._tooltip_after_id = self.canvas.after(
            self.TOOLTIP_DELAY,
            lambda: self._show_tooltip(event.x, event.y)
        )

    def _show_tooltip(self, mx, my):
        # Adjust for scroll position
        for (x1, y1, x2, y2, evt) in self._rects:
            if x1 <= mx <= x2 and y1 <= my <= y2:
                text = (
                    f"Action: {evt.action}\n"
                    f"Instance: #{evt.instance}\n"
                    f"Start: {evt.start_dt.strftime('%H:%M:%S')}\n"
                    f"Duration: {evt.duration_str}\n"
                    f"Status: {evt.status}"
                )
                self._tooltip = tk.Toplevel(self.canvas)
                self._tooltip.wm_overrideredirect(True)
                self._tooltip.wm_attributes("-topmost", True)
                lbl = tk.Label(self._tooltip, text=text, bg="#FFFFE0",
                               relief=tk.SOLID, borderwidth=1,
                               font=("Segoe UI", 9), justify=tk.LEFT, padx=6, pady=4)
                lbl.pack()
                # Position near cursor
                rx = self.canvas.winfo_rootx() + mx + 15
                ry = self.canvas.winfo_rooty() + my + 10
                self._tooltip.wm_geometry(f"+{rx}+{ry}")
                return

    def _hide_tooltip(self, event=None):
        if self._tooltip_after_id:
            self.canvas.after_cancel(self._tooltip_after_id)
            self._tooltip_after_id = None
        if self._tooltip:
            self._tooltip.destroy()
            self._tooltip = None
