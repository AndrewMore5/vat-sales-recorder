"""Record sales in the VAT sheet and mark them sold in the Stock Sheet.

This is the script to run. It opens both sheets, fills in details added to the
Stock Sheet since sales were entered, then records new sales from Vinted
(vinted.py), or from eBay (ebay.py) or Shopify (shopify.py) when asked. Code
shared by every platform is in common.py. eBay and Shopify sales come from an orders
report downloaded into the ebaycsv or shopifycsv folder (reports.py); see SETUP.md.

Run with --ebay or --shopify to record sales from that platform instead of Vinted.
Run with --test to use the newest "Copy of ..." of each sheet instead.
Run with --merge to combine VAT rows that were one listing into a single row.
Run with --fill to match VAT rows entered as not in stock to the Stock Sheet.
Run with --setup to turn two blank sheets into a new VAT sheet and Stock Sheet (newsheets.py).
"""
import difflib
import re
import sys
import time
from pathlib import Path

import gspread
from gspread.exceptions import APIError
from gspread.http_client import HTTPClient

import ebay
import newsheets
import shopify
import vinted
from common import (VAT_LABELS, SalesBook, ask, ask_price, autofill_rows, can_be_this_sale, combine, confirm,
                    confirm_save, earliest_date, linked_stock_rows, match_ranker, money, parse_picks, pence,
                    pick_stock_rows, pounds, print_stock_updates, print_vat_row, purchase_details, sheet_tables,
                    stock_details, stock_item, stock_sale_updates, vat_records, words, write_stock_updates,
                    write_vat_cells)

HERE = Path(__file__).parent
SETTINGS = HERE / ".env"  # the sheet IDs, and optionally where the key is; see .env.example
TAB = "Sheet1"
FILL_PAGE = 20  # VAT rows listed at a time by --fill


def read_settings():
    """The KEY=value lines in .env ({} if there's no .env)."""
    settings = {}
    if SETTINGS.exists():
        for line in SETTINGS.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#"):
                settings[key.strip()] = value.strip().strip("\"'")
    return settings


def credentials_path():
    """The Google service account key: GOOGLE_CREDENTIALS in .env if set (a full path, or one
    relative to this folder), or else service_account.json in this folder."""
    path = HERE / (read_settings().get("GOOGLE_CREDENTIALS") or "service_account.json")
    if not path.exists():
        raise SystemExit(f"No Google service account key at {path}. See the README's setup steps"
                         " (or set GOOGLE_CREDENTIALS in .env to where the key is).")
    return path


def sheet_ids():
    """The VAT sheet's and Stock Sheet's IDs, from .env."""
    if not SETTINGS.exists():
        raise SystemExit("No .env file: run with --setup to make new sheets, or copy .env.example"
                         " to .env and put in your sheet IDs.")
    settings = read_settings()
    ids = [settings.get(key, "") for key in ("VAT_SHEET_ID", "STOCK_SHEET_ID")]
    if not all(ids) or any(i.startswith("your-") for i in ids):
        raise SystemExit("Put your VAT_SHEET_ID and STOCK_SHEET_ID in .env (see .env.example).")
    return ids


class PatientClient(HTTPClient):
    """Talks to Google Sheets, waiting and trying again when Google says to slow down.

    Google allows 60 changes a minute, and each sale saved takes 3, so saving quickly
    (e.g. through many not-in-stock Shopify items) can hit the limit. Busy or briefly
    unavailable servers are retried the same way. The limit counts changes over the last
    minute, so waiting less than about 30 seconds rarely helps.
    """
    def request(self, *args, **kwargs):
        for wait in (30, 30, 60, 60):
            try:
                return super().request(*args, **kwargs)
            except APIError as e:
                if e.code not in (429, 500, 502, 503):
                    raise
                why = "Google's limit of changes per minute reached" if e.code == 429 else "Google Sheets is busy"
                print(f"  ({why} - waiting {wait} seconds, then carrying on.)")
                time.sleep(wait)
        return super().request(*args, **kwargs)


