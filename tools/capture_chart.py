"""Display the first register sample beside the exhaustive input counts."""
from html import escape


def chart(first, counts):
    ink, muted, teal, rust = "#112D38", "#47606C", "#006C69", "#B04021"
    bg, pale, divider = "#FCFBF7", "#EDF2F1", "#B7CECF"
    hidden = sum(row[1] for row in counts)
    total = sum(map(sum, counts))
    page = ['<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="988" viewBox="0 0 1440 988" role="img" aria-labelledby="title desc">',
            '<title id="title">A register samples a one between two zeros</title>',
            '<desc id="desc">A data input changes at the same time as a rising clock edge. '
            'The exclusive OR of the new input and old register is high during sampling. '
            'Both settled values of that wire are low. A second register captures the one.</desc>']

    def label(x, y, content, size, color=ink, bold=False, align="start"):
        page.append(f'<text x="{x}" y="{y}" font-size="{size}" font-family="DejaVu Sans, sans-serif" '
                    f'text-anchor="{align}" font-weight="{700 if bold else 400}" fill="{color}">{escape(str(content))}</text>')

    def rect(x, y, w, h, fill, r=0):
        page.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"/>')

    rect(0, 0, 1440, 988, bg)
    label(68, 57, "EDGEWEAVE    /    DIGITAL LOGIC EXPERIMENT", 19, teal, True)
    label(68, 126, "The waveform shows 0. The register sees 1.", 52, ink, True)
    label(68, 169, "At 2 ns the input changes on a rising clock edge. Two registers sample before their outputs update.", 24, muted)
    label(68, 251, "Signal", 24, muted, True)
    columns = [525, 851, 1177]
    for center, title, desc in zip(columns, ["Before the edge", "At sampling", "After updates"],
                                    ["Previous state", "New input, old registers", "Recorded waveform"]):
        label(center, 230, title, 25, ink, True, "middle")
        label(center, 262, desc, 19, muted, False, "middle")
    signals = [("d", "Input", "d"), ("launch", "First register", "launch"),
               ("skew", "XOR wire", "d XOR launch"), ("seen", "Second register", "samples the XOR wire")]
    for j, (key, title, detail) in enumerate(signals):
        y = 292 + j*103
        label(68, y+38, title, 26, ink, True)
        label(68, y+70, detail, 20, muted)
        for i, (x, entry) in enumerate(zip(columns, first)):
            high = entry[key] == "1"
            focus = (i, j) in ((1, 2), (2, 3))
            color = rust if j == 2 else teal
            fill = color if focus else ("#D2EBE6" if high else pale)
            rect(x-141, y, 282, 88, fill, 9)
            label(x, y+60, entry[key], 47, "#FFFFFF" if focus else (teal if high else muted), True, "middle")
    for color, width in ((bg, 9), (ink, 4)):
        page.append(f'<path d="M953 559 C1024 559 1008 631 1067 640" fill="none" stroke="{color}" '
                    f'stroke-width="{width}" stroke-linecap="round"/>')
    page.append(f'<path d="M1058 629 L1076 641 L1055 649 Z" fill="{ink}" stroke="{bg}" stroke-width="2"/>')
    label(68, 751, "The XOR is high only at sampling. The second register keeps that 1 after the XOR returns to 0.", 23, ink, True)
    rect(68, 790, 1304, 2, divider)
    label(68, 848, f"{hidden:,} of {total:,} samples", 37, rust, True)
    label(68, 890, "Across 65,536 binary input histories, the XOR was high at sampling and low on both sides in 25% of cases.", 22, ink)
    label(68, 941, "The three columns represent phases within a digital simulation. They do not describe an analog pulse width.", 20, muted)
    return "\n".join(page + ["</svg>", ""])
