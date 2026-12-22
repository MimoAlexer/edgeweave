"""Draw the measured 32-sample violation and the two ready outputs."""
from html import escape


def chart(rows):
    row = next(item for item in rows if item["width"] == 5)
    words = row["faulty_count_words"].split()
    count = row["first_drop_sample"]
    if count != 32 or len(words) != count or row["failing_histories"] != 1:
        raise ValueError("unexpected five-bit counter data")
    ink, grey, low = "#102D3B", "#486370", "#DFE8EA"
    teal, rust, paper = "#006D68", "#B34221", "#FCFBF7"
    title = f"One failure in {row['binary_histories']:,} button histories"
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1480" height="1120" viewBox="0 0 1480 1120" '
           'role="img" aria-labelledby="title desc">', f'<title id="title">{title}</title>',
           '<desc id="desc">On a run of 32 high samples a five-bit counter reaches 31, then wraps to zero. '
           'The correct counter holds at 31. A state search finds the sequence after 64 transitions.</desc>']

    def rect(x, y, w, h, fill, r=0):
        out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"/>')

    def text(x, y, content, size, color=ink, bold=False, anchor="start"):
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{700 if bold else 400}" '
                   f'font-family="DejaVu Sans,sans-serif" text-anchor="{anchor}" '
                   f'fill="{color}">{escape(str(content))}</text>')

    rect(0, 0, 1480, 1120, paper)
    text(66, 52, "EDGEWEAVE / DIGITAL LOGIC EXPERIMENT", 20, teal, True)
    text(64, 119, title, 51, ink, True)
    text(66, 168, "A five-bit counter should stop at 31 while the button stays down. One control bit lets it wrap.", 27, grey)

    left, pitch = 248, 36
    rect(left + 31*pitch - 4, 206, 44, 507, "#F6DFD4", 8)
    text(66, 236, "Sample", 22, grey, True)
    for i in range(count):
        if i == 0 or i == 30 or (i + 1) % 4 == 0:
            text(left + i*pitch + 18, 236, i+1, 21, rust if i == 31 else grey, True, "middle")

    def cells(y, label, data, color, last_bad=False):
        text(66, y + 29, label, 21, ink, True)
        for i, level in enumerate(data):
            error = last_bad and i == len(data)-1
            fill = rust if error else color if level == "1" else low
            x = left + i * pitch
            rect(x+1, y, pitch-2, 41, fill, 3)
            foreground = paper if level == "1" or error else grey
            text(x+18, y+28, level, 20, foreground, True, "middle")

    cells(256, "Button down", "1"*count, teal)
    for i in range(5):
        cells(321 + i*46, f"Count bit {4-i}", "".join(word[i] for word in words), ink)
    cells(574, "Ready, correct", row["ready_correct"], teal)
    cells(623, "Ready, faulty", row["ready_faulty"], teal, True)
    text(66, 701, "Faulty count", 21, grey, True)
    for i in [0, 3, 7, 11, 15, 19, 23, 27, 30, 31]:
        text(left+i*pitch+18, 701, int(words[i], 2), 21, rust if i == 31 else grey, True, "middle")
    text(66, 765, "Only 32 consecutive highs expose the fault in 32 samples. Any low resets the count.", 25, ink, True)
    rect(66, 803, 1336, 2, "#B6C9C9")
    text(66, 856, "HOW THE SEARCH FOUND IT", 21, teal, True)
    for x, number, label in ((230, row["states"], "reachable states"), (730, 2, "possible button levels"),
                             (1220, row["transitions"], "transitions checked")):
        text(x, 941, number, 70, ink if number != row["transitions"] else teal, True, "middle")
        text(x, 984, label, 25, grey, True, "middle")
    text(460, 936, "×", 54, grey, False, "middle")
    text(980, 936, "=", 54, grey, False, "middle")
    text(66, 1065, "Different histories that reach the same count have identical futures. The search explores that count once.", 23, grey)
    out.append("</svg>")
    return "\n".join(out) + "\n"
