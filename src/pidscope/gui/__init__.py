"""The PIDscope window (PySide6 + pyqtgraph). Start it with `pidscope gui [LOG ...]`."""


def main(paths=()):
    import os
    import sys

    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from . import desktop
    from .main_window import MainWindow

    app = QApplication.instance() or QApplication(sys.argv[:1])
    # the window's app id, which a Linux desktop finds the program's entry and icon by; the icon itself for the
    # window (X11, Windows, the macOS Dock)
    app.setDesktopFileName(desktop.APP_ID)
    icon = os.path.join(os.path.dirname(__file__), 'pidscope.png')
    app.setWindowIcon(QIcon(icon))
    desktop.install(icon)
    w = MainWindow()
    for p in paths:
        w.open_path(p)
    w.show()
    return app.exec()
