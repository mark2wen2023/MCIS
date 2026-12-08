"""Interpolation of an explicitly supported offset grid. Coordinates use physical units."""
from collections import defaultdict
from numbers import Integral, Real

import numpy as np
from scipy.interpolate import BSpline, CubicSpline, PchipInterpolator, RBFInterpolator
from scipy.linalg import solve

METHODS = ("linear", "pchip", "natural_cubic", "regularized_bspline", "multicurve", "bilinear")


def _real_array(value, name):
    # NumPy promotes mixed Python lists such as [0, True] to int automatically.
    # Inspect original scalars before that coercion.
    array = np.asarray(value)
    if array.dtype.kind not in "iuf" or not isinstance(value, np.ndarray):
        objects = np.asarray(value, dtype=object)
        if any(isinstance(item, (bool, np.bool_)) or not isinstance(item, Real) for item in objects.flat):
            raise ValueError(f"{name} requires real numerical coordinates")
    return np.asarray(value, dtype=float)


def _frozen_input(value, name):
    owned = _real_array(value, name).copy()
    owned.setflags(write=False)
    return owned


def _cell_indices(i, j):
    if any(isinstance(v, (bool, np.bool_)) or not isinstance(v, Integral) for v in (i, j)):
        raise ValueError("cell indices must be integers")


def _edge_curve(axis, values, method):
    if len(axis) == 2:
        return lambda query: np.interp(query, axis, values)
    if method == "pchip":
        return PchipInterpolator(axis, values)
    if method == "natural_cubic":
        return CubicSpline(axis, values, bc_type="natural")

    degree = min(3, len(axis) - 1)
    count = min(len(axis), 6)
    length = axis[-1] - axis[0]
    position = (axis - axis[0]) / length
    knots = np.r_[[0] * (degree + 1), np.linspace(0, 1, count - degree + 1)[1:-1], [1] * (degree + 1)]
    design = BSpline.design_matrix(position, knots, degree).toarray()
    penalty = np.diff(np.eye(count), n=2, axis=0)
    coefficients = solve(design.T @ design + .035 * penalty.T @ penalty, design.T @ values, assume_a="sym")
    spline = BSpline(knots, coefficients, degree)
    residual = values - spline(position)
    return lambda query: spline((query - axis[0]) / length) + np.interp(query, axis, residual)


def _edge_spans(axis, values, method):
    valid = np.flatnonzero(np.isfinite(values))
    breaks = np.flatnonzero(np.diff(valid) != 1) + 1
    spans = {}
    for run in np.split(valid, breaks):
        if len(run) >= 2:
            curve = _edge_curve(axis[run], values[run], method)
            spans.update((index, curve) for index in run[:-1])
    return spans


