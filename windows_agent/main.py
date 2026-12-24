"""Entrypoint for the LaptopControl Windows agent."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from agent.connection.server import AgentRuntime
from agent.logging_setup import configure_logging
from agent.ui.main_window import MainWindow


def main() -> int:
    configure_logging()
    runtime = AgentRuntime.create()
    app = QApplication(sys.argv)
    window = MainWindow(runtime)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
