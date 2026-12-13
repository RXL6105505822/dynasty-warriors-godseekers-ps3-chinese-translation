# -*- coding: utf-8 -*-
"""Paint the v5 atlas: render glyphs for all font_plan assignments into LINKDATA entry #7 alpha channel."""
import os, sys, json, struct
from PIL import Image, ImageDraw, ImageFont

PROJ = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans"
sys.path.insert(0, os.path.join(PROJ, "tools"))
import font_build as fb

PLAN = os.path.join(PROJ, "data", "font", "research", "font_plan.json")
OUTDIR = os.path.join(PROJ, "data", "font", "research")
DEFAULT_FONT = r"C:\Windows\Fonts\NotoSansSC-VF.ttf"


def render_glyph(ch, font, size, cell):
    img = Image.new("L", (cell * 2, cell * 2), 0)
    dr = ImageDraw.Draw(img)
    dr.text((cell // 2, cell // 2), ch, fill=255, font=font, anchor="mm")
    bbox = img.getbbox()
    if bbox is None:
        return None
    glyph = img.crop(bbox)
    out = Image.new("L", (cell, cell), 0)
    gx = max(0, (cell - glyph.width) // 2)
    gy = max(0, (cell - glyph.height) // 2)
    out.paste(glyph, (gx, gy))
    return out


def main():
    font_path = DEFAULT_FONT
    size = 29
    if "--font" in sys.argv:
        font_path = sys.argv[sys.argv.index("--font") + 1]
    if "--size" in sys.argv:
        size = int(sys.argv[sys.argv.index("--size") + 1])
    plan = json.load(open(PLAN, encoding="utf-8"))
    assigns = plan["assignments"]
    print("assignments:", len(assigns), "font:", font_path, "size:", size)
    font = ImageFont.truetype(font_path, size)

    d, data_off, w, h = fb.load_atlas_bytes()
    blob = d[data_off:data_off + w * h]
    im = fb.decode_atlas(blob, w, h)
    blank = []
    for a in assigns:
        ch = a["new_char"]
        u, v, rw, rh = [int(round(x)) for x in a["rect"]]
        g = render_glyph(ch, font, size, 32)
        if g is None:
            blank.append(ch)
            continue
        g = g.resize((rw, rh), Image.LANCZOS)
        blob = fb.write_alpha_region(blob, w, h, u, v, rw, rh, g)
    print("blank glyphs:", len(blank), "".join(blank[:80]))
    im2 = fb.decode_atlas(blob, w, h)
    # montage of assigned slots
    cols = 16
    cell = 40
    rows = (len(assigns) + cols - 1) // cols
    sheet = Image.new("RGBA", (cols * cell, rows * cell), (0, 0, 0, 255))
    for i, a in enumerate(assigns):
        u, v, rw, rh = [int(round(x)) for x in a["rect"]]
        crop = im2.crop((u, v, u + rw, v + rh)).resize((cell - 4, cell - 4), Image.NEAREST)
        x = (i % cols) * cell + 2
        y = (i // cols) * cell + 2
        sheet.paste(crop, (x, y))
    p = os.path.join(OUTDIR, "atlas_v5_montage.png")
    sheet.save(p)
    print("montage saved", p, sheet.size)

    payload = bytes(d[:data_off]) + blob + bytes(d[data_off + w * h:])
    out = os.path.join(OUTDIR, "atlas_v5.bin")
    open(out, "wb").write(payload)
    print("saved", out, os.path.getsize(out))
    json.dump({"font": font_path, "size": size, "blank": blank},
              open(os.path.join(OUTDIR, "atlas_v5_meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