def merge_rows(vat, vat_cols):
    """--merge: combine VAT rows that were really one listing (e.g. 4 BT discs entered
    separately) into one row with the total cost and price; the other rows are removed.
    The Stock Sheet isn't touched - each stock row keeps its own sold price."""
    tables = sheet_tables(vat)
    print("Merge VAT rows that belong to one listing into a single row.")
    while True:
        values = vat.get_all_values()
        # Rows are removed from the table's columns only, so anything beside it stays put.
        first, last = next(((t["range"].get("startColumnIndex", 0), t["range"]["endColumnIndex"]) for t in tables
                            if t["range"].get("startColumnIndex", 0) <= min(vat_cols) < t["range"]["endColumnIndex"]),
                           (0, len(values[0]) if values else 0))
        choice = input("\nVAT row numbers to merge (e.g. 72-75 or 40,41,43) - Enter to finish: ").strip()
        if not choice:
            break
        nums = sorted(parse_picks(choice, len(values)) or [])
        if len(nums) < 2 or nums[0] < 2:
            print("  Give at least two row numbers below the header row.")
            continue
        all_recs = vat_records(values, vat_cols)
        recs = [all_recs[n] for n in nums]
        for n, r in zip(nums, recs):
            print(f"  Row {n}: {r[2]} | {r[0] or '-'} | cost {r[4] or '-'} | sold {r[5] or '-'} for {r[7] or '-'} to {r[6] or '-'}")
        if len({r[6].lower() for r in recs}) > 1 or len({r[5] for r in recs}) > 1:
            print("  WARNING: these rows don't all have the same buyer and date sold.")

        item = ask("ITEM for the merged row (Enter keeps the first)", recs[0][2])
        price = ask_price("PRICE PAID for the whole listing (Enter for the total)",
                          pounds(sum(pence(r[7]) for r in recs))[1:])
        costs = [pence(r[4]) for r in recs]
        receipts, bought, sellers = combine([(r[0], r[1], r[3]) for r in recs])
        row = [receipts, bought, item, sellers, pounds(sum(costs)) if any(costs) else "",
               recs[0][5], recs[0][6], price]
        print_vat_row(f"Row {nums[0]} becomes", row)
        if not all(costs):
            print("  Note: some of these rows had no cost, so the total cost may be too low.")
        print(f"Rows {', '.join(map(str, nums[1:]))} will be removed.")
        if not confirm("Merge?"):
            print("  Not merged.")
            continue

        # The merged row replaces the first one, then the others are removed - bottom row first,
        # so the row numbers stay right.
        write_vat_cells(vat, vat_cols, {nums[0]: list(enumerate(row))}, [
            {"deleteRange": {"range": {"sheetId": vat.id, "startRowIndex": n - 1, "endRowIndex": n,
                                       "startColumnIndex": first, "endColumnIndex": last},
                             "shiftDimension": "ROWS"}}
            for n in reversed(nums[1:])])
        print("  Merged.")


