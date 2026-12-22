"""Plot independently checked coverage and minimum suite sizes."""
from html import escape


def chart(results):
    ink, muted, teal, red = "#102A3A", "#465E6D", "#006B68", "#AE401D"
    paper, quiet, pale, line = "#FCFBF7", "#D8E3E3", "#EBF2F0", "#B1C8C9"
    page = ['<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="1056" viewBox="0 0 1440 1056" role="img" aria-labelledby="title desc">',
            '<title id="title">An eight-bit adder needs fewer tests when more outputs are visible</title>',
            '<desc id="desc">Watching only the final carry exposes 97 single stuck-at faults and requires at least 17 input pairs. '
            'Watching all nine output bits exposes 185 faults. Just four input pairs cover all 185.</desc>']

    def label(x, y, content, size, color=ink, weight=400, align="start"):
        page.append(f'<text x="{x}" y="{y}" font-size="{size}" font-family="DejaVu Sans, sans-serif" '
                    f'text-anchor="{align}" font-weight="{weight}" fill="{color}">{escape(str(content))}</text>')

    def rect(x, y, width, height, fill, radius=0):
        page.append(f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="{radius}" fill="{fill}"/>')

    rect(0, 0, 1440, 1056, paper)
    label(62, 53, "EDGEWEAVE    /    DIGITAL LOGIC EXPERIMENT", 19, teal, 700)
    label(62, 120, "More output bits, fewer tests", 57, ink, 700)
    label(62, 170, "The same eight-bit adder needs 17 input pairs with only the carry visible and just 4 with the full sum.", 24, muted)
    rect(62, 206, 1316, 2, line)
    for x, main, sub in [(62, "Observed bits", "Carry on the left, then bits 7 to 0"),
                         (493, "Detectable faults", "Across 188 single stuck-at faults"),
                         (958, "Minimum tests", "One addition per square")]:
        label(x, 252, main, 27, ink, 700)
        label(x, 286, sub, 19, muted)

    for index, (_, count, _, tests, _) in enumerate(results):
        y = 331 + index * 53
        if index in (0, 8):
            rect(45, y-24, 1350, 48, pale, 5)
        for j in range(9):
            x = 62 + j*34
            seen = j <= index
            rect(x, y-15, 29, 30, ink if seen else quiet, 4)
            label(x+14.5, y+7, "C" if not j else str(8-j), 18,
                  "#FFFFFF" if seen else muted, 700, "middle")
        rect(493, y-11, 339, 22, quiet, 3)
        rect(493, y-11, round(count * 339 / 188, 3), 22, teal, 3)
        label(901, y+9, count, 25, teal, 700, "end")
        for j in range(tests):
            rect(958+j*21, y-9, 17, 18, red, 2)
        label(1374, y+9, tests, 25, red, 700, "end")

    rect(62, 802, 1316, 2, line)
    total = results[-1][1]
    label(62, 856, f"Four additions expose all {total} faults visible in the full sum", 30, ink, 700)
    for i, index in enumerate(results[-1][-1]):
        a, b = divmod(index, 256)
        label(62+i*329, 916, f"{a} + {b} = {a+b}", 30, teal, 700)
    label(62, 976, "Each fault holds one of 94 named wires at 0 or 1. A test detects it when an observed output changes.", 22, muted)
    label(62, 1016, "All 65,536 binary input pairs were checked. Each minimum has a matching lower bound and a replayable test set.", 21, muted)
    return "\n".join(page + ["</svg>", ""])
