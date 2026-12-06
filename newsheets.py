"""--setup: turn two blank Google Sheets into an example VAT sheet and Stock Sheet.

This is for trying the script out or showing it off (the same example sheets are also in
the examples folder as Excel files, to import into Google Sheets by hand; see export_examples): the sheets get the same layout as the
originals (headers, a table with a coloured header and banded rows, frozen header row, column
widths, £ and date formats, and the MARGIN and VAT DUE formulas) and are filled with made-up
example stock and sales (see EXAMPLE_STOCK and EXAMPLE_SALES). Their IDs are then saved in .env.

The examples folder also has made-up orders to record on them: an eBay report and a Shopify
export (copied into ebaycsv and shopifycsv here; see copy_example_reports) and two copied Vinted
pages. reports.py won't record those example reports into any other sheets.

The sheets are made by you (so you own them) and shared with the service account; a
service account can't own files itself.
"""
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

from common import confirm

EXAMPLES = Path(__file__).parent / "examples"
# The example reports, and the platform folder each goes in to be recorded.
EXAMPLE_REPORTS = {"eBay-OrdersReport-EXAMPLE.csv": "ebaycsv", "orders_export_EXAMPLE.csv": "shopifycsv"}
GBP = {"type": "CURRENCY", "pattern": "[$£-809]#,##0.00"}
WHITE, PALE = {"red": 1, "green": 1, "blue": 1}, {"red": 0.965, "green": 0.973, "blue": 0.976}
VAT_HEADER = {"red": 0.208, "green": 0.408, "blue": 0.329}  # the header colours of the originals
STOCK_HEADER = {"red": 0.384, "green": 0.431, "blue": 0.478}

# (header, width in pixels, number format, extra cell format); the VAT headers are the ones
# common.VAT_LABELS looks for (spelling included), and the column order is the original's.
VAT_COLUMNS = [
    ("Item Numer (Reciept Number)", 233, None, {}),
    ("DATE BOUGHT", 242, {"type": "DATE", "pattern": "dd/mm/yy"}, {"horizontalAlignment": "RIGHT"}),
    ("ITEM", 574, None, {}),
    ("NAME OF SELLER", 347, None, {}),
    ("COST OF ITEM", 142, GBP, {}),
    ("DATE SOLD", 118, {"type": "DATE", "pattern": "dd/mm/yyyy"}, {}),
    ("PRICE PAID", 119, GBP, {}),
    ("NAME OF BUYER", 202, None, {}),
    ("MARGIN ON SALE", 164, GBP, {}),
    ("VAT DUE", 163, GBP, {}),
]


def vat_formulas(row):
    """MARGIN ON SALE (price paid minus cost) and VAT DUE (1/6 of the margin, the margin
    scheme rate) for VAT row `row`; each new sale's row copies them from the row above."""
    return [f"=G{row}-E{row}", f"=0.1667*I{row}"]

# The Stock Sheet is read by position, columns A-H (see common.py).
STOCK_COLUMNS = [
    ("Item", 581, None, {}),
    ("Date Purchased", 180, {"type": "DATE", "pattern": "dd/mm/yyyy"}, {}),
    ("Purchase Price", 180, GBP, {}),
    ("Name Of Seller", 180, None, {}),
    ("Purchase Receipt (Y/N)", 273, None, {}),
    ("Date Sold", 212, {"type": "DATE", "pattern": "dd/mm/yyyy"}, {}),
    ("Sold Price", 174, GBP, {}),
    ("Name Of Buyer", 258, None, {}),
]

