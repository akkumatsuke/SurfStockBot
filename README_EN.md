# Surf Stock Bot

A Telegram bot for managing product catalogs and stop-lists for Surf Coffee. A single bot instance supports multiple locations (spots). Each spot has its own suppliers, products, stop-list, manager, employees, and activity history.

## Features

### Multiple spots
- The administrator can create spots and view each spot's data.
- Product catalogs, suppliers, stop-lists, employees, and activity logs are separated by `spot_id`.
- The same supplier and product names can be used independently across different spots.
- Each spot can have only one active manager.

### Roles and access

**Administrator** — one Telegram account specified via `ADMIN_ID`.
- Can switch between administrator mode and manager mode.
- Creates and archives spots in `⚙️ Edit spots`.
- Can view products, stop-lists, employees, managers, and history for any spot.
- Approves or rejects manager access requests.
- Can grant, temporarily block, restore, and permanently revoke manager and employee permissions.
- Can assign themselves as the manager of a new spot.

**Manager**
- Can be assigned to multiple spots, but only after administrator approval.
- Manages the product catalog and suppliers of the selected spot.
- Views and updates the stop-list for their own spot.
- Can approve, reject, block, restore, and revoke employee access only for their own spot.
- Can grant access again to an employee whose previous permissions were revoked. Users can be found by name, username, or Telegram ID, provided they are not assigned to another spot. Manual Telegram ID entry is also available.
- Can view the activity history of their spots and select a spot when opening the history section.

**Employee**
- Selects one spot when submitting an access request.
- Can be assigned to only one spot.
- Once approved by the manager, can view the catalog and stop-list, and add or remove products from the stop-list.

Blocking is temporary: the user remains assigned to the spot, and their access can be restored. Revoking permissions removes the active assignment to a specific spot but does not delete the user's profile or history. After their access is revoked, an employee can be assigned to another spot; an employee can have only one active spot at a time. Revoking a manager's permissions applies only to the selected spot and does not affect their assignments to other spots.

Deleting a spot means archiving it: the spot is removed from active lists and access is revoked, but its catalog, employees, suppliers, stop-list, and history remain in the database.

## Main menus

### Administrator
- `🏬 All spots`
- `⚙️ Edit spots` → `➕ Add spot` / `🗑 Delete spot`
- `👔 Manager requests`
- `📊 Spot data`
- `🕘 Activity history`
- `☕ Manager panel` — switches to manager mode and displays the spots assigned to the administrator.

A spot's details include an overview, products, stop-list, employees, and manager. The employee and manager sections support granting, blocking, restoring, and revoking access.

### Manager
- `📋 Current stop-list`
- `📦 Available products`
- `➕ Add to stop-list`
- `➖ Remove from stop-list`
- `⚙️ Edit catalog`
- `👥 Employees`
- `🕘 Activity history`
- `🔄 Switch spot`

A manager can also submit a request to manage an additional spot. The assignment becomes active only after administrator approval.

### Employee
- `📋 Current stop-list`
- `📦 Available products`
- `➕ Add to stop-list`
- `➖ Remove from stop-list`

## Search

The first button in every long list is `🔎 Search`. Search is available for spots, products, suppliers, employees, managers, requests, and activity history. The current stop-list is also displayed as a searchable list: products can be searched by name, supplier, category, or reason. Search returns exact matches, partial matches, and similar suggestions that account for minor typos. You can run another search without closing the original list.

## Product catalog

The catalog is managed manually through Telegram. Excel, CSV, invoices, OCR, and stock imports are not used.

- Suppliers and products are separated by spot.
- A supplier view displays only that supplier's products.
- Products currently on the stop-list are marked in the catalog.
- Bulk addition is supported: the first line contains the supplier name, and each following line contains one product.
- When adding products to an existing supplier, duplicate entries are skipped.
- Duplicate detection ignores letter case, extra spaces, and the difference between `е` and `ё` in Russian names.
- Catalog deletion is soft deletion: records and history are retained. A product or supplier with active stop-list entries cannot be deleted.

## Installation

Requirements: Python 3.11 or newer and a Telegram bot created via `@BotFather`.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Configure `.env`:

```env
BOT_TOKEN=YOUR_BOTFATHER_TOKEN
ADMIN_ID=YOUR_TELEGRAM_ID
REPORT_TIME=21:00
REPORT_TIMEZONE=Europe/Moscow
REPORT_CHAT_ID=
DATABASE_PATH=data/surf_stock.sqlite3
```

`ADMIN_ID` is the Telegram ID of the single global administrator. For older installations, the previous `MANAGER_ID` variable is supported: if `ADMIN_ID` is empty, the bot uses `MANAGER_ID` as `ADMIN_ID`.

You can find your Telegram ID by sending `/whoami` after starting the bot. Add the returned ID to `.env` and restart the application.

Start the bot:

```bash
python app.py
```

## Updating

To update from a previous version, stop the bot, back up the database, extract the new archive over the project files, and run `python app.py`. Do not replace `.env`, the `data/` directory, or `.venv/`. Version 13.4 does not require a database schema migration: the new actions use the existing access statuses and activity log.

## Updating from the single-spot version

1. Stop the bot with `Ctrl+C`.
2. Back up the database:

   ```bash
   cp data/surf_stock.sqlite3 data/surf_stock_backup.sqlite3
   ```

3. Update the project files. Do not replace your `.env`, `data/`, or `.venv/` directories — the version 13.4 archive intentionally excludes them.
4. Remove the obsolete Excel import module:

   ```bash
   bash cleanup_removed_files.sh
   ```

5. Install dependencies and start the bot:

   ```bash
   source .venv/bin/activate
   pip install -r requirements.txt
   python app.py
   ```

A fresh installation does not create a placeholder spot automatically. Add your first real spot using `➕ Add spot`.

When updating from version 13, if the database contains the automatically created `Основной спот` ("Main spot"), its name will be replaced with the name you enter when creating the first real spot. The spot ID, catalog, suppliers, users, requests, stop-list, and history are preserved. The first spot is not deleted along with its data.

When creating a spot, you can assign yourself as its manager or leave the spot without a manager. Other users can request manager access, which only you can approve. The `☕ Manager panel` button in the administrator panel opens the spots assigned to you in the regular manager interface.

## Telegram API connection

`app.py` is configured to use IPv4 when connecting to the Telegram API. This is useful on networks where the device does not have a working IPv6 route.

## Daily report

The report schedule is configured using `REPORT_TIME` and `REPORT_TIMEZONE`. If `REPORT_CHAT_ID` is set, reports for all spots are sent to the specified chat and include the corresponding spot name. If the parameter is empty, each spot's report is sent to its approved employees and manager.

## Project structure

- `app.py` — bot startup and report scheduler.
- `handlers.py` — commands, menus, requests, and Telegram handlers.
- `keyboards.py` — persistent keyboards.
- `db.py` — SQLite database, migrations, and spot-level data separation.
- `config.py` — settings loaded from `.env`.
- `services/reporting.py` — daily reports.

## Security and data

Do not publish `.env` or commit your bot token or production database to Git. Keep `data/` and `.venv/` local; commit only the source code and `.env.example` to the repository.
