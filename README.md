# VAT margin scheme sales recorder

Records second-hand sales from Vinted, eBay and Shopify in a Google Sheets VAT record
(UK VAT margin scheme) and marks the items sold in a Google Sheets stock list.

For each sale it:
- adds a row to the **VAT sheet**: item, date sold, buyer and price, plus the receipt
  number, date bought, seller and cost taken from the stock list;
- finds the item in the **Stock Sheet** and fills in its date sold, sold price and buyer;
- leaves the sheet's own formulas (margin, VAT due) to work out the rest.

Sales that are already in the VAT sheet are skipped, so running it twice adds nothing.

## Setup

Needs Windows, because the Vinted mode reads the clipboard and keyboard.

1. **Install Python**
   - Download Python 3 (Tested on v3.14) from [python.org/downloads](https://www.python.org/downloads/)
     and run the installer.
   - On the first screen, tick **"Add python.exe to PATH"**, then click **Install Now**.
     The standard installer includes tkinter, which the script uses for the clipboard.
   - Open a new PowerShell window and check that it worked:
     ```powershell
     python --version
     ```
     If this opens the Microsoft Store instead, turn off the `python.exe` app installer
     aliases in Settings → Apps → Advanced app settings → App execution aliases, then try again.

2. **Get the code**: download or clone this repository, then open PowerShell in its folder:
   ```powershell
   cd path\to\the\project\folder
   ```

3. **Create a virtual environment and install the packages**
   A virtual environment (`.venv`) keeps this project's packages separate from the rest of
   your computer. You only need to make it once.
   ```powershell
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install --upgrade pip
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
   Every command in this README runs `.venv\Scripts\python.exe`, so it always uses the
   virtual environment without "activating" it first.
   - *Optional:* to type plain `python` instead, activate it in each new terminal with
     `.venv\Scripts\Activate.ps1`. The prompt then starts with `(.venv)`. If PowerShell says
     running scripts is disabled, allow it once with
     `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
   - *In VS Code:* press **Ctrl+Shift+P** → **Python: Select Interpreter** and choose the
     one in `.venv`. New terminals then activate it automatically.
   - If the packages ever get into a mess, delete the `.venv` folder and repeat this step.
     (`.venv` is in `.gitignore`, so it's never uploaded.)

4. **Google service account**
   - In Google Cloud, create a project, turn on the **Google Sheets API** and the
     **Google Drive API**, and create a service account with a JSON key.
   - Save the key in this folder as `service_account.json`
     (see `service_accountexample.json` for its layout). It's in `.gitignore`: never upload it.

5. **Point it at your sheets.** Either:
   - **Try it with example sheets**: make two new, blank Google Sheets in
     your own Google Drive (e.g. at [sheets.new](https://sheets.new)), share each with the
     service account's email address (`client_email` in the key) as an **Editor**, then run:
     ```powershell
     .venv\Scripts\python.exe record_sales.py --setup
     ```
     Paste each sheet's link when asked. It fills them with made-up example stock and sales
     (see [`--setup`](#--setup)) and saves their IDs in `.env` for you.
   - **Or import the example sheets by hand**: the same example sheets are in the
     [`examples`](examples) folder as Excel files. Upload `Example VAT sheet.xlsx` and
     `Example Stock Sheet.xlsx` to Google Drive and open each with **Google Sheets**
     (or in a blank sheet: File → Import → Upload → *Replace spreadsheet*). Then **File → Save
     as Google Sheets** if offered, share both with the service account as an **Editor**, and
     put their IDs in `.env` as below. Check **File → Settings → Locale** is *United Kingdom*.
   - **Or use sheets you already have**: share both with the service account as an
     **Editor**, copy `.env.example` to `.env` and put in your two sheet IDs (the long ID in
     each sheet's URL, `docs.google.com/spreadsheets/d/<ID>/edit`):
     ```powershell
     Copy-Item .env.example .env
     ```
     ```
     VAT_SHEET_ID=1AbC...
     STOCK_SHEET_ID=1XyZ...
     ```
     They need the layout below, and the tab `Sheet1`.

   `.env` is in `.gitignore`, so your sheet IDs are never uploaded.

### The sheets
- **VAT sheet**: row 1 must have these headers (any order and any capitals; other
  columns are left alone):
  `Item Numer (Reciept Number)`, `DATE BOUGHT`, `ITEM`, `NAME OF SELLER`,
  `COST OF ITEM`, `DATE SOLD`, `NAME OF BUYER`, `PRICE PAID`
- **Stock Sheet**: columns A–H are item, date purchased, purchase price, seller,
  receipt, date sold, sold price, buyer. The script only ever writes F–H, and only
  where they're blank.
- Both sheets should use the UK locale (File → Settings) so £ prices and dd/mm/yyyy
  dates are read correctly. The script warns you if one doesn't.

## Running it

```powershell
.venv\Scripts\python.exe record_sales.py [option]
```

Each run first checks for VAT rows that can now be completed from the Stock Sheet
(for example, a purchase price added after the sale was entered) and offers to fill them in.

### Arguments

| Argument | What it does |
|---|---|
| *(none)* | **Vinted**: record sales from copied Vinted conversation pages. |
| `--ebay` | **eBay**: record the dispatched orders in the newest eBay orders report in `ebaycsv/`. |
| `--shopify` | **Shopify**: record the fulfilled orders in the newest Shopify orders export in `shopifycsv/`. |
| `--fill` | Match VAT rows that were entered as "not in stock" to the Stock Sheet and fill in their purchase details. |
| `--merge` | Combine several VAT rows that were really one listing into a single row. |
| `--setup` | Turn two blank Google Sheets into an example VAT sheet and Stock Sheet, filled with made-up data, and save their IDs in `.env`. |
| `--test` | Use the newest **"Copy of …"** of each sheet instead of the real ones. Add it to any of the above. |

Use one of `--setup`, `--ebay`, `--shopify`, `--fill` or `--merge` at a time, plus `--test` if
wanted. For example, `record_sales.py --shopify --test` tries a Shopify import on the copies.
If more than one is given, the first in this order wins: `--setup`, `--merge`, `--fill`, `--ebay`, `--shopify`.

### Vinted (no argument)
1. Enter the **date sold** for this batch (press **D** later to change it).
2. Open a Vinted conversation in your browser and copy the whole page (**Ctrl+A**, **Ctrl+C**).
   The script picks up the item, buyer and price by itself.
3. Pick the matching Stock Sheet row(s) and confirm **Save?**
4. Copy the next conversation, or press **Enter** to finish.

Only completed sales ("Your sale is complete!") are recorded. For a bundle, you paste or
type the item names and the price is split between them by cost.

### eBay (`--ebay`) and Shopify (`--shopify`)
Download a report and put it in its folder:
- **eBay**: Seller Hub → Orders → All orders → **Download report**. Put it in
  `ebaycsv/`, named `eBay-OrdersReport-….csv` or `ebayorders….csv`.
- **Shopify**: Shopify admin → Orders → **Export** → All orders → CSV. Put it in
  `shopifycsv/`, named `orders_export….csv` or `shopifyorders….csv`.

The newest matching file is used. Files with other names (e.g. an untouched `original.csv`)
are left alone.

Then:
1. Choose the date to record from (**Enter** for the whole report). Oldest sales go first.
2. For each item, at the stock prompt:
   - type the **number(s)** of the matching Stock Sheet rows (e.g. `2` or `1,3`);
   - type **other words** to search again;
   - press **Enter** if it isn't in stock (the purchase details are left blank for `--fill` later);
   - type **s** to skip it, and every other item with the same name, for this run.
3. It saves straight away. **Save?** is only asked when stock rows were picked, the
   order has a warning, or the date bought is after the date sold.
4. After an item that isn't in stock, it adds **all the other items with the same name**
   straight away, also as not in stock. Any of them with a warning are still asked about one by one.

What's recorded:
- only items that have been sent (eBay: dispatched; Shopify: fulfilled);
- not cancelled orders; fully refunded orders are ignored completely (not recorded or listed);
- the buyer's real name (Shopify: the billing name);
- the item price, one VAT row per unit, with the order date as the date sold. **Postage**: on Shopify,
  the postage the buyer paid is added to the order's NeeDoh items, shared evenly between them
  (other items, like cards, are sent free and get none). eBay prices don't include postage.

**Shopify refunds**: the export only gives each order's refund total, so the script works out
what was refunded from the amount. A refund of just the postage means no postage is added. A
refund that matches whole items (with or without the postage) leaves those items out, and the order is
shown with a note saying which. If everything sent was refunded, the order is ignored like a fully refunded one.

A refund it can't match, an eBay partial refund, or a Shopify discount code is shown with a
**warning**, because the price is from before the refund or discount. Check the order before saving.

Each order is removed from the report once all its items are in the VAT sheet. When
nothing recordable is left, it offers to delete the report. In `--test` mode the report is
never changed.

### Matching stock
The Stock Sheet is searched by the words in the item's name, with rare words counting for more.
The best five unsold matches are shown, oldest stock first. Nothing is ever picked
automatically: you always choose.

### `--fill`
Lists the VAT rows that have an item but no match in the Stock Sheet. Enter a row number,
pick the stock row(s), and confirm. It fills in only the blank receipt, date bought, seller
and cost cells, and marks the stock rows sold (a sale over several rows is split by cost).
Press **Enter** to finish.

Stock already marked sold to the same buyer that day is still offered (in case the Stock Sheet
was filled in first), unless the buyer's other matched sales that day account for it.

The list shows 20 rows at a time: type **+** for the next 20. Type words instead of a row
number (e.g. `kfc doomsday`) to list only the rows whose item has them all, and **-** to
show every row again.

After a row is matched to one stock row, any other unmatched rows sold **the same day** that
are the same stock item are listed with an unsold stock row each (oldest bought first), and
**Match these too?** fills them all at once. For example, 12 NeeDoh lanterns sold on 12/10 in
different colours all go to the *… w/ Sticker Sheet* stock rows. A row only counts if its item
has every word of the stock name (near spellings count, e.g. *Color* for *Colour*), so a
lantern without the sticker sheet, a *NeeDoh Sticker Sheet - Christmas* on its own, or a
lantern sold another day isn't included. Rows with exactly
the same title as the one you matched are always offered the same stock, even if you picked
a different stock name for it (e.g. the plain lanterns, once the sticker-sheet ones ran out).
If there's less stock left than sales, as many as possible are matched and the rest stay in
the list.

### `--merge`
Enter the VAT row numbers to combine, e.g. `72-75` or `40,41,43`. You can change the item
name and the total price. Costs are added up, and the first row becomes the merged row; the
others are removed. You're warned if the rows have different buyers or dates. The Stock Sheet
isn't changed. Press **Enter** to finish.

### `--setup`
Makes an example VAT sheet and Stock Sheet from two blank Google Sheets, to try the script
out or show what it does. They're laid out like the originals:
- **VAT sheet**: headers A–J (receipt, date bought, item, seller, cost, date sold, price paid,
  buyer, margin, VAT due), with **MARGIN ON SALE** `=G-E` and **VAT DUE** `=0.1667*I`
  (1/6 of the margin, the margin scheme rate). Each new sale's row copies these formulas.
- **Stock Sheet**: headers A–H as described in [The sheets](#the-sheets).
- Both get a table with a coloured header and banded rows, a frozen header row, column
  widths, £ and date formats, and the UK locale.

They're filled with made-up stock and sales (every name is fictional), set up so each feature
has something to work on:

| Try | What's there |
|---|---|
| `--ebay` | 6 example orders. Two buyers of *Space Quest Adventures* get the two copies, oldest first; one order has two different items; one was partly refunded (warning); one hasn't been sent (skipped); one was fully refunded (ignored). |
| `--shopify` | 9 example orders. 2 *Squishy Stress Balls* matched to stock; 3 *Glow Edition* balls that aren't in stock (the other two are added automatically after the first); a postage-only refund (recorded normally); a refunded keyring (left out); a discount code (warning); an unsent order and a fully refunded one. |
| Vinted (no argument) | Open `examples/vinted-sale-EXAMPLE.txt` and press **Ctrl+A**, **Ctrl+C** while the script waits. `vinted-bundle-EXAMPLE.txt` is a 2-item bundle: when asked for the item names, paste the two lines at the bottom of the file. |
| `--fill` | The *Puzzle Platformer 2* sale was entered as not in stock, but it is in the Stock Sheet. |
| `--merge` | The two *Blu-ray Film Collection* rows (VAT rows 5–6) were really one listing. |
| Margin and VAT | Sales at a profit, and one at a loss (the *Striker Rookie* card). |

Setup copies the example eBay and Shopify reports from `examples/` into `ebaycsv/` and
`shopifycsv/`, unless a real report is already waiting there. The script edits and then deletes
the copy as it records, and the original stays in `examples/`, so to run the demo again, set up
fresh sheets or copy the report back in. An example report is never recorded into sheets that
aren't the example ones: the script stops and says so.

Make the sheets yourself, in your own Drive, so that you own them. A service account can't
own files. For safety, setup refuses any sheet that already has something in it. If `.env`
already has sheet IDs, it shows them and asks before replacing them (the default is No).

### `--test`
Make a copy of each sheet in Google Sheets (File → Make a copy, keeping the name
"Copy of …") and share the copies with the service account. `--test` uses the most recently
changed copy of each.

## Google's limits
Google Sheets allows about 60 changes a minute, and each saved sale uses 3. If the limit is
reached, or Google is busy, the script waits and carries on by itself.

## Privacy
The order reports and both sheets hold buyers' names and addresses, which are personal data
under UK GDPR. `.gitignore` keeps all `.csv` and `.json` files (except the example key) out of
the repository; keep the sheets private too.

## Files
| File | |
|---|---|
| `record_sales.py` | The script to run: opens the sheets, handles the arguments, `--merge` and `--fill`. |
| `newsheets.py` | `--setup`: makes the example sheets. Run it on its own (`python newsheets.py`, needs `pip install openpyxl`) to remake the Excel files in `examples/`. |
| `examples/` | The example VAT sheet and Stock Sheet as Excel files, to import into Google Sheets, and made-up orders to record on them: an eBay report, a Shopify export and two copied Vinted pages. |
| `common.py` | Shared code: matching stock, splitting prices, writing to both sheets. |
| `vinted.py` | Reads copied Vinted conversation pages. |
| `reports.py` | Shared eBay/Shopify report handling: finding, reading and trimming the CSV. |
| `ebay.py` / `shopify.py` | Read each platform's report. |
| `.env.example` | Placeholder for `.env`, which holds your sheet IDs. |
| `SETUP.md` | More detail on the eBay and Shopify reports. |

## Licence
MIT: see [LICENSE](LICENSE). Free to use, change and share, with no warranty.
