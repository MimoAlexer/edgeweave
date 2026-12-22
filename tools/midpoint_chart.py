"""Signed error maps for every pair of eight-bit inputs."""
from html import escape


def chart(summary, joint):
    wrapped, split = summary[:2]
    difference = int(wrapped["mean_absolute_error"] / split["mean_absolute_error"])
    if (wrapped["wrong"], split["wrong"]) != (16384, 16384):
        raise ValueError("unexpected map size")
    above = sum(r["pairs"] for r in joint if r["wrapped_error"] > 0)
    below = sum(r["pairs"] for r in joint if r["wrapped_error"] < 0)
    both = sum(r["pairs"] for r in joint if r["wrapped_error"] and r["split_error"])
    if (above, below, both) != (8256, 8128, 4096):
        raise ValueError("unexpected overflow regions")
    ink, muted, teal, rust, paper = "#102D3B", "#47616D", "#006D68", "#B34221", "#FCFBF7"
    empty = "#E3EBEC"
    title = "Each shortcut misses 25% of the pairs"
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1480" height="1150" viewBox="0 0 1480 1150" '
           'role="img" aria-labelledby="title desc">', f'<title id="title">{title}</title>',
           '<desc id="desc">Out of 65,536 signed byte pairs, each shortcut fails on 16,384. '
           'Halving an overflowing sum misses by 128. Halving the two operands first misses by one when both are odd.</desc>',
           f'<defs><pattern id="odd" width="4" height="4" patternUnits="userSpaceOnUse">'
           f'<rect width="4" height="4" fill="{empty}"/><rect x="2" y="0" width="2" height="2" fill="{rust}"/></pattern></defs>']

    def rect(x, y, w, h, color):
        out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{color}"/>')

    def text(x, y, content, size, color=ink, bold=False, anchor="start", vertical=False):
        turn = f' transform="rotate(-90 {x} {y})"' if vertical else ""
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{700 if bold else 400}" '
                   f'font-family="DejaVu Sans,sans-serif" text-anchor="{anchor}" '
                   f'fill="{color}"{turn}>{escape(str(content))}</text>')

    rect(0, 0, 1480, 1150, paper)
    text(66, 51, "EDGEWEAVE / DIGITAL LOGIC EXPERIMENT", 20, teal, True)
    text(64, 120, title, 55, ink, True)
    text(66, 174, "All 65,536 signed eight-bit input pairs. The exact average rounds down. Each square is one pair.", 26, muted)
    for x, label, note in ((148, "Add, then halve", "The sum overflows"),
                           (852, "Halve, then add", "Both inputs are odd")):
        text(x+256, 241, label, 34, ink, True, "middle")
        text(x+256, 283, note, 25, muted, False, "middle")
        for tick in (-128, -64, 0, 64, 127):
            text(x+2*(tick+128)+1, 866, str(tick).replace("-", "−"), 20, muted, False, "middle")
            text(x-15, 320+2*(127-tick)+8, str(tick).replace("-", "−"), 20, muted, False, "end")
        text(x+256, 904, "Left input", 22, muted, False, "middle")
        text(x-92, 576, "Right input", 22, muted, False, "middle", True)
    out.append('<g shape-rendering="crispEdges">')
    rect(148, 320, 512, 512, empty)
    # x+y < -128 wraps up by 256, while x+y > 127 wraps down.
    # Each staircase is one path to avoid seams at fractional export scales.
    high = "M148 832h256" + "v-2h-2" * 128 + "z"
    low = "M660 320h-254" + "v2h2" * 127 + "z"
    out.append(f'<path d="{high}" fill="{teal}"/><path d="{low}" fill="{rust}"/>')
    rect(852, 320, 512, 512, "url(#odd)")
    out.append("</g>")
    for x, label, color in ((148, "128 too high", teal), (430, "128 too low", rust),
                            (852, "1 too low", rust), (1134, "Correct", empty)):
        rect(x, 942, 24, 24, color)
        text(x+38, 963, label, 22, ink, True)
    rect(66, 1005, 1348, 2, "#BECFCF")
    text(66, 1061, f"The first shortcut has {difference} times the mean absolute error.", 32, ink, True)
    text(66, 1108, f"Both fail together on {both:,} pairs. Errors are 128 units on the left and one unit on the right.", 25, muted)
    out.append("</svg>")
    return "\n".join(out) + "\n"
