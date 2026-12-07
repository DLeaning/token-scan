"""生成应用图标 icon.ico（零第三方依赖，用 Pillow；若无则跳过）。

用法: python make_icon.py
"""
import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    print("Pillow 未安装，跳过图标生成")
    sys.exit(0)

SIZE = 256
img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# 圆角深色底
radius = 48
d.rounded_rectangle((0, 0, SIZE - 1, SIZE - 1), radius=radius, fill=(23, 24, 28, 255))
# 绿色内边框，呼应"正常余额"配色
d.rounded_rectangle(
    (6, 6, SIZE - 7, SIZE - 7), radius=radius - 6, outline=(126, 231, 135, 255), width=6
)

# 居中 ¥ 符号
try:
    font = ImageFont.truetype("msyhbd.ttc", 150)
except Exception:
    font = ImageFont.load_default()
text = "¥"
bbox = d.textbbox((0, 0), text, font=font)
tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
d.text(((SIZE - tw) / 2 - bbox[0], (SIZE - th) / 2 - bbox[1]), text,
       font=font, fill=(126, 231, 135, 255))

out = Path(__file__).resolve().parent / "icon.ico"
img.save(out, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(f"icon written: {out}")
