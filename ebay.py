"""eBay: record sales from an orders report downloaded from Seller Hub.

In Seller Hub: Orders -> All orders -> Download report, and put the file in the ebaycsv folder.
The script reads the newest eBay orders report (eBay-OrdersReport-....csv) here.
Only dispatched orders are recorded; postage isn't included in the price. See reports.py
for how the report is worked through.
"""
import re
from collections import Counter
from datetime import datetime

from common import pence, pounds
from reports import find_report, record_report, report_lines

ORDER_NUMBER = "Order number"


def report_date(text):
    """'17-Nov-26' -> '17/11/2026'."""
    return datetime.strptime(text.strip(), "%d-%b-%y").strftime("%d/%m/%Y")


def read_orders(path):
    """The report's dispatched orders as common.record_orders expects them, and how many
    others were skipped and why."""
    orders, skipped = [], Counter()
    for number, lines in report_lines(path, ORDER_NUMBER).items():
        if not re.fullmatch(r"\d{2}-\d{5}-\d{5}", number):  # the footer lines
            continue
        order = lines[0]
        # An order of several different items has a summary row (no title), then a row per item.
        items = [line for line in lines if line["Item title"]]
        quantity = [int(line["Quantity"] or 1) for line in items]
        total = pence(order["Total price"])
        if not total:  # fully refunded: ignored completely, not even counted as skipped
            continue
        if not order["Dispatched on date"]:
            skipped["not dispatched (or cancelled)"] += 1
            continue
        # "Sold for" is the price of one item; postage isn't part of the price recorded.
        prices = [pence(line["Sold for"]) * q for line, q in zip(items, quantity)]
        partly_refunded = total < sum(prices) + pence(order["Postage and packaging"])
        orders.append({
            "id": number,
            "date": report_date(order["Sale date"]),
            "buyer": order["Buyer name"] or order["Buyer username"],
            "warning": "part of this order was refunded - the price above is before the refund."
                       if partly_refunded else "",
            "items": [{"title": line["Item title"], "quantity": q, "price": pounds(p)}
                      for line, q, p in zip(items, quantity, prices)],
        })
    return orders, skipped


def run(book):
    """Record the dispatched orders in the newest eBay orders report in `book` (a common.SalesBook)."""
    path = find_report("ebaycsv", ["eBay-OrdersReport-*.csv", "ebayorders*.csv"], "In Seller Hub go to Orders -> All orders ->"
                       " Download report, and put the file in that folder.")
    record_report(book, path, "eBay", ORDER_NUMBER, read_orders)
