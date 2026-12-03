"""Vinted: record sales from copied Vinted conversation pages.

Each sale is read from a copied Vinted conversation page (Ctrl+A, Ctrl+C in the
browser): the script watches the clipboard and picks up the item, buyer and price.
"""
import msvcrt
import re
import time
import tkinter

from common import ask, ask_date, ask_lines, ask_price, money, pence, pounds, split_bundle


def parse_vinted(text):
    """Item, buyer and price from a copied Vinted conversation page.

    Returns a dict with item, buyer, price, received (the "You'll receive" amount),
    complete (sale finished or compensated) and bundle - or None if it isn't one.
    """
    lines = [line.strip() for line in text.splitlines()]
    # The conversation header is the buyer's name, then the item title, then its price.
    hi = next((n for n, line in enumerate(lines) if line.startswith("Hi, I'm ")), None)
    if hi is not None:  # the buyer's profile follows the header: "Hi, I'm <buyer>"
        buyer, end = lines[hi][len("Hi, I'm "):].strip(), hi
        top = max((n for n in range(hi) if lines[n] == buyer), default=None)
    else:  # a deleted buyer has no profile; the header starts "Deleted member" and ends at the price
        buyer = "Deleted member"
        top = max((n for n, line in enumerate(lines) if line == buyer), default=None)
        end = next((n + 1 for n in range(top + 1, len(lines)) if lines[n].startswith("£")), None) if top is not None else None
    if top is None or end is None:
        return None
    # (A bare number there is the item count on a bundle's picture, not the title.)
    header = [line for line in lines[top + 1:end]
              if line and not line.isdigit() and not line.endswith("profile picture")]
    # No title when the listing has been removed: the item is "" and has to be typed in.
    item = header[0] if header and not header[0].startswith("£") else ""
    received = re.search(r"You'll receive (£[\d,.]+)", text)
    received = money(received.group(1)) if received else ""
    lower = text.lower()
    return {
        "item": item,
        "buyer": buyer,
        "price": next((money(line) for line in header if line.startswith("£") and money(line)), "") or received,
        "received": received,
        "complete": "your sale is complete" in lower or "compensation received" in lower,
        "bundle": bool(re.match(r"(lot|bundle)\b", item, re.I) or re.search(r"\b\d+\s+(articles|items)\b", item, re.I)),
    }


def wait_for_copy(last):
    """Wait for a newly copied Vinted conversation (text parse_vinted can read) on the clipboard.

    Returns None if Enter is pressed, or "d" if D is pressed (to change the date sold).
    """
    root = tkinter.Tk()
    root.withdraw()
    try:
        while True:
            key = msvcrt.getwch().lower() if msvcrt.kbhit() else ""
            if key in ("\r", "\n"):
                return None
            if key == "d":
                return "d"
            try:
                text = root.clipboard_get()
            except tkinter.TclError:  # clipboard empty or not text
                text = ""
            if text != last and parse_vinted(text):
                return text
            root.update()
            time.sleep(0.5)
    finally:
        root.destroy()


def bundle_total_message(total, expected):
    """Compare a finished bundle's item prices (pence) with its Vinted total."""
    if not expected:
        return f"  Bundle total: {pounds(total)} - check it matches what the buyer paid."
    gap = pence(expected) - total
    if not gap:
        return f"  Bundle total: {pounds(total)} - matches the Vinted total."
    return (f"  WARNING: items add up to {pounds(total)} but the Vinted total is {expected}"
            f" ({pounds(abs(gap))} {'short' if gap > 0 else 'over'}).")