def fill_rows(vat, vat_cols, stock_ws, stock):
    """--fill: match VAT rows entered as not in stock to the Stock Sheet.

    Matches the row's item to the Stock Sheet (several rows can be picked for one listing),
    fills in the row's blank receipt, date bought, seller and cost, and marks the stock rows
    sold with the price split by cost. Cells that already have a value are kept.

    The rows are listed FILL_PAGE at a time (+ shows the next ones), so a long list doesn't
    scroll out of the terminal; typing words lists only the rows whose item has them all.
    """
    used = set()  # stock rows matched this run
    search, start = "", 0
    while True:
        recs = vat_records(vat.get_all_values(), vat_cols)
        # Rows already linked to their stock rows are completed by autofill_rows when the script
        # starts (once the Stock Sheet has the details), so only unlinked ones are listed.
        linked = linked_stock_rows(stock, recs)
        # A missing receipt number alone doesn't count: the stock row may have none to copy
        # (e.g. a Vinted order number instead of #123), and the row would never leave the list.
        missing = [n for n, r in recs.items() if r[2] and not all((r[1], r[3], r[4])) and n not in linked]
        if search:
            missing = [n for n in missing if all(w in recs[n][2].lower() for w in search.lower().split())]
        if start >= len(missing):  # e.g. the last page's rows have all been filled in
            start = 0
        page = missing[start:start + FILL_PAGE]
        print(f"\n{len(missing)} VAT row(s) not matched to the Stock Sheet"
              + (f' with "{search}" in the item' if search else "")
              + (f", showing {start + 1}-{start + len(page)}" if len(page) < len(missing) else "") + ":")
        for n in page:
            print(f"  Row {n}: {recs[n][2]} | sold {recs[n][5] or '-'} for {recs[n][7] or '-'} to {recs[n][6] or '-'}")
        if not missing:
            print("  None.")
        more = start + FILL_PAGE < len(missing)
        choice = input("VAT row number to fill in, or words to search the list"
                       + (", + for the next ones" if more else ", + to go back to the start" if start else "")
                       + (", - to show them all again" if search else "") + " - Enter to finish: ").strip()
        if not choice:
            break
        if choice == "+":
            start = start + FILL_PAGE if more else 0
            continue
        if choice == "-":
            search, start = "", 0
            continue
        if not choice.isdigit():
            search, start = choice, 0
            continue
        n = int(choice)
        if n not in recs or not recs[n][2]:
            print("  That isn't a VAT row with an item.")
            continue
        r = recs[n]
        if all((r[1], r[3], r[4])):
            # Already matched: picking again would mark another stock row sold for the same sale.
            print(f"  Row {n} already has its date bought, seller and cost, so it's been matched before."
                  + ("" if r[0] else " (It has no receipt number: add one by hand if the stock row has none.)"))
            if not confirm("  Match it to more stock rows anyway?", default=False):
                continue
        item, date_sold, buyer, price = r[2], r[5], r[6], money(r[7]) or ""
        taken = taken_by_other_sales(stock, recs, linked, n)
        info = stock_item(stock, item, pick_stock_rows(stock, item, date_sold, buyer, used | taken))
        if not info["rows"]:
            print("  Not matched - nothing changed.")
            continue
        details = purchase_details(stock, info)  # receipt, date bought, seller, cost
        fills = [(k, v) for k, v in zip((0, 1, 3, 4), details) if v and not r[k]]
        updates = stock_sale_updates(stock, info, date_sold, buyer, price)

        print(f"\nVAT row {n}: " + (", ".join(f"{VAT_LABELS[k]} = {v}" for k, v in fills) or "nothing to fill in"))
        print_stock_updates(info["rows"], updates)
        if not confirm_save(details[1], date_sold):
            continue
        if fills:
            write_vat_cells(vat, vat_cols, {n: fills})
        write_stock_updates(stock_ws, stock, updates)
        used.update(info["rows"])
        print("  Saved.")
        if len(info["rows"]) == 1:  # one stock item (not a bundle): offer the same item's other sales that day
            unmatched = [m for m, x in recs.items() if m != n and x[2] and not all((x[1], x[3], x[4]))
                         and m not in linked]  # every unmatched row, not just those the search shows
            fill_same_day(vat, vat_cols, stock_ws, stock, recs, item, info["rows"][0], date_sold, unmatched, used)


