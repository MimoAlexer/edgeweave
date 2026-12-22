"""Draw the measured probability of losing a determinate sum bit."""
from html import escape


def chart(rows):
    data = [row for row in rows if row["bit"] == "all" and row["propagator"] == "XOR"]
    if any(int(row["patterns_with_loss"]) for row in rows if row["propagator"] == "OR"):
        raise ValueError("this chart requires a zero-loss baseline")
    records = [(int(d["width"]), int(d["patterns"]), int(d["patterns_with_loss"])) for d in data]
    if [r[0] for r in records] != list(range(1, 9)):
        raise ValueError("expected widths 1 through 8")
    ink, muted, orange, teal = "#132D38", "#475F6A", "#CC4E2B", "#006F6D"
    page = ['<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="824" viewBox="0 0 1280 824" role="img" aria-labelledby="title desc">',
            '<title id="title">How often a ripple adder loses a known output bit</title>',
            '<desc id="desc">All ternary operand pairs for widths one to eight. XOR propagation loses information for 13.24 percent of eight-bit pairs. OR propagation has zero losses for each tested width.</desc>',
            '<rect width="1280" height="824" fill="#FCFBF7"/>']

    def text(x, y, value, size, color=ink, weight=400, anchor="start"):
        page.append(f'<text x="{x}" y="{y}" fill="{color}" font-family="DejaVu Sans, sans-serif" '
                    f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">{escape(value)}</text>')

    def line(x1, y1, x2, y2, color, thickness):
        page.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{thickness}"/>')

    text(64, 54, "EDGEWEAVE    /    DIGITAL LOGIC EXPERIMENT", 18, teal, 700)
    text(64, 120, "Same binary sum. Different answers for x.", 48, weight=700)
    text(64, 163, "Both 8-bit adders pass 65,536 binary tests. Unknowns reveal a difference.", 23, muted)
    text(64, 229, "Pairs with at least one lost output bit", 25, weight=700)
    text(64, 260, "Share of all patterns using 0, 1 and x", 19, muted)
    for x, color, label in ((805, orange, "XOR carry"), (1020, teal, "OR carry")):
        line(x, 225, x+33, 225, color, 7)
        text(x+45, 232, label, 20, color, 700)

    baseline, scale = 620, 21
    for pct in (0, 5, 10, 15):
        y = baseline - pct * scale
        line(125, y, 1204, y, "#CED8D6", 1.5)
        text(107, y+7, f"{pct}%", 18, muted, anchor="end")
    for i, (width, total, lost) in enumerate(records):
        percent = 100 * lost / total
        center = 190 + 135*i
        height = percent * scale
        top = baseline - height
        page.append(f'<rect x="{center-39}" y="{top:.2f}" width="78" height="{height:.2f}" fill="{orange}"/>')
        text(center, round(top)-14, f"{percent:.2f}%", 20, orange, 700, "middle")
        text(center, baseline+37, str(width), 21, ink, 700, "middle")
    line(125, baseline, 1204, baseline, teal, 4)
    text(665, 692, "Operand width in bits", 19, muted, anchor="middle")
    line(64, 721, 1216, 721, "#BFCBC9", 1.5)
    _, total, lost = records[-1]
    text(64, 760, f"At 8 bits, XOR carry loses information on {lost:,} of {total:,} pairs. OR carry loses none.", 21, weight=700)
    text(64, 795, "A bit counts as lost when the gate simulation returns x but all binary completions agree on 0 or 1.", 18, muted)
    page.append("</svg>")
    return "\n".join(page) + "\n"
