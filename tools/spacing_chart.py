"""Two example traces above the exhaustive offset and spacing grid."""
from html import escape


def chart(rows, traces, decoded):
    title = "Move both errors 1 ns. Save a count."
    ink, muted, teal, rust = "#102D3B", "#47616D", "#006D68", "#B34221"
    paper, guide = "#FCFBF7", "#CCD9DB"
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="1420" '
           'viewBox="0 0 1500 1420" role="img" aria-labelledby="title description">',
           f'<title id="title">{title}</title>',
           '<desc id="description">A 16-phase counter fixes a single corrupted bit on each '
           'rising edge. Parity errors at 12 and 14 ns cost a count. At 13 and 15 ns both '
           'are corrected. Grid rows show a linear increase in the fraction of schedules '
           'that recover, from zero at zero separation to all with one period of separation.</desc>']

    def text(x, y, value, size, color=ink, bold=False, anchor="start"):
        svg.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" '
                   f'text-anchor="{anchor}" font-weight="{700 if bold else 400}" '
                   f'font-family="DejaVu Sans,sans-serif">{escape(str(value))}</text>')

    def box(x, y, w, h, color):
        svg.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{color}"/>')

    box(0, 0, 1500, 1420, paper)
    text(66, 55, "EDGEWEAVE / DIGITAL LOGIC EXPERIMENT", 22, teal, True)
    text(63, 141, title, 64, ink, True)
    text(66, 197, "A counter repairs one bit per rising edge. Both runs flip the same two parity bits 2 ns apart.", 27, muted)

    def clock(t):
        return 262 + (t-10)*105

    for t in range(10, 19):
        x = clock(t)
        box(x-1, 284, 2 if t != 15 else 4, 180, guide if t != 15 else ink)
        text(x, 495, t, 23, muted, False, "middle")
    text(clock(15), 266, "Capture at 15 ns", 26, ink, True, "middle")
    text(66, 495, "Time in ns", 23, muted)
    text(1419, 266, "Count at 25 ns", 25, ink, True, "end")
    for first, y, color in ((12, 333, rust), (13, 415, teal)):
        trace = traces[first]
        count = decoded[trace[25]]
        text(66, y+9, f"{first} & {first+2} ns", 26, color, True)
        box(clock(10), y-1.5, 840, 3, guide)
        box(clock(first), y-3, 210, 6, color)
        for t in (first, first+2):
            if t not in trace:
                raise ValueError("missing flip")
            svg.append(f'<circle cx="{clock(t)}" cy="{y}" r="16" fill="{color}" stroke="{paper}" stroke-width="4"/>')
        text(1419, y+11, f"{count} " + ("(on time)" if count == 3 else "(one behind)"),
             30, color, True, "end")
    text(66, 558, "At 15 ns the counter captures first. The new error applies to the captured word.", 26, muted)
    box(66, 599, 1368, 2, guide)

    text(66, 660, "Which schedules recover?", 36, ink, True)
    for x, label, color in ((797, "Phase shift", rust), (1120, "Exact recovery", teal)):
        box(x, 634, 31, 27, color)
        text(x+43, 657, label, 25, color, True)
    text(66, 719, "Gap (ns)", 24, muted, True)
    text(685, 719, "First flip after the preceding rising edge (ns)", 24, muted, True, "middle")
    text(1427, 719, "Recovered", 24, muted, True, "end")
    for offset in range(10):
        text(244 + 98*offset, 766, offset, 25, ink, True, "middle")
    data = {(r["separation_ns"], r["offset_ns"]): r for r in rows}
    for gap in range(11):
        y = 785 + gap*42
        exact = total = 0
        text(121, y+27, gap, 24, ink, True, "middle")
        for offset in range(10):
            r = data[gap, offset]
            if r["exact"] and r["shifted"]:
                raise ValueError("mixed cell")
            box(197+98*offset, y, 94, 38, teal if r["exact"] else rust)
            exact += r["exact"]
            total += r["exact"] + r["shifted"]
        text(1427, y+27, f"{exact:,} / {total:,}", 24, ink, True, "end")
    text(66, 1310, "Each cell covers 16 phases × 21 distinct bit pairs. All 336 trials in a cell agree.", 29, ink, True)
    text(66, 1364, "36,960 schedules  /  10 ns clock period  /  Zero clock-to-output delay  /  examples/phase7.ew", 23, muted)
    return "\n".join(svg + ["</svg>", ""])
