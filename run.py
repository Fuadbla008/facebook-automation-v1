"""
run.py — entry point (PyInstaller ei file dhore exe banabe).
"""
from app.ui.window import AutomationApp

if __name__ == "__main__":
    app = AutomationApp()
    app.mainloop()