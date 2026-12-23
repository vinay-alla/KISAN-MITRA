"""Puts the frames that scripts/record_demo.mjs recorded side by side, with a caption line, into one GIF.

    python scripts/make_gif.py FOLDER OUT.gif

Frames keep their real timing. A moment where nothing changes becomes one long frame, which keeps the file small."""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FPS = 10
COLOURS = 128
BAR = 58
GAP = 12
PAPER, INK, GREEN = (247, 245, 238), (28, 40, 33), (22, 101, 52)
FONTS = ('C:/Windows/Fonts/Nirmala.ttc', 'C:/Windows/Fonts/segoeui.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')


def font(size):
    for name in FONTS:
        if Path(name).exists():
            return ImageFont.truetype(name, size)
    return ImageFont.load_default(size)


def main(folder, out):
    folder = Path(folder)
    recording = json.loads((folder / 'recording.json').read_text(encoding='utf-8'))
    width, height = recording['size']['width'], recording['size']['height']
    by_side = {side: [f for f in recording['frames'] if f['side'] == side] for side in ('farmer', 'buyer')}
    big, small = font(20), font(14)

    def latest(items, at):
        found = None
        for item in items:
            if item['at'] > at:
                break
            found = item
        return found

    pictures, durations, last = [], [], None
    step = 1000 // FPS
    for at in range(0, recording['length'], step):
        now = (tuple((latest(by_side[side], at) or {}).get('file') for side in by_side), (latest(recording['captions'], at) or {'text': ''})['text'])
        if now == last:
            durations[-1] += step
            continue
        last = now
        page = Image.new('RGB', (2 * width + 3 * GAP, height + BAR + GAP), PAPER)
        draw = ImageDraw.Draw(page)
        draw.text((GAP, 6), now[1], font=big, fill=INK)
        for i, (side, name) in enumerate(zip(by_side, now[0])):
            x = GAP + i * (width + GAP)
            draw.text((x, 36), {'farmer': 'FARMER', 'buyer': 'BUYER'}[side], font=small, fill=GREEN)
            if name:
                with Image.open(folder / name) as shot:
                    page.paste(shot.convert('RGB').resize((width, height)), (x, BAR))
        pictures.append(page)
        durations.append(step)
    durations[-1] = max(durations[-1], 2500)

    # one set of colours for the whole film, taken from moments all through it, so that nothing flickers
    sample = pictures[::max(1, len(pictures) // 24)]
    sheet = Image.new('RGB', (sample[0].width, sample[0].height * len(sample)))
    for i, picture in enumerate(sample):
        sheet.paste(picture, (0, i * picture.height))
    palette = sheet.quantize(COLOURS)
    film = [p.quantize(palette=palette, dither=Image.Dither.NONE) for p in pictures]
    film[0].save(out, save_all=True, append_images=film[1:], duration=durations, loop=0, optimize=False, disposal=1)
    print(f'{out}: {len(film)} pictures, {sum(durations) / 1000:.0f} seconds, {Path(out).stat().st_size / 1e6:.1f} MB')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