def taken_by_other_sales(stock, recs, linked, n):
    """Stock rows already sold to VAT row n's buyer on its date that belong to the buyer's other,
    already matched VAT rows that day - so they aren't offered for row n.

    (The match list shows stock sold to the same buyer, in case the Stock Sheet was filled in
    first; but if the buyer's other sales that day already account for those stock rows - e.g.
    their 2 Pink Nice Ice Babies, when row n is their Blue one - they aren't this sale.)
    Rows linked to another VAT row are always taken. The rest are taken when the buyer's
    matched-but-unlinked VAT rows that day are at least as many as them, so it's certain.
    """
    r = recs[n]
    buyer, day = r[6].strip().lower(), r[5]
    if not buyer or not day:
        return set()
    sold = {i for i, s in enumerate(stock) if s[7].strip().lower() == buyer and s[5] == day}
    others = [m for m, x in recs.items() if m != n and x[6].strip().lower() == buyer and x[5] == day
              and all((x[1], x[3], x[4]))]  # the buyer's other sales that day that are already matched
    taken = {i for m in others for i in linked.get(m, [])} & sold
    unlinked = [m for m in others if m not in linked]
    rest = sold - taken
    return taken | (rest if rest and len(unlinked) >= len(rest) else set())


def fill_same_day(vat, vat_cols, stock_ws, stock, recs, item, picked, date_sold, unmatched, used):
    """After VAT row n is matched to stock row `picked`, offer to match the other unmatched VAT
    rows sold the same day that are the same stock item, each to its own unsold stock row of
    that name (oldest bought first), e.g. 12 lanterns sold on 12/10 in different colours.

    A VAT row counts as the same item when its item has every word of the picked stock name
    (extra words like a colour are fine) and that's the stock name it matches best. So
    "... Purple w/ Sticker Sheet" and "... w/ Sticker Sheet - Random Colour" both go to
    "... w/ Sticker Sheet", but a lantern without the sticker sheet doesn't, and nor does
    "NeeDoh Sticker Sheet - Christmas" (no "Jack-Glow Lantern").
    A row with the same title as the one just matched (`item`) always counts, so the same choice
    is offered for it - e.g. "... w/ Sticker Sheet" sales matched to the plain lantern stock once
    the sticker-sheet ones have run out.
    """
    name = stock[picked][0].strip().lower()
    names, score = match_ranker(stock)
    same_name = [i for i, r in enumerate(stock) if r[0].strip().lower() == name]
    name_words = words(stock[picked][0])

    def spelt_as_stock(title):
        """The title's words, with near spellings of the stock name's words ("color" for
        "colour", "grey" for "gray") changed to the stock name's spelling."""
        return {next((s for s in name_words if len(w) >= 4 and len(s) >= 4
                      and difflib.SequenceMatcher(None, w, s).ratio() >= 0.8), w) for w in words(title)}
    picked_title = spelt_as_stock(item)

    def best_is_this_item(title):
        q = spelt_as_stock(title)
        if not name_words or not name_words <= q:
            return False
        if q == picked_title:
            return True
        best = max((score(q, i) for i, nm in enumerate(names) if q & nm), default=0)
        return best > 0 and any(score(q, i) >= best for i in same_name)

    rows = [m for m in unmatched if recs[m][5] == date_sold and best_is_this_item(recs[m][2])]
    if not rows:
        return
    plan, taken = [], set(used)
    for m in rows:
        buyer = recs[m][6]
        # Only stock rows with what the VAT row needs, so nothing has to be asked for each one.
        free = sorted((i for i in same_name if i not in taken and not stock[i][5]
                       and can_be_this_sale(stock[i], i, date_sold, buyer, taken)
                       and stock[i][1] and stock[i][3] and money(stock[i][2])),
                      key=lambda i: (earliest_date(stock[i][1]), i))
        if not free:
            break
        plan.append((m, free[0]))
        taken.add(free[0])

    print(f"\n{len(rows)} other unmatched VAT row(s) sold on {date_sold} are this item ({stock[picked][0].strip()}).")
    if not plan:
        print("  There are no more unsold stock rows of it to match them to.")
        return
    for m, i in plan:
        print(f"  VAT row {m}: {recs[m][2]} | {recs[m][7] or '-'} to {recs[m][6] or '-'}"
              f"  ->  stock row {i + 2} (bought {stock[i][1]} for {stock[i][2]})")
    if len(plan) < len(rows):
        print(f"  Only {len(plan)} unsold stock row(s) of it are left, so {len(rows) - len(plan)} can't be matched.")
    if not confirm(f"Match these {len(plan)} too?"):
        return
    vat_changes, stock_updates = {}, []
    for m, i in plan:
        r = recs[m]
        info = stock_item(stock, r[2], [i])
        receipts, bought, sellers = stock_details(stock, [i])
        details = (receipts, bought, sellers, info["cost"])
        fills = [(k, v) for k, v in zip((0, 1, 3, 4), details) if v and not r[k]]
        if fills:
            vat_changes[m] = fills
        updates = stock_sale_updates(stock, info, date_sold, r[6], money(r[7]) or "")
        stock_updates += updates
        for rr, _, si, v in updates:  # so the next row in the plan sees this one as sold
            stock[rr][si] = v
    if vat_changes:
        write_vat_cells(vat, vat_cols, vat_changes)
    write_stock_updates(stock_ws, stock, stock_updates)
    used.update(i for _, i in plan)
    print(f"  Saved {len(plan)} more.")


