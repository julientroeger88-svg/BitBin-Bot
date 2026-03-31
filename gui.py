"""
BitBin Bot — tkinter GUI.
Tabs: Instances | Actions | Timeline
"""

import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from datetime import datetime

from timeline import TimelineCanvas


class BitBinBotGUI:
    """Main application window with tabbed interface."""

    REFRESH_INTERVAL_MS = 3000

    def __init__(self, root, mumu_manager, instance_config, global_config,
                 logger, scheduler, timeline_store):
        self.root = root
        self.mumu = mumu_manager
        self.inst_cfg = instance_config
        self.config = global_config
        self.logger = logger
        self.scheduler = scheduler
        self.timeline_store = timeline_store

        self._stop_event = threading.Event()

        # Window setup
        self.root.title("BitBin Bot — MuMu Instance Manager")
        self.root.geometry("960x640")
        self.root.minsize(800, 500)

        # Status bar (top)
        self._build_status_bar()

        # Notebook (tabs)
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        # Tab 1: Instances
        self.instances_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.instances_tab, text="Instances")
        self._build_instances_tab()

        # Tab 2: Actions
        self.actions_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.actions_tab, text="Actions")
        self._build_actions_tab()

        # Tab 3: Timeline
        self.timeline_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.timeline_tab, text="Timeline")
        self._build_timeline_tab()

        # Start auto-refresh
        self._auto_refresh()

        # Cleanup on close
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ==================================================================
    # Status bar
    # ==================================================================

    def _build_status_bar(self):
        bar = ttk.Frame(self.root)
        bar.pack(fill=tk.X, padx=5, pady=(5, 0))

        ttk.Label(bar, text="MuMu Path:").pack(side=tk.LEFT)
        self.path_label = ttk.Label(bar, text="Searching...", foreground="gray")
        self.path_label.pack(side=tk.LEFT, padx=(5, 10))

        ttk.Button(bar, text="Browse...", command=self._browse_path).pack(side=tk.LEFT)

        # Slot display
        self.slot_label = ttk.Label(bar, text="Slots: 0/0")
        self.slot_label.pack(side=tk.RIGHT, padx=10)

        # Scheduler status
        self.scheduler_status = ttk.Label(bar, text="Scheduler: OFF", foreground="gray")
        self.scheduler_status.pack(side=tk.RIGHT, padx=10)

        # Update path display
        self._update_path_display()

    def _update_path_display(self):
        if self.mumu.manager_exe:
            self.path_label.config(text=self.mumu.install_dir, foreground="green")
        else:
            self.path_label.config(text="Not found — click Browse", foreground="red")

    def _browse_path(self):
        path = filedialog.askdirectory(title="Select MuMu Player 12 installation folder")
        if path:
            if self.mumu.set_path(path):
                self.config.set("mumu_path", path)
                self._update_path_display()
                self._refresh_instances()
            else:
                messagebox.showerror("Error",
                                     "Could not find MuMuManager.exe in the selected folder.\n"
                                     "Expected: <folder>/shell/MuMuManager.exe")

    # ==================================================================
    # Tab 1: Instances
    # ==================================================================

    def _build_instances_tab(self):
        # Treeview for instance list
        columns = ("index", "name", "status", "adb_port")
        self.tree = ttk.Treeview(self.instances_tab, columns=columns,
                                 show="headings", selectmode="extended")
        self.tree.heading("index", text="#")
        self.tree.heading("name", text="Name")
        self.tree.heading("status", text="Status")
        self.tree.heading("adb_port", text="ADB Port")

        self.tree.column("index", width=50, stretch=False)
        self.tree.column("name", width=200)
        self.tree.column("status", width=100, stretch=False)
        self.tree.column("adb_port", width=100, stretch=False)

        # Scrollbar
        tree_scroll = ttk.Scrollbar(self.instances_tab, orient=tk.VERTICAL,
                                    command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)

        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(5, 0), pady=5)
        tree_scroll.pack(side=tk.LEFT, fill=tk.Y, pady=5)

        # Right-side button panel
        btn_frame = ttk.Frame(self.instances_tab)
        btn_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=5, pady=5)

        buttons = [
            ("Start", self._start_selected),
            ("Stop", self._stop_selected),
            ("Rename", self._rename_selected),
            ("View Log", self._view_log),
            ("---", None),
            ("Start All", self._start_all),
            ("Stop All", self._stop_all),
            ("Staggered Start", self._staggered_start_dialog),
            ("---", None),
            ("Create New", self._create_new_instance),
            ("Refresh", self._refresh_instances),
        ]

        for text, cmd in buttons:
            if text == "---":
                ttk.Separator(btn_frame, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=5)
            else:
                ttk.Button(btn_frame, text=text, command=cmd, width=18).pack(pady=2)

        # Double-click to rename
        self.tree.bind("<Double-1>", lambda e: self._rename_selected())

        # Tag-based row coloring
        self.tree.tag_configure("stopped", foreground="#757575")
        self.tree.tag_configure("starting", foreground="#FF8F00")
        self.tree.tag_configure("running", foreground="#1565C0")
        self.tree.tag_configure("ready", foreground="#2E7D32")
        self.tree.tag_configure("timeout", foreground="#C62828")
        self.tree.tag_configure("unknown", foreground="#9E9E9E")

    def _refresh_instances(self):
        """Refresh the instance list from MuMu Player."""
        self.tree.delete(*self.tree.get_children())

        if not self.mumu.manager_exe:
            return

        instances = self.mumu.list_instances()
        running_count = 0
        max_slots = self.config.get("max_slots", 2)

        for inst in instances:
            idx = inst["index"]
            name = self.inst_cfg.get_name(idx)
            state = self.mumu.get_state(idx)
            port = self.mumu.get_adb_port(idx) if state in ("running", "ready") else "-"

            if state in ("running", "ready", "starting"):
                running_count += 1

            tag = state if state in ("stopped", "starting", "running", "ready", "timeout") else "unknown"
            self.tree.insert("", tk.END, iid=str(idx), values=(idx, name, state, port),
                             tags=(tag,))

        self.slot_label.config(text=f"Slots: {running_count}/{max_slots}")

    def _get_selected_indices(self):
        """Get list of selected instance indices."""
        selection = self.tree.selection()
        return [int(s) for s in selection]

    def _start_selected(self):
        indices = self._get_selected_indices()
        if not indices:
            messagebox.showinfo("Info", "Select one or more instances first.")
            return
        for idx in indices:
            threading.Thread(
                target=self._launch_and_monitor,
                args=(idx,), daemon=True
            ).start()

    def _launch_and_monitor(self, idx):
        self.mumu.launch_instance(idx)
        self.mumu.wait_for_ready(
            idx,
            callback=lambda i, s: self.root.after(0, self._refresh_instances)
        )
        self.root.after(0, self._refresh_instances)

    def _stop_selected(self):
        indices = self._get_selected_indices()
        if not indices:
            messagebox.showinfo("Info", "Select one or more instances first.")
            return
        for idx in indices:
            threading.Thread(
                target=lambda i=idx: (self.mumu.shutdown_instance(i),
                                      self.root.after(0, self._refresh_instances)),
                daemon=True
            ).start()

    def _start_all(self):
        """Start all stopped instances."""
        if not self.mumu.manager_exe:
            return
        instances = self.mumu.list_instances()
        for inst in instances:
            idx = inst["index"]
            state = self.mumu.get_state(idx)
            if state == "stopped":
                threading.Thread(
                    target=self._launch_and_monitor,
                    args=(idx,), daemon=True
                ).start()

    def _stop_all(self):
        """Stop all running instances."""
        if not self.mumu.manager_exe:
            return
        instances = self.mumu.list_instances()
        for inst in instances:
            idx = inst["index"]
            state = self.mumu.get_state(idx)
            if state in ("running", "ready", "starting"):
                threading.Thread(
                    target=lambda i=idx: (self.mumu.shutdown_instance(i),
                                          self.root.after(0, self._refresh_instances)),
                    daemon=True
                ).start()

    def _rename_selected(self):
        indices = self._get_selected_indices()
        if len(indices) != 1:
            messagebox.showinfo("Info", "Select exactly one instance to rename.")
            return
        idx = indices[0]
        current = self.inst_cfg.get_name(idx)
        new_name = simpledialog.askstring("Rename Instance",
                                          f"New name for Instance #{idx}:",
                                          initialvalue=current,
                                          parent=self.root)
        if new_name is not None and new_name.strip():
            self.inst_cfg.set_name(idx, new_name.strip())
            self._refresh_instances()

    def _view_log(self):
        indices = self._get_selected_indices()
        if len(indices) != 1:
            messagebox.showinfo("Info", "Select exactly one instance to view its log.")
            return
        idx = indices[0]
        lines = self.logger.get_log(idx, last_n=200)
        name = self.inst_cfg.get_name(idx)

        # Log viewer window
        win = tk.Toplevel(self.root)
        win.title(f"Log — #{idx} {name}")
        win.geometry("700x400")

        text = tk.Text(win, wrap=tk.WORD, font=("Consolas", 9))
        scroll = ttk.Scrollbar(win, orient=tk.VERTICAL, command=text.yview)
        text.configure(yscrollcommand=scroll.set)

        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        text.pack(fill=tk.BOTH, expand=True)

        text.insert(tk.END, "".join(lines))
        text.see(tk.END)
        text.config(state=tk.DISABLED)

        # Refresh button
        def refresh_log():
            text.config(state=tk.NORMAL)
            text.delete("1.0", tk.END)
            text.insert(tk.END, "".join(self.logger.get_log(idx, last_n=200)))
            text.see(tk.END)
            text.config(state=tk.DISABLED)

        ttk.Button(win, text="Refresh", command=refresh_log).pack(pady=3)

    def _create_new_instance(self):
        success, msg = self.mumu.create_instance()
        if success:
            messagebox.showinfo("Create Instance", msg)
        else:
            messagebox.showerror("Error", f"Could not create instance:\n{msg}")

    def _staggered_start_dialog(self):
        """Dialog for configuring and launching a staggered start."""
        if not self.mumu.manager_exe:
            messagebox.showerror("Error", "MuMu Player not found.")
            return

        instances = self.mumu.list_instances()
        if not instances:
            messagebox.showinfo("Info", "No instances found.")
            return

        dlg = tk.Toplevel(self.root)
        dlg.title("Staggered Start")
        dlg.geometry("400x500")
        dlg.transient(self.root)
        dlg.grab_set()

        # Settings
        settings_frame = ttk.LabelFrame(dlg, text="Settings")
        settings_frame.pack(fill=tk.X, padx=10, pady=5)

        ttk.Label(settings_frame, text="Delay between starts (seconds):").grid(
            row=0, column=0, padx=5, pady=3, sticky=tk.W)
        delay_var = tk.IntVar(value=self.config.get("stagger_delay_seconds", 30))
        ttk.Spinbox(settings_frame, from_=5, to=300, textvariable=delay_var,
                     width=8).grid(row=0, column=1, padx=5, pady=3)

        ttk.Label(settings_frame, text="Max simultaneous slots:").grid(
            row=1, column=0, padx=5, pady=3, sticky=tk.W)
        slots_var = tk.IntVar(value=self.config.get("max_slots", 2))
        ttk.Spinbox(settings_frame, from_=1, to=20, textvariable=slots_var,
                     width=8).grid(row=1, column=1, padx=5, pady=3)

        # Instance selection
        sel_frame = ttk.LabelFrame(dlg, text="Select Instances")
        sel_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        check_vars = {}
        canvas = tk.Canvas(sel_frame)
        scrollbar = ttk.Scrollbar(sel_frame, orient=tk.VERTICAL, command=canvas.yview)
        scroll_frame = ttk.Frame(canvas)

        scroll_frame.bind("<Configure>",
                          lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=scroll_frame, anchor=tk.NW)
        canvas.configure(yscrollcommand=scrollbar.set)

        for inst in instances:
            idx = inst["index"]
            name = self.inst_cfg.get_name(idx)
            var = tk.BooleanVar(value=True)
            check_vars[idx] = var
            ttk.Checkbutton(scroll_frame, text=f"#{idx} — {name}",
                            variable=var).pack(anchor=tk.W, padx=5, pady=1)

        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # Buttons
        btn_frame = ttk.Frame(dlg)
        btn_frame.pack(fill=tk.X, padx=10, pady=10)

        def do_start():
            selected = [idx for idx, var in check_vars.items() if var.get()]
            if not selected:
                messagebox.showinfo("Info", "No instances selected.")
                return
            delay = delay_var.get()
            slots = slots_var.get()
            self.config.set("stagger_delay_seconds", delay)
            self.config.set("max_slots", slots)
            dlg.destroy()

            threading.Thread(
                target=self.mumu.staggered_start,
                args=(selected, delay, slots),
                kwargs={
                    "callback": lambda i, s: self.root.after(0, self._refresh_instances),
                    "stop_event": self._stop_event,
                },
                daemon=True,
            ).start()

        ttk.Button(btn_frame, text="Start", command=do_start).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Cancel", command=dlg.destroy).pack(side=tk.RIGHT, padx=5)

    # ==================================================================
    # Tab 2: Actions
    # ==================================================================

    def _build_actions_tab(self):
        # Top: Action list
        list_frame = ttk.Frame(self.actions_tab)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        columns = ("name", "mode", "instances", "next_run", "enabled")
        self.action_tree = ttk.Treeview(list_frame, columns=columns,
                                        show="headings", selectmode="browse")
        self.action_tree.heading("name", text="Action Name")
        self.action_tree.heading("mode", text="Schedule")
        self.action_tree.heading("instances", text="Instances")
        self.action_tree.heading("next_run", text="Next Run")
        self.action_tree.heading("enabled", text="Enabled")

        self.action_tree.column("name", width=200)
        self.action_tree.column("mode", width=120)
        self.action_tree.column("instances", width=120)
        self.action_tree.column("next_run", width=150)
        self.action_tree.column("enabled", width=70, stretch=False)

        action_scroll = ttk.Scrollbar(list_frame, orient=tk.VERTICAL,
                                      command=self.action_tree.yview)
        self.action_tree.configure(yscrollcommand=action_scroll.set)

        self.action_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        action_scroll.pack(side=tk.LEFT, fill=tk.Y)

        # Buttons
        btn_frame = ttk.Frame(list_frame)
        btn_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=5)

        for text, cmd in [
            ("Add Action", self._add_action),
            ("Edit Action", self._edit_action),
            ("Delete Action", self._delete_action),
            ("Toggle Enable", self._toggle_action),
            ("---", None),
            ("Refresh", self._refresh_actions),
        ]:
            if text == "---":
                ttk.Separator(btn_frame, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=5)
            else:
                ttk.Button(btn_frame, text=text, command=cmd, width=16).pack(pady=2)

        # Bottom: Queue display + scheduler controls
        bottom = ttk.LabelFrame(self.actions_tab, text="Queue & Scheduler")
        bottom.pack(fill=tk.X, padx=5, pady=5)

        self.queue_label = ttk.Label(bottom, text="Queue: idle")
        self.queue_label.pack(side=tk.LEFT, padx=10, pady=5)

        # Scheduler settings
        settings = ttk.Frame(bottom)
        settings.pack(side=tk.RIGHT, padx=10, pady=5)

        ttk.Label(settings, text="Max Slots:").pack(side=tk.LEFT)
        self.slots_spinbox = ttk.Spinbox(settings, from_=1, to=20, width=4,
                                         command=self._save_scheduler_settings)
        self.slots_spinbox.set(self.config.get("max_slots", 2))
        self.slots_spinbox.pack(side=tk.LEFT, padx=(2, 10))

        ttk.Label(settings, text="Delay (s):").pack(side=tk.LEFT)
        self.delay_spinbox = ttk.Spinbox(settings, from_=5, to=300, width=5,
                                         command=self._save_scheduler_settings)
        self.delay_spinbox.set(self.config.get("stagger_delay_seconds", 30))
        self.delay_spinbox.pack(side=tk.LEFT, padx=(2, 10))

        self.scheduler_btn = ttk.Button(settings, text="Start Scheduler",
                                        command=self._toggle_scheduler)
        self.scheduler_btn.pack(side=tk.LEFT, padx=5)

    def _refresh_actions(self):
        """Refresh the action list."""
        self.action_tree.delete(*self.action_tree.get_children())
        for action in self.scheduler.actions:
            next_run = action.next_run_time()
            next_str = next_run.strftime("%Y-%m-%d %H:%M") if next_run else "-"
            mode = action.schedule.get("mode", "interval")
            inst_str = ", ".join(f"#{i}" for i in action.instances[:5])
            if len(action.instances) > 5:
                inst_str += f" +{len(action.instances) - 5}"

            self.action_tree.insert("", tk.END, iid=action.id,
                                    values=(action.name, mode, inst_str,
                                            next_str, "Yes" if action.enabled else "No"))

        # Update queue display
        counts = self.scheduler.queue.count_by_status()
        self.queue_label.config(
            text=f"Queue: {counts['waiting']} waiting | "
                 f"{counts['starting'] + counts['running']} running | "
                 f"{counts['completed']} done"
        )

        # Update scheduler button
        if self.scheduler.is_running:
            self.scheduler_btn.config(text="Stop Scheduler")
            self.scheduler_status.config(text="Scheduler: ON", foreground="green")
        else:
            self.scheduler_btn.config(text="Start Scheduler")
            self.scheduler_status.config(text="Scheduler: OFF", foreground="gray")

    def _toggle_scheduler(self):
        if self.scheduler.is_running:
            self.scheduler.stop()
        else:
            self.scheduler.start()
        self._refresh_actions()

    def _save_scheduler_settings(self):
        try:
            self.config.set("max_slots", int(self.slots_spinbox.get()))
            self.config.set("stagger_delay_seconds", int(self.delay_spinbox.get()))
        except ValueError:
            pass

    def _add_action(self):
        self._action_dialog()

    def _edit_action(self):
        sel = self.action_tree.selection()
        if not sel:
            messagebox.showinfo("Info", "Select an action first.")
            return
        action = self.scheduler.get_action(sel[0])
        if action:
            self._action_dialog(action)

    def _delete_action(self):
        sel = self.action_tree.selection()
        if not sel:
            messagebox.showinfo("Info", "Select an action first.")
            return
        if messagebox.askyesno("Delete", f"Delete action '{sel[0]}'?"):
            self.scheduler.delete_action(sel[0])
            self._refresh_actions()

    def _toggle_action(self):
        sel = self.action_tree.selection()
        if not sel:
            messagebox.showinfo("Info", "Select an action first.")
            return
        action = self.scheduler.get_action(sel[0])
        if action:
            data = action.to_dict()
            data["enabled"] = not data["enabled"]
            self.scheduler.update_action(sel[0], data)
            self._refresh_actions()

    def _action_dialog(self, existing=None):
        """Dialog to add or edit an action."""
        dlg = tk.Toplevel(self.root)
        dlg.title("Edit Action" if existing else "Add Action")
        dlg.geometry("450x550")
        dlg.transient(self.root)
        dlg.grab_set()

        data = existing.to_dict() if existing else {}
        schedule = data.get("schedule", {})

        # Name
        ttk.Label(dlg, text="Action Name:").pack(anchor=tk.W, padx=10, pady=(10, 0))
        name_var = tk.StringVar(value=data.get("name", ""))
        ttk.Entry(dlg, textvariable=name_var).pack(fill=tk.X, padx=10, pady=2)

        # Schedule mode
        ttk.Label(dlg, text="Schedule Mode:").pack(anchor=tk.W, padx=10, pady=(10, 0))
        mode_var = tk.StringVar(value=schedule.get("mode", "interval"))
        mode_frame = ttk.Frame(dlg)
        mode_frame.pack(fill=tk.X, padx=10, pady=2)
        for mode in ("interval", "daily_once", "scheduled"):
            ttk.Radiobutton(mode_frame, text=mode.replace("_", " ").title(),
                            variable=mode_var, value=mode).pack(side=tk.LEFT, padx=5)

        # Interval
        ttk.Label(dlg, text="Interval (minutes):").pack(anchor=tk.W, padx=10, pady=(10, 0))
        interval_var = tk.IntVar(value=schedule.get("interval_minutes", 60))
        ttk.Spinbox(dlg, from_=1, to=1440, textvariable=interval_var, width=8).pack(
            anchor=tk.W, padx=10, pady=2)

        # Days
        ttk.Label(dlg, text="Days:").pack(anchor=tk.W, padx=10, pady=(10, 0))
        days_frame = ttk.Frame(dlg)
        days_frame.pack(fill=tk.X, padx=10, pady=2)
        day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        day_vars = {}
        current_days = schedule.get("days", [0, 1, 2, 3, 4, 5, 6])
        for i, name in enumerate(day_names):
            var = tk.BooleanVar(value=i in current_days)
            day_vars[i] = var
            ttk.Checkbutton(days_frame, text=name, variable=var).pack(side=tk.LEFT, padx=2)

        # Time ranges
        ttk.Label(dlg, text="Time Ranges (HH:MM-HH:MM, comma separated):").pack(
            anchor=tk.W, padx=10, pady=(10, 0))
        ranges = schedule.get("time_ranges", [])
        ranges_str = ", ".join(f"{r['start']}-{r['end']}" for r in ranges)
        time_var = tk.StringVar(value=ranges_str)
        ttk.Entry(dlg, textvariable=time_var).pack(fill=tk.X, padx=10, pady=2)

        # Instance selection
        ttk.Label(dlg, text="Instances:").pack(anchor=tk.W, padx=10, pady=(10, 0))
        inst_frame = ttk.Frame(dlg)
        inst_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=2)

        inst_vars = {}
        instances = self.mumu.list_instances()
        current_instances = data.get("instances", [])

        inst_canvas = tk.Canvas(inst_frame, height=100)
        inst_scrollbar = ttk.Scrollbar(inst_frame, orient=tk.VERTICAL,
                                       command=inst_canvas.yview)
        inst_scroll_frame = ttk.Frame(inst_canvas)
        inst_scroll_frame.bind("<Configure>",
                               lambda e: inst_canvas.configure(scrollregion=inst_canvas.bbox("all")))
        inst_canvas.create_window((0, 0), window=inst_scroll_frame, anchor=tk.NW)
        inst_canvas.configure(yscrollcommand=inst_scrollbar.set)

        for inst in instances:
            idx = inst["index"]
            iname = self.inst_cfg.get_name(idx)
            var = tk.BooleanVar(value=idx in current_instances)
            inst_vars[idx] = var
            ttk.Checkbutton(inst_scroll_frame, text=f"#{idx} — {iname}",
                            variable=var).pack(anchor=tk.W, padx=5, pady=1)

        inst_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        inst_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # Buttons
        btn_frame = ttk.Frame(dlg)
        btn_frame.pack(fill=tk.X, padx=10, pady=10)

        def do_save():
            name = name_var.get().strip()
            if not name:
                messagebox.showerror("Error", "Please enter a name.")
                return

            # Parse time ranges
            time_ranges = []
            for part in time_var.get().split(","):
                part = part.strip()
                if "-" in part:
                    s, e = part.split("-", 1)
                    time_ranges.append({"start": s.strip(), "end": e.strip()})

            action_data = {
                "name": name,
                "enabled": data.get("enabled", True),
                "schedule": {
                    "mode": mode_var.get(),
                    "interval_minutes": interval_var.get(),
                    "days": [i for i, v in day_vars.items() if v.get()],
                    "time_ranges": time_ranges,
                },
                "instances": [idx for idx, v in inst_vars.items() if v.get()],
                "last_run": data.get("last_run", ""),
                "action_type": data.get("action_type", "placeholder"),
            }

            if existing:
                self.scheduler.update_action(existing.id, action_data)
            else:
                self.scheduler.add_action(action_data)

            dlg.destroy()
            self._refresh_actions()

        ttk.Button(btn_frame, text="Save", command=do_save).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Cancel", command=dlg.destroy).pack(side=tk.RIGHT, padx=5)

    # ==================================================================
    # Tab 3: Timeline
    # ==================================================================

    def _build_timeline_tab(self):
        self.timeline_canvas = TimelineCanvas(
            self.timeline_tab,
            self.timeline_store,
            instance_config=self.inst_cfg,
        )

    # ==================================================================
    # Auto-refresh
    # ==================================================================

    def _auto_refresh(self):
        """Periodically refresh instance list and action queue."""
        if self._stop_event.is_set():
            return

        # Only refresh the currently visible tab to avoid unnecessary work
        current_tab = self.notebook.index(self.notebook.select())
        if current_tab == 0:
            self._refresh_instances()
        elif current_tab == 1:
            self._refresh_actions()
        elif current_tab == 2:
            self.timeline_canvas.redraw()

        self.root.after(self.REFRESH_INTERVAL_MS, self._auto_refresh)

    def _on_close(self):
        """Clean shutdown."""
        self._stop_event.set()
        if self.scheduler.is_running:
            self.scheduler.stop()
        self.timeline_store.cleanup_old()
        self.root.destroy()
