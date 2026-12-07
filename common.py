"""Shared by every platform: the VAT sheet and Stock Sheet, matching sold items to
stock, splitting prices, and recording sales in both sheets.

VAT sheet: each sale is added as a new row. Columns are found by their header
in row 1, and only those columns are written; margin and VAT due are left to
the sheet's own formulas.
Stock Sheet: the sold item is found by matching words in its name, its purchase
details are pulled into the VAT row, and Date Sold, Sold Price and Name Of
Buyer (F-H) are filled in where they are blank. Nothing else is changed.
Sales whose item isn't in the Stock Sheet go in with the purchase details blank.
"""
import math
import re
from collections import Counter
from datetime import date, datetime

from gspread.utils import rowcol_to_a1

MATCHES_SHOWN = 5
STOP_WORDS = {"a", "and", "for", "in", "of", "the", "to", "w", "with"}

# VAT sheet headers (matched ignoring case and surrounding spaces), in the order the
# script builds a row; their position in the sheet doesn't matter.
VAT_LABELS = ["Item Numer (Reciept Number)", "DATE BOUGHT", "ITEM", "NAME OF SELLER",
              "COST OF ITEM", "DATE SOLD", "NAME OF BUYER", "PRICE PAID"]
# Formats for the date cells written, matching how each column already looks.
VAT_DATE_FORMATS = {
    # DATE BOUGHT; aligned right so a cell with several dates (text) lines up with the single ones.
    1: {"numberFormat": {"type": "DATE", "pattern": "dd/mm/yy"}, "horizontalAlignment": "RIGHT"},
    5: {"numberFormat": {"type": "DATE", "pattern": "dd/mm/yyyy"}},  # DATE SOLD
}
# Stock Sheet columns A-H: item, date purchased, purchase price, seller, receipt,
# date sold, sold price, buyer.
# Sale columns filled in on the Stock Sheet: (column, index in a stock row)
STOCK_SALE_COLS = [("F", 5), ("G", 6), ("H", 7)]


def words(text):
    # Plurals count as the singular ("games" = "game"), so a rare plural spelling doesn't outweigh real matches.
    return {w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
            for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP_WORDS}


def money(text):
    """'£3.49 ' -> '£3.49', or None if it isn't a price."""
    try:
        return f"£{float(text.replace('£', '').replace(',', '').strip()):.2f}"
    except ValueError:
        return None


