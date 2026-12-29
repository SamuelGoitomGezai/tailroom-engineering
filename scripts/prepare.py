"""Read the pinned UCI workbook into anonymous baskets. No customer fields."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
import json
import re
import xml.etree.ElementTree as ET

SOURCE = Path("data/retail.zip")
CHECKSUM = "f5385cbb54bbebf7196389109c6b0621faab0c304e3702548165e71c84aede8b"
if sha256(SOURCE.read_bytes()).hexdigest() != CHECKSUM:
    raise ValueError("Unexpected UCI archive. Check source version.")
ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
orders = defaultdict(set)
dates = {}
names = defaultdict(Counter)
with ZipFile(SOURCE) as archive, ZipFile(BytesIO(archive.read("Online Retail.xlsx"))) as book:
    shared = ["".join(x.itertext()) for x in ET.fromstring(book.read("xl/sharedStrings.xml"))]
    with book.open("xl/worksheets/sheet1.xml") as sheet:
        for _, row in ET.iterparse(sheet):
            if row.tag != ns + "row" or row.get("r") == "1":
                continue
            fields = {}
            for cell in row:
                key = cell.get("r")[0]
                if key not in "ABCDEF":
                    continue
                value = cell.findtext(ns + "v")
                if value:
                    fields[key] = shared[int(value)] if cell.get("t") == "s" else value
            row.clear()
            if len(fields) != 6:
                continue
            doc, sku, title, quantity, when, price = (fields[k] for k in "ABCDEF")
            if not doc.isdigit() or not re.fullmatch(r"[0-9]{5}[A-Za-z]*", sku):
                continue
            if float(quantity) <= 0 or float(price) <= 0:
                continue
            day = (date(1899, 12, 30) + timedelta(days=int(float(when)))).isoformat()
            if doc in dates and dates[doc] != day:
                raise ValueError("Order spans dates")
            dates[doc] = day
            orders[doc].add(sku)
            if day < "2011-10-01":
                names[sku][" ".join(title.split()).title()] += 1

out = dict(names={s:c.most_common(1)[0][0] for s,c in names.items()},
           orders=sorted((dates[k], sorted(v)) for k,v in orders.items()))
Path("data/baskets.json").write_text(json.dumps(out))
print(len(orders), "baskets,",len(names),"training SKUs")
