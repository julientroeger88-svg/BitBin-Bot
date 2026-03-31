"""
BitBin Bot — MuMu Player Multi-Instance Manager
Entry point: initializes all components and launches the GUI.
"""

import sys
import tkinter as tk
from tkinter import messagebox

from instance_config import InstanceConfig, GlobalConfig
from instance_logger import InstanceLogger
from mumu_manager import MuMuManager
from action_scheduler import ActionScheduler
from timeline import TimelineStore
from gui import BitBinBotGUI


def main():
    # Initialize components
    global_config = GlobalConfig()
    instance_config = InstanceConfig()
    logger = InstanceLogger()
    timeline_store = TimelineStore()

    mumu = MuMuManager(logger=logger)

    # Try to find MuMu Player automatically
    saved_path = global_config.get("mumu_path", "")
    found = mumu.find_installation(saved_path=saved_path)
    if found and not saved_path:
        # Save the discovered path for next time
        global_config.set("mumu_path", mumu.install_dir)

    # Initialize scheduler
    scheduler = ActionScheduler(
        mumu_manager=mumu,
        config=global_config,
        logger=logger,
        timeline=timeline_store,
    )

    # Launch GUI
    root = tk.Tk()

    # Set icon if available (optional)
    try:
        root.iconbitmap(default="")
    except tk.TclError:
        pass

    app = BitBinBotGUI(
        root=root,
        mumu_manager=mumu,
        instance_config=instance_config,
        global_config=global_config,
        logger=logger,
        scheduler=scheduler,
        timeline_store=timeline_store,
    )

    if not found:
        root.after(500, lambda: messagebox.showwarning(
            "MuMu Player Not Found",
            "Could not find MuMu Player 12 installation.\n\n"
            "Please click 'Browse...' in the top bar to select\n"
            "your MuMu Player 12 installation folder manually."
        ))

    root.mainloop()


if __name__ == "__main__":
    main()
