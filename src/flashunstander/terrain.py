"""Bake spherical relief before the GPU builds the map's mip levels."""

import numpy as np

from .cosmic import _smooth
from .earth_material import _mix, _noise
from .terrain_noise import polar_weight, spherical_fbm


def terrain_slopes(elevation):
    """Encode the east and north slopes linearly so they average in mipmaps."""
    rows, columns = elevation.shape
    latitudes = np.pi * ((np.arange(rows, dtype=np.float32) + .5)/rows - .5)
    arc = np.cos(latitudes)[:, None]
    east = (np.roll(elevation, -1, axis=1) - np.roll(elevation, 1, axis=1))
    east *= columns / (4*np.pi) / arc
    north = np.gradient(elevation, np.pi/rows, axis=0)
    slopes = np.empty((rows, columns, 3), dtype=np.uint8)
    for channel, slope in enumerate((east, north)):
        slopes[..., channel] = np.rint(128 + 127*np.clip(.065*slope, -1, 1))
    slopes[..., 2] = 0
    return slopes


def impact_catalog(seed):
    rng = np.random.default_rng(3659 + 997*seed)
    catalog = []
    for count, low, high in ((6, .025, .051), (30, .009, .025), (105, .003, .011)):
        for _ in range(count):
            catalog.append((
                rng.random(), .5 + np.arcsin(rng.uniform(-.96, .96))/np.pi,
                rng.uniform(low, high), rng.uniform(.72, 1.15), rng.random(),
                rng.uniform(0, 2*np.pi), rng.random() < .16,
            ))
    return sorted(catalog, key=lambda impact: -impact[2])


def rock_tile(seed, height, start, stop, impacts, *, noise_mode="legacy"):
    width = height * 2
    u = (np.arange(width, dtype=np.float32) + .5)/width
    v = (np.arange(start, stop, dtype=np.float32) + .5)/height
    rng = np.random.default_rng(1723 + 391*seed)
    broad = _noise(u[None, :], v[:, None], 13, rng)
    ridges = _noise(u[None, :] + .034*broad, v[:, None], 39, rng)
    grain = _noise(u[None, :], v[:, None] + .012*ridges, 119, rng)
    polar_fade = _smooth(3*np.cos(np.pi*(v - .5)))[:, None]
    elevation = .25*broad + .11*ridges + .029*grain*polar_fade
    if noise_mode != "legacy":
        fbm = spherical_fbm(u[None, :], v[:, None], seed, noise_mode, frequency=8.)
        elevation = .18 + .25*fbm + .029*grain*polar_fade
    slow = _noise(u[None, :] + .04*broad, v[:, None], 5, rng)
    mineral = _smooth(.66*slow + .24*broad + .10*ridges)
    albedo = _mix((116, 76, 58), (205, 149, 109), mineral)
    albedo *= rng.uniform(.87, 1.13, 3).astype(np.float32)
    chips = _noise(u[None, :] + .006*grain, v[:, None] + .004*ridges, 237, rng) - .5
    chips *= polar_fade
    elevation += .010*chips
    pigment = .12*(broad - .5) + .09*(ridges - .5) + .072*(grain - .5)*polar_fade + .11*chips

    weight = polar_weight(v[:, None])
    rows = weight[:, 0] > 0
    if np.any(rows):
        mode = noise_mode if noise_mode != "legacy" else "value-fbm"
        stone = spherical_fbm(u[None, :], v[rows, None], seed + 803, mode, frequency=18.)
        w = weight[rows]
        polar_color = _mix((123, 83, 67), (197, 146, 118), _smooth(.5 + stone))
        albedo[rows] += w[..., None]*(polar_color - albedo[rows])
        pigment[rows] *= 1 - w
        elevation[rows] += w*(.18 + .32*stone - elevation[rows])

    for longitude, latitude, size, shape, age, angle, fresh in impacts:
        dy = (v - latitude)/size
        rows = np.flatnonzero(np.abs(dy) < 1.75)
        if not rows.size:
            continue
        # Bound the spherical cap in longitude, then project onto the
        # impact's own tangent plane. A cap crossing a pole spans every meridian.
        phi = np.pi*(latitude - .5)
        radius_angle = 1.8*np.pi*size*max(1., shape)
        delta = 2*np.pi*((u - longitude + .5) % 1 - .5)
        limit = (np.pi if abs(phi) + radius_angle >= np.pi/2 else
                 np.arcsin(np.sin(radius_angle)/np.cos(phi)))
        columns = np.flatnonzero(np.abs(delta) <= limit)
        if not columns.size:
            continue
        lat = np.pi*(v[rows, None] - .5)
        lon = delta[columns]
        x = np.cos(lat)*np.sin(lon)
        y = np.sin(lat)*np.cos(phi) - np.cos(lat)*np.sin(phi)*np.cos(lon)
        dot = np.sin(lat)*np.sin(phi) + np.cos(lat)*np.cos(phi)*np.cos(lon)
        distance = np.hypot(x, y)
        scale = np.arctan2(distance, dot)/(np.maximum(distance, 1e-12)*np.pi*size)
        x, y = x*scale/shape, y*scale
        region = np.ix_(rows, columns)
        heading = np.arctan2(y, x)
        rubble = chips[region]
        radius = np.hypot(x, y) / (1 + .068*np.cos(3*heading + angle)
                                    + .036*np.sin(7*heading - angle) + .065*rubble)
        bowl = 1 - _smooth((radius - (.20 + .22*age)) / (.67 - .22*age))
        crest = np.exp(-((radius - .91)/(.115 + .135*age))**2)
        crest *= .70 + .30*np.cos(4*heading - angle)**2
        scale = np.sqrt(size/.025) * (1 - .56*age)
        excavation = (-.115*bowl + .056*crest)*scale
        # Later impacts partially overwrite the older relief at their floors.
        ground = elevation[region]
        elevation[region] = ground*(1 - .38*bowl) + .16*.38*bowl + excavation
        pigment[region] += ((.049 + .07*rubble)*crest - .055*bowl)*scale
        if fresh:
            debris = _smooth((radius - .91)*13) * (1 - _smooth((radius - 1.06)*2.2))
            pigment[region] += .085*debris*(.45 + .55*np.cos(9*heading + angle)**2)*scale

    albedo *= (1 + pigment)[..., None]
    return np.clip(albedo, 0, 255).astype(np.uint8), elevation
