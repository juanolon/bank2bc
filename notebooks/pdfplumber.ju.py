# ---
# jupyter:
#   jupytext:
#     text_representation:
#       extension: .py
#       format_name: percent
#       format_version: '1.3'
#       jupytext_version: 1.3.4
#   kernelspec:
#     display_name: Python 3
#     language: python
#     name: python3
# ---

# %%
# finding table using default method
import pdfplumber
import re

RAIKA_PATH = "stmts/Assets/Raika/AT463633600007728942_EUR_202600002.pdf"

# %%
with pdfplumber.open(RAIKA_PATH) as pdf:
    page = pdf.pages[-1]
    print(page.chars[0])
    image = page.to_image(resolution=150, antialias=True)

image.debug_tablefinder(table_settings={})

# %%
# since the table don't contain lines, we need to use the "text" heuristic
settings = {
    "vertical_strategy": "text",
    "horizontal_strategy": "text",
    "intersection_tolerance": 5,
    "snap_tolerance": 5,
    "join_tolerance": 3,
}

image = page.to_image(resolution=150, antialias=True)
image.debug_tablefinder(settings)

# %%
# find all boxes, aka find the header
header_rect = max(page.rects, key=lambda r: r["width"])
bottom_rect = min(page.rects, key=lambda r: r["width"])
for r in page.rects:
    print(f"Rect: \n{r}")


print(f"Header rect: \n{header_rect}")
print(f"Bottom rect: \n{bottom_rect}")

# %%
bottom = page.crop(
    (
        bottom_rect["x0"] + 1,
        bottom_rect["top"] + 1,
        bottom_rect["x1"],
        bottom_rect["bottom"],
    )
)
bottom_words = bottom.extract_text()
print(f"Bottom words: \n{bottom_words}")
bottom.to_image(resolution=150, antialias=True)

# %%
bottom_right = page.crop(
    (
        0,
        bottom_rect["top"] + 1,
        bottom_rect["x0"] + 1,
        page.height,
    )
)
bottom_right_words = bottom_right.extract_text_simple()
print(f"Bottom right words: \n{bottom_right_words.splitlines()}")
bottom_right.to_image(resolution=150, antialias=True)

# %%
# x0, top, x1, bottom = bbox
header = page.crop(
    (
        header_rect["x0"] + 1,
        header_rect["top"] + 1,
        header_rect["x1"],
        header_rect["bottom"],
    )
)
header.to_image(resolution=150, antialias=True).debug_tablefinder(settings)

# %%
header_words = header.extract_words()
print(f"Header words: \n{header_words}")

header_words = sorted(header_words, key=lambda w: w["x0"])

for w in header_words:
    print(w["text"], w["x0"], w["x1"])

# build intervals
columns = []
for i, w in enumerate(header_words):
    left = w["x0"]

    if i < len(header_words) - 1:
        right = header_words[i + 1]["x0"] - 2
    else:
        right = w["x1"]

    columns.append((w["text"], left, right))

print(f"Columns: \n{columns}")

header_img = header.to_image(resolution=150, antialias=True)
for name, left, right in columns:
    header_img.draw_vline(left, stroke="red", stroke_width=1)
    header_img.draw_vline(right, stroke="blue", stroke_width=1)

header_img

# %%
# crop are top-based coordinates
table = page.crop(
    (
        header_rect["x0"],  # left aligned with header
        header_rect["bottom"],  # start just below header
        header_rect["x1"],  # same width
        bottom_rect["top"],
    )
)

table.to_image(resolution=150, antialias=True).debug_tablefinder(settings)

# %%
words = table.extract_words(use_text_flow=True)
words = sorted(words, key=lambda w: (w["bottom"]))
print(f"words: \n{words}")

# %%
ROW_TOL = 1.5  # pixels
lines = []

for w in words:
    placed = False
    for row in lines:
        if abs(row["bottom"] - w["bottom"]) < ROW_TOL:
            row["words"].append(w)
            placed = True
            break

    if not placed:
        lines.append({"bottom": w["bottom"], "words": [w]})

print(f"lines: \n{lines}")


# %%
def assign_column(word, columns):
    x = word["x0"]
    for i, (_, left, right) in enumerate(columns):
        if left <= x < right:
            return i
    return None


DATE_RE = re.compile(r"\d{2}\.\d{2}")


def looks_like_date(text):
    return bool(DATE_RE.match(text.strip()))


rows = []

# skip first line: Alter Kontostand...
for line in lines[1:]:
    row = [""] * len(columns)

    for word in line["words"]:
        col = assign_column(word, columns)

        if col is not None:
            row[col] += " " + word["text"]

    row = [c.strip() for c in row]

    # is a new entry. aka, the first column is a date
    if looks_like_date(row[0]):
        entry = {"line": row, "meta": []}
        rows.append(entry)
    else:
        if not rows:
            print(f"Warning: found continuation line without a previous row: {row}")
            continue

        last_row = rows[-1]
        if any(row):
            last_row["meta"].append(" ".join(row))

print(f"Extracted rows: \n{rows}")

# %%
CC_PATH="/home/juanolon/fro-bs/documents/Liabilities/JPS/Cards/Raika/2026-03-Kreditkartenabrechnung-20260325.pdf"

# %%
from IPython.display import display
with pdfplumber.open(CC_PATH) as pdf:
    print(f"pages: {len(pdf.pages)}")
    for i, page in enumerate(pdf.pages):
        image = page.to_image(resolution=150, antialias=True)
        image.debug_tablefinder(table_settings={})
        display(image)

# %%
from decimal import Decimal
for i, page in enumerate(pdf.pages):
    table = page.extract_table(table_settings={})
    table = table[1:]
    print(f"table without header: {table[0]}")
    if i ==  0:
        table = table[2:]
    else:
        table = table[1:]
    print(f"table without first: {table[0]}")

    total = 0
    for row in table:
        if row[0] is not None:
            raw = row[5].replace("EUR", "").replace(".", "").replace(",", ".")
            if raw != "":
                amount = Decimal(raw.strip())
                print(f"Amount: {amount}")
                total += amount
    
    print(f"page total: {total}")

# %%
settings = {
    "horizontal_strategy": "text",
    "intersection_tolerance": 5,
    "snap_tolerance": 8,
}
with pdfplumber.open(CC_PATH) as pdf:
    first_page = pdf.pages[0]

    header = first_page.crop(
        (
            page.width / 2,
            0,
            page.width,
            page.height/3,
        )
    )

    display(header.to_image(resolution=150, antialias=True).debug_tablefinder(settings))

    # table = header.extract_table()
    # print(f"table: \n{table}")

    # text = header.extract_text()
    # print(f"text: \n{text}")
    #
    #
    # lines = header.extract_text_lines()
    # print(f"lines: \n{lines}")
    text = header.extract_text_simple()
    print(f"text: \n{text}")

# %%
match = re.search(r"Datum[:\s]+(\d{2}\.\d{2}\.\d{4})", text)
if match:
    datum = match.group(1)
    print(datum)  # e.g. "25.03.2026"
