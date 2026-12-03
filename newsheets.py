"""--setup: turn two blank Google Sheets into a new VAT sheet and Stock Sheet.

The sheets are made by you (so you own them) and shared with the service account; a
service account can't own files itself. Each gets the same layout as the originals:
headers, a table with a coloured header and banded rows, frozen header row, column widths,
£ and date formats - and on the VAT sheet the MARGIN and VAT DUE formulas, which each new
sale's row copies from the row above. Their IDs are then saved in .env.
"""
import json
import re

from common import confirm

GBP = {"type": "CURRENCY", "pattern": "[$£-809]#,##0.00"}
WHITE, PALE = {"red": 1, "green": 1, "blue": 1}, {"red": 0.965, "green": 0.973, "blue": 0.976}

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
# Margin is price paid minus cost; VAT due under the margin scheme is 1/6 of the margin.
VAT_FORMULAS = {"I2": "=G2-E2", "J2": "=0.1667*I2"}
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


def set_up(ws, columns, table_name, header_colour, formulas=None):
    """Lay out blank worksheet `ws` (see layout_requests) and write its headers and formulas."""
    sh = ws.spreadsheet
    # UK locale, so £ prices and dd/mm/yyyy dates are read the way the script writes them.
    sh.batch_update({"requests": [{"updateSpreadsheetProperties": {
        "properties": {"locale": "en_GB", "timeZone": "Europe/London"}, "fields": "locale,timeZone"}}]})
    ws.update([[name for name, *_ in columns]], "A1")
    sh.batch_update({"requests": layout_requests(ws, columns, table_name, header_colour)})
    if formulas:
        ws.batch_update([{"range": cell, "values": [[f]]} for cell, f in formulas.items()],
                        value_input_option="USER_ENTERED")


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
    """Write the sheet IDs to .env, after checking before replacing different ones."""
    if path.exists():
        old = path.read_text(encoding="utf-8")
        if vat_id in old and stock_id in old:
            return
        print(f"\n.env already has sheet IDs in it:\n{old.strip()}")
        if not confirm("Replace them with the new sheets' IDs? (copy the old ones above if you may need them)",
                       default=False):
            print(f"  .env not changed. The new IDs are:\n  VAT_SHEET_ID={vat_id}\n  STOCK_SHEET_ID={stock_id}")
            return
    path.write_text("# The Google Sheets this script records sales in: the long ID in each sheet's URL,\n"
                    "# docs.google.com/spreadsheets/d/<ID>/edit\n"
                    f"VAT_SHEET_ID={vat_id}\nSTOCK_SHEET_ID={stock_id}\n", encoding="utf-8")
    print("  Saved the sheet IDs in .env.")


def run(gc, creds_path, env_path):
    """Set up a new VAT sheet and Stock Sheet from two blank sheets, and save their IDs."""
    robot = json.loads(creds_path.read_text(encoding="utf-8"))["client_email"]
    print("Set up a new VAT sheet and Stock Sheet.\n"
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
    set_up(vat, VAT_COLUMNS, "VAT", {"red": 0.208, "green": 0.408, "blue": 0.329}, VAT_FORMULAS)
    print("  VAT sheet set up.")
    set_up(stock, STOCK_COLUMNS, "Stock", {"red": 0.384, "green": 0.431, "blue": 0.478})
    print("  Stock Sheet set up.")
    save_ids(env_path, vat.spreadsheet.id, stock.spreadsheet.id)
    print("\nDone. Add your stock to the Stock Sheet, then run the script as usual to record sales.")
