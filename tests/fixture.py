"""Build a small raster-only regression fixture using open fonts on Linux."""

import sys
from PIL import Image, ImageDraw, ImageFont
import pymupdf as pdf


def draw(section):
    img = Image.new("RGB", (1400, 1900), "white")
    d = ImageDraw.Draw(img)

    def line(x, y, text, size=38, bold=False, math=False):
        font = (
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
            if math
            else "/usr/share/fonts/opentype/noto/NotoSerifCJK-"
            + ("Bold" if bold else "Regular")
            + ".ttc"
        )
        d.text(
            (x, y),
            text,
            fill="black",
            font=ImageFont.truetype(font, size, index=0 if math else 2),
        )

    if section == 1:
        line(110, 130, "第一章   电路中的能量转换", 58, True)
        line(110, 300, "　　电阻的发热现象称为焦耳热。电流流过电阻时，电能转化")
        line(110, 372, "为热能。对于恒定电流，发热量可以由下式确定。")
        line(500, 540, "Q = I² R t", 82, math=True)
        line(110, 755, "　　在电路中可以使用电流表测量电流。下图给出了实验中")
        line(110, 827, "使用的闭合电路，开关用来控制电路的通断。")
        d.line(
            [(370, 1050), (370, 1400), (1030, 1400), (1030, 1050), (370, 1050)],
            "black",
            6,
        )
        d.rectangle((571, 1012, 835, 1088), "white", "black", 6)
        d.ellipse((940, 1135, 1120, 1315), "white", "black", 6)
        line(1002, 1182, "A", 72, math=True)
        d.rectangle((655, 1385, 743, 1415), "white")
        d.line((655, 1330, 655, 1470), "black", 6)
        d.line((743, 1360, 743, 1440), "black", 10)
        line(520, 1520, "图 1   电流测量电路", 33)
    else:
        line(110, 130, "第二章   信号的采样", 58, True)
        line(110, 300, "　　模拟信号经过采样后得到离散时间信号。如果采样频率")
        line(110, 372, "过低，信号的频谱就会发生混叠，导致信号无法正确恢复。")
        line(110, 500, "　　工程上通常先使用低通滤波器限制输入信号的带宽，再用")
        line(110, 572, "模数转换器进行采样。时钟的稳定性会影响测量的精度。")
    line(670, 1740, str(section))
    return img


if __name__ == "__main__":
    doc = pdf.open()
    for s in [2, 1, 1]:
        img = draw(s)
        page = doc.new_page(width=560, height=760)
        page.insert_image(
            page.rect,
            stream=pdf.Pixmap(pdf.csRGB, *img.size, img.tobytes(), False).tobytes(),
        )
    doc.save(sys.argv[1], garbage=4, deflate=True)
