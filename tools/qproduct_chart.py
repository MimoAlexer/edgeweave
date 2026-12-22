"""Render the fixed-point product error totals as a self-contained SVG."""
from html import escape


def chart(stats, details):
    wrapped, clipped, half_up, even = stats
    total = wrapped["squared_sum"]
    bad = wrapped["maximum_error"] ** 2
    if not (details[0]["wrapped"] == 1 and details[0]["error_128"] == -256 * 128
            and total - bad + 1 == clipped["squared_sum"]
            and even["squared_sum"] == half_up["squared_sum"]):
        raise ValueError("unexpected overflow or rounding behavior")
    ink, muted, teal, rust = "#102D3B", "#47616D", "#006D68", "#B34221"
    paper, tint, line = "#FCFBF7", "#E4EDEE", "#B6C9CE"
    title = f"One pair caused {bad/total:.1%} of the squared error"
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="1100" '
           'viewBox="0 0 1500 1100" role="img" aria-labelledby="title description">',
           f'<title id="title">{title}</title>',
           '<desc id="description">All signed eight-bit fractions with seven fractional bits. '
           'Minus one times minus one wraps to minus one. Clipping that one result lowers the '
           'sum of squared errors from 86,357 to 20,822. Rounding and clipping lowers it to 5,462.</desc>']

    def text(x, y, content, size=26, color=ink, bold=False, anchor="start"):
        svg.append(f'<text x="{x}" y="{y}" fill="{color}" text-anchor="{anchor}" '
                   f'font-family="DejaVu Sans,sans-serif" font-weight="{700 if bold else 400}" '
                   f'font-size="{size}">{escape(str(content))}</text>')

    def box(x, y, width, height, color):
        svg.append(f'<rect x="{x}" y="{y}" width="{width:.4f}" height="{height}" fill="{color}"/>')

    box(0, 0, 1500, 1100, paper)
    text(66, 51, "EDGEWEAVE / DIGITAL LOGIC EXPERIMENT", 21, teal, True)
    text(64, 124, title, 54, ink, True)
    text(66, 177, "All 65,536 ordered pairs of signed eight-bit fractions. One output step equals 1/128.", 28, muted)
    box(66, 220, 1368, 202, tint)
    for x, tag, number, note, color in (
            (285, "EXACT PRODUCT", "−1 × −1 = +1", "One step above the maximum", ink),
            (750, "WRAPPED RESULT", "−1", "Wrong by 256 steps", rust),
            (1215, "CLIPPED RESULT", "127/128", "Wrong by one step", teal)):
        text(x, 267, tag, 21, color, True, "middle")
        text(x, 337, number, 50, color, True, "middle")
        text(x, 385, note, 24, muted, False, "middle")
    for x in (517, 982):
        box(x, 253, 2, 136, line)
    text(66, 493, "Sum of squared errors", 38, ink, True)
    text(1434, 493, "Measured in squared output steps", 23, muted, False, "end")
    x0, extent = 388, 903
    for i, (name, series) in enumerate((("Floor and wrap", wrapped),
                                       ("Floor and clip", clipped),
                                       ("Round and clip", even))):
        score = series["squared_sum"]
        y = 540 + 121*i
        text(66, y+51, name, 30, ink, True)
        box(x0, y, extent, 78, tint)
        box(x0, y, extent*score/total, 78, teal)
        if i == 0:
            split = extent*bad/total
            box(x0, y, split, 78, rust)
            text(x0+split/2, y+49, f"{bad:,} from one pair", 27, "#FFFFFF", True, "middle")
            text(x0+(split+extent)/2, y+49, f"{total-bad:,}", 27, "#FFFFFF", True, "middle")
        text(1434, y+51, f"{score:,}", 32, ink, True, "end")
    box(66, 913, 1368, 2, line)
    text(66, 977, "Clipping changes just one result. Its squared error falls from 65,536 to 1.", 31, ink, True)
    text(66, 1035, "Rounding to the nearest step cuts the remaining total by another "
         f"{1-even['squared_sum']/clipped['squared_sum']:.1%}. Ties go to the even code.", 25, muted)
    svg.append("</svg>")
    return "\n".join(svg) + "\n"
