"""A moving sampling window across a shortest passing input stream."""
from html import escape


def chart(rows):
    row = next(r for r in rows if r["width"] == 3)
    stream, windows, votes = row["shortest_stream"], row["window_order"].split(), row["votes"]
    if len(stream) != 10 or len(windows) != 8 or len(votes) != 8:
        raise ValueError("unexpected majority-filter dimensions")
    ink, muted, low = "#102D3B", "#47616D", "#D8E5E7"
    teal, paper, slate = "#006D68", "#FCFBF7", "#EDF1F1"
    title = "Ten samples test every three-bit pattern"
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1480" height="1150" viewBox="0 0 1480 1150" '
           'role="img" aria-labelledby="title desc">', f'<title id="title">{title}</title>',
           f'<desc id="desc">The stream {stream} contains all eight three-bit windows, each exactly once. '
           f'A majority filter produces {votes} in that order.</desc>']

    def rect(x, y, w, h, fill, r=0):
        out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"/>')

    def text(x, y, content, size, color=ink, bold=False, anchor="start"):
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{700 if bold else 400}" '
                   f'font-family="DejaVu Sans,sans-serif" text-anchor="{anchor}" '
                   f'fill="{color}">{escape(str(content))}</text>')

    def bit(x, y, digit, active=False):
        fill = (teal if digit == "1" else low) if active else ink
        text_color = ink if active and digit == "0" else paper
        rect(x-34, y, 68, 48, fill, 5)
        text(x, y+34, digit, 28, text_color, True, "middle")

    rect(0, 0, 1480, 1150, paper)
    text(66, 52, "EDGEWEAVE / DIGITAL LOGIC EXPERIMENT", 20, teal, True)
    text(64, 121, title, 55, ink, True)
    text(66, 175, "A majority filter reads the last three bits. A new bit moves the window one place to the right.", 27, muted)
    start, pitch = 307, 85
    text(66, 246, "Sample", 24, muted, True)
    text(66, 309, "Input", 24, ink, True)
    for i, value in enumerate(stream):
        x = start+pitch*i
        text(x, 246, i+1, 23, muted, True, "middle")
        bit(x, 274, value)
    rect(66, 349, 1348, 2, "#BECFCF")
    text(66, 397, "Samples", 23, muted, True)
    text(688, 397, "Three-bit window", 23, muted, True, "middle")
    text(1292, 397, "Majority", 23, muted, True, "middle")
    for i, word in enumerate(windows):
        y = 420+i*62
        text(66, y+33, f"{i+1} to {i+3}", 24, ink)
        for j in range(len(stream)):
            x = start + j*pitch
            if i <= j <= i+2:
                bit(x, y, word[j-i], True)
            else:
                rect(x-34, y, 68, 48, slate, 5)
        bit(1292, y, votes[i], True)
    rect(66, 938, 1348, 2, "#BECFCF")
    text(66, 994, "The first two samples fill the history. Each of the next eight completes a new pattern.", 27, ink, True)
    text(66, 1051, f"Only {row['shortest_stream_count']} of {row['binary_streams']:,} ten-bit streams cover every pattern.", 31, teal, True)
    text(66, 1102, "The search found the first in binary order. Independent enumeration checked every stream of this length.", 23, muted)
    out.append("</svg>")
    return "\n".join(out) + "\n"
