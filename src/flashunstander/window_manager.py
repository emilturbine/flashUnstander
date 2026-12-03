"""Manage independent QML windows; the caller supplies shared-service controllers."""
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRect, QSize, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine

from .window_bridge import WindowBridge


PREVIEW_GAP = 18


def preview_geometry(area, planet, desired, minimum, *, prefer_right=False):
    protected = area.intersected(planet.adjusted(-PREVIEW_GAP, -PREVIEW_GAP, PREVIEW_GAP, PREVIEW_GAP))
    if protected.isEmpty():
        return None
    zones = {
        "left": QRect(area.left(), area.top(), protected.left() - area.left(), area.height()),
        "right": QRect(protected.right() + 1, area.top(), area.right() - protected.right(), area.height()),
        "above": QRect(area.left(), area.top(), area.width(), protected.top() - area.top()),
        "below": QRect(area.left(), protected.bottom() + 1, area.width(), area.bottom() - protected.bottom()),
    }
    sides = ("right", "left", "above", "below") if prefer_right else tuple(zones)
    eligible = [side for side in sides if zones[side].width() >= minimum.width()
                and zones[side].height() >= minimum.height()]
    if not eligible:
        return None
    side = max(eligible, key=lambda name: min(desired.width(), zones[name].width())
               * min(desired.height(), zones[name].height()))
    space = zones[side]
    width = min(desired.width(), space.width())
    height = min(desired.height(), space.height())
    x = planet.center().x() - width//2
    y = planet.center().y() - height//2
    if side == "left":
        x = space.right() + 1 - width
    elif side == "right":
        x = space.left()
    elif side == "above":
        y = space.bottom() + 1 - height
    else:
        y = space.top()
    x = max(space.left(), min(x, space.right() + 1 - width))
    y = max(space.top(), min(y, space.bottom() + 1 - height))
    return QRect(x, y, width, height)


