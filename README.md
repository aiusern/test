# Site POS

A desktop point-of-sale and stock app for a construction-materials business.
Click products to build a sale, print an invoice, and the stock levels update
by themselves. All data is kept in **one Excel workbook**, which only the app
can change.

![Point of Sale](docs/screenshots/pos.png)

## What it does

| Tab | What you do there |
|---|---|
| **Point of Sale** | Click product tiles to add them to the sale (or type a name/SKU and press Enter). Use − / + or *Edit qty / price* to change lines (fractional quantities such as 2.5 m³ are allowed). Enter the customer, site/project, payment method and an optional discount (`50` or `5%`). **Complete Sale (F9)** saves the invoice, takes the items out of stock and creates a printable PDF. |
| **Inventory** | Add, edit and delete products (name, SKU, category, unit, price, low-stock level). **Receive Stock** adds deliveries; **Adjust Count** sets stock to a physically counted number (damage, losses, stock take). Low items are yellow and out-of-stock items are red. |
| **Invoices** | Sales history with totals for today, the last 7 days, this month or all time. Reprint any invoice, **Mark as Paid** for sales made *On Account* (on credit), or **Void** an invoice, which puts its items back into stock. |
| **Stock History** | Every movement in or out of stock: opening stock, deliveries, adjustments, sales and voids, each with its reference. |
| **Settings** | Company name, address, phone, tax/VAT number, currency symbol, tax rate, invoice numbering and footer. Also has tools for the data file. |

The header shows a warning when items are low or out of stock. Click it to see those items.

By default you cannot sell more than you have in stock. To allow it, turn on
*Allow selling more than what is in stock* in Settings.

| Inventory | Invoices | Printed invoice |
|---|---|---|
| ![](docs/screenshots/inventory.png) | ![](docs/screenshots/invoices.png) | ![](docs/screenshots/invoice_pdf.png) |

## The Excel data file

Everything is saved to `data/site_pos.xlsx`, next to the app:

| Sheet | Contents |
|---|---|
| Summary | Stock value, sales total, unpaid total, low-stock count |
| Products | Catalogue with price, stock, stock value, status |
| Invoices | One row per sale |
| Invoice Items | The lines of every invoice |
| Stock Log | Every stock movement |
| Settings | Business settings |

**It is read-only outside the app:**

- Every sheet is password-protected, so Excel will not let anyone edit cells. Filtering for viewing is still allowed.
- Between saves the file is marked *read-only* on disk.
- **View data in Excel** (in Inventory or Settings) opens a copy, so having Excel open never blocks the app from saving.
- **Export editable copy…** (Settings) writes an unlocked copy for your own reports. The master file is not touched.
- The file is saved safely: the app writes a temporary file first and then swaps it in. If a save fails, the app reloads the last good data and tells you.
- One backup is kept per day in `data/backups/` (the last 30 days).
- Invoice PDFs are kept in `data/invoices/`.

The sheet password is set in `site_pos/config.py` (`SHEET_PASSWORD`), or with the
`SITE_POS_SHEET_PASSWORD` environment variable. Change it before first use if
you want your own. To store data in a different folder (for example a synced
OneDrive folder), set `SITE_POS_DATA_DIR`.

## Install and run (Windows)

1. Install **Python 3.10 or newer** from python.org. During setup, tick *"Add Python to PATH"*.
2. Copy this folder to the computer.
3. Double-click **`run_windows.bat`**. The first time, it installs the two required packages.

Or run it from a terminal:

```bash
pip install -r requirements.txt
python main.py
```

On the first start the app offers to load sample construction products so you
can try it out. You can delete them afterwards.

### Make a single .exe (no Python needed on the shop PC)

Double-click **`build_exe.bat`** on a Windows machine that has Python. It creates
`dist\SitePOS.exe`. Put that file in its own folder on the shop computer; it will
create its `data` folder next to itself.

## Keyboard shortcuts

| Key | Action |
|---|---|
| F9 | Complete sale |
| F2 / Ctrl+F | Jump to product search |
| Enter (in search) | Add the product whose SKU matches, or the only match |
| + / − / Delete (in the sale list) | Change quantity / remove line |
| Double-click a sale line | Edit its quantity and price |

## Notes

- This is a single-computer app. Do not run two copies against the same data file at the same time.
- Excel works well for thousands of invoices. If the business grows to tens of
  thousands, a database such as SQLite would be faster, and the storage layer
  (`site_pos/storage.py`) is the only part that would need to change.

## Development

```bash
pip install -r requirements.txt pytest
python -m pytest
```

Code layout:

```
main.py                  entry point
site_pos/storage.py      Excel data store (all reads/writes, validation, backups)
site_pos/invoice_pdf.py  printable invoice
site_pos/ui/             Tkinter screens (sales, inventory, invoices, stock log, settings)
tests/                   storage and invoice tests
```