# Made-up example data; every name is fictional. Stock Sheet rows: item, date purchased,
# purchase price, seller, receipt, then date sold, sold price and buyer once sold.
EXAMPLE_STOCK = [
    ["Super Kart Racer - Nintendo Wii Game Boxed w/ Manual", "02/09/2026", "2.00", "Car Boot Sale", "#101",
     "14/09/2026", "6.50", "Sam Taylor"],
    ["Space Quest Adventures - Sony PS3 Game Boxed", "02/09/2026", "1.50", "Car Boot Sale", "#101"],
    ["Retro Handheld Console - Boxed", "05/09/2026", "18.00", "Example Trader", "#102",
     "20/09/2026", "35.00", "Alex Morgan"],
    ["Space Quest Adventures - Sony PS3 Game Boxed", "05/09/2026", "1.00", "Example Trader", "#102"],
    ["Football Trading Card - Striker Rookie Gold /50", "10/09/2026", "12.00", "Card Fair", "#103",
     "25/09/2026", "9.00", "Jordan Lee"],
    ["Blu-ray Film Collection - Disc 1", "12/09/2026", "0.50", "Charity Shop", "#104",
     "30/09/2026", "3.00", "Chris Patel"],
    ["Blu-ray Film Collection - Disc 2", "12/09/2026", "0.50", "Charity Shop", "#104",
     "30/09/2026", "3.00", "Chris Patel"],
    ["Squishy Stress Ball - Random Colour", "01/10/2026", "1.20", "Wholesale Supplier", "#105"],
    ["Squishy Stress Ball - Random Colour", "01/10/2026", "1.20", "Wholesale Supplier", "#105"],
    ["Puzzle Platformer 2 - Nintendo Switch Game", "03/10/2026", "8.00", "Online Auction", "#106"],
    ["Racing Wheel Controller - Sony PS3", "03/10/2026", "6.00", "Online Auction", "#106",
     "15/10/2026", "15.00", "Riley Evans"],
    ["Football Trading Card - Midfielder Silver /99", "10/10/2026", "4.00", "Card Fair", "#107"],
    ["Classic Arcade Collection - Xbox 360 Game", "12/10/2026", "1.00", "Car Boot Sale", "#108"],
    ["Football Trading Card - Defender Bronze /199", "10/10/2026", "2.00", "Card Fair", "#107"],
    ["Super Kart Racer 2 - Nintendo Wii Game Boxed", "14/10/2026", "2.50", "Car Boot Sale", "#109"],
    ["Handheld Console Carry Case - Black", "14/10/2026", "1.50", "Car Boot Sale", "#109"],
]
# VAT sheet rows (A-H; the formulas go in I and J), showing what each part of the script does:
EXAMPLE_SALES = [
    # Sales recorded from the stock above (purchase details pulled in from its row)...
    ["#101", "02/09/2026", "Super Kart Racer - Nintendo Wii Game Boxed w/ Manual", "Car Boot Sale", "2.00",
     "14/09/2026", "6.50", "Sam Taylor"],
    ["#102", "05/09/2026", "Retro Handheld Console - Boxed", "Example Trader", "18.00",
     "20/09/2026", "35.00", "Alex Morgan"],
    # ...one sold at a loss...
    ["#103", "10/09/2026", "Football Trading Card - Striker Rookie Gold /50", "Card Fair", "12.00",
     "25/09/2026", "9.00", "Jordan Lee"],
    # ...two rows that were really one listing (try --merge on them)...
    ["#104", "12/09/2026", "Blu-ray Film Collection - Disc 1", "Charity Shop", "0.50",
     "30/09/2026", "3.00", "Chris Patel"],
    ["#104", "12/09/2026", "Blu-ray Film Collection - Disc 2", "Charity Shop", "0.50",
     "30/09/2026", "3.00", "Chris Patel"],
    ["#106", "03/10/2026", "Racing Wheel Controller - Sony PS3", "Online Auction", "6.00",
     "15/10/2026", "15.00", "Riley Evans"],
    # ...and one entered as not in stock, though it is in the Stock Sheet (try --fill on it).
    ["", "", "Puzzle Platformer 2 - Nintendo Switch Game", "", "", "02/11/2026", "20.00", "Casey Brown"],
]


def layout_requests(ws, columns, table_name, header_colour):
    """Requests giving worksheet `ws` its headers' look, column formats and widths, a frozen
    header row and a table over the whole sheet."""
    sid, rows = ws.id, ws.row_count
    requests = [{"updateSheetProperties": {
        "properties": {"sheetId": sid, "gridProperties": {"frozenRowCount": 1, "columnCount": len(columns)}},
        "fields": "gridProperties.frozenRowCount,gridProperties.columnCount"}}]
    for c, (_, width, number, extra) in enumerate(columns):
        column = {"sheetId": sid, "startColumnIndex": c, "endColumnIndex": c + 1}
        requests.append({"updateDimensionProperties": {
            "range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": c, "endIndex": c + 1},
            "properties": {"pixelSize": width}, "fields": "pixelSize"}})
        fmt = {**({"numberFormat": number} if number else {}), **extra}
        if fmt:
            requests.append({"repeatCell": {"range": {**column, "startRowIndex": 1, "endRowIndex": rows},
                                            "cell": {"userEnteredFormat": fmt},
                                            "fields": ",".join(f"userEnteredFormat.{f}" for f in fmt)}})
    requests.append({"repeatCell": {
        "range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": 1, "startColumnIndex": 0, "endColumnIndex": len(columns)},
        "cell": {"userEnteredFormat": {"textFormat": {"bold": True}, "horizontalAlignment": "CENTER"}},
        "fields": "userEnteredFormat.textFormat.bold,userEnteredFormat.horizontalAlignment"}})
    requests.append({"addTable": {"table": {
        "name": table_name,
        "range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": rows, "startColumnIndex": 0, "endColumnIndex": len(columns)},
        "rowsProperties": {"headerColorStyle": {"rgbColor": header_colour},
                           "firstBandColorStyle": {"rgbColor": WHITE}, "secondBandColorStyle": {"rgbColor": PALE}},
    }}})
    return requests