class WindowManager(QObject):
    windowCreated = Signal(object)
    windowsChanged = Signal()
    deleteRequested = Signal(int)

    def __init__(self, controller_factory, parent=None, qml_path=None):
        super().__init__(parent)
        self.controller_factory = controller_factory
        self.qml_path = Path(qml_path) if qml_path else Path(__file__).parent / "qml" / "Main.qml"
        self.windows = []
        self.last_window = None
        self.preview = None
        self._preview_size = None

    def create_window(self, source=None, *, conversation_id=None, visible=True):
        bridge = WindowBridge()
        controller = (self.controller_factory(bridge) if conversation_id is None
                      else self.controller_factory(bridge, conversation_id))
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("bridge", bridge)
        engine.load(QUrl.fromLocalFile(str(self.qml_path.resolve())))
        if not engine.rootObjects():
            raise RuntimeError("无法加载悬浮窗口")
        window = engine.rootObjects()[0]
        window.newWindowRequested.connect(lambda: self.create_window(window))
        if hasattr(window, "deleteConfirmed"):
            window.deleteConfirmed.connect(lambda: self._request_delete(window))
        window.activeChanged.connect(lambda: self._activated(window, bridge))
        bridge.replyCompleted.connect(lambda: bridge.register_reply_completion(
            window.isVisible() and window.isActive()
            and window.windowState() != Qt.WindowState.WindowMinimized
        ))
        window.visibleChanged.connect(self._visibility_changed)
        self._place(window, source or self.last_window)
        self.windows.append((window, engine, bridge, controller))
        self.last_window = window
        self.windowCreated.emit(window)
        if visible:
            window.show()
            window.requestActivate()
        else:
            self.windowsChanged.emit()
        return window

    def delete_window(self, index):
        window, engine, bridge, controller = self.windows[index]
        if bridge.busy:
            return False
        controller.delete_conversation()
        if self.preview is window:
            self.preview = None
            self._preview_size = None
        self.windows.pop(index)
        if self.last_window is window:
            self.last_window = self.windows[-1][0] if self.windows else None
        window.hide()
        engine.deleteLater()
        controller.deleteLater()
        bridge.deleteLater()
        self.windowsChanged.emit()
        return True

    def _place(self, window, source):
        screen = source.screen() if source else QGuiApplication.primaryScreen()
        area = screen.availableGeometry().adjusted(8, 8, -8, -8)
        # Leave clearance around both the bundled and custom window designs.
        size = QSize(window.width() + 16, window.height() + 40)
        max_x = max(area.left(), area.right() - size.width() + 1)
        max_y = max(area.top(), area.bottom() - size.height() + 1)
        occupied = [item[0].frameGeometry() for item in self.windows
                    if item[0].isVisible()]
        if source:
            base = source.frameGeometry()
            candidates = [
                (base.right() + 12, base.top()), (base.left() - size.width() - 12, base.top()),
                (base.left(), base.bottom() + 12), (base.left(), base.top() - size.height() - 12),
            ]
        else:
            candidates = [(area.center().x() - size.width() // 2,
                           area.center().y() - size.height() // 2)]
        columns = list(range(area.left(), max_x, size.width() + 12)) + [max_x]
        rows = list(range(area.top(), max_y, size.height() + 12)) + [max_y]
        candidates.extend((x, y) for y in rows for x in columns)
        for x, y in candidates:
            point = QPoint(min(max_x, max(area.left(), x)), min(max_y, max(area.top(), y)))
            if not any(rect.intersects(QRect(point, size)) for rect in occupied):
                window.setFramePosition(point)
                return
        # A full screen still gets a visible offset for the new title bar.
        used_positions = {(rect.x(), rect.y()) for rect in occupied}
        for y in range(area.top(), max_y + 1, 28):
            for x in range(area.left(), max_x + 1, 28):
                if (x, y) not in used_positions:
                    window.setFramePosition(QPoint(x, y))
                    return
        window.setFramePosition(QPoint(area.left(), area.top()))

    def _activated(self, window, bridge):
        if window.isActive() and window is not self.preview:
            self.last_window = window
            if window.isVisible() and window.windowState() != Qt.WindowState.WindowMinimized:
                bridge.mark_reply_read()

    @Slot(bool)
    def _visibility_changed(self, visible):
        if self.preview is not None and not self.preview.isVisible():
            window, self.preview = self.preview, None
            window.setProperty("deleteConfirmation", False)
            window.setProperty("inspectionPreview", False)
            window.resize(self._preview_size)
            self._preview_size = None
        self.windowsChanged.emit()

    def preview_at(self, index, planet, topmost, *, prefer_right=False, refresh=False):
        window = self.windows[index][0]
        if not hasattr(window, "deleteConfirmed"):
            return
        existing = self.preview is window
        if existing:
            if not refresh and not window.frameGeometry().intersects(
                    planet.adjusted(-PREVIEW_GAP, -PREVIEW_GAP, PREVIEW_GAP, PREVIEW_GAP)):
                return
        else:
            if not refresh or window.isVisible():
                return
            self.dismiss_preview()
        screen = QGuiApplication.screenAt(planet.center()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry().adjusted(8, 8, -8, -8)
        desired = self._preview_size if existing else window.size()
        geometry = preview_geometry(area, planet, desired, window.minimumSize(), prefer_right=prefer_right)
        if geometry is None:
            if existing and not window.property("deleteConfirmation"):
                self.dismiss_preview()
            return
        if not existing:
            self.preview = window
            self._preview_size = desired
            window.setProperty("inspectionTopmost", topmost)
            window.setProperty("inspectionPreview", True)
        window.resize(geometry.size())
        window.setFramePosition(geometry.topLeft())
        if not existing:
            window.show()
            window.raise_()

    def dismiss_preview(self):
        if self.preview is not None:
            window = self.preview
            window.hide()

    def open_window(self, window, *, activate=True):
        if window is self.preview:
            self.preview = None
            self._preview_size = None
            position = window.framePosition()
            window.setProperty("inspectionPreview", False)
            window.setFramePosition(position)
        self._show_window(window)
        if activate:
            window.raise_()
            window.requestActivate()

    def confirm_delete_at(self, index, planet, topmost, *, prefer_right=False):
        window = self.windows[index][0]
        if not hasattr(window, "deleteConfirmed"):
            return
        self.preview_at(index, planet, topmost, prefer_right=prefer_right,
                        refresh=window is not self.preview)
        window.setProperty("deleteError", "")
        window.setProperty("deleteConfirmation", True)
        if window is not self.preview:
            self.open_window(window)

    def _request_delete(self, window):
        for index, (candidate, *_) in enumerate(self.windows):
            if candidate is window:
                self.deleteRequested.emit(index)
                return

    def show_recent(self):
        window = self.last_window or self.create_window()
        self.open_window(window)

    def show_all(self):
        for window, _, _, _ in self.windows:
            self.open_window(window, activate=False)

    @staticmethod
    def _show_window(window):
        if window.windowState() == Qt.WindowState.WindowMinimized:
            window.showNormal()
        else:
            window.show()
