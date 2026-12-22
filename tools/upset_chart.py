"""Normalize trial counts by the number of phase and bit combinations."""
from html import escape


def chart(data):
    rows = {(r["design"], r["weight"]): r for r in data}
    ink, muted, teal, rust = "#102D3B", "#47616D", "#006D68", "#B34221"
    paper, guide, foreign = "#FCFBF7", "#CCD9D9", "#687890"
    title = "Back in the loop, still out of step"
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="1300" '
           'viewBox="0 0 1500 1300" role="img" aria-labelledby="title description">',
           f'<title id="title">{title}</title>',
           '<desc id="description">Six counters cycle through 16 phases. A single upset in a '
           'seven-bit Hamming counter is always repaired. Two simultaneous flips cause a '
           'persistent phase error in all 336 cases. Regenerating parity alone preserves the '
           'correct phase in 48 of these 336 cases.</desc>']

    def text(x, y, value, size, color=ink, bold=False, anchor="start"):
        svg.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" '
                   f'text-anchor="{anchor}" font-weight="{700 if bold else 400}" '
                   f'font-family="DejaVu Sans,sans-serif">{escape(str(value))}</text>')

    def box(x, y, w, h, color):
        svg.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{color}"/>')

    box(0, 0, 1500, 1300, paper)
    text(66, 52, "EDGEWEAVE / DIGITAL LOGIC EXPERIMENT", 22, teal, True)
    text(62, 139, title, 67, ink, True)
    text(66, 195, "Every counter has 16 phases. Flip stored bits once, then keep the clock running.", 30, muted)
    text(66, 242, "Does the disturbed counter ever match the undisturbed one on the same tick?", 30, muted)
    for x, label, color in ((66, "Exact recovery", teal), (418, "Permanent phase shift", rust),
                            (915, "Different cycle", foreign)):
        box(x, 286, 33, 27, color)
        text(x+47, 309, label, 26, color, True)

    labels = {"binary": "Binary count", "ring": "One-hot ring",
              "restart": "Ring with restart", "priority": "Ring with priority",
              "parity": "Regenerate parity", "correct": "Correct one error"}

    def heading(y, label):
        text(66, y, label, 30, ink, True)
        text(531, y, "0%", 22, muted, False, "middle")
        text(865, y, "50%", 22, muted, False, "middle")
        text(1199, y, "100%", 22, muted, False, "middle")
        text(1432, y, "Exact / trials", 24, muted, True, "end")
        box(66, y+18, 1368, 2, guide)

    def bar(y, name, weight):
        r = rows[name, weight]
        text(66, y+9, labels[name], 28, ink, name == "correct")
        text(477, y+9, f'{r["width"]} bits', 23, muted, False, "end")
        x = 531
        for key, color in (("exact", teal), ("shifted", rust), ("different", foreign)):
            n = r[key]
            if n:
                size = 668*n/r["trials"]
                box(x, y-21, size, 42, color)
                if size > 107:
                    text(x + size/2, y+8, f'{n/r["trials"]:.1%}', 23, "#FFFFFF", True, "middle")
                x += size
        if abs(x - 1199) > 0.01:
            raise ValueError("incomplete trial partition")
        text(1432, y+9, f'{r["exact"]} / {r["trials"]}', 27, ink, True, "end")

    heading(385, "One flipped bit")
    for i, name in enumerate(labels):
        bar(449 + 69*i, name, 1)
    heading(892, "Two simultaneous flips")
    for i, name in enumerate(("parity", "correct")):
        bar(956 + 69*i, name, 2)
    box(66, 1082, 1368, 2, guide)
    text(66, 1138, "The seven-bit designs have the same 16-state cycle. Only the decoder table changes.", 27, ink, True)
    text(66, 1184, "A decoder that fixes every single flip follows the wrong phase after every double flip.", 27, muted)
    text(66, 1246, "All phases and bit choices counted equally within each bar  /  Zero delay  /  No further errors", 22, muted)
    return "\n".join(svg + ["</svg>", ""])
