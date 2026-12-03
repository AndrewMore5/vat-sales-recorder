"""Recording sales from an orders report downloaded from eBay or Shopify (a CSV file).

The report goes in the platform's folder (ebaycsv or shopifycsv). Each platform's module
says how to read its report
(read_orders); everything else is the same for both: pick a start date, record each order
(see common.record_orders), take each order out of the report once it's all in the VAT sheet,
and once nothing recordable is left offer to delete the report. In --test mode the report
isn't changed.
"""
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

from common import ask_date, confirm, earliest_date, parse_date, record_orders, sale_key

FOLDER = Path(__file__).parent


def find_report(subfolder, patterns, how_to):
    """The most recently changed report whose name matches one of `patterns`, in `subfolder`
    of this folder (e.g. shopifycsv) or in this folder itself."""
    folder = FOLDER / subfolder
    reports = {p for pattern in patterns for where in (folder, FOLDER) for p in where.glob(pattern)}
    if not reports:
        raise SystemExit(f"No report found in {folder}. {how_to}")
    return max(reports, key=lambda p: p.stat().st_mtime)


def read_report(path, id_column):
    """The report's rows, and which of them holds the column names: the first row
    with `id_column`, the order number's column."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    header = next((i for i, r in enumerate(rows) if id_column in r), None)
    if header is None:
        raise SystemExit(f"{path.name} doesn't look like an orders report (it has no '{id_column}' column).")
    return rows, header


def report_lines(path, id_column):
    """The report's lines under its column names, as {column name: value}, grouped by order number."""
    rows, header = read_report(path, id_column)
    columns = rows[header]
    by_order = {}
    for r in rows[header + 1:]:
        line = dict(zip(columns, (c.strip() for c in r + [""] * (len(columns) - len(r)))))
        if line[id_column]:
            by_order.setdefault(line[id_column], []).append(line)
    return by_order


def finished_orders(orders, book):
    """The ids of the orders that are all in the VAT sheet and can come out of the report.

    VAT rows don't have order numbers, only item, buyer and date sold (see common.sale_key), so
    a buyer's separate orders for the same item on the same day share VAT rows. They're counted
    against those orders oldest first (the order common.record_orders saves them in), and none of
    them comes out until all of them are in: once one has gone, a later run couldn't tell how
    many of the others' VAT rows are really theirs.
    """
    allotted, complete, keys = Counter(), {}, {}
    for o in sorted(orders, key=lambda o: earliest_date(o["date"])):
        units = Counter()
        for it in o["items"]:
            units[sale_key(it["title"], o["buyer"], o["date"])] += it["quantity"]
        allotted.update(units)
        complete[o["id"]] = all(book.recorded[key] >= allotted[key] for key in units)
        keys[o["id"]] = set(units)
    orders_with = defaultdict(set)
    for oid, ks in keys.items():
        for key in ks:
            orders_with[key].add(oid)
    return {oid for oid, ok in complete.items()
            if ok and all(complete[other] for key in keys[oid] for other in orders_with[key])}


def remove_recorded(path, id_column, orders, book):
    """Rewrite the report without the orders that are now all in the VAT sheet (see
    finished_orders), so what's left is only what still needs dealing with. `orders` is every
    recordable order in the report. Returns the order numbers removed."""
    done = finished_orders(orders, book)
    if not done:
        return []
    rows, header = read_report(path, id_column)
    number = rows[header].index(id_column)
    removed = {r[number].strip() for r in rows[header + 1:] if len(r) > number} & done
    if removed:
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows(r for r in rows if not (len(r) > number and r[number].strip() in removed))
    return sorted(removed)


def is_example_book(book):
    """Whether `book`'s VAT sheet is an example one made by --setup (it has the first example sale)."""
    from newsheets import EXAMPLE_SALES
    first = EXAMPLE_SALES[0]
    return book.recorded[sale_key(first[2], first[7], first[5])] > 0


def record_report(book, path, platform, id_column, read_orders):
    """Record the orders in a downloaded report in `book` (a common.SalesBook).

    read_orders(path) returns the report's orders as common.record_orders expects them, and a
    Counter of orders skipped, by reason. `id_column` is the report's order number column.
    """
    print(f"Reading {path.name}")
    if "example" in path.name.lower() and not is_example_book(book):
        raise SystemExit(f"{path.name} is the made-up example report, and these aren't the example sheets"
                         " (see --setup), so it won't be recorded. Delete it from its folder.")
    all_orders, skipped = read_orders(path)
    orders = all_orders
    since = parse_date(ask_date(f"Record {platform} sales from (date, or Enter for everything in the report)"))
    if since:
        before = len(orders)
        orders = [o for o in orders if parse_date(o["date"]) >= since]
        if before - len(orders):
            skipped[f"sold before {since:%d/%m/%Y}"] += before - len(orders)
    for reason, count in skipped.items():
        print(f"  Skipped {count} order(s): {reason}.")
    # Test runs use the sheet copies, which shouldn't decide what's removed from the real report.
    if "--test" in sys.argv:
        print(f"  (Test mode: {path.name} won't be changed.)")
        record_orders(book, orders)
        return
    # Orders already fully in the VAT sheet (e.g. from an earlier run) come out first...
    if removed := remove_recorded(path, id_column, all_orders, book):
        print(f"  Removed {len(removed)} order(s) already in the VAT sheet from {path.name}.")

    # ...and each order as soon as its last unit is saved.
    def saved(order):
        for number in remove_recorded(path, id_column, all_orders, book):
            print(f"  Removed order {number} from {path.name}.")
    record_orders(book, orders, on_saved=saved)

    # Once nothing left in the report can be recorded (only unsent, cancelled or refunded orders,
    # which a newer report will include if they're sent later), the report can go.
    left, _ = read_orders(path)
    if left:
        print(f"\n{len(left)} order(s) in {path.name} still to record, so it's been kept.")
    elif confirm(f"\nEverything in {path.name} that can be recorded is done. Delete it?"):
        path.unlink()
        print(f"  Deleted {path.name}.")
