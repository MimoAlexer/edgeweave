"""Aligned sample rasters with all snapshots from the clock study."""
from html import escape


def chart(data):
    bg, ink, muted = "#FCFBF7", "#102D3B", "#47616D"
    teal, red, empty = "#006D68", "#B34221", "#DCE6E6"
    page = ['<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="1120" viewBox="0 0 1440 1120" role="img" aria-labelledby="title desc">',
            '<title id="title">Both clocks sampled high 48 times</title>',
            '<desc id="desc">A 4 ns pulse repeats every 48 ns. With a 48 ns sample period only two of 24 starting offsets '
            'ever see a pulse. With a 50 ns sample period every offset sees two pulses in 24 samples.</desc>']

    def text(x, y, message, size, color=ink, bold=False, anchor="start", rotate=False):
        turn = f' transform="rotate(-90 {x} {y})"' if rotate else ""
        page.append(f'<text x="{x}" y="{y}" font-size="{size}" font-family="DejaVu Sans,sans-serif" '
                    f'text-anchor="{anchor}" font-weight="{700 if bold else 400}" fill="{color}"{turn}>{escape(str(message))}</text>')

    def rect(x, y, w, h, color, r=0):
        page.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{color}"/>')

    rect(0, 0, 1440, 1120, bg)
    text(66, 52, "EDGEWEAVE    /    DIGITAL LOGIC EXPERIMENT", 19, teal, True)
    text(66, 123, "Both clocks sampled high 48 times", 54, ink, True)
    text(66, 172, "A 4 ns pulse repeats every 48 ns. Each row starts at a different time and records 24 samples.", 25, muted)
    for period, start, color in [(48, 143, red), (50, 824, teal)]:
        counts = [data[period, first].count("1") for first in range(2, 49, 2)]
        if sum(counts) != 48 or counts.count(0) != (22 if period == 48 else 0):
            raise ValueError("phase counts changed")
        center = start + 263
        text(center, 245, f"Sample every {period} ns", 32, ink, True, "middle")
        note = "22 of 24 starts miss every pulse" if period == 48 else "All 24 starts catch two pulses"
        text(center, 285, note, 25, color, True, "middle")
        text(start-64, 583, "First sample (ns)", 21, muted, False, "middle", True)
        for i, first in enumerate(range(2, 49, 2)):
            y = 318 + i*22
            if first == 2 or first % 8 == 0:
                text(start-16, y+17, first, 18, muted, False, "end")
            for j, level in enumerate(data[period, first]):
                rect(start+j*22, y, 20, 20, color if level == "1" else empty, 2)
        for sample in (1, 4, 8, 12, 16, 20, 24):
            text(start+(sample-1)*22+10, 875, sample, 18, muted, False, "middle")
        text(center, 911, "Sample number", 20, muted, False, "middle")
        rect(start+103, 938, 19, 19, color, 2)
        text(start+135, 955, "High", 21, ink, True)
        rect(start+296, 938, 19, 19, empty, 2)
        text(start+328, 955, "Low", 21, ink, True)
    rect(66, 987, 1308, 2, "#B2C9CC")
    text(66, 1039, "At 48 ns each sample lands at the same point in the cycle. At 50 ns it moves 2 ns each time.", 23, ink, True)
    text(66, 1084, "Each grid contains 576 samples. Pulse edges occur on odd nanoseconds and samples on even ones.", 21, muted)
    return "\n".join(page + ["</svg>", ""])
