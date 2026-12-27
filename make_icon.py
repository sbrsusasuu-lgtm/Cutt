"""Tạo icon.png 512x512 cho app. Chạy: python make_icon.py (cần Pillow)"""
from PIL import Image, ImageDraw

S = 512
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# nền bo góc, màu tối kiểu Discord
def rounded(draw, box, r, fill):
    draw.rounded_rectangle(box, radius=r, fill=fill)

rounded(d, (0, 0, S, S), 90, (17, 20, 26, 255))

# hộp quà
c = (120, 82, 220)      # tím
box = (140, 220, 372, 400)
d.rounded_rectangle(box, radius=18, fill=c)
# nắp
d.rounded_rectangle((120, 180, 392, 235), radius=14, fill=(90, 60, 170))
# ruy băng dọc
d.rectangle((246, 180, 266, 400), fill=(255, 214, 90))
# nơ
d.ellipse((180, 120, 250, 190), fill=(255, 214, 90))
d.ellipse((262, 120, 332, 190), fill=(255, 214, 90))
d.ellipse((236, 150, 276, 190), fill=(255, 235, 150))

img.save("icon.png")
print("Đã tạo icon.png (512x512)")
