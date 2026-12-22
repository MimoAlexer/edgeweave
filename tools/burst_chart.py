"""Two gate activity histories plotted with the same time and transition scales."""
from html import escape


def chart(offsets, signals):
    result = offsets[43]
    reduction = 1 - result["inputs_total"] / result["output_total"]
    rise = result["inputs_peak"] / result["output_peak"]
    title = f"{reduction:.1%} fewer toggles, {rise:.1f}× the peak"
    ink, muted, teal, rust = "#102D3B", "#47616D", "#006D68", "#B34221"
    paper, guide, active = "#FCFBF7", "#CAD9DB", "#EBF0EF"
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="1250" '
           'viewBox="0 0 1500 1250" role="img" aria-labelledby="title description">',
           f'<title id="title">{title}</title>',
           '<desc id="description">A 385-gate multiplier. Moving the mask from the output to '
           'both inputs lowers the number of transitions in a cycle from 17,542 to 9,192. '
           'Peak transitions per nanosecond rise from 106 at 82 ns to 329 at 171 ns.</desc>']

    def text(x, y, value, size, color=ink, bold=False, anchor="start"):
        svg.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" '
                   f'text-anchor="{anchor}" font-weight="{700 if bold else 400}" '
                   f'font-family="DejaVu Sans,sans-serif">{escape(str(value))}</text>')

    def box(x, y, w, h, color):
        svg.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{color}"/>')

    box(0, 0, 1500, 1250, paper)
    text(66, 53, "EDGEWEAVE / DIGITAL LOGIC EXPERIMENT", 21, teal, True)
    text(64, 128, title, 63, ink, True)
    text(66, 182, "Both 385-gate circuits give the same output. Shading marks the enabled samples.", 28, muted)
    x0, scale, sy = 130, 5.0, 0.78
    for i, (method, label, color) in enumerate((("output", "Mask the output", teal),
                                                ("inputs", "Mask both inputs", rust))):
        baseline = 574 + i * 420
        series = signals[i][:256]
        peak = max(series)
        time = series.index(peak) + 1
        if (peak, time, sum(series)) != tuple(result[method + suffix] for suffix in ("_peak", "_ns", "_total")):
            raise ValueError("chart and native peak disagree")
        text(66, baseline-307, label, 35, color, True)
        text(1410, baseline-307, f"{sum(series):,} gate transitions per cycle", 28, ink, True, "end")
        box(x0+42*scale, baseline-272, 128*scale, 272, active)
        for value in range(0, 301, 100):
            y = baseline - value*sy
            box(x0, y, 256*scale, 1.5, guide)
            text(x0-20, y+8, value, 22, muted, False, "end")
        for t, v in enumerate(series):
            if v:
                box(x0 + t*scale + 0.4, baseline - sy*v, 4.2, sy*v, color)
        point_x, point_y = x0 + (time-0.5)*scale, baseline - peak*sy
        svg.append(f'<circle cx="{point_x}" cy="{point_y:.2f}" r="6" fill="{color}"/>')
        label_y = point_y - 43 if i == 0 else point_y
        if i == 0:
            box(point_x-1, label_y, 2, point_y-label_y, color)
        box(point_x if i == 0 else point_x+8, label_y-1, 49 if i == 0 else 41, 2, color)
        text(point_x+61, label_y+9, f"Peak of {peak} at {time} ns", 26, color, True)
        for tick in (0, 32, 64, 96, 128, 160, 192, 224, 256):
            text(x0 + tick*scale, baseline+38, tick, 21, muted, False, "middle")
    text(770, 1073, "Time in nanoseconds. Each bar counts transitions in one nanosecond.", 24, muted, False, "middle")
    box(66, 1102, 1368, 2, guide)
    higher = sum(r["inputs_peak"] > r["output_peak"] for r in offsets)
    text(66, 1160, f"Moving the mask raised the peak at {higher} of {len(offsets)} starting offsets.", 32, ink, True)
    text(66, 1213, "This is offset 43, the largest increase. The input follows a Gray code and the gain is 255.", 26, muted)
    svg.append("</svg>")
    return "\n".join(svg) + "\n"
