"""Route a coarse drainage graph and bake its channels into the Earth atlas."""

from heapq import heapify, heappop, heappush

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen


def drainage_graph(elevation, ocean, rainfall):
    """Fill depressions from the coast and return downstream links and flow."""
    rows, columns = elevation.shape
    surface = elevation.ravel().tolist()
    outlets = np.flatnonzero(ocean).tolist()
    downstream = [-2] * len(surface)
    pending = [(surface[index], index) for index in outlets]
    heapify(pending)
    for index in outlets:
        downstream[index] = -1

    order = []
    while pending:
        level, index = heappop(pending)
        order.append(index)
        row, column = divmod(index, columns)
        for y in range(max(0, row - 1), min(rows, row + 2)):
            for x in (column - 1, column, column + 1):
                neighbor = y*columns + x % columns
                if downstream[neighbor] != -2:
                    continue
                downstream[neighbor] = index
                heappush(pending, (max(level, surface[neighbor]), neighbor))

    flow = rainfall.ravel().copy()
    for index in reversed(order):
        target = downstream[index]
        if target >= 0:
            flow[target] += flow[index]
    return np.asarray(downstream).reshape(elevation.shape), flow.reshape(elevation.shape)


def _rasterize(lines, height, width_index):
    width = height*2
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.black)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor("white"))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    for start, control_a, control_b, end, river_width, valley_width in lines:
        pen.setWidthF((river_width, valley_width)[width_index])
        painter.setPen(pen)
        path = QPainterPath(QPointF(*start))
        path.cubicTo(QPointF(*control_a), QPointF(*control_b), QPointF(*end))
        painter.drawPath(path)
        if path.controlPointRect().left() < 8:
            painter.drawPath(path.translated(width, 0))
        if path.controlPointRect().right() > width - 8:
            painter.drawPath(path.translated(-width, 0))
    painter.end()
    pixels = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(height, image.bytesPerLine())
    return pixels[:, :width*4:4].copy()


def _river_lines(downstream, flow, ocean, width, height, seed):
    rows, columns = ocean.shape
    targets, volumes = downstream.ravel(), flow.ravel()
    sources = np.flatnonzero((volumes > 14) & ~ocean.ravel())
    preferred = {}
    for source in sources:
        target = targets[source]
        if target not in preferred or volumes[source] > volumes[preferred[target]]:
            preferred[target] = source

    rng = np.random.default_rng(seed + 601)
    indices = np.arange(rows*columns)
    grid = np.stack((indices % columns, indices // columns), axis=-1) + .5
    points = (grid + rng.uniform(-.24, .24, size=grid.shape)) * (width/columns, height/rows)

    def nearby(index, reference):
        x, y = points[index]
        x += round((reference[0] - x)/width)*width
        return np.array((x, y))

    # Smooth through the main stem at a confluence so adjoining segments share tangents.
    for _ in range(2):
        eased = points.copy()
        for index, upstream in preferred.items():
            if targets[index] < 0:
                continue
            center = points[index]
            neighbors = nearby(upstream, center) + nearby(targets[index], center)
            eased[index] = .46*center + .27*neighbors
        points = eased

    for source in sources:
        target = targets[source]
        start = points[source]
        end = nearby(target, start)
        upstream = nearby(preferred[source], start) if source in preferred else 2*start - end
        following = nearby(targets[target], end) if targets[target] >= 0 else 2*end - start
        main_stem = nearby(preferred[target], end)
        a = start + (end - upstream)/6
        b = end - (following - main_stem)/6
        volume = min(1., np.log(volumes[source]/14)/3.5)
        yield start, a, b, end, .62 + 2.78*volume, 4. + 10.*volume


def river_masks(elevation, height, seed):
    """Return antialiased water and valley masks using a lower-cost route grid."""
    stride = max(1, elevation.shape[0] // 192)
    coarse = (elevation.reshape(elevation.shape[0]//stride, stride,
                                elevation.shape[1]//stride, stride).mean(axis=(1, 3))
              if not any(size % stride for size in elevation.shape)
              else elevation[::stride, ::stride])
    rows, columns = coarse.shape
    latitude = np.abs(2*(np.arange(rows, dtype=np.float32) + .5)/rows - 1)[:, None]
    # At high latitudes the elevation channel also includes sea ice.
    ocean = (coarse < .525) | (latitude > .90)
    rainfall = (.45 + .55*np.cos(latitude*np.pi/2))*np.where(
        (latitude > .23) & (latitude < .43), .55, 1,
    )
    rainfall = np.where(ocean, 0., rainfall)
    downstream, flow = drainage_graph(coarse, ocean, rainfall)

    lines = list(_river_lines(downstream, flow, ocean, height*2, height, seed))
    water = _rasterize(lines, height, 0)
    valley = _rasterize(lines, height, 1).astype(np.float32)
    for axis in (0, 1):
        valley = (.4*valley + .20*(np.roll(valley, 2, axis) + np.roll(valley, -2, axis))
                  + .10*(np.roll(valley, 4, axis) + np.roll(valley, -4, axis)))
    return water, np.rint(valley).astype(np.uint8)


def paint_river_tile(color, elevation, river, valley, detail):
    """Carve shallow river valleys while retaining the existing coastline."""
    wet = river.astype(np.float32) / 255
    floodplain = valley.astype(np.float32) / 255
    partial = 4*wet*(1 - wet)
    wet += .26*partial*(wet - .47 + detail)
    np.clip(wet, 0, 1, out=wet)
    inland = np.clip((elevation - .512)*50, 0, 1)
    incised = .027*floodplain*inland
    elevation -= np.minimum(incised, np.maximum(elevation - .526, 0))
    # Declutter polar ice and high snowy summits without painting green over them.
    snow = np.clip((color[..., 0] - 175)/46, 0, 1)
    banks = (.25*floodplain*inland*(1 - wet)*(1 - snow)*(1 + .60*detail))[..., None]
    color += (np.array((91., 117., 91.), dtype=np.float32) - color)*banks
    water = (.87*wet*inland)[..., None]
    color += (np.array((37., 99., 120.), dtype=np.float32) - color)*water
    color += (partial*inland*detail)[..., None]*np.array((10, 15, 13), dtype=np.float32)
    return np.rint(wet*inland*255).astype(np.uint8)