class GridSurface:
    """Four-corner cells only. Guide rows contain (station, height, half_width, i, j).

    An optional partition splits disconnected ends before RBF fitting, and may only
    lie in a gap. A guide point must lie in its declared cell. No I/O or global data.
    """

    def __init__(self, stations, heights, half_widths, method, guides=(), partition=None, guide_scale=(2.5, .70)):
        self.x = _frozen_input(stations, "stations")
        self.z = _frozen_input(heights, "heights")
        self.width = _frozen_input(half_widths, "half widths")
        self.method = method
        self.partition = partition
        self.scale = _frozen_input(guide_scale, "guide scale")
        if method not in METHODS:
            raise ValueError("unknown interpolation method")
        for axis in (self.x, self.z):
            if axis.ndim != 1 or len(axis) < 2 or not np.isfinite(axis).all() or not (np.diff(axis) > 0).all():
                raise ValueError("each axis requires at least two increasing finite coordinates")
        if self.width.shape != (len(self.x), len(self.z)) or np.isinf(self.width).any() or (self.width < 0).any():
            raise ValueError("half_widths must be nonnegative and match the axes; use NaN for missing offsets")
        if self.scale.shape != (2,) or not np.isfinite(self.scale).all() or np.any(self.scale <= 0):
            raise ValueError("guide_scale must contain two positive finite values")
        valid = np.isfinite(self.width)
        supported = valid[:-1, :-1] & valid[:-1, 1:] & valid[1:, :-1] & valid[1:, 1:]
        self.cells = tuple(map(tuple, np.argwhere(supported)))
        self._supported = set(self.cells)
        if partition is not None:
            split = _real_array(partition, "partition")
            if split.ndim or not np.isfinite(split) or not self.x[0] < split < self.x[-1]:
                raise ValueError("partition must be a finite scalar strictly within the station range")
            self.partition = float(split)
            sides = {self._group(self.x[i]) for i, _ in self.cells}
            if len(sides) != 2 or any(self.x[i] <= split < self.x[i + 1] for i, _ in self.cells):
                raise ValueError("partition must separate two supported components")
        if method in ("linear", "bilinear"):
            return
        edge_method = "pchip" if method == "multicurve" else method
        self.row = [_edge_spans(self.x, self.width[:, j], edge_method) for j in range(len(self.z))]
        self.column = [_edge_spans(self.z, self.width[i], edge_method) for i in range(len(self.x))]
        if method == "multicurve":
            self._fit_guides(guides)

    def _group(self, station):
        return self.partition is not None and station > self.partition

    def _fit_guides(self, guides):
        groups = defaultdict(list)
        for x, z, width, i, j in guides:
            _cell_indices(i, j)
            coordinates = _real_array([x, z, width], "guide coordinates")
            if coordinates.shape != (3,) or not np.isfinite(coordinates).all() or width < 0 or (i, j) not in self._supported:
                raise ValueError("invalid guide or unsupported cell")
            if not (self.x[i] - 1e-8 <= x <= self.x[i + 1] + 1e-8 and self.z[j] - 1e-8 <= z <= self.z[j + 1] + 1e-8):
                raise ValueError("guide outside its assigned cell")
            groups[self._group(x)].append((x, z, width, i, j))
        self.fields = {}
        for group in {self._group(self.x[i]) for i, _ in self.cells}:
            rows = groups[group]
            if not rows:
                raise ValueError("each supported partition requires guides for the multicurve method")
            xy = np.array([[row[0], row[1]] for row in rows])
            residual = np.array([row[2] for row in rows], dtype=float)
            by_cell = defaultdict(list)
            for index, row in enumerate(rows):
                by_cell[row[3], row[4]].append(index)
            for (i, j), indices in by_cell.items():
                residual[indices] -= self._base(i, j, xy[indices, 0], xy[indices, 1])
            corners = [[x, z] for i, x in enumerate(self.x) for j, z in enumerate(self.z)
                       if np.isfinite(self.width[i, j]) and self._group(x) == group]
            positions = np.vstack([xy, corners])
            residual = np.r_[residual, np.zeros(len(corners))]
            unique, inverse = np.unique(np.round(positions, 5), axis=0, return_inverse=True)
            mean = np.bincount(inverse, weights=residual) / np.bincount(inverse)
            self.fields[group] = RBFInterpolator(unique / self.scale, mean, kernel="thin_plate_spline",
                                                  smoothing=.003, neighbors=min(48, len(unique)))

    def _base(self, i, j, x, z):
        u = (np.asarray(x) - self.x[i]) / (self.x[i + 1] - self.x[i])
        v = (np.asarray(z) - self.z[j]) / (self.z[j + 1] - self.z[j])
        a, b = self.width[i, j:j + 2]
        c, d = self.width[i + 1, j:j + 2]
        if self.method == "linear":
            return np.where(u + v <= 1, a + (c - a) * u + (b - a) * v, d + (b - d) * (1 - u) + (c - d) * (1 - v))
        bilinear = (1 - u) * ((1 - v) * a + v * b) + u * ((1 - v) * c + v * d)
        if self.method == "bilinear":
            return bilinear
        return ((1 - v) * self.row[j][i](x) + v * self.row[j + 1][i](x) +
                (1 - u) * self.column[i][j](z) + u * self.column[i + 1][j](z) - bilinear)

    def __call__(self, i, j, x, z):
        _cell_indices(i, j)
        if (i, j) not in self._supported:
            raise ValueError("the cell does not have four observed corners")
        x, z = np.broadcast_arrays(_real_array(x, "station"), _real_array(z, "height"))
        if not (np.isfinite(x).all() and np.isfinite(z).all() and
                (self.x[i] - 1e-8 <= x).all() and (x <= self.x[i + 1] + 1e-8).all() and
                (self.z[j] - 1e-8 <= z).all() and (z <= self.z[j + 1] + 1e-8).all()):
            raise ValueError("query outside its assigned cell")
        base = self._base(i, j, x, z)
        if self.method != "multicurve":
            return base
        u = (x - self.x[i]) / (self.x[i + 1] - self.x[i])
        v = (z - self.z[j]) / (self.z[j + 1] - self.z[j])
        field = self.fields[self._group(self.x[i])]
        corners = np.array([[self.x[i], self.z[j]], [self.x[i], self.z[j + 1]],
                            [self.x[i + 1], self.z[j]], [self.x[i + 1], self.z[j + 1]]])
        a, b, c, d = field(corners / self.scale)
        correction = field(np.c_[x.ravel(), z.ravel()] / self.scale).reshape(x.shape)
        return base + correction - ((1 - u) * ((1 - v) * a + v * b) + u * ((1 - v) * c + v * d))
