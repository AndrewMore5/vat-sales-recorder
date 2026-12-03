# Recording eBay and Shopify sales

Both work from a report you download and put in its folder in the project: eBay reports in
`ebaycsv`, Shopify exports in `shopifycsv`. These folders aren't uploaded to GitHub (see
`.gitignore`), since the reports hold buyers' names and addresses.

```powershell
.venv\Scripts\python.exe record_sales.py --ebay       # eBay sales
.venv\Scripts\python.exe record_sales.py --shopify    # Shopify sales
.venv\Scripts\python.exe record_sales.py              # Vinted, as before
```

Add `--test` to use the copies of the sheets first (the report isn't changed in test mode).

## Getting the reports
- **eBay**: in Seller Hub go to **Orders → All orders → Download report**. The file is
  called `eBay-OrdersReport-....csv`.
- **Shopify**: in Shopify admin go to **Orders → Export**, choose **All orders** (or the
  dates you want) and **CSV**. The file is called `orders_export_1.csv` or similar.

The script reads the newest report of that kind in its folder: eBay files named
`eBay-OrdersReport-….csv` or `ebayorders….csv`, Shopify files named `orders_export….csv` or
`shopifyorders….csv`. Any other name (e.g. `original.csv`, an untouched copy) is left alone.

## What gets recorded
It asks which date to record from (Enter for everything in the report), then goes through
each item: pick its Stock Sheet row, **Enter** if it isn't in stock, or **s** to skip it (and
the rest with that name) this time. It saves straight away; **Save?** is only asked when a
stock row was picked, the order has a warning, or the date bought is after the date sold.
After an item that isn't in stock, it adds all the others with the same name straight away
(except any with a warning, which are asked about one by one).
- Only items that have been **sent** (eBay: dispatched; Shopify: fulfilled).
- **Fully refunded** orders are ignored completely (not recorded or listed); **cancelled** ones are skipped.
- **Buyer**: the buyer's real name (Shopify: the billing name, i.e. who paid).
- **Price**: the item price. On Shopify, the postage the buyer paid is added to the order's
  NeeDoh items, shared evenly between them; other items (e.g. cards) get none. eBay: no postage. Each unit gets its own VAT row
  (2 × £7.50 is two rows of £7.50), with the order date as date sold.
- Items already in the VAT sheet are skipped, so running a report twice adds nothing.

Each order is taken out of the report once it's in the VAT sheet, and when nothing
recordable is left the script offers to delete the report.

## Partial refunds and discounts
- **Shopify**: the export only gives each order's refund total, so the script works out what
  was refunded from the amount:
  - a refund of just the postage: no postage is added; of items that weren't sent: nothing changes;
  - a refund matching whole items (with or without the postage): those items are left out,
    and the order is shown with a note saying which, to check before saving;
  - everything sent refunded: ignored, like a fully refunded order;
  - anything else: a warning that the price is from before the refund.
- **eBay partly refunded orders** are shown with a warning that the price is from before the
  refund. Check the order, then save it, or press `n` at Save to skip it and enter it by hand.
- **Shopify discount codes** are flagged the same way: the price shown is before the discount.

Buyer names are personal data under UK GDPR, so keep the sheets and the reports private.
