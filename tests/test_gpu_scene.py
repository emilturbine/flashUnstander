from PySide6.QtCore import QEventLoop, QRectF, QTimer
from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickImageProvider
from PySide6.QtWidgets import QApplication

from flashunstander.gpu_spheres import GpuSphereLayer
from flashunstander.texture_cache import DetailTextureCache


class FixtureMaps(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self.requests = []

    def requestImage(self, key, size, requested_size):
        self.requests.append(key)
        image = QImage(32, 16, QImage.Format.Format_RGB32)
        image.fill(0xff18a762)
        size.setWidth(image.width())
        size.setHeight(image.height())
        return image


def test_surface_maps_stay_loaded_in_cropped_view(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("QT_QUICK_BACKEND", "software")
    app = QApplication.instance() or QApplication([])
    layer = GpuSphereLayer(DetailTextureCache(tmp_path))
    engine = layer.engine()
    engine.removeImageProvider("planet")
    provider = FixtureMaps()
    engine.addImageProvider("planet", provider)

    key = "1/1/detail/test-planet"
    body = dict(texture=key, terrestrial=1., kind=1, px=4., py=4., diameter=48., alpha=1.)
    layer.resize(60, 60)
    layer.show()
    try:
        layer.preload_detail(key)
        layer.submit([body], [])
        loop = QEventLoop()
        timer = QTimer(interval=10)
        timer.timeout.connect(lambda: loop.quit() if key in layer._ready_preloads else None)
        timeout = QTimer(interval=3000, singleShot=True)
        timeout.timeout.connect(loop.quit)
        timer.start()
        timeout.start()
        loop.exec()
        timer.stop()
        timeout.stop()
        assert key in layer._ready_preloads
        assert set(provider.requests) == {key, key + "/weather", key + "/terrain"}

        crop = QRectF(12., 6., 20., 42.)
        layer.submit([dict(body, crop=crop)], [])
        app.processEvents()
        viewport = next(item for item in layer.rootObject().childItems() if item.property("index") == 0)
        assert viewport.property("clip") and viewport.width() == crop.width()
        assert viewport.childItems()[0].property("loadComplete")
        assert len(provider.requests) == 3
    finally:
        layer.close()
