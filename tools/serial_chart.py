"""Draw a detection matrix and mark two competing sampling schedules."""
from html import escape


def chart(cells, experiments):
    ink, muted, teal, rust = "#102D3B", "#47616D", "#006D68", "#B34221"
    paper, guide, white = "#FCFBF7", "#DCE5E4", "#FFFFFF"
    row = next(r for r in experiments if r["injection_grid"] == "0:3" and r["horizon_ns"] == 35)
    selected = list(map(int, row["samples_ns"].split()))
    levels = {(r["bit"], r["sample_ns"]): r["detections"] for r in cells}
    times = sorted({t for _, t in levels})
    lanes = [f"q[{i}]" for i in range(5, -1, -1)]
    greedy = []
    remaining = set(lanes)
    while remaining:
        choice = max(times, key=lambda t: sum(levels[b, t] for b in remaining))
        if not any(levels[b, choice] for b in remaining):
            raise ValueError("uncoverable lane")
        greedy.append(choice)
        remaining = {b for b in remaining if not levels[b, choice]}
    if len(greedy) != row["greedy_count"] or selected != [31, 35]:
        raise ValueError("matrix schedules changed")
    title = f"Two samples catch all {row['caught']} errors"
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="1320" '
           'viewBox="0 0 1500 1320" role="img" aria-labelledby="title description">',
           f'<title id="title">{title}</title>',
           '<desc id="description">Visibility of injected errors on a serial output. '
           'Sampling at 27 ns first requires two extra observations. Sampling at 31 and 35 ns '
           'covers alternate bit positions and detects every injection.</desc>']

    def text(x, y, value, size, color=ink, bold=False, anchor="start"):
        svg.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" '
                   f'text-anchor="{anchor}" font-weight="{700 if bold else 400}" '
                   f'font-family="DejaVu Sans,sans-serif">{escape(str(value))}</text>')

    def box(x, y, w, h, color):
        svg.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{color}"/>')

    def dot(x, y, radius, color):
        svg.append(f'<circle cx="{x}" cy="{y}" r="{radius}" fill="{color}"/>')

    box(0, 0, 1500, 1320, paper)
    text(65, 54, "EDGEWEAVE / DIGITAL LOGIC EXPERIMENT", 22, teal, True)
    text(62, 141, title, 68, ink, True)
    text(65, 201, "A six-bit register shifts one bit every 4 ns. Flip one bit at 0, 1, 2 or 3 ns.", 30, muted)
    text(65, 251, "A dot means the serial output reveals all four flips of that bit at the sample time.", 28, muted)
    x0, y0, w, h = 225, 374, 134, 78
    text(65, 340, "Flipped bit", 25, muted, True)
    text(x0 + 4.5*w, 304, "Sample time in nanoseconds", 23, muted, True, "middle")
    for j, t in enumerate(times):
        x = x0 + w*j
        text(x+w/2, 349, t, 27, teal if t in selected else ink, True, "middle")
        for i, b in enumerate(lanes):
            y = y0 + h*i
            box(x+3, y+3, w-6, h-6, "#D9EFE9" if t in selected else "#EDF1F1")
            if levels[b, t]:
                dot(x+w/2, y+h/2, 21, teal if t in selected else ink)
        if t in selected:
            box(x+3, y0-6, w-6, 6, teal)
    for i, b in enumerate(lanes):
        text(168, y0+h*i+49, b, 27, ink, True, "end")
    for y, label, picks, color in ((862, "Greedy", greedy, rust), (932, "Minimum", selected, teal)):
        text(65, y+40, label, 25, color, True)
        for j, t in enumerate(times):
            x = x0 + w*j
            if t in picks:
                box(x+3, y, w-6, 60, color)
                text(x+w/2, y+40, t, 28, white, True, "middle")
            else:
                box(x+3, y+29, w-6, 2, guide)
    text(65, 1051, "27 ns catches 16 errors at once.", 30, rust, True)
    text(65, 1095, "But q[2] and q[3] never appear together. Each needs another sample.", 27, muted)
    text(65, 1159, "31 ns catches the even bits. 35 ns catches the odd bits.", 30, teal, True)
    text(65, 1203, "Each sample covers 12 errors. Together they leave no gaps.", 27, muted)
    box(65, 1241, 1370, 2, guide)
    text(65, 1289, "One sample per selected column  /  Last nanosecond before each rise  /  examples/serial6.ew",
         23, muted)
    return "\n".join(svg + ["</svg>", ""])
