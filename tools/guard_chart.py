"""Which ordered pairs trigger an alarm, and which also corrupt the phase?"""
from html import escape


def chart(rows, bits):
    ink, muted, teal, rust = "#102D3B", "#47616D", "#006D68", "#B34221"
    paper, guide = "#FCFBF7", "#DCE5E4"
    alarm, wrong = (sum(r[k] for r in rows) for k in ("alarm", "phase"))
    title = f"{alarm:,} alarms. {wrong:,} wrong counts."
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="1240" '
           'viewBox="0 0 1500 1240" role="img" aria-labelledby="title description">',
           f'<title id="title">{title}</title>',
           '<desc id="description">A matrix compares all ordered pairs of different storage '
           'bits in an extended Hamming counter. Two overlapping errors raise an alarm. '
           'When either affects the extra parity bit, the count remains correct.</desc>']

    def text(x, y, value, size, color=ink, bold=False, anchor="start"):
        svg.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" '
                   f'text-anchor="{anchor}" font-weight="{700 if bold else 400}" '
                   f'font-family="DejaVu Sans,sans-serif">{escape(str(value))}</text>')

    def box(x, y, w, h, color):
        svg.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{color}"/>')

    box(0, 0, 1500, 1240, paper)
    text(66, 54, "EDGEWEAVE / DIGITAL LOGIC EXPERIMENT", 22, teal, True)
    text(62, 141, title, 68, ink, True)
    text(66, 201, "A counter starts with one bad bit. A second flips before the first correction at 5 ns.", 29, muted)
    text(66, 246, "Every colored square raised an alarm in all 80 trials. The color shows whether the count survived.", 26, muted)
    text(65, 325, "First bit", 25, muted, True)
    text(485, 325, "Second bit", 25, muted, True, "middle")
    x0, y0, size = 171, 397, 80
    for i, name in enumerate(bits):
        text(x0+size*i+38, y0-25, name, 24, ink, True, "middle")
        text(135, y0+size*i+47, name, 24, ink, True, "end")
    for i, first in enumerate(bits):
        for j, second in enumerate(bits):
            x, y = x0+size*j, y0+size*i
            if i == j:
                box(x, y, 75, 75, guide)
                text(x+37, y+46, "–", 26, muted, False, "middle")
                continue
            group = [r for r in rows if r["initial_bit"] == first and
                     r["second_bit"] == second and r["offset_ns"] < 5]
            fired = sum(r["alarm"] for r in group)
            lost = sum(r["phase"] for r in group)
            if fired != 80 or lost not in (0, 80):
                raise ValueError("alarm matrix changed")
            color = rust if lost else teal
            box(x, y, 75, 75, color)
            # Mark with a diagonal for the correct-count cases, too, so
            # readers can distinguish the groups in monochrome.
            if not lost:
                svg.append(f'<path d="M{x+18},{y+39} l13,13 l26,-30" fill="none" '
                           'stroke="#FFFFFF" stroke-width="6"/>')
    box(887, 375, 47, 47, rust)
    text(956, 409, "Wrong count", 33, rust, True)
    text(887, 474, f"{wrong:,} schedules", 35, ink, True)
    text(887, 525, "Both errors hit the seven-bit", 26, muted)
    text(887, 564, "code. The decoder chooses", 26, muted)
    text(887, 603, "a different phase.", 26, muted)
    box(887, 672, 47, 47, teal)
    svg.append('<path d="M898,696 l8,8 l17,-19" fill="none" stroke="#FFFFFF" stroke-width="4"/>')
    text(956, 706, "Correct count", 33, teal, True)
    text(887, 771, f"{alarm-wrong:,} schedules", 35, ink, True)
    text(887, 822, "One error hits ext, the extra", 26, muted)
    text(887, 861, "parity bit. The decoder can", 26, muted)
    text(887, 900, "still correct the other bit.", 26, muted)
    text(887, 995, "Gray cells omit same-bit pairs.", 24, muted)
    box(66, 1076, 1368, 2, guide)
    after = [r for r in rows if r["offset_ns"] >= 5]
    if any(r[k] for r in after for k in ("alarm", "phase")):
        raise ValueError("unexpected alarm after the correction edge")
    text(66, 1135, "Move the second flip to 5–9 ns. All 4,480 counts stay correct and no alarm fires.", 29, ink, True)
    text(66, 1190, "16 starting counts × 5 times per pair in each window  /  10 ns period  /  Zero delay  /  examples/guard8.ew",
         22, muted)
    return "\n".join(svg + ["</svg>", ""])