def open_copy(gc, sh):
    """The most recently modified 'Copy of <title>' shared with the service account.

    Spacing and capitals are ignored, so renaming the original slightly doesn't break it.
    """
    def norm(name):
        return re.sub(r"\s+", "", name).lower()
    files = [f for f in gc.list_spreadsheet_files() if norm(f["name"]) == norm(f"Copy of {sh.title}")]
    if not files:
        raise SystemExit(f"No 'Copy of {sh.title}' is shared with the service account.")
    return gc.open_by_key(max(files, key=lambda f: f["modifiedTime"])["id"])


def main_tab(sh):
    """The tab with the sales or stock: the one called Sheet1, or else the first tab
    (so renaming it, or adding more tabs after it, doesn't stop the script)."""
    for ws in sh.worksheets():
        if ws.title == TAB:
            return ws
    return sh.sheet1


def main():
    creds = credentials_path()
    gc = gspread.service_account(filename=creds, http_client=PatientClient)
    if "--setup" in sys.argv:
        return newsheets.run(gc, creds, SETTINGS)
    vat_id, stock_id = sheet_ids()
    vat_sh, stock_sh = gc.open_by_key(vat_id), gc.open_by_key(stock_id)
    if "--test" in sys.argv:
        vat_sh, stock_sh = open_copy(gc, vat_sh), open_copy(gc, stock_sh)
        print(f"TEST MODE: using '{vat_sh.title}' and '{stock_sh.title}'.")
    for sh in (vat_sh, stock_sh):
        if sh.locale != "en_GB":
            print(f"Warning: '{sh.title}' is not set to the UK locale, so £ prices and dates may be misread.")
    vat, stock_ws = main_tab(vat_sh), main_tab(stock_sh)

    vat_values = vat.get_all_values()
    headers = [h.strip().lower() for h in vat_values[0]] if vat_values else []
    missing = [label for label in VAT_LABELS if label.lower() not in headers]
    if missing:
        raise SystemExit(f"VAT sheet is missing these headers in row 1: {missing}")
    vat_cols = [headers.index(label.lower()) for label in VAT_LABELS]
    if "--merge" in sys.argv:
        return merge_rows(vat, vat_cols)
    stock = [[c.strip() for c in (r + [""] * 8)[:8]] for r in stock_ws.get("A2:H")]
    recs = vat_records(vat_values, vat_cols)
    # Details added to the Stock Sheet since a sale was entered (e.g. a purchase price) go into its VAT row.
    autofill_rows(vat, vat_cols, recs, stock)
    if "--fill" in sys.argv:
        return fill_rows(vat, vat_cols, stock_ws, stock)
    platform = ebay if "--ebay" in sys.argv else shopify if "--shopify" in sys.argv else vinted
    book = SalesBook(vat, vat_cols, recs, stock_ws, stock)
    try:
        platform.run(book)
    finally:  # also when stopped part-way (Ctrl+C)
        book.fit_item_column()


if __name__ == "__main__":
    main()
