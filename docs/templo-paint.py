"""Texturas del tema «Templo jaguar» (Jaguares Casino), pintadas por código para no depender de imágenes externas.

  frontend/src/assets/templo/piedra.webp  bloque de piedra caliza oscura, sin costuras (fondo de página y muros 3D)
  frontend/src/assets/templo/friso.webp   friso de greca escalonada en oro tallado sobre piedra (bordes y muros 3D)

Uso:  python docs/templo-paint.py
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "frontend" / "src" / "assets" / "templo"
OUT.mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(7)


def seamless_noise(n: int, scale: float) -> np.ndarray:
    """Ruido suave que se repite sin costuras (filtro en frecuencia sobre ruido blanco)."""
    f = np.fft.fft2(rng.standard_normal((n, n)))
    ky = np.fft.fftfreq(n)[:, None]
    kx = np.fft.fftfreq(n)[None, :]
    k = np.sqrt(kx**2 + ky**2)
    f *= np.exp(-((k * scale) ** 2))
    a = np.real(np.fft.ifft2(f))
    return (a - a.mean()) / (a.std() + 1e-9)


def stone(n: int = 512) -> Image.Image:
    rows = 6
    h = n // rows
    base = np.zeros((n, n), np.float32)
    mortar = np.zeros((n, n), np.float32)
    bevel = np.zeros((n, n), np.float32)
    for r in range(rows):
        y0 = r * h
        x = int(rng.integers(0, n))
        widths = []
        total = 0
        while total < n:
            w = int(rng.integers(n // 5, n // 3))
            if n - total - w < n // 6:
                w = n - total
            widths.append(w)
            total += w
        for w in widths:
            tone = float(np.clip(rng.normal(0, 0.06), -0.1, 0.1))
            xs = (np.arange(x, x + w) % n)
            base[y0:y0 + h, xs] = tone
            # junta de mortero y bisel (luz arriba-izquierda)
            mortar[y0:y0 + 3, xs] = 1
            mortar[y0:y0 + h, xs[:3]] = 1
            bevel[y0 + 3:y0 + 7, xs] += 0.5
            bevel[y0 + h - 5:y0 + h, xs] -= 0.6
            bevel[y0:y0 + h, xs[3:7]] += 0.3
            bevel[y0:y0 + h, xs[-4:]] -= 0.4
            x += w
    grain = seamless_noise(n, 90) * 0.55 + seamless_noise(n, 18) * 0.3 + seamless_noise(n, 3) * 0.18
    pits = (seamless_noise(n, 2) > 2.3).astype(np.float32)
    fine = rng.standard_normal((n, n)) * 0.035
    v = 0.38 + base + grain * 0.08 + fine + bevel * 0.09 - pits * 0.12
    v = np.where(mortar > 0, 0.16 + grain * 0.03, v)
    v = np.clip(v, 0, 1)
    # caliza cálida, en penumbra
    col = np.stack([v * 112, v * 96, v * 76], -1)
    moss = np.clip(seamless_noise(n, 40), 0, None)[..., None] * np.array([-3, 2, -1])
    img = np.clip(col + moss, 0, 255).astype(np.uint8)
    return Image.fromarray(img, "RGB")


def frieze(w: int = 512, h: int = 64) -> Image.Image:
    """Greca escalonada (xicalcoliuhqui) en oro, tallada en la piedra; se repite horizontalmente."""
    s = 4  # supermuestreo
    W, H = w * s, h * s
    bg = stone(512).resize((W, W)).crop((0, 0, W, H))
    bg = Image.fromarray((np.asarray(bg).astype(np.float32) * 0.55).astype(np.uint8))
    gold = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(gold)
    u = 64 * s  # ancho de un motivo
    t = 5 * s  # grosor del trazo
    for k in range(w * s // u + 1):
        x0 = k * u
        y_base = H - 12 * s
        # escalones que suben y espiral cuadrada que remata
        pts = [
            (x0, y_base), (x0 + 8 * s, y_base), (x0 + 8 * s, y_base - 10 * s), (x0 + 16 * s, y_base - 10 * s),
            (x0 + 16 * s, y_base - 20 * s), (x0 + 24 * s, y_base - 20 * s), (x0 + 24 * s, 10 * s), (x0 + 52 * s, 10 * s),
            (x0 + 52 * s, 36 * s), (x0 + 34 * s, 36 * s), (x0 + 34 * s, 22 * s), (x0 + 44 * s, 22 * s),
        ]
        d.line(pts, fill=255, width=t, joint="curve")
        d.line([(x0 + 24 * s, y_base), (x0 + 64 * s, y_base)], fill=255, width=t)
    # filetes arriba y abajo
    d.rectangle((0, 2 * s, W, 4 * s), fill=255)
    d.rectangle((0, H - 4 * s, W, H - 2 * s), fill=255)
    gold = gold.filter(ImageFilter.GaussianBlur(0.6 * s))
    shadow = gold.filter(ImageFilter.GaussianBlur(2 * s))
    a = np.asarray(gold).astype(np.float32)[..., None] / 255
    sh = np.roll(np.asarray(shadow).astype(np.float32), (3 * s, 2 * s), (0, 1))[..., None] / 255
    yy = np.linspace(0, 1, H)[:, None, None]
    metal = np.concatenate([235 - yy * 70, 190 - yy * 75, 105 - yy * 60], -1)
    out = np.asarray(bg).astype(np.float32) * (1 - sh * 0.7)
    out = out * (1 - a) + metal * a
    img = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB")
    return img.resize((w, h), Image.LANCZOS)


stone().save(OUT / "piedra.webp", quality=86, method=6)
frieze().save(OUT / "friso.webp", quality=88, method=6)
print("ok", sorted(p.name for p in OUT.iterdir()))
