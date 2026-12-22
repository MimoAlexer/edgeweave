"""Show exact counter failure rates with a common 50% high probability."""
from html import escape
from math import log10


def chart(rows):
    ink, muted, teal, rust = "#102D3B", "#47616D", "#006D68", "#B34221"
    paper, rule = "#FCFBF7", "#BDCDCE"
    rates = [r["failed_32"] / r["total_32"] for r in rows]
    ratio = rates[15] / rates[8]
    title = "Each sample has a 50% chance of being high"
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1480" height="1120" viewBox="0 0 1480 1120" '
           'role="img" aria-labelledby="title desc">', f'<title id="title">{title}</title>',
           '<desc id="desc">On a faulty five-bit counter, 32 consecutive highs cause a wrap. '
           'When the input repeats with probability 50% the failure rate is one in 4.29 billion. '
           'A repeat probability of 93.75% gives a 6.76% failure rate.</desc>']

    def text(x, y, content, size, color=ink, bold=False, anchor="start"):
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{700 if bold else 400}" '
                   f'font-family="DejaVu Sans,sans-serif" text-anchor="{anchor}" '
                   f'fill="{color}">{escape(str(content))}</text>')

    def line(x1, y1, x2, y2, color, width=2):
        out.append(f'<path d="M{x1} {y1} L{x2} {y2}" stroke="{color}" stroke-width="{width}"/>')

    out.append(f'<rect width="1480" height="1120" fill="{paper}"/>')
    text(66, 52, "EDGEWEAVE / DIGITAL LOGIC EXPERIMENT", 20, teal, True)
    text(64, 120, title, 52, ink, True)
    text(66, 173, "A five-bit counter fails on 32 consecutive highs. How often the input repeats changes the odds.", 26, muted)
    line(66, 214, 1414, 214, rule)
    text(66, 267, "Chance of repeating the last level", 24, muted, True)
    text(66, 336, "Chance of failure in 32 samples", 24, muted, True)
    for index, x, color in ((8, 791, teal), (15, 1213, rust)):
        text(x, 269, f"{100*index/16:g}%", 32, color, True, "middle")
        value = f"1 in {1/rates[index]/1e9:.2f} billion" if index == 8 else f"{rates[index]:.2%}"
        text(x, 340, value, 36, color, True, "middle")
    line(66, 382, 1414, 382, rule)

    left, pitch = 286, 132
    text(66, 438, "Failure probability", 23, ink, True)
    text(1414, 438, "Log scale  /  Each row is a factor of 100", 21, muted, False, "end")
    labels = ["1", "1 in 100", "1 in 10,000", "1 in 1 million", "1 in 100 million", "1 in 10 billion"]
    for i, label in enumerate(labels):
        y = 480 + i * 72
        text(245, y+8, label, 21, muted, False, "end")
        line(left, y, left+8*pitch, y, rule, 1.6)
    for index in range(8, 17):
        x = left + (index-8)*pitch
        color = teal if index == 8 else rust if index == 15 else ink
        y = round(480 - 36 * log10(rates[index]), 2)
        text(x, 887, f"{100*index/16:g}%", 21, color, index in (8, 15), "middle")
        line(x, y+10, x, 850, color if index in (8, 15) else rule, 1.8)
        radius = 14 if index in (8, 15) else 9
        out.append(f'<circle cx="{x}" cy="{y}" r="{radius}" fill="{color}" stroke="{paper}" stroke-width="3"/>')
    text(815, 938, "Chance of repeating the last level", 24, ink, True, "middle")
    line(66, 974, 1414, 974, rule)
    text(66, 1032, f"The failure is {ratio:,.0f} times as likely in the 93.75% repeat model.", 30, ink, True)
    text(66, 1080, "Exact counts over 16 equally likely symbols per sample. Both models start with a fair first bit.", 23, muted)
    out.append("</svg>")
    return "\n".join(out) + "\n"
