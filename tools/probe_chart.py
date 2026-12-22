"""A second output probe can shorten the smallest adder test suite."""
from html import escape


def chart(results):
    data = [results[256 | (1 << bit)] for bit in range(8)]
    if data[4][0] != data[7][0] or data[4][1] != 9 or data[7][1] != 15:
        raise ValueError("probe comparison has changed")
    ink, muted, teal, red = "#112D38", "#465F6C", "#006A69", "#B04223"
    bg, grid = "#FCFBF7", "#C4D5D7"
    page = ['<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="1056" viewBox="0 0 1440 1056" role="img" aria-labelledby="title desc">',
            '<title id="title">Moving a probe saves six additions</title>',
            '<desc id="desc">In an eight-bit adder, one probe observes carry and the other moves along the sum bits. '
            'The minimum suite falls from 15 to 9 tests when moving from bit 7 to bit 4. '
            'Each pair can detect 109 faults, including 97 shared faults and 12 unique to each.</desc>']

    def text(x, y, message, size, color=ink, bold=False, anchor="start"):
        page.append(f'<text x="{x}" y="{y}" font-size="{size}" font-family="DejaVu Sans,sans-serif" '
                    f'text-anchor="{anchor}" font-weight="{700 if bold else 400}" fill="{color}">{escape(str(message))}</text>')

    def rect(x, y, width, height, color, radius=0):
        page.append(f'<rect x="{x}" y="{y}" width="{width}" height="{height}" fill="{color}" rx="{radius}"/>')

    def line(x1, y1, x2, y2, color, width):
        page.append(f'<path d="M{x1} {y1} L{x2} {y2}" stroke="{color}" stroke-width="{width}" fill="none"/>')

    rect(0, 0, 1440, 1056, bg)
    text(65, 55, "EDGEWEAVE    /    DIGITAL LOGIC EXPERIMENT", 19, teal, True)
    text(65, 125, "Moving one probe saves six tests", 55, ink, True)
    text(65, 175, "Keep one probe on the carry. Move the other across the eight sum bits of a ripple adder.", 25, muted)
    text(65, 241, "Minimum additions needed to expose every detectable fault", 26, ink, True)
    x = [165 + j*160 for j in range(8)]

    def y(value):
        return 644 - (value - 8)*41

    for level in (8, 10, 12, 14, 16):
        line(118, y(level), 1368, y(level), grid, 2)
        text(98, y(level)+7, level, 20, muted, False, "end")
    for j in (4, 7):
        line(x[j], y(data[j][1]), x[j], 654, teal if j == 4 else red, 3)
    coords = " ".join(f"{x[j]},{y(row[1])}" for j, row in enumerate(data))
    page.append(f'<polyline points="{coords}" stroke="#6D8C96" stroke-width="5" fill="none" stroke-linejoin="round"/>')
    for j, (_, total) in enumerate(data):
        color = teal if j == 4 else (red if j == 7 else ink)
        r = 15 if j in (4, 7) else 10
        page.append(f'<circle cx="{x[j]}" cy="{y(total)}" r="{r}" stroke="{bg}" stroke-width="4" fill="{color}"/>')
        text(x[j], y(total)-26, total, 31, color, True, "middle")
        text(x[j], 688, f"Bit {j}", 24, color, j in (4, 7), "middle")
    for left, start, color in [(118, 0, "#E6EEEF"), (751, 4, "#D7EDE7")]:
        count = data[start][0]
        if any(detected != count for detected, _ in data[start:start+4]):
            raise ValueError("probe count group no longer uniform")
        rect(left, 711, 617, 50, color, 5)
        text(left + 308, 744, f"{count} faults detectable at each position", 21, ink, True, "middle")

    text(65, 827, "The two arrangements share 97 of their 109 detectable faults", 27, ink, True)
    text(65, 875, "12 only with bit 4", 22, teal, True)
    text(720, 875, "97 shared faults", 22, ink, True, "middle")
    text(1375, 875, "12 only with bit 7", 22, red, True, "end")
    unit = 1300 / 121
    rect(65, 891, 12*unit, 23, teal, 3)
    rect(70+12*unit, 891, 97*unit, 23, ink, 3)
    rect(1375-12*unit, 891, 12*unit, 23, red, 3)
    text(65, 965, "Both arrangements expose 109 of 188 single stuck-at faults. Moving from bit 7 to bit 4 cuts the suite by 40%.", 22, ink)
    text(65, 1009, "Each test adds two eight-bit numbers. All 65,536 binary input pairs and 511 nonempty output selections were checked.", 20, muted)
    return "\n".join(page + ["</svg>", ""])