def set_up(ws, columns, table_name, header_colour, rows, formulas=None):
    """Lay out blank worksheet `ws` (see layout_requests) and write its headers and `rows`,
    each followed by formulas(row number) if given."""
    sh = ws.spreadsheet
    # UK locale, so £ prices and dd/mm/yyyy dates are read the way the script writes them.
    sh.batch_update({"requests": [{"updateSpreadsheetProperties": {
        "properties": {"locale": "en_GB", "timeZone": "Europe/London"}, "fields": "locale,timeZone"}}]})
    # Thin borders round the headers and example rows, as rows the script adds get (see common.new_row_requests).
    line = {"style": "SOLID"}
    borders = {"updateBorders": {
        "range": {"sheetId": ws.id, "startRowIndex": 0, "endRowIndex": len(rows) + 1,
                  "startColumnIndex": 0, "endColumnIndex": len(columns)},
        **{side: line for side in ("top", "bottom", "left", "right", "innerHorizontal", "innerVertical")}}}
    sh.batch_update({"requests": layout_requests(ws, columns, table_name, header_colour) + [borders]})
    # As if typed in, so the dates and prices become real dates and numbers.
    ws.update(sheet_values(columns, rows, formulas), "A1", value_input_option="USER_ENTERED")


def sheet_values(columns, rows, formulas=None):
    """The headers, then each of `rows` padded to the columns and followed by formulas(row
    number) if given."""
    width = len(columns) - (2 if formulas else 0)
    return [[name for name, *_ in columns]] + [
        (row + [""] * width)[:width] + (formulas(n) if formulas else []) for n, row in enumerate(rows, start=2)]


def open_blank(gc, what, robot):
    """Ask for a blank sheet's link until it can be opened and is empty; its first worksheet,
    renamed Sheet1."""
    while True:
        link = input(f"\nLink (or ID) of the blank sheet for the {what}: ").strip()
        match = re.search(r"/d/([\w-]+)", link)
        key = match.group(1) if match else link
        if not re.fullmatch(r"[\w-]{20,}", key):
            print("  That doesn't look like a Google Sheets link.")
            continue
        try:
            sh = gc.open_by_key(key)
        except Exception:
            print(f"  Couldn't open it. Share it with {robot} as an Editor, then try again.")
            continue
        if any(any(ws.get_all_values()) for ws in sh.worksheets()):
            print(f"  '{sh.title}' already has something in it. Use a new, blank sheet"
                  " - setup never changes a sheet with data in it.")
            continue
        ws = sh.sheet1
        if ws.title != "Sheet1":
            ws.update_title("Sheet1")
        return ws


def save_ids(path, vat_id, stock_id):
    """Write the sheet IDs to .env, after checking before replacing different ones. The rest of
    .env (e.g. GOOGLE_CREDENTIALS) is kept as it was."""
    new = {"VAT_SHEET_ID": vat_id, "STOCK_SHEET_ID": stock_id}

    def key(line):
        return line.partition("=")[0].strip()

    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    old = [line for line in lines if key(line) in new]
    if old:
        if all(line.partition("=")[2].strip().strip("\"'") == new[key(line)] for line in old):
            return
        print("\n.env already has sheet IDs in it:\n  " + "\n  ".join(old))
        if not confirm("Replace them with the new sheets' IDs? (copy the old ones above if you may need them)",
                       default=False):
            print(f"  .env not changed. The new IDs are:\n  VAT_SHEET_ID={vat_id}\n  STOCK_SHEET_ID={stock_id}")
            return
    if not lines:
        lines = ["# The Google Sheets this script records sales in: the long ID in each sheet's URL,",
                 "# docs.google.com/spreadsheets/d/<ID>/edit"]
    # The new IDs go where the first old one was (or at the end); every other line stays.
    at = next((i for i, line in enumerate(lines) if key(line) in new), len(lines))
    kept = [line for line in lines if key(line) not in new]
    kept[at:at] = [f"{k}={v}" for k, v in new.items()]
    path.write_text("\n".join(kept) + "\n", encoding="utf-8")
    print("  Saved the sheet IDs in .env.")


