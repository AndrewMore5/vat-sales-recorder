"""Shopify: record sales from an orders export downloaded from Shopify admin.

In Shopify admin: Orders -> Export -> All orders (or a date range) -> CSV, and put the file
in the shopifycsv folder. The script reads the newest export (orders_export....csv) there.
Only items that have been sent (fulfilled) are recorded; cancelled and fully refunded orders
are skipped. The postage the buyer paid is part of the price of the order's NeeDohs, shared
evenly between them (see add_postage); other items, e.g. cards, are sent free. See reports.py for how the export is worked through.
"""
from collections import Counter
from datetime import datetime

from common import money, pence, pounds
from reports import find_report, record_report, report_lines

ORDER_NUMBER = "Name"  # Shopify's column for the order number, e.g. #2434


def read_orders(path):
    """The export's sent items, by order, as common.record_orders expects them, and how many
    other orders were skipped and why. Fully refunded orders are ignored completely: not
    recorded, and not counted as skipped."""
    orders, skipped = [], Counter()
    for number, lines in report_lines(path, ORDER_NUMBER).items():
        # One line per item; the order's own details (status, totals, buyer) are on its first line.
        order = lines[0]
        status = order["Financial Status"]
        if status == "refunded":
            continue
        if order["Cancelled at"]:
            skipped["cancelled"] += 1
            continue
        if status not in ("paid", "partially_refunded"):
            skipped[f"payment {status.replace('_', ' ') or 'status missing'}"] += 1
            continue
        sent = [line for line in lines if line["Lineitem fulfillment status"] == "fulfilled"]
        if not sent:
            skipped["not sent yet"] += 1
            continue
        # "Lineitem price" is the price of one item.
        quantities = [int(line["Lineitem quantity"] or 1) for line in sent]
        prices = [pence(line["Lineitem price"]) * q - pence(line["Lineitem discount"])
                  for line, q in zip(sent, quantities)]
        warnings = []
        # Items that weren't sent are already left out, so their refund doesn't matter. Postage
        # refunded (on its own or with items) wasn't kept, so it isn't added to the price.
        unsent = sum(pence(line["Lineitem price"]) * int(line["Lineitem quantity"] or 1)
                     for line in lines if line["Lineitem fulfillment status"] != "fulfilled")
        refunded, postage = pence(order["Refunded Amount"]) - unsent, pence(order.get("Shipping", ""))
        if postage and refunded == postage:
            postage = 0
        elif refunded:
            returned, with_postage = refunded_units(prices, quantities, refunded, postage)
            if with_postage:
                postage = 0
            if returned is None:
                warnings.append(f"{pounds(refunded)} of this order was refunded - the price above is before the refund.")
            else:
                warnings.append("refunded, so left out: " + ", ".join(
                    f"{n} x {sent[i]['Lineitem name']}" for i, n in sorted(returned.items())) + ".")
                for i, n in returned.items():
                    prices[i] -= prices[i] * n // quantities[i]
                    quantities[i] -= n
                kept = [k for k, q in enumerate(quantities) if q]
                if not kept:  # everything sent was refunded: as good as fully refunded
                    continue
                sent, quantities, prices = ([x[k] for k in kept] for x in (sent, quantities, prices))
        prices = add_postage(prices, quantities, postage, [takes_postage(line["Lineitem name"]) for line in sent])
        if pence(order["Discount Amount"]):
            warnings.append(f"a discount code took {money(order['Discount Amount'])} off this order"
                            " - the price above is before the discount.")
        orders.append({
            "id": number,
            "date": datetime.strptime(order["Created at"][:10], "%Y-%m-%d").strftime("%d/%m/%Y"),
            # The billing name is the person who paid; the shipping name can be someone else.
            "buyer": order["Billing Name"] or order["Shipping Name"] or f"Shopify order {number}",
            "warning": " Also, ".join(warnings),
            "items": [{"title": line["Lineitem name"], "quantity": q, "price": pounds(p)}
                      for line, q, p in zip(sent, quantities, prices)],
        })
    return orders, skipped


def takes_postage(title):
    """Whether an item carries postage in its price: only NeeDohs do (cards etc. are sent free)."""
    return "needoh" in title.lower().replace(" ", "")


def add_postage(prices, quantities, postage, eligible):
    """Each line's price with its share of the order's postage: shared evenly between the units
    of the lines that are `eligible` (see takes_postage), any odd pennies going to the first
    ones. With none eligible, nothing is added. `prices` are each line's total for its
    `quantities` units."""
    units = sum(q for q, ok in zip(quantities, eligible) if ok)
    if not units:
        return list(prices)
    share, extra = divmod(postage, units)
    out, unit = [], 0
    for price, q, ok in zip(prices, quantities, eligible):
        if ok:
            price += share * q + max(0, min(q, extra - unit))
            unit += q
        out.append(price)
    return out


def refunded_units(prices, quantities, refunded, shipping):
    """Which items a refund was for, worked out from its amount, and whether the postage was
    refunded with them: ({line index: units}, True/False), or (None, False) if no set of whole
    items (with or without the postage) adds up to it, or more than one different set does.
    `prices` are each line's total for its `quantities` units."""
    units = [i for i, q in enumerate(quantities) for _ in range(q)]
    if len(units) > 12:  # too many to try every set
        return None, False
    found = set()
    for mask in range(1, 2 ** len(units)):
        chosen = [units[b] for b in range(len(units)) if mask >> b & 1]
        total = sum(prices[i] // quantities[i] for i in chosen)
        if total == refunded:
            found.add((tuple(sorted(Counter(chosen).items())), False))
        elif shipping and total == refunded - shipping:
            found.add((tuple(sorted(Counter(chosen).items())), True))
    if len({items for items, _ in found}) != 1:
        return None, False
    items, with_postage = found.pop()
    return dict(items), with_postage


def run(book):
    """Record the sent items in the newest Shopify orders export in `book` (a common.SalesBook)."""
    path = find_report("shopifycsv", ["orders_export*.csv", "shopifyorders*.csv"], "In Shopify admin go to Orders -> Export, export"
                       " the orders as a CSV file, and put the file in that folder.")
    record_report(book, path, "Shopify", ORDER_NUMBER, read_orders)