def record_bundle(book, sale, date_sold):
    """Record a bundle: paste its item names, match each to the Stock Sheet, then save each item
    as its own VAT row at its share of the bundle's total."""
    total, buyer = sale["price"], sale["buyer"]
    print(f"  This is a bundle ({sale['item']}) for {total} in total.")
    names = ask_lines("  Paste the item names, one per line, then press Enter on an empty line:")
    if not names:
        print("  No items pasted - skipped.")
        return
    count = re.search(r"\d+", sale["item"])
    if count and int(count.group()) != len(names):
        print(f"  WARNING: the page says {sale['item']} but {len(names)} names were pasted.")
    # The same bundle copied again: its items are already recorded for this buyer.
    repeats = [name for name in names if book.is_recorded(name, buyer)]
    if len(repeats) == len(names):
        print("  Skipped: these items are already in the VAT sheet for this buyer.")
        return
    if repeats:
        print(f"  WARNING: already in the VAT sheet for this buyer: {', '.join(repeats)}"
              " - check this bundle wasn't recorded before.")

    # Match every item first: the split needs each one's cost.
    print("\nFirst, match each item to the Stock Sheet so the price can be split by cost.")
    items = []
    for k, name in enumerate(names, start=1):
        print(f"\nBundle item {k} of {len(names)}: {name}")
        items.append(book.match(name, date_sold, buyer, {r for x in items for r in x["rows"]}))
    costs = sum(pence(x["cost"]) for x in items)
    if total and costs > pence(total):
        print(f"  WARNING: the items cost {pounds(costs)} but the bundle sold for {total},"
              " so some margins will be negative.")

    saved = 0  # pence
    for k, info in enumerate(items):
        print(f"\nBundle item {k + 1} of {len(items)} (VAT row {book.next_row}),"
              f" total so far {pounds(saved)} of {total}")
        print(f"  ITEM: {info['item']}\n  DATE SOLD: {date_sold}\n  NAME OF BUYER: {buyer}")
        # Suggest this item's share of what's left of the total (see split_bundle), so it always
        # adds up and no item sells below cost. Re-split if a price is typed instead.
        left = pence(total) - saved
        share = split_bundle(left, [pence(x["cost"]) for x in items[k:]])[0] if left > 0 else 0
        price = ask_price("PRICE PAID (this item's share)", pounds(share)[1:] if share > 0 else "")
        if info["cost"] and pence(price) < pence(info["cost"]):
            print(f"  Note: that's below this item's cost ({info['cost']}), so its margin will be negative.")
        if book.record(info["item"], date_sold, buyer, price, info):
            saved += pence(price)
    print(bundle_total_message(saved, total))


def run(book):
    """Record Vinted sales in `book` (a common.SalesBook), one copied conversation at a time."""
    last_copy = ""
    # Asked once and used for every sale, since a lot sell on the same day; D changes it.
    date_sold = ask_date("DATE SOLD for these sales", required=True)
    while True:
        print(f"\nNew sale (VAT row {book.next_row}), date sold {date_sold}")
        print("  Open a Vinted conversation and copy the page (Ctrl+A, Ctrl+C)"
              " - or press D here to change the date, Enter to finish.")
        copied = wait_for_copy(last_copy)
        if copied is None:
            break
        if copied == "d":
            date_sold = ask_date("DATE SOLD", required=True, default=date_sold)
            continue
        last_copy = copied
        sale = parse_vinted(copied)  # wait_for_copy only returns pages it can read
        print(f"  From Vinted: {sale['item'] or '(no item shown)'} | {sale['buyer']}"
              f" | {sale['price'] or 'no price found'}")
        if not sale["complete"]:
            print("  Skipped: this sale isn't complete (no \"Your sale is complete!\" on the page).")
            continue
        if not sale["item"]:
            print("  This conversation doesn't show the item (the listing may have been removed).")
            sale["item"] = ask("ITEM (copy it from the order page)")
            if not sale["item"]:
                print("  Skipped.")
                continue
        if book.is_recorded(sale["item"], sale["buyer"]):
            print("  Skipped: this item and buyer are already in the VAT sheet.")
            continue
        if sale["received"] and sale["price"] and sale["received"] != sale["price"]:
            print(f"  Note: price shown is {sale['price']} but Vinted says you'll receive {sale['received']}.")
        if sale["bundle"]:
            record_bundle(book, sale, date_sold)
            continue
        item, buyer = sale["item"], sale["buyer"]
        print(f"  DATE SOLD: {date_sold}\n  NAME OF BUYER: {buyer}")
        price = sale["price"] or ask_price("PRICE PAID")
        print(f"  PRICE PAID: {price}")
        book.record(item, date_sold, buyer, price, book.match(item, date_sold, buyer))
