"""Render a diverging bar chart of gate transition counts."""
from html import escape


def chart(stats):
    changes = [r["isolated_total"]/r["plain_total"]-1 for r in stats]
    title = f"50% idle. {changes[0]:.0%} more toggles or {abs(changes[-1]):.0%} fewer."
    ink, muted, teal, rust = "#102D3B", "#47616D", "#006D68", "#B34221"
    paper, guide = "#FCFBF7", "#CAD9DB"
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1520" height="1140" '
           'viewBox="0 0 1520 1140" role="img" aria-labelledby="title description">',
           f'<title id="title">{title}</title>',
           '<desc id="description">Moving the output mask to the inputs of an 8-bit multiplier. '
           'Compared with masking the output, gate transitions rise by 48 percent with alternating '
           'idle samples but fall by 50 percent with 128 consecutive idle samples.</desc>']

    def text(x, y, value, size, color=ink, bold=False, anchor="start"):
        svg.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
                   f'text-anchor="{anchor}" font-weight="{700 if bold else 400}" '
                   f'font-family="DejaVu Sans,sans-serif">{escape(str(value))}</text>')

    def box(x, y, width, height, color):
        svg.append(f'<rect x="{x:.3f}" y="{y}" width="{width:.3f}" height="{height}" fill="{color}"/>')

    box(0, 0, 1520, 1140, paper)
    text(66, 52, "EDGEWEAVE / DIGITAL LOGIC EXPERIMENT", 21, teal, True)
    text(64, 123, title, 56, ink, True)
    text(66, 179, "Move 16 masking gates from a multiplier’s output to its inputs. Both circuits have 385 gates.", 28, muted)
    text(66, 260, "Sample pattern", 25, ink, True)
    text(761, 260, "Change in gate transitions", 26, ink, True, "middle")
    text(1454, 260, "Offsets with fewer", 24, ink, True, "end")
    for x, s in ((391, "−50%"), (576, "−25%"), (761, "0"), (946, "+25%"), (1131, "+50%")):
        text(x, 311, s, 22, muted, False, "middle")
        box(x-1, 329, 2, 584, muted if x == 761 else guide)
    for i, (r, delta) in enumerate(zip(stats, changes)):
        y = 364 + i*73
        color = rust if delta > 0 else teal
        length = r["length"]
        text(66, y+10, f"{length} on, {length} off", 27, ink, True)
        end = 761 + 740*delta
        box(min(761, end), y-20, abs(740*delta), 40, color)
        label = f"{delta:+.2%}".replace("-", "−")
        if abs(delta) > 0.18:
            text(end+(13 if delta < 0 else -13), y+9, label, 24, "#FFFFFF", True,
                 "start" if delta < 0 else "end")
        else:
            text(781, y+9, label, 24, color, True)
        text(1454, y+10, f"{r['fewer']} of {r['phases']}", 27, ink, True, "end")
    box(66, 947, 1388, 2, guide)
    text(66, 1003, "At two on and two off, the average hides three losing offsets out of four.", 31, ink, True)
    text(66, 1060, "Each run cycles through 0 to 255 at a fixed gain of 85. Bars compare totals over all starting offsets.", 25, muted)
    text(66, 1101, "The simulator counts settled gate-output changes. Actual energy use depends on the hardware.", 24, muted)
    svg.append("</svg>")
    return "\n".join(svg) + "\n"
