"""Render the 2 ns / 9 ns path slice of the full timing sweep."""
from html import escape


def chart(grid):
    ink, muted = "#132D38", "#475F6A"
    red, teal, blank = "#C24428", "#006F6D", "#DAE6E7"
    page = ['<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="904" viewBox="0 0 1280 904" role="img" aria-labelledby="title desc">',
            '<title id="title">Capturing a static hazard on a clock edge</title>',
            '<desc id="desc">For outgoing and incoming paths delayed by two and nine nanoseconds, a seven-nanosecond low pulse survives output delays zero through seven nanoseconds. A later clock can sample the shifted pulse. Delays above seven suppress it.</desc>']

    def text(x, y, value, size, color=ink, weight=400, anchor="start"):
        page.append(f'<text x="{x}" y="{y}" fill="{color}" font-family="DejaVu Sans, sans-serif" '
                    f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">{escape(value)}</text>')

    def rect(x, y, width, height, fill, r=0):
        page.append(f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="{r}" fill="{fill}"/>')

    rect(0, 0, 1280, 904, "#FCFBF7")
    text(64, 53, "EDGEWEAVE    /    DIGITAL LOGIC EXPERIMENT", 18, teal, 700)
    text(64, 116, "Both inputs stay high. The output dips.", 49, weight=700)
    text(64, 158, "At 40 ns a selector changes paths. One turns off after 2 ns. The other turns on after 9 ns.", 23, muted)
    text(64, 217, "What the flip-flop captured", 26, weight=700)
    for x, color, label in ((721, red, "Low pulse stored"), (986, blank, "Stayed high")):
        rect(x, 197, 24, 24, color, 4)
        text(x+36, 217, label, 20, ink, 700)
    x0, y0, dx, dy = 207, 284, 39, 26
    text(157, 264, "Delay (ns)", 17, muted, 700, "end")
    for i in range(25):
        text(x0+i*dx+17, 264, str(40+i), 17, muted, 700, "middle")
    for row, data in enumerate(grid):
        y = y0+row*dy
        text(157, y+17, str(row), 18, ink, 700, "end")
        for col, caught in enumerate(data):
            rect(x0+dx*col, y, dx-4, dy-4, red if caught else blank, 3)
    text(692, 658, "Rising clock edge (ns)", 20, muted, 700, "middle")
    text(64, 706, "An output delay of 7 ns passes the pulse. At 8 ns the inertial gate filters it out.", 22, weight=700)
    rect(64, 736, 1152, 2, "#BFCBC9")
    text(64, 777, "FULL SWEEP", 18, teal, 700)
    text(242, 778, "54,925 timing cases", 22, weight=700)
    text(561, 778, "2,730 low captures", 22, red, 700)
    text(886, 778, "0 with a guard term", 22, teal, 700)
    text(64, 827, "The full grid varies both path delays and output delay from 0 to 12 ns. Clock edges range from 40 to 64 ns.", 18, muted)
    text(64, 861, "The chart shows one path pair. Counts come from a digital simulation with integer delays.", 18, muted)
    page.append('</svg>')
    return '\n'.join(page)+'\n'
