"""Spherical fBm bake inputs for comparing terrain noise bases."""

import numpy as np


NOISE_MODES = ("legacy", "value-fbm", "simplex-fbm")


def _permute(value):
    return value * (34*value + 133)


def _lattice_hash(x, y, z):
    xy = _permute((_permute(x % 289) + y) % 289)
    return _permute((xy + z) % 289)


def _gradient_table():
    indices = np.arange(48)
    cube = ((indices[:, None] >> np.arange(3)) & 1)*2 - 1
    edge = cube.copy()
    edge[indices, indices//16] = 0
    extended = (indices & 8) != 0
    face = np.where(extended[:, None], edge + np.cross(cube, edge), cube)
    scale = 3.5946317686139184 * (1 - .042942436724648037*extended)
    return ((1.22474487139*edge + face)*scale[:, None]).astype(np.float32)


_GRADIENTS = _gradient_table()


def _bcc_half(x, y, z):
    ix, iy, iz = (np.floor(coordinate).astype(np.int32) for coordinate in (x, y, z))
    fx, fy, fz = (coordinate - origin.astype(np.float32)
                  for coordinate, origin in zip((x, y, z), (ix, iy, iz)))
    opposite = fx + fy + fz >= 1.5
    opposite_x = -fx + fy + fz >= .5
    opposite_y = fx - fy + fz >= .5
    opposite_z = fx + fy - fz >= .5
    result = np.zeros_like(fx)
    for ox, oy, oz in (
        (opposite, opposite, opposite),
        (~opposite_x, opposite_x, opposite_x),
        (opposite_y, ~opposite_y, opposite_y),
        (opposite_z, opposite_z, ~opposite_z),
    ):
        dx, dy, dz = fx - ox, fy - oy, fz - oz
        falloff = np.maximum(.75 - dx*dx - dy*dy - dz*dz, 0)
        gradient = _GRADIENTS[_lattice_hash(ix + ox, iy + oy, iz + oz) % 48]
        contribution = gradient[..., 0]*dx + gradient[..., 1]*dy + gradient[..., 2]*dz
        squared = falloff*falloff
        result += squared*squared*contribution
    return result


def _simplex_noise(x, y, z):
    """Value-only port of KdotJPG's CC0 OpenSimplex2S 3D GLSL reference.

    https://github.com/KdotJPG/OpenSimplex2/blob/master/glsl/OpenSimplex2S.glsl
    """
    diagonal = (x + y + z)*(2./3)
    x, y, z = diagonal - x, diagonal - y, diagonal - z
    return _bcc_half(x, y, z) + _bcc_half(x + 144.5, y + 144.5, z + 144.5)


def _value_noise(x, y, z):
    ix, iy, iz = (np.floor(coordinate).astype(np.int32) for coordinate in (x, y, z))
    weights = []
    for coordinate, origin in zip((x, y, z), (ix, iy, iz)):
        t = coordinate - origin.astype(np.float32)
        weights.append(t*t*(3 - 2*t))
    wx, wy, wz = weights
    result = np.zeros_like(wx)
    for dz, z_weight in enumerate((1 - wz, wz)):
        for dy, y_weight in enumerate((1 - wy, wy)):
            for dx, x_weight in enumerate((1 - wx, wx)):
                sample = _lattice_hash(ix + dx, iy + dy, iz + dz) % 65521
                result += (sample.astype(np.float32)*(2./65520) - 1)*x_weight*y_weight*z_weight
    return result


def spherical_fbm(u, v, seed, mode, *, frequency, ridged=False):
    """Sample four octaves on the unit sphere, starting at `frequency`."""
    longitude = 2*np.pi*(u % 1)
    latitude = np.pi*(v - .5)
    horizontal = np.cos(latitude)
    x = horizontal*np.cos(longitude)
    y = horizontal*np.sin(longitude)
    z = np.broadcast_to(np.sin(latitude), x.shape)
    offsets = np.random.default_rng(seed).uniform(-40, 40, size=(4, 3)).astype(np.float32)
    source = {"value-fbm": _value_noise, "simplex-fbm": _simplex_noise}[mode]
    result = np.zeros_like(x, dtype=np.float32)
    amplitude = 1.
    for ox, oy, oz in offsets:
        sample = source(x*frequency + ox, y*frequency + oy, z*frequency + oz)
        if ridged:
            sample = 1 - np.minimum(abs(sample), 1)
            sample *= sample
        result += amplitude*sample
        frequency *= 2
        amplitude *= .5
    return result / 1.875


def polar_weight(v):
    """Smooth transition from 60 to 75 degrees in either hemisphere."""
    t = np.clip((np.abs(v - .5)*180 - 60)/15, 0, 1)
    return t*t*(3 - 2*t)
