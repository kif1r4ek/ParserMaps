"""Генерация иконки-заглушки packaging/app.ico (метка карты, градиент индиго→бирюза).

Разовый инструмент. Запуск без постоянной зависимости Pillow:
    uv run --with pillow python tools/make_icon.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ACCENT = (0x5B, 0x6C, 0xF0)   # индиго
ACCENT2 = (0x2B, 0xB9, 0xA6)  # бирюза
BASE = 1024  # рисуем крупно, потом уменьшаем


def _lerp(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


def _rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return mask


def _gradient(size: int) -> Image.Image:
    img = Image.new("RGB", (size, size))
    px = img.load()
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2 * (size - 1))  # диагональ индиго→бирюза
            px[x, y] = _lerp(ACCENT, ACCENT2, t)
    return img


def _draw_pin(draw: ImageDraw.ImageDraw, size: int) -> None:
    """Метка карты: капля + отверстие, белым."""
    cx = size / 2
    top = size * 0.20
    r = size * 0.19          # радиус головки
    cy = top + r             # центр головки
    tip_y = size * 0.80      # остриё
    white = (255, 255, 255, 255)
    # головка
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=white)
    # треугольник к острию
    k = r * 0.80
    draw.polygon([(cx - k, cy + r * 0.35), (cx + k, cy + r * 0.35), (cx, tip_y)], fill=white)
    # отверстие (цвет фона просвечивает)
    hr = r * 0.42
    draw.ellipse([cx - hr, cy - hr, cx + hr, cy + hr], fill=(0, 0, 0, 0))


def main() -> None:
    out = Path(__file__).resolve().parent.parent / "packaging" / "app.ico"
    out.parent.mkdir(parents=True, exist_ok=True)

    bg = _gradient(BASE).convert("RGBA")
    bg.putalpha(_rounded_mask(BASE, radius=int(BASE * 0.22)))

    pin_layer = Image.new("RGBA", (BASE, BASE), (0, 0, 0, 0))
    _draw_pin(ImageDraw.Draw(pin_layer), BASE)
    icon = Image.alpha_composite(bg, pin_layer)

    sizes = [16, 24, 32, 48, 64, 128, 256]
    icon.save(out, format="ICO", sizes=[(s, s) for s in sizes])
    print(f"Готово: {out} ({out.stat().st_size} байт), размеры {sizes}")


if __name__ == "__main__":
    main()
