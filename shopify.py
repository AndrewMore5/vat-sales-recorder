"""Shopify: record sales from an orders export downloaded from Shopify admin.

In Shopify admin: Orders -> Export -> All orders (or a date range) -> CSV, and put the file
in the shopifycsv folder. The script reads the newest export (orders_export....csv) there.
Only items that have been sent (fulfilled) are recorded; cancelled and fully refunded orders
are skipped, and postage isn't included in the price. See reports.py for how the export is
worked through.
"""
from collections import Counter
from datetime import datetime

from common import money, pence, pounds
from reports import find_report, record_report, report_lines

ORDER_NUMBER = "Name"  # Shopify's column for the order number, e.g. #2434


def read_orders(path):
    """The export's sent items, by order, as common.record_orders expects them, and how many
    other orders were skipped and why."""
    orders, skipped = [], Counter()
    for number, lines in report_lines(path, ORDER_NUMBER).items():
        # One line per item; the order's own details (status, totals, buyer) are on its first line.
        order = lines[0]
        status = order["Financial Status"]
        if order["Cancelled at"]:
            skipped["cancelled"] += 1
            continue
        if status == "refunded":
            skipped["refunded"] += 1
            continue
        if status not in ("paid", "partially_refunded"):
            skipped[f"payment {status.replace('_', ' ') or 'status missing'}"] += 1
            continue
        sent = [line for line in lines if line["Lineitem fulfillment status"] == "fulfilled"]
        if not sent:
            skipped["not sent yet"] += 1
            continue
        # "Lineitem price" is the price of one item.
        prices = [pence(line["Lineitem price"]) * int(line["Lineitem quantity"] or 1)
                  - pence(line["Lineitem discount"]) for line in sent]
        warnings = []
        refunded = pence(order["Refunded Amount"])
        # A refund for exactly the items that weren't sent leaves the sent items' prices right.
        unsent = sum(pence(line["Lineitem price"]) * int(line["Lineitem quantity"] or 1)
                     for line in lines if line["Lineitem fulfillment status"] != "fulfilled")
        if refunded and refunded != unsent:
            warnings.append(f"{pounds(refunded)} of this order was refunded - the price above is before the refund.")
        if pence(order["Discount Amount"]):
            warnings.append(f"a discount code took {money(order['Discount Amount'])} off this order"
                            " - the price above is before the discount.")
        orders.append({
            "id": number,
            "date": datetime.strptime(order["Created at"][:10], "%Y-%m-%d").strftime("%d/%m/%Y"),
            # The billing name is the person who paid; the shipping name can be someone else.
            "buyer": order["Billing Name"] or order["Shipping Name"] or f"Shopify order {number}",
            "warning": " Also, ".join(warnings),
            "items": [{"title": line["Lineitem name"], "quantity": int(line["Lineitem quantity"] or 1),
                       "price": pounds(p)} for line, p in zip(sent, prices)],
        })
    return orders, skipped


def run(book):
    """Record the sent items in the newest Shopify orders export in `book` (a common.SalesBook)."""
    path = find_report("shopifycsv", ["orders_export*.csv", "shopifyorders*.csv"], "In Shopify admin go to Orders -> Export, export"
                       " the orders as a CSV file, and put the file in that folder.")
    record_report(book, path, "Shopify", ORDER_NUMBER, read_orders)
