"""经固定域实验验证的单值水线网格。"""
import numpy as np
import trimesh
from geometry import intersect

def knots(values, n):
    return np.r_[np.concatenate([np.linspace(a, b, n, endpoint=False)
                                 for a, b in zip(values, values[1:])]), values[-1]]


def mesh_grid(core, xs, levels, curves, method, x_steps, z_steps):
    widths = np.empty((len(xs), len(levels)))
    for i, x in enumerate(xs):
        for j, points in enumerate(curves):
            ys = intersect(points, 0, x)
            if not ys or np.ptp(ys) > 1e-6:
                raise ValueError("水线在站位缺失或多值")
            widths[i, j] = np.mean(ys)
    surface = core.GridSurface(xs, levels, widths, method)
    xx, zz = np.meshgrid(knots(xs, x_steps), knots(levels, z_steps), indexing="ij")
    yy = np.full(xx.shape, np.nan)
    for i, j in surface.cells:
        sel = (slice(i*x_steps,(i+1)*x_steps+1),slice(j*z_steps,(j+1)*z_steps+1))
        values = surface(i,j,xx[sel],zz[sel])
        old = yy[sel]
        overlap = np.isfinite(old)
        if not np.allclose(old[overlap], values[overlap], atol=1e-9, rtol=0):
            raise ValueError("单元接缝不同值")
        yy[sel] = values
    vertices = np.stack([xx,yy,zz],axis=-1).reshape(-1,3)
    ids = np.arange(xx.size).reshape(xx.shape)
    a,b,c,d = ids[:-1,:-1],ids[:-1,1:],ids[1:,1:],ids[1:,:-1]
    faces = np.stack([a,b,c,a,c,d],axis=-1).reshape(-1,3)
    return trimesh.Trimesh(vertices=vertices,faces=faces,process=False)


