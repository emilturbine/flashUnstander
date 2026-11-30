"""Bake spherical relief before the GPU builds the map's mip levels."""

import numpy as np

from .cosmic import _smooth
from .earth_material import _mix, _noise
from .terrain_noise import spherical_fbm


def terrain_slopes(elevation):
    """Encode the east and north slopes linearly so they average in mipmaps."""
    rows, columns = elevation.shape
    latitudes = np.pi * ((np.arange(rows, dtype=np.float32) + .5)/rows - .5)
    arc = np.maximum(.14, np.cos(latitudes))[:, None]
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

    for longitude, latitude, size, shape, age, angle, fresh in impacts:
        dy = (v - latitude)/size
        rows = np.flatnonzero(np.abs(dy) < 1.75)
        if not rows.size:
            continue
        projected_width = size*.5*shape / max(.23, np.cos(np.pi*(latitude - .5)))
        dx = ((u - longitude + .5) % 1 - .5)/projected_width
        columns = np.flatnonzero(np.abs(dx) < 1.75)
        if not columns.size:
            continue
        x, y = dx[columns][None, :], dy[rows][:, None]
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
