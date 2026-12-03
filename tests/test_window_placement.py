import pytest
from PySide6.QtCore import QRect, QSize

from flashunstander.window_manager import PREVIEW_GAP, preview_geometry


@pytest.mark.parametrize(("prefer_right", "expected_side"), [(False, "left"), (True, "right")])
def test_preview_keeps_planet_clear_on_preferred_side(prefer_right, expected_side):
    area = QRect(0, 0, 1200, 800)
    planet = QRect(490, 300, 220, 200)
    desired = QSize(420, 500)
    window = preview_geometry(area, planet, desired, QSize(320, 240), prefer_right=prefer_right)
    assert area.contains(window) and window.size() == desired
    if expected_side == "left":
        assert window.right() < planet.left() - PREVIEW_GAP
    else:
        assert window.left() > planet.right() + PREVIEW_GAP


def test_preview_reduces_height_when_neither_side_has_room():
    area = QRect(-680, 0, 660, 760)
    planet = QRect(-515, 330, 330, 190)
    window = preview_geometry(area, planet, QSize(420, 500), QSize(320, 240))
    assert area.contains(window)
    assert window.bottom() < planet.top() - PREVIEW_GAP
    assert window.size() == QSize(420, 312)
