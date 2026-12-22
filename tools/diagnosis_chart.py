"""Measured distribution of three-tap readings and optimal test lengths."""
from html import escape


def chart(rows, counts):
    ink, muted, teal, rust = "#102D3B", "#47616D", "#006D68", "#B34221"
    paper, guide = "#FCFBF7", "#DCE5E4"
    data = {r["scope"]: r for r in rows if r["pins"] == "0 2 3" and r["horizon_ns"] == 40}
    if any(r["unresolved"] for r in data.values()) or counts["100"] != 1:
        raise ValueError("diagnosis example changed")
    title = "One reading finds a fault. Seven locate it."
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="1260" '
           'viewBox="0 0 1500 1260" role="img" aria-labelledby="title description">',
           f'<title id="title">{title}</title>',
           '<desc id="description">In a six-stage register, sampling three pins at 40 ns '
           'detects every flip. Up to nine faults yield the same reading. Seven samples '
           'are necessary and sufficient to identify both the bit and injection time.</desc>']

    def text(x, y, value, size, color=ink, bold=False, anchor="start"):
        svg.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" '
                   f'text-anchor="{anchor}" font-weight="{700 if bold else 400}" '
                   f'font-family="DejaVu Sans,sans-serif">{escape(str(value))}</text>')

    def box(x, y, w, h, color):
        svg.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{color}"/>')

    def dot(x, y, radius, color):
        svg.append(f'<circle cx="{x}" cy="{y}" r="{radius}" fill="{color}"/>')

    box(0, 0, 1500, 1260, paper)
    text(65, 54, "EDGEWEAVE / DIGITAL LOGIC EXPERIMENT", 22, teal, True)
    text(62, 138, title, 57, ink, True)
    text(65, 198, "Flip one of six bits at one of six times. Read the serial output, bit 3 and bit 2.", 30, muted)
    text(65, 275, "Cases with the same reading at 40 ns", 33, ink, True)
    text(65, 321, "Only the clean run gives 100. Nine different faults give 101.", 28, muted)
    base, w = 622, 166
    for i in range(8):
        code = format(i, "03b")
        x = 155 + w*i
        n = counts[code]
        color = teal if code == "100" else rust
        for unit in range(n):
            box(x-52, base-27*(unit+1), 104, 23, color)
        text(x, base-27*n-12, n, 29, color, True, "middle")
        text(x, base+36, code, 29, ink, True, "middle")
    box(65, 704, 1370, 2, guide)
    text(65, 767, "Minimum readings for each question", 33, ink, True)
    questions = [("detect", "Did any bit flip?"), ("known-bit", "When did a known bit flip?"),
                 ("known-time", "Which bit flipped at a known time?"), ("time", "When did the fault occur?"),
                 ("bit", "Which bit flipped?"), ("all", "Which bit flipped, and when?")]
    for row, (key, label) in enumerate(questions):
        n = data[key]["samples"]
        y = 817+55*row
        color = teal if key in ("detect", "all") else ink
        text(67, y+21, label, 25, color, key in ("detect", "all"))
        for j in range(7):
            box(705+92*j, y-6, 84, 32, color if j < n else guide)
        text(1407, y+20, n, 28, color, True, "end")
    box(65, 1165, 1370, 2, guide)
    text(65, 1220, "36 faults + one clean run  /  666 pairs  /  Flips at 0, 4, 8, 12, 16 or 20 ns  /  examples/serial6.ew",
         22, muted)
    return "\n".join(svg + ["</svg>", ""])
