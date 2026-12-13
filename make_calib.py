"""Generate an asymmetric stereo calibration pattern (1728x960, one 864x960 per eye)."""
import sys

from PIL import Image, ImageDraw, ImageFont

W, H = 864, 960
FONT = "C:/Windows/Fonts/arialbd.ttf"


def font(size):
    return ImageFont.truetype(FONT, size)


def eye_img(tag, accent):
    img = Image.new("RGB", (W, H), (32, 32, 32))
    d = ImageDraw.Draw(img)
    # top / bottom bars
    d.rectangle([0, 0, W - 1, 118], fill=(240, 240, 240))
    d.rectangle([0, H - 118, W - 1, H - 1], fill=(240, 240, 240))
    d.text((W // 2, 60), "TOP", font=font(92), fill=(0, 0, 0), anchor="mm")
    d.text((W // 2, H - 60), "BOTTOM", font=font(72), fill=(0, 0, 0), anchor="mm")
    # corner squares: TL red, TR green, BL blue, BR yellow
    d.rectangle([24, 150, 244, 370], fill=(220, 30, 30))
    d.rectangle([W - 244, 150, W - 24, 370], fill=(30, 190, 60))
    d.rectangle([24, H - 370, 244, H - 150], fill=(40, 80, 230))
    d.rectangle([W - 244, H - 370, W - 24, H - 150], fill=(235, 210, 30))
    for x, y in ((134, 260), (W - 134, 260), (134, H - 260), (W - 134, H - 260)):
        d.text((x, y), tag, font=font(110), fill=(255, 255, 255), anchor="mm")
    # side labels
    d.text((20, H // 2), "LEFT", font=font(56), fill=(200, 200, 200), anchor="lm")
    d.text((W - 20, H // 2), "RIGHT", font=font(56), fill=(200, 200, 200), anchor="rm")
    # big centre tag + accent ring
    d.ellipse([W // 2 - 150, H // 2 - 150, W // 2 + 150, H // 2 + 150], outline=accent, width=14)
    d.text((W // 2, H // 2), tag, font=font(220), fill=(255, 255, 255), anchor="mm")
    d.text((W // 2, H // 2 + 210), f"{tag} EYE", font=font(56), fill=accent, anchor="mm")
    return img


def main(path):
    out = Image.new("RGB", (W * 2, H), (0, 0, 0))
    out.paste(eye_img("L", (0, 240, 255)), (0, 0))
    out.paste(eye_img("R", (255, 160, 30)), (W, 0))
    out.save(path)
    print(path, out.size)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "out/calib.png")
