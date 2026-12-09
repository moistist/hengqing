"""gen_textures —— 程序化生成幕墙玻璃贴图（可平铺），供 Blender 打包进 GLB。

一个 tile = 一个开间 (BAY=5.0 m) × 一层 (FLOOR_H=3.6 m)，
贴图里画 4×2 个玻璃分格，每格颜色带随机变化与竖向渐变，
外加少量高反射亮格 —— 对齐实拍里那种「一格一色」的细密幕墙观感。
"""
import os
import math
import numpy as np
from PIL import Image

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "textures")
os.makedirs(OUT, exist_ok=True)

BAY = 5.0
FLOOR_H = 3.6
TILE_W, TILE_H = 160, 96      # 一个开间×一层的像素
COLS, ROWS = 4, 2             # 每 tile 的分格数

# 各塔幕墙色板（对应实拍的蓝灰 / 青蓝 / 深蓝灰）
# 色值按**最终观感**定（不再是 sRGB 原色再乘底色）：
# 阴天实拍里幕墙是中调的蓝灰，不是近黑。
PALETTES = {
    "glassBlue": ["#4a6e80", "#557a8c", "#3f6274", "#5f8698",
                  "#456a7c", "#6b91a3", "#37596b", "#527a8c"],
    "glassTeal": ["#2f5f80", "#366a8c", "#3c7294", "#28536f",
                  "#3a6d8e", "#487e9e", "#244a65", "#35638a"],
    "glassDeep": ["#3d5b66", "#44636e", "#4c6d78", "#36525c",
                  "#476773", "#547682", "#304a54", "#3f5e69"],
    "glassGray": ["#5a7079", "#647b84", "#6e858e", "#51666f",
                  "#637984", "#738b95", "#495c64", "#5b727c"],
}
FRAME = "#1b2c34"             # 分格缝（深色）
REFLECT = "#cfe0e8"           # 少量高反射亮格


def _rng(seed):
    return np.random.default_rng(seed)


def make_curtain(name, palette_key, seed=1):
    """生成一张可平铺的幕墙贴图。"""
    rng = _rng(seed)
    pal = [tuple(int(h[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
           for h in PALETTES[palette_key]]
    frame = tuple(int(FRAME[i:i + 2], 16) / 255.0 for i in (1, 3, 5))

    img = np.zeros((TILE_H, TILE_W, 3), dtype=np.float32)
    img[:] = frame

    cw, ch = TILE_W // COLS, TILE_H // ROWS
    gap = 3
    for r in range(ROWS):
        for c in range(COLS):
            x0, x1 = c * cw + gap, (c + 1) * cw - gap
            y0, y1 = r * ch + gap, (r + 1) * ch - gap
            if rng.random() < 0.10:
                base = np.array((0.725, 0.824, 0.878), dtype=np.float32)   # 亮反射格
            else:
                base = np.array(pal[rng.integers(0, len(pal))], dtype=np.float32)
            # 竖向渐变：上亮下暗（模拟天光反射）
            hgt = max(1, y1 - y0)
            grad = np.linspace(1.16, 0.72, hgt, dtype=np.float32)[:, None]
            pane = np.clip(base[None, :] * grad, 0.0, 1.0)
            # 窗内轻微竖纹（百叶/室内隔断感）
            if rng.random() < 0.3:
                stripes = (rng.random() < 0.5)
                for k in range(y0, y1, 4):
                    pane[k - y0] *= 0.86 if stripes else 1.08
            img[y0:y1, x0:x1] = pane[:, None, :]

    # 极轻的噪点，避免大面积死平
    img += rng.normal(0, 0.008, img.shape).astype(np.float32)
    img = np.clip(img, 0.0, 1.0)

    out = os.path.join(OUT, f"curtain_{name}.png")
    Image.fromarray((img * 255).astype(np.uint8)).save(out)
    return out


def make_stucco(name, hexcol, seed=7, grain=0.030):
    """抹灰墙面的细颗粒质感（白墙不是纯平色）。"""
    rng = _rng(seed)
    h = hexcol.lstrip("#")
    base = np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], dtype=np.float32)
    n = 128
    img = np.repeat(np.repeat(base[None, None, :], n, axis=0), n, axis=1)
    img += rng.normal(0, grain, (n, n, 3)).astype(np.float32)
    # 低频起伏
    low = rng.normal(0, 0.018, (16, 16, 3)).astype(np.float32)
    low = np.repeat(np.repeat(low, 8, axis=0), 8, axis=1)
    img += low
    img = np.clip(img, 0, 1)
    out = os.path.join(OUT, f"stucco_{name}.png")
    Image.fromarray((img * 255).astype(np.uint8)).save(out)
    return out


def make_roof_tile(name, hexcol, seed=11, rows=26):
    """瓦屋面：横向瓦垄 + 颜色抖动，让大面积屋顶不呆板。"""
    rng = _rng(seed)
    h = hexcol.lstrip("#")
    base = np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], dtype=np.float32)
    n = 128
    img = np.repeat(np.repeat(base[None, None, :], n, axis=0), n, axis=1)
    img *= np.linspace(0.86, 1.10, n, dtype=np.float32)[:, None]     # 上亮下暗
    for r in range(rows):
        y = int(r * n / rows)
        img[y:y + 2, :, :] *= 0.74                                   # 瓦缝暗线
    img += rng.normal(0, 0.022, (n, n, 3)).astype(np.float32)
    img = np.clip(img, 0, 1)
    out = os.path.join(OUT, f"roof_{name}.png")
    Image.fromarray((img * 255).astype(np.uint8)).save(out)
    return out


if __name__ == "__main__":
    made = []
    for i, k in enumerate(["glassBlue", "glassTeal", "glassDeep", "glassGray"]):
        made.append(make_curtain(k, k, seed=101 + i))
    made.append(make_stucco("wallWhite", "#eceae2"))
    made.append(make_stucco("wallGray", "#dcd8ce"))
    made.append(make_roof_tile("roofOrange", "#bc4f2e"))
    made.append(make_roof_tile("roofWine", "#7c332c"))
    made.append(make_roof_tile("roofSlateB", "#8497ad"))
    made.append(make_roof_tile("roofSlate", "#655f58"))
    made.append(make_roof_tile("roofSlateD", "#5c6570"))
    made.append(make_roof_tile("roofGray", "#756d63"))
    made.append(make_roof_tile("roofGreen", "#66794a"))
    made.append(make_roof_tile("roofBlue", "#eef4f8"))
    for m in made:
        print("[TEX]", os.path.basename(m), os.path.getsize(m), "bytes")
