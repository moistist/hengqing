#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""澳琴大学城 · 超写实 PBR 贴图生成器（v1.60）

按 AAA（GTA6 / UE5 主流管线）的做法，而不是"手画贴图"：

  1. 先建**高度场**（height field）——描述表面真实的凹凸结构
       砖的顺砌错缝、瓦的搭接弧面、抹灰的颗粒、铺装的接缝……
  2. 由高度场**烘出法线贴图**（等价于 ZBrush 高模 → 烘 normal map）
  3. 由高度场**烘出腔体 AO**（多尺度 blur 差分，等价于烘 ambient occlusion）
  4. 由高度场 + 噪声生成 **baseColor** 与 **roughness**
  5. 叠加**脏化层**（GTA 的 "storytelling through imperfection"）：
       低频污渍、竖向流痕、边缘积灰、苔痕、水渍

所有颜色均从用户提供的实拍照片中采样（见 build_campus.py 的 PAL 表）。
输出：textures_pbr/<family>_{bc,nrm,rgh}.{jpg,png}
"""

import os
import math
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "textures_pbr")
os.makedirs(OUT, exist_ok=True)

SEED = 20261119


# ---------------------------------------------------------------------------
# 基础数学
# ---------------------------------------------------------------------------

def srgb_to_lin(c):
    c = np.asarray(c, dtype=np.float32)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def lin_to_srgb(c):
    c = np.clip(np.asarray(c, dtype=np.float32), 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * (c ** (1 / 2.4)) - 0.055)


def hex2rgb(h):
    h = h.lstrip('#')
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32) / 255.0


def rng(seed):
    return np.random.default_rng(seed)


def value_noise(h, w, freq, seed, smooth=True):
    """双线性插值的值噪声，freq = 每边格数。"""
    r = rng(seed)
    g = r.random((freq + 1, freq + 1)).astype(np.float32)
    # 平滑权重（smoothstep），避免格子感
    g = g * g * (3 - 2 * g) if smooth else g
    yi = np.linspace(0, freq, h, dtype=np.float32)
    xi = np.linspace(0, freq, w, dtype=np.float32)
    y0 = np.floor(yi).astype(int); x0 = np.floor(xi).astype(int)
    y1 = np.minimum(y0 + 1, freq); x1 = np.minimum(x0 + 1, freq)
    fy = (yi - y0)[:, None]; fx = (xi - x0)[None, :]
    fy = fy * fy * (3 - 2 * fy); fx = fx * fx * (3 - 2 * fx)
    a = g[np.ix_(y0, x0)]; b = g[np.ix_(y0, x1)]
    c = g[np.ix_(y1, x0)]; d = g[np.ix_(y1, x1)]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def fbm(h, w, base_freq, octaves, seed, gain=0.5, lacunarity=2.0, smooth=True):
    """分形叠加噪声。"""
    total = np.zeros((h, w), np.float32)
    amp = 1.0; norm = 0.0; f = base_freq
    for i in range(octaves):
        total += amp * value_noise(h, w, max(2, int(f)), seed + i * 977, smooth)
        norm += amp
        amp *= gain; f *= lacunarity
    return total / norm


def blur(a, radius):
    """盒式模糊（可分离），radius 为半径（像素）。"""
    if radius < 1:
        return a
    k = 2 * radius + 1
    ker = np.ones(k, np.float32) / k
    out = np.apply_along_axis(lambda m: np.convolve(m, ker, mode='same'), 0, a)
    out = np.apply_along_axis(lambda m: np.convolve(m, ker, mode='same'), 1, out)
    return out.astype(np.float32)


def height_to_normal(h, strength=1.0):
    """高度场 → 切线空间法线贴图（OpenGL 约定，+Y 朝上）。

    行号向下增大，UV 的 v 向上增大 ⇒ dh/dv = -dh/drow
    ⇒ nx = -dh/du, ny = -dh/dv = +dh/drow
    """
    gy, gx = np.gradient(h.astype(np.float32))
    nx = -gx * strength
    ny = gy * strength
    nz = np.ones_like(h)
    n = np.stack([nx, ny, nz], axis=-1)
    n /= np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-6)
    return (n * 0.5 + 0.5).astype(np.float32)


def cavity_ao(h, radii=(2, 5, 12, 26), strength=1.0, floor=0.12):
    """多尺度腔体 AO：把"低于局部均值"的地方压暗。

    这是烘焙 AO 的廉价等价物——凹缝、接缝、瓦垄底部会自然变暗。
    """
    h = h.astype(np.float32)
    hn = (h - h.min()) / max(h.max() - h.min(), 1e-6)
    ao = np.ones_like(hn)
    for i, r in enumerate(radii):
        w = 1.0 / (1.0 + i)          # 小半径权重高（细缝更明显）
        d = blur(hn, r) - hn
        ao -= np.clip(d, 0, None) * w * strength * 6.0
    return np.clip(ao, floor, 1.0).astype(np.float32)


def streaky_noise(h, w, fx, fy, seed):
    """各向异性噪声：fx 频率高、fy 频率低 → 竖向流痕。"""
    r = rng(seed)
    gh = max(2, int(fx)); gw = max(2, int(fy))
    g = r.random((gh + 1, gw + 1)).astype(np.float32)
    g = g * g * (3 - 2 * g)
    yi = np.linspace(0, gh, h, dtype=np.float32)
    xi = np.linspace(0, gw, w, dtype=np.float32)
    y0 = np.floor(yi).astype(int); x0 = np.floor(xi).astype(int)
    y1 = np.minimum(y0 + 1, gh); x1 = np.minimum(x0 + 1, gw)
    fy_ = (yi - y0)[:, None]; fx_ = (xi - x0)[None, :]
    fy_ = fy_ * fy_ * (3 - 2 * fy_); fx_ = fx_ * fx_ * (3 - 2 * fx_)
    a = g[np.ix_(y0, x0)]; b = g[np.ix_(y0, x1)]
    c = g[np.ix_(y1, x0)]; d = g[np.ix_(y1, x1)]
    return ((a * (1 - fx_) + b * fx_) * (1 - fy_) + (c * (1 - fx_) + d * fx_) * fy_)


def save_bc(name, rgb_srgb):
    """baseColor：sRGB → JPEG（无 alpha，体积小）。"""
    arr = (np.clip(rgb_srgb, 0, 1) * 255.0 + 0.5).astype(np.uint8)
    Image.fromarray(arr).save(os.path.join(OUT, f"{name}_bc.jpg"),
                              quality=92, subsampling=0, optimize=True)


def save_data(name, arr, suffix):
    """normal / roughness：无损 PNG。"""
    arr = (np.clip(arr, 0, 1) * 255.0 + 0.5).astype(np.uint8)
    Image.fromarray(arr).save(os.path.join(OUT, f"{name}_{suffix}.png"), optimize=True)


def write_set(name, height, base_srgb, rough, ao, normal_strength=1.0,
              bc_is_srgb=True, rough_scale=(0.0, 1.0)):
    """把一个材质族的三张图写出去。

    base_srgb : HxWx3 sRGB 基础色（已含污渍调制）
    rough     : HxW 粗糙度
    ao        : HxW 环境光遮蔽
    """
    h, w = height.shape
    nrm = height_to_normal(height, normal_strength)
    save_bc(name, base_srgb)
    save_data(name, nrm, "nrm")
    save_data(name, rough, "rgh")
    return {"size": (w, h)}


# ---------------------------------------------------------------------------
# 材质族生成器
# 每个函数返回 (height, base_srgb, rough)
# ---------------------------------------------------------------------------

def mat_stucco(N=1024, seed=SEED, base_hex='#d8cebf'):
    """米白抹灰（英式学院风外墙）：细颗粒 + 低频起伏 + 竖向流痕。"""
    fine = fbm(N, N, 128, 4, seed, gain=0.55)          # 抹灰颗粒
    mid = fbm(N, N, 24, 3, seed + 101, gain=0.5)        # 中频起伏
    low = fbm(N, N, 5, 2, seed + 202, gain=0.5)         # 低频色斑
    h = 0.55 * fine + 0.32 * mid + 0.13 * low

    base = hex2rgb(base_hex)                            # 取自实体沙盘实物色
    # 低频色差：老墙不是纯色
    tint = (low[..., None] - 0.5) * 0.09
    rgb = base[None, None, :] * (1.0 + tint)

    # 脏化：竖向流痕（雨水从窗檐往下冲）
    streak = streaky_noise(N, N, 6, 90, seed + 303)
    streak = np.clip((streak - 0.55) * 2.4, 0, 1)
    grime = fbm(N, N, 8, 3, seed + 404)
    grime = np.clip((grime - 0.48) * 1.8, 0, 1) * 0.5
    streak = np.clip((streak - 0.42) * 2.0, 0, 1)
    grime = np.clip((grime - 0.40) * 1.9, 0, 1) * 0.62
    dirt = np.clip(streak * 0.62 + grime * 0.58, 0, 1)
    # 脏的地方偏冷灰（雨水冲刷带出的灰泥）
    dirt_col = np.array([0.62, 0.60, 0.56], np.float32)
    rgb = rgb * (1 - dirt[..., None] * 0.42) + dirt_col[None, None, :] * (dirt[..., None] * 0.42)

    rough = np.full((N, N), 0.86, np.float32)
    rough -= dirt * 0.10                                  # 冲刷过的面稍光
    rough += (fine - 0.5) * 0.08

    ao = cavity_ao(h, radii=(2, 5, 14), strength=0.75)
    rgb *= ao[..., None]
    return h, rgb, np.clip(rough, 0.05, 1.0)


def mat_brick(N=512, seed=SEED + 1000, base_hex='#6b4f42'):
    """砖砌勒脚：顺砌错缝 + 灰缝凹陷 + 每块砖随机色差。"""
    h, w = N, N
    bh = N / 26.0          # 砖高（26 行）
    bw = N / 9.0           # 砖宽
    rows = np.arange(h)[:, None] / bh
    cols = np.arange(w)[None, :] / bw
    r0 = np.floor(rows).astype(np.int32)
    c0 = np.floor(cols).astype(np.int32)
    off = (r0 % 2) * 0.5                                   # 错缝
    fx = cols + off
    fy = rows
    # 每块砖内的局部坐标
    lx = fx - np.floor(fx)
    ly = fy - np.floor(fy)
    mortar = 0.055                                         # 灰缝宽度（比例）
    in_x = np.clip((lx - mortar) / (1 - 2 * mortar), 0, 1)
    in_y = np.clip((ly - mortar * 1.6) / (1 - 2 * mortar * 1.6), 0, 1)

    # 砖面：中间略鼓
    dome = np.sin(np.pi * in_x) * np.sin(np.pi * in_y)
    grain = fbm(h, w, 96, 3, seed + 1, gain=0.5)
    hgt = 0.62 * dome + 0.22 * grain
    # 灰缝：低于砖面
    edge = np.minimum(np.minimum(in_x, 1 - in_x) / mortar,
                      np.minimum(in_y, 1 - in_y) / (mortar * 1.6))
    hgt -= 0.55 * np.clip(1 - edge, 0, 1)

    # 每块砖色差
    brick_id = r0 * 7919 + np.floor(fx).astype(np.int32) * 104729
    rr = rng(seed + 5)
    jitter = rr.random((1, 1, 1))
    bcol = np.zeros((h, w, 3), np.float32)
    base = hex2rgb(base_hex)
    # 用砖块索引做确定性扰动
    idn = (brick_id % 9973) / 9973.0
    shift = (idn[..., None] - 0.5) * 0.30
    bcol = base[None, None, :] * (1.0 + shift)
    # 偏红的 / 偏灰的砖
    warm = (idn[..., None] - 0.5)
    bcol[..., 0] *= 1 + warm[..., 0] * 0.16
    bcol[..., 2] *= 1 - warm[..., 0] * 0.16
    # 灰缝色（浅灰）
    joint = np.clip(1 - edge, 0, 1)[..., None]
    jcol = np.array([0.62, 0.60, 0.56], np.float32)[None, None, :] * 0.9
    rgb = bcol * (1 - joint * 0.75) + jcol * (joint * 0.75)
    rgb *= (0.92 + 0.16 * grain[..., None])

    rough = np.full((h, w), 0.90, np.float32)
    rough -= joint[..., 0] * 0.10
    rough += (grain - 0.5) * 0.10
    # 苔痕
    moss = np.clip((fbm(h, w, 14, 3, seed + 9) - 0.62) * 3.2, 0, 1) * (1 - joint[..., 0])
    rgb = rgb * (1 - moss[..., None] * 0.55) + np.array([0.22, 0.26, 0.16], np.float32)[None, None, :] * (moss[..., None] * 0.55)

    ao = cavity_ao(hgt, radii=(2, 4, 9), strength=1.0)
    rgb *= ao[..., None]
    return hgt, rgb, np.clip(rough, 0.05, 1.0)


def mat_roof(N=1024, seed=SEED + 2000, base_hex='#8a5c4e', moss_hex='#424e30', dirt_hex='#59534c'):
    """陶土/石板瓦屋面：搭接的瓦垄 + 上下明暗 + 苔痕 + 水渍。

    同一套结构，靠材质的 baseColorFactor 染色（橙 / 酒红 / 墨绿 / 蓝灰）。
    """
    h, w = N, N
    cols = np.arange(w)[None, :] / (N / 14.0)     # 瓦垄（沿坡方向的圆弧）
    rows = np.arange(h)[:, None] / (N / 9.0)      # 瓦排搭接
    # 圆弧瓦截面
    barrel = np.sin(np.pi * (cols - np.floor(cols)))
    barrel = barrel ** 0.65
    # 搭接：每排压住上一排 35%
    lap = (rows - np.floor(rows))
    step = np.clip(lap / 0.35, 0, 1)
    profile = 0.62 * barrel + 0.38 * step
    grain = fbm(h, w, 110, 3, seed + 1, gain=0.5)
    hgt = 0.80 * profile + 0.20 * grain

    base = hex2rgb(base_hex)
    # 每片瓦色差
    idn = ((np.floor(rows).astype(np.int32) * 131 + np.floor(cols).astype(np.int32) * 977) % 8191) / 8191.0
    rgb = base[None, None, :] * (1.0 + (idn[..., None] - 0.5) * 0.26)
    # 瓦垄谷底积尘
    valley = np.clip(1.0 - barrel * 1.6, 0, 1)
    rgb = rgb * (1 - valley[..., None] * 0.28) + hex2rgb(dirt_hex)[None, None, :] * (valley[..., None] * 0.28)

    # 苔痕 /  lichen（阴天潮湿，苔很显眼）
    moss = np.clip((fbm(h, w, 10, 4, seed + 21) - 0.55) * 2.6, 0, 1)
    moss *= (0.35 + 0.65 * valley)
    rgb = rgb * (1 - moss[..., None] * 0.6) + hex2rgb(moss_hex)[None, None, :] * (moss[..., None] * 0.6)

    # 顺坡水渍（竖向拉长）
    streak = np.clip((streaky_noise(h, w, 5, 110, seed + 31) - 0.58) * 2.6, 0, 1)
    rgb *= (1 - streak[..., None] * 0.22)

    rough = np.full((h, w), 0.84, np.float32)
    rough += (grain - 0.5) * 0.10
    rough -= streak * 0.16          # 水渍处更光
    rough += moss * 0.08

    ao = cavity_ao(hgt, radii=(2, 5, 12), strength=0.95)
    rgb *= ao[..., None]
    return hgt, rgb, np.clip(rough, 0.05, 1.0)


def mat_curtain_glass(N=1024, seed=SEED + 3000, base_hex='#5d6d7a'):
    """幕墙玻璃：分格凹槽 + 每格反射率差异 + 少量"开窗"扇。

    真实玻璃的观感主要来自**反射天空**，贴图负责分格与脏污，
    天空反射交给 Three.js 的环境贴图。
    """
    h = w = N
    cols = np.arange(w)[None, :] / (N / 8.0)
    rows = np.arange(h)[:, None] / (N / 16.0)
    gx = cols - np.floor(cols)
    gy = rows - np.floor(rows)
    mull = 0.035
    ex = np.clip(np.minimum(gx, 1 - gx) / mull, 0, 1)
    ey = np.clip(np.minimum(gy, 1 - gy) / (mull * 0.85), 0, 1)
    groove = 1 - np.minimum(ex, ey)
    hgt = -0.5 * groove + 0.12 * fbm(h, w, 90, 2, seed + 1)

    base = hex2rgb(base_hex)
    # 每格的反射率差异（真实幕墙每块玻璃贴日光角度不同）——幅度要小，
    # 否则在立面上会读成一条条竖向脏带（实拍里是很轻微的逐格差异）
    idn = ((np.floor(rows).astype(np.int32) * 337 + np.floor(cols).astype(np.int32) * 613) % 6151) / 6151.0
    rgb = base[None, None, :] * (1.0 + (idn[..., None] - 0.5) * 0.085)
    # 天空偏冷的高光倾向
    rgb[..., 2] *= 1.03

    # 少量"开着的窗扇"（略暗 + 略斜）
    r = rng(seed + 7)
    open_mask = (r.random((16, 8)) < 0.045)
    open_tex = np.repeat(np.repeat(open_mask, N // 16, 0), N // 8, 1)[:h, :w]
    rgb *= (1 - open_tex[..., None] * 0.16)

    # 脏化：竖向水痕 + 边框积灰（都要克制，幕墙本来就是很干净的东西）
    streak = np.clip((streaky_noise(h, w, 5, 120, seed + 11) - 0.62) * 2.6, 0, 1)
    rgb *= (1 - streak[..., None] * 0.07)
    rgb *= (1 - groove[..., None] * 0.15)

    rough = np.full((h, w), 0.16, np.float32)
    rough += (idn - 0.5) * 0.07
    rough += streak * 0.14
    rough += groove * 0.22
    rough += open_tex * 0.10

    ao = cavity_ao(hgt, radii=(2, 4), strength=0.5)
    rgb *= ao[..., None]
    return hgt, rgb, np.clip(rough, 0.03, 1.0)


def mat_window(N=512, seed=SEED + 4000, base_hex='#24282c'):
    """深色窗玻璃：近黑 + 天空反射渐变 + 窗框分格 + 灰尘。"""
    h = w = N
    cols = np.arange(w)[None, :] / (N / 4.0)
    rows = np.arange(h)[:, None] / (N / 3.0)
    gx = cols - np.floor(cols)
    gy = rows - np.floor(rows)
    mull = 0.05
    ex = np.clip(np.minimum(gx, 1 - gx) / mull, 0, 1)
    ey = np.clip(np.minimum(gy, 1 - gy) / mull, 0, 1)
    frame = 1 - np.minimum(ex, ey)
    hgt = -0.6 * frame + 0.1 * fbm(h, w, 60, 2, seed)

    rgb = np.full((h, w, 3), 0.0, np.float32)
    rgb[:] = hex2rgb(base_hex)[None, None, :]
    # 上部有天空反射（越靠上越亮）——玻璃的经典特征
    grad = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    rgb += (grad[..., None] * np.array([0.16, 0.19, 0.22], np.float32)[None, None, :])
    # 窗框：近黑
    rgb = rgb * (1 - frame[..., None] * 0.85)

    rough = np.full((h, w), 0.12, np.float32)
    rough += frame * 0.45
    rough += (fbm(h, w, 30, 2, seed + 3) - 0.5) * 0.08
    ao = cavity_ao(hgt, radii=(2, 5), strength=0.7)
    rgb *= ao[..., None]
    return hgt, rgb, np.clip(rough, 0.03, 1.0)


def mat_timber(N=512, seed=SEED + 5000, base_hex='#4a3628'):
    """半木构深褐木材：顺纹沟槽 + 年轮色差 + 灰化。"""
    h = w = N
    rings = np.sin((np.arange(w)[None, :] / (N / 3.0)) * math.pi * 2 +
                   fbm(h, w, 7, 3, seed) * 3.2) * 0.5 + 0.5
    grain = fbm(h, w, 140, 3, seed + 1, gain=0.55)
    hgt = 0.6 * rings + 0.4 * grain
    base = hex2rgb(base_hex)
    rgb = base[None, None, :] * (0.82 + 0.36 * rings[..., None])
    rgb *= (0.9 + 0.2 * grain[..., None])
    rough = np.full((h, w), 0.88, np.float32) + (grain - 0.5) * 0.12
    ao = cavity_ao(hgt, radii=(2, 5, 11), strength=0.8)
    rgb *= ao[..., None]
    return hgt, rgb, np.clip(rough, 0.05, 1.0)


def mat_stone(N=512, seed=SEED + 6000, base_hex='#94958e'):
    """石材基座 / 混凝土：粗琢面 + 凿痕 + 水渍。"""
    h = w = N
    chisel = fbm(h, w, 26, 3, seed + 1, gain=0.45)     # 凿痕：频率降一半，避免雪花
    fine = fbm(h, w, 110, 2, seed + 4, gain=0.4)       # 极细颗粒（弱）
    coarse = fbm(h, w, 7, 3, seed + 2)                 # 大尺度斑驳（主）
    hgt = 0.40 * chisel + 0.52 * coarse + 0.08 * fine
    base = hex2rgb(base_hex)
    rgb = base[None, None, :] * (0.84 + 0.30 * coarse[..., None])
    rgb *= (0.97 + 0.06 * fine[..., None])
    streak = np.clip((streaky_noise(h, w, 6, 70, seed + 3) - 0.56) * 2.4, 0, 1)
    rgb *= (1 - streak[..., None] * 0.26)
    rough = np.full((h, w), 0.88, np.float32) + (chisel - 0.5) * 0.10
    ao = cavity_ao(hgt, radii=(2, 6, 14), strength=0.85)
    rgb *= ao[..., None]
    return hgt, rgb, np.clip(rough, 0.05, 1.0)


def mat_lawn(N=512, seed=SEED + 7000, base_hex='#6b7540'):
    """草坪：成簇草叶 + 干湿斑块 + 踩秃的土。"""
    h = w = N
    clump = fbm(h, w, 40, 4, seed + 1, gain=0.6)
    blades = fbm(h, w, 200, 2, seed + 2, gain=0.5)
    hgt = 0.7 * clump + 0.3 * blades
    base = hex2rgb(base_hex)
    patch = fbm(h, w, 6, 3, seed + 3)
    rgb = base[None, None, :] * (0.78 + 0.42 * patch[..., None])
    # 干草（偏黄）
    dry = np.clip((patch - 0.62) * 3.0, 0, 1)
    rgb = rgb * (1 - dry[..., None] * 0.5) + np.array([0.58, 0.52, 0.28], np.float32)[None, None, :] * (dry[..., None] * 0.5)
    # 秃土
    bare = np.clip((fbm(h, w, 18, 3, seed + 4) - 0.72) * 4.0, 0, 1)
    rgb = rgb * (1 - bare[..., None] * 0.6) + np.array([0.34, 0.30, 0.23], np.float32)[None, None, :] * (bare[..., None] * 0.6)
    rough = np.full((h, w), 0.96, np.float32) - bare * 0.1
    ao = cavity_ao(hgt, radii=(2, 5, 12), strength=0.9)
    rgb *= ao[..., None]
    return hgt, rgb, np.clip(rough, 0.05, 1.0)


def mat_paving(N=1024, seed=SEED + 8000, base_hex='#8f8f8c'):
    """广场铺装：方砖网格 + 深缝 + 每块色差 + 污渍 + 苔。"""
    h = w = N
    n = 12
    cell = N / n
    rows = np.arange(h)[:, None] / cell
    cols = np.arange(w)[None, :] / cell
    r0 = np.floor(rows).astype(np.int32); c0 = np.floor(cols).astype(np.int32)
    lx = cols - c0; ly = rows - r0
    joint = 0.055
    ex = np.clip(np.minimum(lx, 1 - lx) / joint, 0, 1)
    ey = np.clip(np.minimum(ly, 1 - ly) / joint, 0, 1)
    edge = np.minimum(ex, ey)
    joint_m = 1 - edge
    tilt = (fbm(h, w, 16, 2, seed + 11) - 0.5) * 0.25
    hgt = 0.62 * edge + 0.28 * tilt + 0.10 * fbm(h, w, 80, 2, seed + 1)

    idn = ((r0 * 7919 + c0 * 104729) % 9973) / 9973.0
    base = hex2rgb(base_hex)
    rgb = base[None, None, :] * (0.86 + 0.26 * idn[..., None])
    rgb *= (0.94 + 0.12 * fbm(h, w, 30, 3, seed + 2)[..., None])
    # 缝隙深色
    jcol = np.array([0.22, 0.22, 0.21], np.float32)[None, None, :]
    rgb = rgb * (1 - joint_m[..., None]) + jcol * joint_m[..., None]
    # 苔与水渍
    moss = np.clip((fbm(h, w, 22, 3, seed + 3) - 0.66) * 3.4, 0, 1) * joint_m
    rgb = rgb * (1 - moss[..., None] * 0.6) + np.array([0.24, 0.28, 0.17], np.float32)[None, None, :] * (moss[..., None] * 0.6)
    rough = np.full((h, w), 0.88, np.float32) + joint_m[..., 0] * 0.06
    ao = cavity_ao(hgt, radii=(2, 4, 10), strength=0.9)
    rgb *= ao[..., None]
    return hgt, rgb, np.clip(rough, 0.05, 1.0)


def mat_asphalt(N=512, seed=SEED + 9000, base_hex='#3c3c3b'):
    """沥青路面：骨料颗粒 + 裂缝 + 补丁 + 油污。"""
    h = w = N
    grit = fbm(h, w, 160, 3, seed + 1, gain=0.6)
    broad = fbm(h, w, 8, 3, seed + 2)
    hgt = 0.7 * grit + 0.3 * broad
    base = hex2rgb(base_hex)
    rgb = base[None, None, :] * (0.88 + 0.22 * grit[..., None])
    # 骨料亮点（弱化，避免"花"）
    spec = np.clip((grit - 0.80) * 3.2, 0, 1)
    rgb += spec[..., None] * np.array([0.075, 0.075, 0.072], np.float32)[None, None, :]
    # 修补块（色差）
    patch = np.clip((fbm(h, w, 5, 2, seed + 3) - 0.62) * 3.2, 0, 1)
    rgb *= (1 - patch[..., None] * 0.3) + np.array([0.16, 0.16, 0.16], np.float32)[None, None, :] * (patch[..., None] * 0.3)
    # 裂缝
    cr = np.abs(fbm(h, w, 18, 3, seed + 4) - 0.5)
    crack = np.clip(1 - cr / 0.035, 0, 1)
    hgt -= crack * 0.45
    rgb *= (1 - crack[..., None] * 0.55)
    rough = np.full((h, w), 0.93, np.float32) + (grit - 0.5) * 0.08 - patch * 0.12
    ao = cavity_ao(hgt, radii=(2, 5, 12), strength=0.9)
    rgb *= ao[..., None]
    return hgt, rgb, np.clip(rough, 0.05, 1.0)


def mat_metal(N=512, seed=SEED + 10000, base_hex='#b6b6ae'):
    """阳极氧化铝竖梃 / 金属构件：拉丝纹 + 边缘磨损。"""
    h = w = N
    brush = streaky_noise(h, w, 180, 3, seed + 1)
    hgt = 0.5 * brush + 0.5 * fbm(h, w, 40, 2, seed + 2)
    base = hex2rgb(base_hex)
    rgb = base[None, None, :] * (0.86 + 0.24 * brush[..., None])
    rough = np.full((h, w), 0.38, np.float32) + (brush - 0.5) * 0.14
    ao = cavity_ao(hgt, radii=(2, 4), strength=0.4)
    rgb *= ao[..., None]
    return hgt, rgb, np.clip(rough, 0.05, 1.0)


def mat_foliage(N=512, seed=SEED + 11000, base_hex='#4e6b34'):
    """树叶：叶簇团块 + 透光变化。"""
    h = w = N
    cl = fbm(h, w, 30, 4, seed + 1, gain=0.6)
    leaf = fbm(h, w, 90, 2, seed + 2)
    hgt = 0.65 * cl + 0.35 * leaf
    base = hex2rgb(base_hex)
    rgb = base[None, None, :] * (0.68 + 0.62 * cl[..., None])
    rgb[..., 0] *= 1.02
    rough = np.full((h, w), 0.88, np.float32) + (leaf - 0.5) * 0.12
    ao = cavity_ao(hgt, radii=(2, 5, 10), strength=1.0)
    rgb *= ao[..., None]
    return hgt, rgb, np.clip(rough, 0.05, 1.0)


def mat_bark(N=512, seed=SEED + 12000, base_hex='#5a4636'):
    """树干：纵向裂纹。"""
    h = w = N
    crack = np.abs(np.sin(np.arange(w)[None, :] / (N / 26.0) * math.pi * 2 +
                           fbm(h, w, 6, 2, seed) * 2.4))
    hgt = 1.0 - crack
    base = hex2rgb(base_hex)
    rgb = base[None, None, :] * (0.72 + 0.5 * crack[..., None])
    rough = np.full((h, w), 0.95, np.float32)
    ao = cavity_ao(hgt, radii=(2, 4, 9), strength=1.0)
    rgb *= ao[..., None]
    return hgt, rgb, np.clip(rough, 0.05, 1.0)


def mat_water(N=512, seed=SEED + 13000, base_hex='#3d4a4a'):
    """水面：细波纹（法线为主，基色靠反射）。"""
    h = w = N
    ripple = fbm(h, w, 8, 4, seed + 1, gain=0.55)
    ripple2 = fbm(h, w, 22, 3, seed + 2)
    hgt = 0.7 * ripple + 0.3 * ripple2
    rgb = np.broadcast_to(hex2rgb(base_hex)[None, None, :], (h, w, 3)).copy()
    rough = np.full((h, w), 0.10, np.float32) + (ripple - 0.5) * 0.06
    return hgt, rgb, np.clip(rough, 0.02, 1.0)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

# (族名, 函数, 分辨率, 法线强度, [(bc文件名, 基础色, 额外参数), ...])
FAMILIES = [
    ("stucco",   mat_stucco, 1024, 1.0, [
        ("stucco",     "#cabfa9", {}),
        ("wallGray",   "#b0aea6", {}),
        ("wallBlue",   "#aeb9c2", {}),
        ("white",      "#d6cdbc", {}),      # 窗套 / 窗楣 / 窗台
    ]),
    ("brick",    mat_brick,  512, 1.0, [
        ("brick",      "#6b4f42", {}),
        ("brickDark",  "#54392f", {}),
    ]),
    ("roofTile", mat_roof,  1024, 1.0, [
        ("roofOrange", "#7d5d51", {}),
        ("roofWine",   "#684b45", {}),
        ("roofSlate",  "#585f6a", {"moss_hex": "#4a5340", "dirt_hex": "#5b5c58"}),
        ("roofSlateB", "#666e7a", {"moss_hex": "#4d5642", "dirt_hex": "#5e5f5b"}),
        ("roofSlateD", "#4d535d", {"moss_hex": "#434c39", "dirt_hex": "#4f504c"}),
        ("roofGreen",  "#46543f", {"moss_hex": "#5c6a46", "dirt_hex": "#5c5a50"}),
        ("roofGray",   "#97999a", {"moss_hex": "#5b6152", "dirt_hex": "#6b6b66"}),
        ("roofGrayD",  "#787c7e", {"moss_hex": "#525848", "dirt_hex": "#5f5f5b"}),
        ("roofBlue",   "#7d95a8", {"moss_hex": "#566049", "dirt_hex": "#66676a"}),
        ("roofPurple", "#857b8c", {"moss_hex": "#565a4c", "dirt_hex": "#686469"}),
    ]),
    ("glass",    mat_curtain_glass, 1024, 1.0, [
        ("glassBlue",  "#a3b6c8", {}),
        ("glassTeal",  "#9fbab5", {}),
        ("glassDeep",  "#8fa0ad", {}),
        ("glassGray",  "#b4bdc4", {}),
    ]),
    ("window",   mat_window, 512, 1.0, [("window", "#24282c", {})]),
    ("timber",   mat_timber, 512, 1.0, [
        ("timber",      "#4a3628", {}),
        ("timberLight", "#8a6a4c", {}),
    ]),
    ("stone",    mat_stone, 512, 1.0, [
        ("stone",    "#94958e", {}),
        ("concrete", "#b0b0a8", {}),
    ]),
    ("lawn",     mat_lawn,  512, 1.0, [("lawn", "#6b7540", {})]),
    ("paving",   mat_paving, 1024, 1.0, [("paving", "#8f8f8c", {})]),
    ("asphalt",  mat_asphalt, 512, 1.0, [("asphalt", "#3c3c3b", {})]),
    ("metal",    mat_metal, 512, 1.0, [
        ("metal",       "#b6b6ae", {}),
        ("gold",        "#d8b25c", {}),
        ("mullion",     "#c4c4bb", {}),
        ("spandrel",    "#7d8890", {}),
        ("spandrelWarm", "#ab5f47", {}),
    ]),
    ("foliage",  mat_foliage, 512, 1.0, [
        ("leafA", "#5d7a3a", {}),
        ("leafB", "#456b2c", {}),
    ]),
    ("bark",     mat_bark,  512, 1.0, [("bark", "#5a4636", {})]),
    ("water",    mat_water, 512, 1.0, [("water", "#3d4a4a", {})]),
]


def main():
    total = 0
    for fam, fn, res, nstr, variants in FAMILIES:
        # 第一份变体：写 nrm / rgh + bc
        for vi, (bcname, base_hex, extra) in enumerate(variants):
            h, rgb, rough = fn(res, SEED + abs(hash(fam)) % 100000, base_hex=base_hex, **extra)
            if vi == 0:
                save_data(fam, height_to_normal(h, nstr), "nrm")
                save_data(fam, rough, "rgh")
            save_bc(bcname, rgb)
            for suf in ('_bc.jpg',):
                total += os.path.getsize(os.path.join(OUT, f"{bcname}{suf}"))
        for suf in ('_nrm.png', '_rgh.png'):
            total += os.path.getsize(os.path.join(OUT, f"{fam}{suf}"))
        print(f"  {fam:10s} {res}x{res}  变体 {len(variants)}: {', '.join(v[0] for v in variants)}")
    print(f"\n贴图集输出：{OUT}")
    print(f"总计 {total/1024/1024:.1f} MB")


if __name__ == "__main__":
    main()
