"""船壳网格的几何查询。装配工具只问船壳几件事：某一点正上方的顶面多高、某一高度上半宽多大、甲板边缘在哪、某一站的横剖面什么形状。
只用船体坐标系（x 向首、y 向左舷、z 自基线向上，米），不依赖船壳是怎么搭出来的——换成别的来源的封闭船壳也能用。"""
from pathlib import Path

import numpy as np
import trimesh
from shapely.geometry import Polygon
from shapely.ops import unary_union

from coordinate_contract import convert, read_meta

UP = np.array([0.0, 0.0, 1.0])


class Hull:
    def __init__(self, path):
        extras = read_meta(Path(path))
        if "coordinates" not in extras:
            raise ValueError("船壳 GLB 里没有坐标契约（asset.extras.coordinates）：不知道它的坐标轴、原点和单位，装配不了。"
                             "型线图路径出的 hull.glb 带着它；别的来源的船壳要先按坐标契约（scripts/coordinate_contract.py）写明坐标轴、原点和单位，"
                             "并说明船壳是怎么来的")
        meta = extras["coordinates"]
        scene = trimesh.load_scene(str(path), process=False)
        if len(scene.geometry) != 1:
            raise ValueError("船壳 GLB 里不止一个网格")
        g = next(iter(scene.geometry.values()))
        v = convert(np.asarray(g.vertices, float), "gltf_y_up", meta["reference_frame"], meta)
        self.mesh = trimesh.Trimesh(v, np.asarray(g.faces, int), process=False)
        self.meta = meta
        self.ray = trimesh.ray.ray_triangle.RayMeshIntersector(self.mesh)
        self.lo, self.hi = (np.asarray(a, float) for a in self.mesh.bounds)
        self.closed = bool(self.mesh.is_watertight and self.mesh.is_winding_consistent and self.mesh.body_count == 1)

    def _down(self, x, y):
        x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
        origins = np.column_stack([x.ravel(), y.ravel(), np.full(x.size, self.hi[2] + 1.0)])
        loc, idx, _ = self.ray.intersects_location(origins, np.tile([0.0, 0.0, -1.0], (x.size, 1)), multiple_hits=False)
        out = np.full(x.size, np.nan)
        if len(idx):
            out[idx] = loc[:, 2]
        return out.reshape(x.shape)

    def top_z(self, x, y):
        """(x, y) 正上方朝下看，碰到的第一处船壳面的高度（米）；这一点不在船壳的水平投影里时是 nan。可以是数组。"""
        return self._down(x, y)

    def half_breadth(self, x, z):
        """(x, z) 处船壳的半宽（米，左舷为正）：从舷外向中线打一条水平射线，碰到的第一处；船壳在这一高度上没有点时是 nan。可以是数组。"""
        x, z = np.broadcast_arrays(np.asarray(x, float), np.asarray(z, float))
        origins = np.column_stack([x.ravel(), np.full(x.size, self.hi[1] + 1.0), z.ravel()])
        loc, idx, _ = self.ray.intersects_location(origins, np.tile([0.0, -1.0, 0.0], (x.size, 1)), multiple_hits=False)
        out = np.full(x.size, np.nan)
        if len(idx):
            out[idx] = loc[:, 1]
        return out.reshape(x.shape)

    def deck_edge(self, xs, step=0.1, slope=0.8, iters=12, back=1e-4):
        """各站甲板边缘线的半宽和高度 (ye, ze)，米；这一站没有船壳时是 nan。
        做法：先从中线往外每隔 step 米问一次顶面高度，粗粗找到边缘落在哪一段；再在这一段里对分 iters 次。
        对分时每一点只看它往里 back 米这一小段：顶面往外每米下降不到 slope 米（梁拱最陡也就 0.2~0.3）的算是甲板，
        再往外是舷侧（往下降得快）或者是船壳以外。基准取得很短，舷侧比较平缓时也不会把边缘划到外面去。
        比这还平的舷侧会被当成甲板，这是做法的限度（slope 可以调）。"""
        xs = np.asarray(xs, float)
        ys = np.arange(0.0, self.hi[1] + 2.0 * step, step)
        z = self.top_z(np.repeat(xs, len(ys)), np.tile(ys, len(xs))).reshape(len(xs), len(ys))
        keep = np.isfinite(z)
        keep[:, 1:] &= z[:, 1:] - z[:, :-1] > -slope * step
        k = np.maximum(np.cumprod(keep, axis=1).sum(axis=1) - 1, 1)           # 最后一个过了粗筛的采样点；从它前面一个点起步
        has = np.isfinite(z[:, 0])
        lo, hi = ys[k - 1], ys[np.minimum(k + 1, len(ys) - 1)] + np.where(k + 1 >= len(ys), step, 0.0)
        for _ in range(iters):
            mid = 0.5 * (lo + hi)
            here, before = self.top_z(xs, mid), self.top_z(xs, mid - back)
            good = np.isfinite(here) & np.isfinite(before) & (before - here <= slope * back)
            lo, hi = np.where(good, mid, lo), np.where(good, hi, mid)
        out = np.where(has, lo, np.nan)
        return out, np.where(has, self.top_z(xs, out), np.nan)

    def _polys(self, path, cols):
        """把一个剖面的线圈并成多边形（带孔时孔被填上；船壳剖面本来就是实心的）。cols：剖面坐标取顶点的哪两列。"""
        out = []
        if path is None:
            return out
        v = np.asarray(path.vertices, float)
        if v.shape[1] == 2:                               # 二维的剖面（一次切一片时给的是这种）：按它自带的变换搬回三维
            v = trimesh.transform_points(np.column_stack([v, np.zeros(len(v))]), path.metadata["to_3D"])
        for e in path.entities:
            lp = v[e.points][:, cols]
            if len(lp) >= 3:
                p = Polygon(lp)
                if p.is_valid and p.area > 1e-12:
                    out.append(p)
        if not out:
            return []
        u = unary_union(out)
        return list(u.geoms) if u.geom_type == "MultiPolygon" else [u]

    def _section(self, axis, value):
        origin, normal = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
        origin[axis], normal[axis] = float(value), 1.0
        return self._polys(self.mesh.section(plane_origin=origin, plane_normal=normal), [c for c in (0, 1, 2) if c != axis])

    def section(self, x):
        """x 处船壳的横剖面：(y, z) 平面上的多边形列表；船壳到不了这里时是空列表。"""
        return self._section(0, x)

    def long_section(self, y):
        """y 处船壳的纵剖面：(x, z) 平面上的多边形列表。"""
        return self._section(1, y)

    def sections(self, xs, axis=0):
        """axis 方向上一串位置处的剖面（多边形列表的列表），坐标是另外两轴，按下标顺序。"""
        xs = np.asarray(xs, float)
        origin, normal = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
        normal[axis] = 1.0
        secs = self.mesh.section_multiplane(plane_origin=origin, plane_normal=normal, heights=xs)
        return [self._polys(s, [c for c in (0, 1, 2) if c != axis]) for s in secs]
