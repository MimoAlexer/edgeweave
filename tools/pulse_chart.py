"""Draw the measured integer-nanosecond waveforms with SVG paths."""
from html import escape


def chart(data):
    ink, muted, teal, rust = "#0D3040", "#526772", "#006E69", "#B53A1A"
    bg, faint = "#FAFAF6", "#D4E1E1"
    page = ['<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="998" viewBox="0 0 1440 998" role="img" aria-labelledby="title desc">',
            '<title id="title">Three buffers in reverse order remove a 50 nanosecond pulse</title>',
            '<desc id="desc">Both paths delay an isolated edge by fourteen nanoseconds. '
            'The three nanosecond buffer fills a short gap. A ten nanosecond buffer at the end '
            'passes a fifty nanosecond high. A ten nanosecond buffer at the start rejects every high.</desc>']

    def text(x, y, value, size, color=ink, weight=400, align="start"):
        page.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}" '
                    f'font-family="DejaVu Sans, sans-serif" text-anchor="{align}">{escape(str(value))}</text>')

    def line(xa, ya, xb, yb, color=ink, width=2):
        page.append(f'<path d="M{xa} {ya} L{xb} {yb}" stroke="{color}" stroke-width="{width}"/>')

    def rect(x, y, w, h, fill):
        page.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}"/>')

    def x(t):
        return 288 + (t-80) * 13.5

    def signal(y, name, color, fill):
        line(x(80), y, x(160), y, faint, 2)
        samples = data[name][80:160]
        # Do not draw a false leading edge for a pulse already in progress.
        path = [f"M{x(80)} {y-58*int(samples[0])}"]
        for i, v in enumerate(samples):
            if v != "0" and v != "1":
                raise ValueError("waveform must be fully known")
            if i and v != samples[i-1]:
                path.append(f"H{x(i+80)}")
                path.append(f"V{y-58*int(v)}")
        path.append(f"H{x(160)}")
        cmd = " ".join(path)
        page.append(f'<path d="{cmd} V{y} H{x(80)} Z" fill="{fill}"/>')
        page.append(f'<path d="{cmd}" fill="none" stroke="{color}" stroke-width="4" stroke-linejoin="round"/>')

    rect(0, 0, 1440, 998, bg)
    text(68, 54, "EDGEWEAVE    /    DIGITAL LOGIC EXPERIMENT", 19, teal, 700)
    text(68, 122, "Reverse three buffers. Lose a 50 ns pulse.", 53, ink, 700)
    text(68, 168, "Both paths delay a single edge by 14 ns. A train of short pulses reveals the difference.", 25, muted)
    text(68, 236, "Time (ns)", 21, muted, 700)
    for t in range(80, 161, 10):
        text(x(t), 236, t, 21, muted, 700, "middle")
        line(x(t), 251, x(t), 743, faint)
    for y, name, label, note, color, fill in [
            (372, "pulse", "Input", "Five of 11 pulses", ink, "#DAE6EB"),
            (495, "second", "After 1 → 3 ns", "Two pulses join", teal, "#C8EBE4"),
            (618, "ordered", "1 → 3 → 10 ns", "Output", teal, "#BFE7DF"),
            (741, "reversed", "10 → 3 → 1 ns", "Output", rust, "#F3DDCF")]:
        text(68, y-34, label, 24, color, 700)
        text(68, y-3, note, 20, muted)
        signal(y, name, color, fill)
    rect(x(93)+3, 315, x(95)-x(93)-6, 55, "#F6C6AE")
    text(x(94), 289, "2 ns gap", 21, rust, 700, "middle")
    line(x(94), 297, x(94), 325, rust, 3)
    text(x(97.5), 474, "15 ns high", 22, teal, 700, "middle")
    text(x(125), 598, "50 ns high", 25, teal, 700, "middle")
    text(x(125), 722, "0 ns high", 25, rust, 700, "middle")
    line(68, 781, 1372, 781, "#B7CBCD")
    text(68, 829, "With 10 ns last", 23, teal, 700)
    text(314, 829, "The 3 ns buffer fills the 2 ns gap. The 10 ns buffer then fills the later gaps.", 23)
    text(68, 877, "With 10 ns first", 23, rust, 700)
    text(314, 877, "Even the longest input pulse lasts only 8 ns. The first buffer rejects all 11.", 23)
    text(68, 946, "Integer-time simulation with inertial delays. The chart shows 80–160 ns of the same input sequence.", 21, muted)
    return "\n".join(page + ["</svg>", ""])