def run(gc, creds_path, env_path):
    """Set up a new VAT sheet and Stock Sheet from two blank sheets, and save their IDs."""
    robot = json.loads(creds_path.read_text(encoding="utf-8"))["client_email"]
    print("Set up an example VAT sheet and Stock Sheet, filled with made-up stock and sales.\n"
          "1. Make two new, blank Google Sheets in your own Google Drive (e.g. at sheets.new),\n"
          "   named for example 'VAT' and 'Stock Sheet'.\n"
          f"2. Share each one with {robot} as an Editor.\n"
          "3. Paste each sheet's link below.")
    vat = open_blank(gc, "VAT sheet", robot)
    stock = open_blank(gc, "Stock Sheet", robot)
    if vat.spreadsheet.id == stock.spreadsheet.id:
        raise SystemExit("Those are the same sheet - the VAT sheet and Stock Sheet need one each.")
    if not confirm(f"Set up '{vat.spreadsheet.title}' as the VAT sheet and"
                   f" '{stock.spreadsheet.title}' as the Stock Sheet?"):
        raise SystemExit("Nothing changed.")
    set_up(vat, VAT_COLUMNS, "VAT", VAT_HEADER, EXAMPLE_SALES, vat_formulas)
    print(f"  VAT sheet set up, with {len(EXAMPLE_SALES)} example sales.")
    set_up(stock, STOCK_COLUMNS, "Stock", STOCK_HEADER, EXAMPLE_STOCK)
    print(f"  Stock Sheet set up, with {len(EXAMPLE_STOCK)} example items.")
    save_ids(env_path, vat.spreadsheet.id, stock.spreadsheet.id)
    copy_example_reports()
    print("\nDone. Things to try:\n"
          "  record_sales.py --ebay      record the example eBay orders\n"
          "  record_sales.py --shopify   record the example Shopify orders\n"
          "  record_sales.py             Vinted: open examples\\vinted-sale-EXAMPLE.txt (or the bundle\n"
          "                              one) and press Ctrl+A, Ctrl+C while the script waits\n"
          "  record_sales.py --fill      match the Puzzle Platformer 2 sale to its stock row\n"
          "  record_sales.py --merge     combine the two Blu-ray rows into one listing")


def copy_example_reports():
    """Copy the example eBay and Shopify reports into their folders, ready to record. Not where
    a real report is waiting: the newest report is the one read, so the example would hide it."""
    for name, folder in EXAMPLE_REPORTS.items():
        target = EXAMPLES.parent / folder
        waiting = [p.name for p in target.glob("*.csv") if "example" not in p.name.lower()]
        if waiting:
            print(f"  {folder} already has a report ({', '.join(waiting)}), so the example one wasn't"
                  f" copied there. To try it, move that out and copy examples\\{name} in.")
            continue
        target.mkdir(exist_ok=True)
        shutil.copy2(EXAMPLES / name, target / name)
        print(f"  Copied the example orders to {folder}\\{name}.")


def export_examples(folder):
    """Save the example sheets as Excel files in `folder`, to import into Google Sheets by hand.

    Run `python newsheets.py` to make them again after changing the example data (needs the
    openpyxl package: pip install openpyxl; the script itself doesn't). Cells are styled one by
    one (header colour, banded rows, borders) rather than as an Excel table, so the look
    survives the import into Google Sheets.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    def hex_colour(c):
        return "".join(f"{round(c[k] * 255):02X}" for k in ("red", "green", "blue"))

    def excel_format(number):
        if not number:
            return None
        return '"£"#,##0.00' if number["type"] == "CURRENCY" else number["pattern"]

    line = Side(style="thin")
    border = Border(top=line, bottom=line, left=line, right=line)
    band = PatternFill("solid", fgColor=hex_colour(PALE))
    folder.mkdir(exist_ok=True)
    for name, columns, rows, formulas, header in (
            ("Example VAT sheet", VAT_COLUMNS, EXAMPLE_SALES, vat_formulas, VAT_HEADER),
            ("Example Stock Sheet", STOCK_COLUMNS, EXAMPLE_STOCK, None, STOCK_HEADER)):
        book = Workbook()
        ws = book.active
        ws.title = "Sheet1"
        ws.freeze_panes = "A2"
        for r, row in enumerate(sheet_values(columns, rows, formulas), start=1):
            for c, (value, (_, width, number, extra)) in enumerate(zip(row, columns), start=1):
                cell = ws.cell(r, c)
                if r == 1:
                    cell.value = value
                    cell.font = Font(bold=True, color="FFFFFF")
                    cell.fill = PatternFill("solid", fgColor=hex_colour(header))
                    cell.alignment = Alignment(horizontal="center")
                    ws.column_dimensions[cell.column_letter].width = width / 7  # pixels to Excel's width
                else:
                    # Dates and prices as real dates and numbers, as they would be typed in.
                    if number and value and not str(value).startswith("="):
                        value = datetime.strptime(value, "%d/%m/%Y") if number["type"] == "DATE" else float(value)
                    cell.value = value or None
                    if number:
                        cell.number_format = excel_format(number)
                    if extra.get("horizontalAlignment"):
                        cell.alignment = Alignment(horizontal=extra["horizontalAlignment"].lower())
                    if r % 2 == 0:
                        cell.fill = band
                cell.border = border
        book.save(folder / f"{name}.xlsx")
        print(f"Saved {folder / name}.xlsx")


if __name__ == "__main__":
    export_examples(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "examples")
