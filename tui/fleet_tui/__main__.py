"""Entry point: `python -m fleet_tui` launches the fleet TUI."""
import sys

if __name__ == "__main__":   # before the monitor is imported: that reads the environment, and an error quotes what it holds
    from fleet_tui.fleet_cli import show_crash
    sys.excepthook = show_crash

from fleet_tui.app import main

if __name__ == "__main__":
    main()