def parse_date(text):
    """'15/08/26', '01/09/2026' or '21.09.26' -> date, or None."""
    for fmt in ("%d/%m/%y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text.strip().replace(".", "/"), fmt).date()
        except ValueError:
            pass
    return None


def dates_in(text):
    """The dates in a cell, which can hold several: '03/07/26, 09/06/26' or '03/07/26 & 09/06/26'."""
    return [d for d in map(parse_date, re.split(r"[,&]", text)) if d]


def earliest_date(text):
    """The earliest date in a cell, for sorting oldest first; undated cells go last."""
    return min(dates_in(text), default=date.max)


def pence(price):
    """'£3.49' -> 349 (0 if it isn't a price)."""
    m = money(price or "")
    return round(float(m[1:]) * 100) if m else 0


def pounds(p):
    """349 -> '£3.49'."""
    return f"£{p / 100:.2f}"


def split_bundle(total, costs):
    """Split a bundle's total (pence) across its items, given their costs (pence).

    Under the margin scheme a loss on one item can't be set against profit on another,
    so each item gets its cost first and the profit on top is shared evenly - no item
    shows a negative margin. If the bundle sold for less than it all cost, the total is
    shared in proportion to cost instead. Odd pennies go to the first items.
    """
    n, spare = len(costs), total - sum(costs)
    if spare >= 0:
        return [c + spare // n + (k < spare % n) for k, c in enumerate(costs)]
    shares = [total * c // sum(costs) for c in costs]
    return [s + (k < total - sum(shares)) for k, s in enumerate(shares)]


def ask(prompt, default=""):
    value = input(f"  {prompt} [{default}]: " if default else f"  {prompt}: ").strip()
    return value or default


def ask_date(prompt, required=False, default=""):
    while True:
        value = ask(prompt, default)
        if (not value and not required) or parse_date(value):
            return value
        print("    Not a date, try again (e.g. 14/10/2026).")


def ask_lines(prompt):
    """Pasted lines until an empty one."""
    print(prompt)
    lines = []
    while line := input().strip():
        lines.append(line)
    return lines


def ask_price(prompt, default=""):
    while True:
        value = ask(prompt, default)
        if not value or money(value):
            return money(value) if value else ""
        print("    Not a price, try again (e.g. 3.49).")


def combine(parts):
    """Receipt, date bought and seller from several rows as one VAT row's three cells, kept in step.

    `parts` is a (receipt, date bought, seller) for each row. The lists go oldest first, and the
    1st receipt, 1st date and 1st seller belong together: '#119, #13' / '03/07/26, 09/06/26' /
    'seller_one, seller_two'. Identical rows (e.g. 4 BT discs on one receipt) are listed once,
    and a missing detail shows as '-' so the positions still line up.
    """
    parts = sorted(parts, key=lambda p: earliest_date(p[1]))
    parts = list(dict.fromkeys(tuple(x.strip() for x in p) for p in parts))
    if not parts:
        return "", "", ""
    return tuple(", ".join(x or "-" for x in column) if any(column) else "" for column in zip(*parts))


def bought_after(bought, sold):
    """Whether (the latest of) the date(s) bought is after the date sold."""
    b, s = dates_in(bought), parse_date(sold)
    return bool(b and s and max(b) > s)


def confirm(question, default=True):
    """Ask a yes/no question. Enter gives the default; anything but y or n asks again,
    so a mistyped key doesn't count as an answer."""
    while True:
        answer = input(f"{question} {'[Y/n]' if default else '[y/N]'}: ").strip().lower()
        if not answer:
            return default
        if answer in ("y", "yes", "n", "no"):
            return answer.startswith("y")
        print("    Type y or n.")


def confirm_save(bought, date_sold):
    """Ask whether to save, warning (and defaulting to no) if the date bought is after the date sold."""
    late = bought_after(bought, date_sold)
    if late:
        print(f"WARNING: date bought ({bought}) is after date sold ({date_sold}).")
    if confirm("Save anyway?" if late else "Save?", default=not late):
        return True
    print("  Not saved.")
    return False


def print_vat_row(title, row):
    print(f"\n{title}:")
    for label, value in zip(VAT_LABELS, row):
        print(f"  {label}: {value or '-'}")


def can_be_this_sale(r, i, date_sold, buyer, used):
    """Whether stock row r (index i) could be the item in this sale."""
    if bought_after(r[1], date_sold) or i in used:  # can't sell before buying; or picked earlier this run
        return False
    # Sold items are hidden, unless sold to this buyer: the Stock Sheet may have been updated first.
    return not r[5] or (buyer and r[7].lower() == buyer.lower())


def word_weights(stock):
    """Each stock item's name as a set of words, and how much each word counts when linking
    VAT rows to stock rows (linked_stock_rows; searches rank with match_ranker):
    a word shared with few stock items (e.g. "bourne") counts far more than a common one ("ps3").
    Identical names count once, so many copies of one item (e.g. 30 of the same game) don't make
    their own words look common."""
    names = [words(r[0]) for r in stock]
    distinct = {frozenset(name) for name in names}
    return names, {w: 1 / n for w, n in Counter(w for name in distinct for w in name).items()}


def match_ranker(stock):
    """Each stock item's name as a set of words, and score(query words, stock index): how well
    a search matches that stock row, for listing the best matches first.

    A word counts for more the fewer stock items share it - on a log scale, so one rare word
    (e.g. "video" in a listing title) can't outweigh several that match. A match also counts
    for more the more of the stock name it covers. Words in brackets are a detail (the game in
    "PS3 Mystery Game (Space Marine)"), so they don't count against a match.
    """
    names = [words(r[0]) for r in stock]
    distinct = {frozenset(name) for name in names}
    weight = {w: math.log(len(distinct) / n) for w, n in Counter(w for name in distinct for w in name).items()}
    mains = [words(re.sub(r"\([^)]*\)", " ", r[0])) or name for r, name in zip(stock, names)]

    def score(q, i):
        matched = q & names[i]
        # The name's size: its main words, plus any bracketed words the search matched.
        size = sum(weight[w] for w in mains[i] | matched) or 1
        return sum(weight[w] for w in matched) ** 2 / size
    return names, score


def parse_picks(choice, count):
    """'2', '2-5' or '2,4 5' -> list of numbers 1..count, or None if it isn't a valid pick."""
    picks = []
    for part in re.split(r"[,\s]+", choice.strip()):
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not m:
            return None
        picks += range(int(m[1]), int(m[2] or m[1]) + 1)
    return list(dict.fromkeys(picks)) if picks and all(1 <= p <= count for p in picks) else None


def print_stock_row(prefix, i, r):
    print(f"  {prefix}Row {i + 2}: {r[0]}")
    print(f"     Bought {r[1] or '-'} for {r[2] or '-'} from {r[3] or '-'} | Receipt: {r[4] or '-'}")


# What's in each kind of mystery pack, as Stock Sheet cards.
PACK_CONTENTS = {"standard": ["auto", "numbered", "numbered"],  # every pack: 1 auto + 2 numbered
                 "psa": ["psa", "numbered", "numbered"],         # PSA pack: 1 PSA random + 2 numbered
                 "mag": ["numbered"]}                            # Mag pack: 1 numbered


def pack_card(name):
    """What a Stock Sheet row is as a mystery pack card: (team, kind), e.g. 'Liverpool Mystery Pack
    Numbered' -> ('liverpool', 'numbered'), 'Mystery Pack Auto' -> ('', 'auto'), 'PSA Mystery Pack'
    -> ('', 'psa') - or None if it isn't one. ('Mystert' typos are allowed for.)"""
    if re.search(r"\bpsa myster[yt] pack\b", name, re.I):
        return "", "psa"
    m = re.match(r"(.*?)\s*myster[yt]\b(.*)", name, re.I)
    kind = m and ("numbered" if "numbered" in m[2].lower() else "auto" if re.search(r"\bauto", m[2], re.I) else None)
    return (m[1].strip().lower(), kind) if kind else None


def mystery_pack(stock, title, date_sold, used):
    """The Stock Sheet cards for a sold mystery pack, picked oldest first.

    Returns None if `title` isn't a mystery pack; otherwise (description, stock indices), with the
    indices None if there aren't enough unsold cards. A pack naming a team (e.g. "NEWCASTLE UNITED
    ... MYSTERY PACK") uses that team's cards; other packs use the plain "Mystery Pack" ones.
    """
    t = title.lower()
    if "mystery pack" not in t or not re.search(r"numbered|auto|psa|card|football|soccer", t):
        return None
    contents = PACK_CONTENTS["mag" if re.search(r"\bmag\b", t) else "psa" if "psa" in t else "standard"]
    cards = [pack_card(r[0]) for r in stock]
    team = max((c[0] for c in cards if c and c[0] and c[0] in t), key=len, default="")
    need = Counter(contents)
    description = (f" ({team.title()})" if team else "") + ": " + " + ".join(
        f"{n} {kind.replace('psa', 'PSA random')}" for kind, n in need.items())
    picked = []
    for kind, n in need.items():
        # Team packs take any card whose team the title names (e.g. "newcastle" and "newcastle united").
        fits = [i for i, c in enumerate(cards) if c and c[1] == kind and (c[0] in t if c[0] else not team or kind == "psa")
                and not stock[i][5] and i not in used and not bought_after(stock[i][1], date_sold)]
        fits.sort(key=lambda i: (earliest_date(stock[i][1]), i))
        if len(fits) < n:
            return description, None
        picked += fits[:n]
    return description, picked


def pick_stock_rows(stock, query, date_sold, buyer, used, can_skip=False):
    """Show the best word matches and let the user pick one or more.

    Returns the picked stock indices - several when one listing covers several stock
    items (e.g. "4x BT WiFi Disc", or "GTA V & GTA IV" stored under different names,
    picked with "1+" and a second search) - or [] if the item isn't in stock. With
    `can_skip`, typing s returns None: don't record this sale now.
    """
    names, score = match_ranker(stock)
    quantity = re.search(r"\b(\d+)\s*x\b", query, re.I)  # "4x ..." - show all four copies
    shown = max(MATCHES_SHOWN, int(quantity[1]) + 1 if quantity else 0)
    picked = []
    while True:
        q, excluded = words(query), used | set(picked)
        # Best match first; on a tie the closer name (fewest words beyond the search, so "Mystery Pack
        # Numbered" before "West Ham Mystery Pack Numbered"), then unsold before sold, then oldest bought.
        matches = sorted(
            ((score(q, i), stock[i][5] != "", i) for i, name in enumerate(names)
             if q & name and can_be_this_sale(stock[i], i, date_sold, buyer, excluded)),
            key=lambda m: (-m[0], len(names[m[2]] - q), m[1], earliest_date(stock[m[2]][1]), m[2]),
        )[:shown]
        print(f"\nStock Sheet matches for: {query}")
        if not matches:
            print("  No matches.")
        for n, (_, sold, i) in enumerate(matches, start=1):
            r = stock[i]
            print_stock_row(f"{n}. ", i, r)
            print("     " + (f"Already marked sold to this buyer on {r[5]} for {r[6] or '-'}" if sold else "Not sold yet"))
        if picked:
            print(f"  Already picked for this listing: row {', '.join(str(i + 2) for i in picked)}"
                  " - Enter if that's all.")
        print("Pick a number, or several (2-5 or 2,4). Add + to also search for another item (e.g. 1+).")
        choice = input("Number(s), other words to search again, Enter if it is not in stock"
                       + (", or s to skip it: " if can_skip else ": ")).strip()
        if not choice or choice.lower() == "n":  # Enter: not in stock (or, after a 1+, that's all)
            return picked
        if can_skip and choice.lower() == "s":
            return None
        more = choice.endswith("+")
        picks = parse_picks(choice.rstrip("+"), len(matches))
        if picks:
            picked += [matches[p - 1][2] for p in picks]
            if not more:
                return picked
            query = input("  Search for the next item in this listing: ").strip() or query
        elif choice:
            query = choice


def stock_item(stock, name, rows):
    """One listing: the stock rows it covers (none if not in stock) and their costs.

    A listing can cover several stock rows (e.g. "4x BT WiFi Disc"); it still gets one
    VAT row, with the total cost. Asks for any row's cost that the Stock Sheet doesn't have.
    """
    costs = []
    for idx in rows:
        cost = money(stock[idx][2]) or ask_price(
            f"{VAT_LABELS[4]} for row {idx + 2} (the Stock Sheet has none, Enter to leave blank)")
        costs.append(pence(cost))
    return {"item": name, "rows": rows, "costs": costs, "cost": pounds(sum(costs)) if any(costs) else ""}


def receipt_numbers(text):
    """'Y (Vinted Reciept) #406' or '#406, #410' -> ['406', '410']."""
    return re.findall(r"#\s*(\d+)", text)


def stock_details(stock, rows):
    """Receipt number(s), date bought and seller(s) of a listing's stock rows, as they go in a VAT row.

    Several stock rows (one listing of several things) combine into one VAT row; see combine.
    """
    return combine([(" ".join(f"#{n}" for n in receipt_numbers(stock[r][4])), stock[r][1], stock[r][3])
                    for r in rows])


def purchase_details(stock, info):
    """VAT receipt number, date bought, seller and cost for a listing's stock rows,
    asking for whatever the Stock Sheet doesn't have."""
    receipts, bought, sellers = stock_details(stock, info["rows"])
    if not (receipts and bought and sellers):
        print("\nFill in what the Stock Sheet doesn't have (Enter to leave blank):")
    typed = "" if receipts else ask(VAT_LABELS[0]).lstrip("#").strip()
    return (receipts or (f"#{typed}" if typed else ""),
            bought or ask_date(VAT_LABELS[1]),
            sellers or ask(VAT_LABELS[3]),
            info["cost"])


def stock_sale_updates(stock, info, date_sold, buyer, price):
    """Stock Sheet cells to fill for a sale: each of the listing's stock rows gets the date and
    buyer, and its share of the price (split by cost). Cells that already have a value are kept.
    Returns (stock index, column letter, index in a stock row, value) for each cell."""
    updates = []
    for r, share in zip(info["rows"], split_bundle(pence(price), info["costs"]) if info["rows"] else []):
        sale_values = {5: date_sold, 6: pounds(share) if price else "", 7: buyer}
        updates += [(r, col, si, sale_values[si]) for col, si in STOCK_SALE_COLS
                    if not stock[r][si] and sale_values[si]]
    return updates


def print_stock_updates(rows, updates):
    for r in rows:
        changes = [f"{col}{r + 2} = {v}" for rr, col, _, v in updates if rr == r]
        print(f"Stock Sheet row {r + 2}: "
              + (", ".join(changes) or "Date Sold, Sold Price and Buyer already filled, no change."))


def write_stock_updates(stock_ws, stock, updates):
    if updates:
        stock_ws.batch_update([{"range": f"{col}{r + 2}", "values": [[v]]} for r, col, _, v in updates],
                              value_input_option="USER_ENTERED")
        for r, _, si, v in updates:
            stock[r][si] = v


def cell_range(ws, row, col, last=None):
    """The grid range of one cell (1-based row, 0-based column) for spreadsheet requests, or
    of that column from `row` down to row `last`."""
    return {"sheetId": ws.id, "startRowIndex": row - 1, "endRowIndex": last or row,
            "startColumnIndex": col, "endColumnIndex": col + 1}


def sheet_tables(ws):
    """The tables on a worksheet, each with its tableId and range."""
    md = ws.spreadsheet.fetch_sheet_metadata({"fields": "sheets(properties.sheetId,tables(tableId,range))"})
    return next(s.get("tables", []) for s in md["sheets"] if s["properties"]["sheetId"] == ws.id)


def date_format_requests(ws, row, vat_cols, fields=tuple(VAT_DATE_FORMATS), last=None):
    """Requests giving a VAT row's date cells (or rows `row` to `last`'s) the format their column uses."""
    return [{"repeatCell": {"range": cell_range(ws, row, vat_cols[k], last), "cell": {"userEnteredFormat": VAT_DATE_FORMATS[k]},
                            "fields": ",".join(f"userEnteredFormat.{f}" for f in VAT_DATE_FORMATS[k])}}
            for k in fields]


def new_row_requests(ws, row, tables, formula_cols, last=None):
    """Requests to get a new VAT row ready (or rows `row` to `last`).

    Stretches the table down to include it, so it gets the table's formatting (typing
    below a table in the browser does this; the API doesn't), copies the formatting
    (fonts, alignment etc.) and formulas (MARGIN and VAT DUE) from the row above, and draws
    thin borders round every cell in the table's columns - so a new, empty sheet's first rows
    get them too, with no row above to copy them from. `tables` is kept up to date as it grows.
    """
    requests, last = [], last or row
    for t in tables:
        if t["range"].get("endRowIndex", 0) < last:
            t["range"]["endRowIndex"] = last
            requests.append({"updateTable": {"table": {"tableId": t["tableId"], "range": {**t["range"], "sheetId": ws.id}},
                                             "fields": "range"}})
    if row > 2:
        # The row above's look (borders, fonts, alignment), as rows typed in the browser get;
        # the date formats go on after (see date_format_requests).
        requests.append({"copyPaste": {"source": {"sheetId": ws.id, "startRowIndex": row - 2, "endRowIndex": row - 1},
                                       "destination": {"sheetId": ws.id, "startRowIndex": row - 1, "endRowIndex": last},
                                       "pasteType": "PASTE_FORMAT"}})
        # (Pasted into several rows, each gets the formula with its own row number.)
        requests += [{"copyPaste": {"source": cell_range(ws, row - 1, c), "destination": cell_range(ws, row, c, last),
                                    "pasteType": "PASTE_FORMULA"}} for c in formula_cols]
    # After the copied formatting, which would otherwise replace them.
    line = {"style": "SOLID"}
    requests += [{"updateBorders": {
        "range": {"sheetId": ws.id, "startRowIndex": row - 1, "endRowIndex": last,
                  "startColumnIndex": t["range"].get("startColumnIndex", 0), "endColumnIndex": t["range"]["endColumnIndex"]},
        **{side: line for side in ("top", "bottom", "left", "right", "innerHorizontal", "innerVertical")}}}
        for t in tables]
    return requests


def write_vat_cells(vat, vat_cols, changes, requests=()):
    """Write {row number: [(field index, value), ...]} to the VAT sheet, formatting any dates.
    Any other spreadsheet `requests` (e.g. removing rows) go in the same batch as the formats."""
    vat.batch_update([{"range": rowcol_to_a1(n, vat_cols[k] + 1), "values": [[v]]}
                      for n, fills in changes.items() for k, v in fills], value_input_option="USER_ENTERED")
    formats = [req for n, fills in changes.items()
               for req in date_format_requests(vat, n, vat_cols, [k for k, _ in fills if k in VAT_DATE_FORMATS])]
    if formats or requests:
        vat.spreadsheet.batch_update({"requests": formats + list(requests)})


def vat_records(values, vat_cols):
    """VAT rows by row number, each as its values in VAT_LABELS order."""
    width = len(values[0]) if values else 0
    return {n: [(r + [""] * width)[c].strip() for c in vat_cols] for n, r in enumerate(values, start=1) if n > 1}


def linked_stock_rows(stock, recs):
    """The stock rows each VAT row's sale was recorded on, where that's certain.

    A sale's stock rows were marked sold on the same date to the same buyer. If the buyer
    bought several listings that day, a VAT row is linked by its receipt number(s), or by
    its price matching one stock row's sold price - only when no other VAT row for that
    sale could match the same way - or else by name: to the stock row its item matches
    best, when that stock row matches it best too.
    """
    names, weight = word_weights(stock)
    stock_sales, vat_sales = {}, {}
    for i, r in enumerate(stock):
        if r[7] and parse_date(r[5]):
            stock_sales.setdefault((r[7].lower(), parse_date(r[5])), []).append(i)
    for n, r in recs.items():
        if r[6] and parse_date(r[5]):
            vat_sales.setdefault((r[6].lower(), parse_date(r[5])), []).append(n)
    links = {}
    for sale, ns in vat_sales.items():
        rows = stock_sales.get(sale, [])
        if not rows:
            continue
        if len(ns) == 1:
            links[ns[0]] = rows
            continue
        for n in ns:
            others = [recs[o] for o in ns if o != n]
            nums, price = set(receipt_numbers(recs[n][0])), pence(recs[n][7])
            by_receipt = [i for i in rows if nums & set(receipt_numbers(stock[i][4]))]
            by_price = [i for i in rows if price and pence(stock[i][6]) == price]
            if by_receipt and all(o[0] and not nums & set(receipt_numbers(o[0])) for o in others):
                links[n] = by_receipt
            elif len(by_price) == 1 and all(pence(o[7]) != price for o in others):
                links[n] = by_price
        # By name, for the rest: link pairs that are each other's clear best match.
        taken = {i for n in ns if n in links for i in links[n]}
        left_vat, left_stock = [n for n in ns if n not in links], [i for i in rows if i not in taken]
        score = {(n, i): sum(weight[w] for w in words(recs[n][2]) & names[i]) for n in left_vat for i in left_stock}

        def best(options, key):  # the single highest-scoring option, if there is one
            ranked = sorted(options, key=key, reverse=True)
            if ranked and key(ranked[0]) > 0 and (len(ranked) == 1 or key(ranked[0]) > key(ranked[1])):
                return ranked[0]
        for n in left_vat:
            i = best(left_stock, lambda i: score[n, i])
            if i is not None and best(left_vat, lambda m: score[m, i]) == n:
                links[n] = [i]
    return links


def autofill_rows(vat, vat_cols, recs, stock):
    """Fill blank VAT cells (receipt, date bought, seller, cost) from details added to the
    Stock Sheet since the sale was entered, e.g. a purchase price filled in later."""
    changes = {}
    for n, rows in linked_stock_rows(stock, recs).items():
        r = recs[n]
        costs = [pence(stock[i][2]) for i in rows]
        details = (*stock_details(stock, rows), pounds(sum(costs)) if all(costs) else "")
        fills = [(k, v) for k, v in zip((0, 1, 3, 4), details) if v and not r[k]]
        if fills:
            changes[n] = fills
    if not changes:
        return
    print(f"\n{len(changes)} VAT row(s) can be completed with details now in the Stock Sheet:")
    for n, fills in changes.items():
        late = " - WARNING: bought after sold" if bought_after(dict(fills).get(1, recs[n][1]), recs[n][5]) else ""
        print(f"  Row {n} ({recs[n][2][:45]}): " + ", ".join(f"{VAT_LABELS[k]} = {v}" for k, v in fills) + late)
    if not confirm("Fill these in?"):
        print("  Not filled in.")
        return
    write_vat_cells(vat, vat_cols, changes)
    for n, fills in changes.items():
        for k, v in fills:
            recs[n][k] = v
    print("  Filled in.")


def sale_key(item, buyer, date_sold):
    """What makes VAT rows the same sale: item, buyer and date sold (capitals ignored)."""
    return item.lower(), buyer.lower(), parse_date(date_sold)


def record_orders(book, orders, on_saved=None):
    """Record orders from an eBay or Shopify orders report (see reports.py) in `book` (a SalesBook).

    Each order is {"id", "date" (dd/mm/yyyy), "buyer", "items": [{"title", "quantity", "price"}]},
    with each item's price being what the buyer paid for that line (postage not included), and
    "warning" saying anything to check before saving it (e.g. a partial refund), or "".

    Every unit sold gets its own VAT row: 2 x £19.99 is two rows of £19.99, each matched to its
    own stock row. Units already in the VAT sheet (same item, buyer and date) are skipped.
    `on_saved(order)` is called after each unit is saved.

    A sale is saved as soon as it's matched to the Stock Sheet; Save? is only asked when a stock
    row was picked (saving marks it sold), the order has a warning, or the date bought is after
    the date sold. After a sale that isn't in stock, all the rest with the same name are added
    there and then, also not in stock (so they sit together in the VAT sheet) - except any with
    a warning, which are still asked about one at a time. Typing s at the stock search skips a
    sale, and the rest with its name, for this run (they stay in the report for next time).
    """
    units, new, seen = 0, [], Counter()
    # Oldest sale first, so earlier sales take the older stock (as with "oldest stock first"):
    # a later sale using it first could leave an earlier one with nothing bought before it.
    for o in sorted(orders, key=lambda o: earliest_date(o["date"])):
        for it in o["items"]:
            # The line's price shared between its units, any odd pennies going to the first ones.
            share, extra = divmod(pence(it["price"]), it["quantity"])
            for n in range(1, it["quantity"] + 1):
                units += 1
                key = sale_key(it["title"], o["buyer"], o["date"])
                seen[key] += 1
                if seen[key] > book.recorded[key]:
                    new.append((o, it["title"], pounds(share + (n <= extra)) if it["price"] else "",
                                f" ({n} of {it['quantity']} in this order)" if it["quantity"] > 1 else ""))
    print(f"\n{len(orders)} order(s) with {units} item(s) found;"
          f" {units - len(new)} already in the VAT sheet, {len(new)} to record.")
    passed_over = Counter()  # item names skipped this run (lower case) -> how many more were skipped
    added = set()    # item names (lower case) whose rest were added all at once
    done = set()     # positions in `new` already added that way
    for k, (order, title, price, which) in enumerate(new, start=1):
        name, warning = title.lower(), order.get("warning")
        if k in done:
            continue
        if name in passed_over:
            passed_over[name] += 1
            continue
        print(f"\nItem {k} of {len(new)}, order {order['id']} (VAT row {book.next_row})")
        print(f"  ITEM: {title}{which}")
        print(f"  DATE SOLD: {order['date']}\n  NAME OF BUYER: {order['buyer']}\n  PRICE PAID: {price or '-'}")
        if warning:
            # E.g. a partial refund: how these should be recorded hasn't been decided yet.
            print(f"  WARNING: {warning} Check the order, then save it or press n at Save to skip it.")
        info = book.match(title, order["date"], order["buyer"], can_skip=True)
        if info is None:
            passed_over[name] = 0
            print(f"  Skipped. Any more \"{title}\" will be skipped this time.")
            continue
        if not book.record(title, order["date"], order["buyer"], price, info, ask=bool(warning or info["rows"])):
            continue
        if on_saved:
            on_saved(order)
        # Not in stock: add all the rest with this name now, the same way (once per name).
        if not info["rows"] and name not in added:
            added.add(name)
            rest = [j for j, (o, t, _, _) in enumerate(new[k:], start=k + 1)
                    if t.lower() == name and not o.get("warning")]
            if rest:
                print(f"  Adding the other {len(rest)} \"{title}\" item(s) too, all not in stock.")
                # Saved together in one go (see SalesBook.record_many), then listed.
                sales = [(t, o["date"], o["buyer"], p) for o, t, p, _ in (new[j - 1] for j in rest)]
                vat_rows = book.record_many(sales)
                for count, (j, n, (t, date_sold, buyer, p)) in enumerate(zip(rest, vat_rows, sales), start=1):
                    print(f"  ({count} of {len(rest)}) Saved VAT row {n}: {t} | {date_sold} | {buyer} | {p or '-'}")
                    done.add(j)
                if on_saved:  # once per order (an order can have several of these)
                    for o in {id(new[j - 1][0]): new[j - 1][0] for j in rest}.values():
                        on_saved(o)
                print(f"  Added all {len(rest)} other \"{title}\" item(s).")
    if more := sum(passed_over.values()):
        print(f"\nSkipped {more} more item(s) with the same name as one you skipped:")
        for name, n in passed_over.items():
            if n:
                print(f"  {n} x {next(t for _, t, _, _ in new if t.lower() == name)}")


class SalesBook:
    """The VAT sheet and Stock Sheet, ready for recording new sales from any platform."""

    def __init__(self, vat, vat_cols, recs, stock_ws, stock):
        self.vat, self.vat_cols, self.stock_ws, self.stock = vat, vat_cols, stock_ws, stock
        # Last row with data in the columns we write (formula columns don't count).
        self.next_row = 1 + max((n for n, r in recs.items() if any(r)), default=1)
        # Read once: the tables to stretch over new rows, and the columns whose formulas they copy.
        self.tables = sheet_tables(vat)
        # (If a VAT sheet has no sales yet but has formulas in row 2, they're copied from there.)
        formula_row = max(self.next_row - 1, 2)
        last = vat.get(f"{formula_row}:{formula_row}", value_render_option="FORMULA")
        self.formula_cols = [c for c, f in enumerate(last[0] if last else [])
                             if str(f).startswith("=") and c not in vat_cols]
        # How many VAT rows each sale (see sale_key) already has - one per unit sold - so sales
        # aren't entered twice.
        self.recorded = Counter(sale_key(r[2], r[6], r[5]) for r in recs.values())
        self.used_stock = set()  # stock rows matched to a sale this run, so they can't be picked twice
        self.first_new_row = self.next_row  # to tell whether anything was saved this run

    def fit_item_column(self):
        """Resize the ITEM column to fit its longest item (Fit to data in Google Sheets), if any
        rows were added this run. Done once at the end rather than per sale, to save requests."""
        if self.next_row > self.first_new_row:
            c = self.vat_cols[2]
            self.vat.spreadsheet.batch_update({"requests": [{"autoResizeDimensions": {"dimensions": {
                "sheetId": self.vat.id, "dimension": "COLUMNS", "startIndex": c, "endIndex": c + 1}}}]})

    def is_recorded(self, item, buyer):
        """Whether this item and buyer are in the VAT sheet on any date."""
        return any(key[:2] == (item.lower(), buyer.lower()) for key in self.recorded)

    def match(self, name, date_sold, buyer, also_used=(), can_skip=False):
        """Let the user match a listing to its stock row(s); see pick_stock_rows and stock_item.
        `also_used` are stock rows already picked for other items of the same bundle.
        A mystery pack's cards are picked automatically (see mystery_pack), to accept or change.
        With `can_skip`, returns None if the user chooses to skip the sale."""
        used = self.used_stock | set(also_used)
        pack = mystery_pack(self.stock, name, date_sold, used)
        if pack:
            description, rows = pack
            print(f"\nMystery pack{description} (oldest unsold first)")
            if rows is None:
                print("  There aren't enough unsold cards for this pack - pick them yourself.")
            else:
                for i in rows:
                    print_stock_row("", i, self.stock[i])
                print(f"  Total cost: {pounds(sum(pence(self.stock[i][2]) for i in rows))}")
                if confirm("Use these? (n to pick them yourself)"):
                    return stock_item(self.stock, name, rows)
        rows = pick_stock_rows(self.stock, name, date_sold, buyer, used, can_skip)
        return None if rows is None else stock_item(self.stock, name, rows)

    def record(self, item, date_sold, buyer, price, info, ask=True, quiet=False):
        """Show a sale's VAT row and Stock Sheet changes and save them - after asking, if `ask`
        (always if the date bought is after the date sold). `quiet` shows one line instead,
        starting with `quiet` itself if it's text (e.g. "(3 of 191) ").
        `info` is the listing's stock match (see match). Returns whether it was saved."""
        rows = info["rows"]
        # Not in stock: the purchase details aren't known, so they're left blank for later.
        receipt_no, bought, seller, cost = purchase_details(self.stock, info) if rows else ("", "", "", "")
        row = [receipt_no, bought, item, seller, cost, date_sold, buyer, price]
        stock_updates = stock_sale_updates(self.stock, info, date_sold, buyer, price)

        if not quiet:
            print_vat_row(f"VAT row {self.next_row}", row)
            if not rows:
                print("Not in the Stock Sheet: purchase details left blank (--fill can add them later).")
            print_stock_updates(rows, stock_updates)
        if (ask or bought_after(bought, date_sold)) and not confirm_save(bought, date_sold):
            return False

        if self.next_row > self.vat.row_count:
            self.vat.add_rows(1)
        self.vat.spreadsheet.batch_update({"requests": new_row_requests(self.vat, self.next_row, self.tables,
                                                                        self.formula_cols)
                                           + date_format_requests(self.vat, self.next_row, self.vat_cols)})
        self.vat.batch_update([{"range": rowcol_to_a1(self.next_row, c + 1), "values": [[v]]}
                               for c, v in zip(self.vat_cols, row) if v], value_input_option="USER_ENTERED")
        write_stock_updates(self.stock_ws, self.stock, stock_updates)
        print(f"  {quiet if isinstance(quiet, str) else ''}Saved VAT row {self.next_row}: {item} | {date_sold}"
              f" | {buyer} | {price or '-'}" if quiet else f"  Saved (VAT row {self.next_row}).")
        self.recorded[sale_key(item, buyer, date_sold)] += 1
        self.used_stock.update(rows)
        self.next_row += 1
        return True

    def record_many(self, sales):
        """Save several sales that aren't in the Stock Sheet, each (item, date sold, buyer, price),
        all at once: a VAT row each, in a few requests rather than a few per row, so Google's
        limit on changes per minute isn't reached. Nothing is saved if it fails. Returns the
        VAT row numbers."""
        first, last = self.next_row, self.next_row + len(sales) - 1
        if last > self.vat.row_count:
            self.vat.add_rows(last - self.vat.row_count)
        self.vat.spreadsheet.batch_update({"requests": new_row_requests(self.vat, first, self.tables,
                                                                        self.formula_cols, last)
                                           + date_format_requests(self.vat, first, self.vat_cols, last=last)})
        cells = []
        for n, (item, date_sold, buyer, price) in enumerate(sales, start=first):
            # Not in stock: the purchase details are left blank for later (see --fill).
            row = ["", "", item, "", "", date_sold, buyer, price]
            cells += [{"range": rowcol_to_a1(n, c + 1), "values": [[v]]} for c, v in zip(self.vat_cols, row) if v]
        self.vat.batch_update(cells, value_input_option="USER_ENTERED")
        for item, date_sold, buyer, _ in sales:
            self.recorded[sale_key(item, buyer, date_sold)] += 1
        self.next_row = last + 1
        return list(range(first, last + 1))
