"""Coordinate plot of the final steps of two verified feedback traces."""
from html import escape
from math import hypot


def chart(plane, paths):
    low, high = plane[64], plane[65]
    if low["origin"] != 65536 or high["origin"] != 1 or high["loops"] != 2:
        raise ValueError("wrong gain boundary")
    title = f'{low["origin"]:,} starts reach zero. Then only one.'
    ink, muted, teal, rust = "#102D3B", "#47616D", "#006D68", "#B34221"
    paper, guide, axis = "#FCFBF7", "#CDDBDB", "#829DA4"
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="1240" '
           'viewBox="0 0 1500 1240" role="img" aria-labelledby="title description">',
           f'<title id="title">{title}</title>',
           '<desc id="description">A pair of signed byte registers rotates by a quarter turn '
           'and shrinks each clock. When gain increases from 64 to 65 over 128, a path '
           'to the origin becomes a square loop through the coordinates plus or minus one.</desc>']

    def text(x, y, value, size, color=ink, bold=False, anchor="start"):
        svg.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" '
                   f'text-anchor="{anchor}" font-weight="{700 if bold else 400}" '
                   f'font-family="DejaVu Sans,sans-serif">{escape(str(value))}</text>')

    def line(x1, y1, x2, y2, color, width):
        svg.append(f'<path d="M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}" '
                   f'fill="none" stroke="{color}" stroke-width="{width}"/>')

    def dot(x, y, color, r=10, fill=None):
        svg.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" stroke="{color}" '
                   f'stroke-width="4" fill="{fill or color}"/>')

    def arrow(a, b, color, width):
        dx, dy = b[0]-a[0], b[1]-a[1]
        size = hypot(dx, dy)
        dx, dy = dx/size, dy/size
        tip_x, tip_y = b[0]-15*dx, b[1]-15*dy
        u, v = tip_x-18*dx, tip_y-18*dy
        line(a[0], a[1], u+2*dx, v+2*dy, color, width)
        svg.append(f'<path d="M{tip_x:.1f},{tip_y:.1f} L{u+10*dy:.1f},{v-10*dx:.1f} '
                   f'L{u-10*dy:.1f},{v+10*dx:.1f} Z" fill="{color}"/>')

    svg.append(f'<rect width="1500" height="1240" fill="{paper}"/>')
    text(66, 57, "EDGEWEAVE / DIGITAL LOGIC EXPERIMENT", 22, teal, True)
    text(62, 137, title, 59, ink, True)
    text(66, 196, "Each tick rotates the point 90°, scales it and rounds to the nearest integer, breaking ties to even.", 26, muted)
    text(66, 238, "Both traces start at (−128, 64). The plots begin after five ticks, at the hollow dots.", 26, muted)
    for i, (gain, color) in enumerate(((64, teal), (65, rust))):
        cx, cy, unit = 404 + 700*i, 563, 67

        def point(x, y):
            return cx + x*unit, cy - y*unit

        text(cx, 314, f"Gain {gain}/128", 37, color, True, "middle")
        for n in range(-4, 5):
            shade, width = (axis, 2.5) if n == 0 else (guide, 1.5)
            line(*point(n, -5), *point(n, 3), shade, width)
            text(point(n, 0)[0], 940, str(n).replace("-", "−"), 22, muted, False, "middle")
        for n in range(-5, 4):
            shade, width = (axis, 2.5) if n == 0 else (guide, 1.5)
            line(*point(-4, n), *point(4, n), shade, width)
            text(cx-292, point(0, n)[1]+8, str(n).replace("-", "−"), 22, muted, False, "end")
        text(cx+299, cy+8, "x", 24, muted, True, "middle")
        text(cx-301, 341, "y", 24, muted, True, "middle")

        path = paths[gain]
        for j in range(5, 8):
            arrow(point(*path[j]), point(*path[j+1]), ink, 5)
        dot(*point(*path[5]), ink, 11, paper)
        for p in path[6:8]:
            dot(*point(*p), ink, 8)
        if gain == 65:
            if path[8] != path[12] or len(set(path[8:12])) != 4:
                raise ValueError("missing four-state loop")
            for j in range(8, 12):
                arrow(point(*path[j]), point(*path[j+1]), color, 8)
                dot(*point(*path[j]), color)
            label = "Four corners repeat every four ticks"
        else:
            if set(path[8:]) != {(0, 0)}:
                raise ValueError("expected a fixed point")
            dot(*point(0, 0), color, 14)
            label = "The point stops at zero on tick 8"
        text(cx, 1001, label, 28, color, True, "middle")
    line(66, 1040, 1434, 1040, guide, 2)
    text(66, 1098, f'At 65/128, {high["off_axes"]:,} starts reach the square. Another {high["axes"]:,} circle the axes.', 31, ink, True)
    text(66, 1146, "Only the origin stays at zero. The change comes from rounding 64/128 to 0 and 65/128 to 1.", 26, muted)
    text(66, 1200, "Two signed 8-bit registers  /  Every starting pair checked at each of 128 gains  /  examples/spiral.ew", 21, muted)
    return "\n".join(svg + ["</svg>", ""])
