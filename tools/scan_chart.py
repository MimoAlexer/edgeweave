"""Plot settled event traces and annotate the intervals where values disagree."""
from html import escape


def chart(rows, traces):
    title = "Same output, wrong address"
    ink, muted, teal, rust = "#102D3B", "#47616D", "#006D68", "#B34221"
    paper, guide, shade = "#FCFBF7", "#CDDBDB", "#F9E3D8"
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="1350" '
           'viewBox="0 0 1500 1350" role="img" aria-labelledby="title description">',
           f'<title id="title">{title}</title>',
           '<desc id="description">An address error shifts a four-cell RAM scan by two '
           'positions forever without changing its sampled output. A flipped bit in cell 2 '
           'changes the read value at 10 ns and the registered output at 12 ns.</desc>']

    def text(x, y, value, size, color=ink, bold=False, anchor="start"):
        svg.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" '
                   f'text-anchor="{anchor}" font-weight="{700 if bold else 400}" '
                   f'font-family="DejaVu Sans,sans-serif">{escape(str(value))}</text>')

    def box(x, y, w, h, color):
        svg.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{color}"/>')

    def time(t):
        return 326+40*t

    def segments(trace, column):
        edges = []
        for row in trace:
            if not edges or row[column] != edges[-1][1]:
                edges.append((row[0], row[column]))
        for i, (t, value) in enumerate(edges):
            end = edges[i+1][0] if i+1 < len(edges) else 27
            yield t, end, value

    def level(trace, t, bit):
        return next(row[bit] for row in reversed(trace) if row[0] <= t)

    def grid(top, bottom):
        for t in [0, 5, 7, 10, 12, 15, 17, 20, 22, 25, 27]:
            box(time(t)-0.7, top, 1.4, bottom-top, guide)
            text(time(t), bottom+32, t, 22, muted, False, "middle")
        text(65, bottom+32, "Time in ns", 22, muted)

    def wave(trace, column, y, name, color):
        text(66, y-6, name, 24, color, True)
        points = []
        for start, end, value in segments(trace, column):
            pos = y - value*34
            points.extend((f"{time(start)},{pos}", f"{time(end)},{pos}"))
        svg.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="{color}" '
                   'stroke-width="6" stroke-linejoin="miter"/>')

    def address(trace, y, name, color):
        text(66, y+9, name, 24, color, True)
        for start, end, value in segments(trace, 1):
            x0, x1 = time(start), time(end)
            if x0 == x1:
                continue
            svg.append(f'<path d="M{x0},{y} l10,-21 H{x1-10} l10,21 l-10,21 H{x0+10} Z" '
                       f'stroke="{color}" stroke-width="3" fill="{paper}"/>')
            text((x0+x1)/2, y+9, value, 25, color, True, "middle")

    clean, shifted, changed = traces
    box(0, 0, 1500, 1350, paper)
    text(66, 55, "EDGEWEAVE / DIGITAL LOGIC EXPERIMENT", 22, teal, True)
    text(62, 141, title, 73, ink, True)
    text(66, 200, "A scanner steps through four RAM cells storing 0, 1, 0, 1. It samples each cell two ns later.", 27, muted)
    text(66, 281, "Flip the upper address bit", 33, ink, True)
    text(66, 327, "The scanner stays two cells ahead. Both outputs keep alternating in sync.", 26, muted)
    grid(366, 637)
    address(clean, 397, "Address", teal)
    address(shifted, 461, "With error", rust)
    wave(clean, 3, 551, "Output", teal)
    wave(shifted, 3, 619, "With error", rust)
    box(66, 705, 1368, 2, guide)
    text(66, 765, "Flip the stored bit in cell 2", 33, ink, True)
    text(66, 811, "Now the RAM read differs at 10 ns and the sampled output at 12 ns. Shading marks the gaps.", 26, muted)
    for bit, top in ((2, 853), (3, 991)):
        for t in range(27):
            if level(clean, t, bit) != level(changed, t, bit):
                box(time(t), top, 40, 123, shade)
    grid(846, 1123)
    wave(clean, 2, 898, "RAM read", teal)
    wave(changed, 2, 962, "With error", rust)
    wave(clean, 3, 1036, "Output", teal)
    wave(changed, 3, 1100, "With error", rust)
    box(66, 1190, 1368, 2, guide)
    hidden = sum(r["first_echo_ns"] is None for r in rows)
    text(66, 1246, f"Of {len(rows)} possible changes, {hidden} stay invisible at the sampled output forever.", 31, ink, True)
    text(66, 1300, "Every phase and every other seven-bit state checked  /  Cell 0 refreshed on each rise  /  examples/scan4.ew",
         21, muted)
    return "\n".join(svg + ["</svg>", ""])
