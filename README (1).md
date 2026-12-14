# ICC Bank ATM

A desktop ATM and internet-banking simulator written in Python. It has a dark-themed Tkinter interface on top of a small, tested SQLite core: open an account, sign in with a four-digit PIN, deposit, withdraw, transfer money to another account holder, check your balance, read a mini statement and change your PIN.

The app is a learning project, not a real banking system. All data stays on your own machine.

**Version:** 2.1.2  **Build:** 2026-12-12

## Features

- **Account registration** with field-by-field checks: name, gender (`Male`, `Female`, `Others`), age (whole number, minimum 10), date of birth, 10-digit mobile number, 12-digit Aadhar number, a unique username without spaces, and an 8-digit account number between `11111111` and `99999999` that you can type or have generated with the **Get New** button.
- **Automatic PIN issue.** A four-digit PIN between `1111` and `9999` is generated with `secrets`, shown once on screen, and stored only as a salted `pbkdf2_sha256` hash (120,000 iterations, 16-byte hex salt).
- **Deposits, withdrawals and transfers** with validation: whole-rupee amounts only, nothing zero or negative, no overdraft, no transfer to yourself, no transfer to a username that does not exist, and a guard against amounts or balances too large for SQLite's integer range (the ceiling is 2^62).
- **Live balance and recent activity.** The dashboard shows your balance and your last five ledger entries; the Mini Statement page lists the last ten with a running balance.
- **Indian number formatting** everywhere: `Rs.1,23,456` rather than `Rs.123,456`.
- **Change PIN** behind your current PIN, plus a logout button in the top bar that returns to the sign-in screen.
- **Login recovery file.** Every PIN the app creates or changes is also appended to a plain-text file, so a forgotten login can be looked up. The forgot-PIN page shows the file's path, explains how to read it, and can open it in your desktop's default editor.
- **Version 1 data migration.** If an older database with the `transaction_data` table is found, it is backed up once and its plain-text ledger is parsed into the new ledger.
- **No pop-up dialogs.** Every success, error and information message appears as an inline coloured strip on the page you are on: green for success, red for an error, neutral for information. A message never follows you to the next screen.
- **87 automated tests** (45 for the core, 42 for the interface) that run without a display.

## Screens

Every screen is built inside one 1000 × 690 window with the same top bar: the ICC BANK ATM brand on the left, and, once you are signed in, "Signed in as *username*" with a Logout button on the right.

| Screen | What it does |
| --- | --- |
| Sign in | Username and PIN, with links to register and to "Forgot your PIN?" |
| Forgot PIN | Shows the recovery file's path, explains how to find your PIN in it, warns you to keep it private, and opens the file |
| Registration | Two-column form for the eight fields, with **Get New**, **Reset** and **Back to login** |
| Dashboard | Greeting, live balance, six action tiles, the last five ledger entries, and a link to the full statement |
| Cash Deposit | Amount field with quick-amount chips (`Rs.500`, `Rs.1,000`, `Rs.2,000`, `Rs.5,000`) |
| Cash Withdrawal | The same form, refused if it would overdraw the account |
| Cash Transfer | Receiver's username and amount, on one page |
| Balance Enquiry | Your clear balance in large type, with the time it was read |
| Mini Statement | Last ten ledger entries as a table: date, description, amount, balance after; then the clear balance |
| Change PIN | Current PIN, new PIN and confirmation |

## Requirements

- Python 3.8 or newer.
- Tkinter, which comes with the official Python installers on Windows and macOS. On Debian/Ubuntu install it with `sudo apt install python3-tk`.

There are no third-party packages. Everything the app uses comes from the Python standard library (`sqlite3`, `hashlib`, `hmac`, `secrets`, `shutil`, `datetime`, `re`, `subprocess`, `tkinter`).

The code also runs on Python 3.15: a small `prefix_match()` helper in `atm_core.py` uses the newer `re.Pattern.prefixmatch` spelling where it exists and falls back to `re.Pattern.match` elsewhere. `run.cmd` prefers `py -3.15`, then any Python 3, then `python`.

If you start the program with a Python that was built without Tk, it stops with a message telling you to install the `tcl/tk and IDLE` component rather than printing a traceback.

## Getting started

Clone the repository and run the app from the project folder:

```bash
git clone https://github.com/<your-username>/<your-repo>.git
cd <your-repo>
python ATMmain.py
```

On Windows you can also double-click **`run.cmd`**. It finds a Python 3 on your machine, runs `ATMmain.py`, writes the program's output to `run-log.txt`, prints that log when the app closes, and keeps the window open so you can read any error.

To print the version without opening a window:

```bash
python ATMmain.py --version
```

On startup the program prints its version, build stamp and the database path, then creates any missing tables. Register an account, note the PIN shown in the green strip, and sign in.

## How to use it

1. On the sign-in screen choose **New user? Create an account**.
2. Fill in the form. Leave the account number blank to have one generated, or press **Get New** to fill it in, or type your own eight-digit number.
3. The PIN is shown once, in the success strip. Write it down: the database holds only a hash, so it cannot be read back. A copy also goes to the recovery file.
4. Sign in and use the dashboard tiles to deposit, withdraw, transfer, check your balance, view the statement or change your PIN.
5. The dashboard's **Recent activity** list shows five entries; **View full statement** opens the ten-entry table.

## Project structure

```
ATMmain.py            Tkinter interface: screens, palette, form handling, entry point
atm_core.py           All rules and data access: validation, hashing, ledger, migration
test_atm_core.py      Unit tests for the core (45)
test_atm_gui.py       Tests for the screens, with a stub tkinter when headless (42)
run.cmd               Windows launcher: finds Python, runs the app, shows its log
run-tests.cmd         Windows launcher for both test suites
console.svg           A 16 × 16 terminal icon kept with the project
ATMdatabase.db        SQLite database, created or opened on startup
ATM_recovery_login_data.txt   Created on first registration; keep private
```

`ATMmain.py` imports everything it needs from `atm_core.py`; it holds no business rules of its own. That split is what lets the whole test suite run without opening a window.

Inside `ATMmain.py` all screens live on one `ATMApp` class. Each page is drawn by a `show_*` method that clears the window and rebuilds it, the `submit_*` methods call into `atm_core`, and a single `_attempt()` wrapper turns any `ATMError` into the red message strip. Colours, fonts and button styles are module-level constants at the top of the file.

## Data and storage

The database is a single SQLite file with four tables and three indexes:

| Table | Purpose |
| --- | --- |
| `schema_meta` | Schema version and one-off migration flags |
| `Registration_data` | Name, gender, age, date of birth, mobile, Aadhar, username, account number, PIN hash |
| `accounts` | One balance row per username, with the time it last changed |
| `transactions` | The append-only ledger: timestamp, kind, amount, balance after, counterparty, note |

Ledger kinds are `opening`, `deposit`, `withdrawal`, `transfer_in`, `transfer_out` and `legacy`. A transfer writes two rows in one transaction, one on each side. The balance and its ledger entry are always written together inside a single connection that commits on success and rolls back on error, and the tests check that the two never drift apart.

### Configuration

Both settings are optional environment variables:

| Variable | Default | Meaning |
| --- | --- | --- |
| `ATM_DB` | `ATMdatabase.db` next to the code | Path of the SQLite database |
| `ATM_RECOVERY` | `ATM_recovery_login_data.txt` next to the database | Path of the login recovery file |

```bash
ATM_DB=/tmp/atm.db python ATMmain.py
```

If the database cannot be opened (missing folder, read-only disk, locked file) the program says so, suggests setting `ATM_DB`, and exits with status 1 instead of showing a traceback.

## Tests

Run both suites from the project folder:

```bash
python -m unittest test_atm_core -v
python -m unittest test_atm_gui -v
```

Or run the two files directly, which is what `run-tests.cmd` does on Windows, with deprecation warnings promoted to errors:

```bash
python -W error::DeprecationWarning test_atm_core.py
python -W error::DeprecationWarning test_atm_gui.py
```

Each test builds its own temporary database and temporary recovery file, so nothing touches your real data. The interface tests check whether a display is available; when there is none, or when `tkinter` cannot be imported at all, they substitute a small stub `tkinter` module (frames, labels, entries, buttons, the variable types and `TclError`) before importing `ATMmain`, so the whole suite still runs on CI or a headless server. Both suites pass on a clean checkout: 45 + 42 tests.

What the tests cover: registration checks, hashing, login with and without a hash, deposits, withdrawals and transfers including the negative-amount and overdraft cases, the SQLite integer ceiling, the statement limit, PIN change, the version 1 migration and its plain-text PIN upgrade, the recovery file (including a failed write), every screen building, the absence of pop-up dialogs, the message strip's colours, and the Indian number grouping.

## Upgrading from version 1

Version 1 kept every transaction in one long text string inside a `transaction_data` table and stored PINs in plain text. On startup, if that table is present and has not been imported yet:

1. The database is copied once to `<database>.v1-backup`.
2. Each old entry is parsed into a row of the new `transactions` table, keeping its original wording. Entries that cannot be parsed are kept as `legacy` rows with their text intact.
3. Old plain-text PINs keep working and are replaced with a hash the first time they are used successfully.

The import is recorded in `schema_meta` and never runs twice, and accounts that already exist in the new tables are skipped.

Version 1 could also wipe a PIN when its "new PIN" dialog was cancelled. At startup the program lists any account whose stored PIN is empty and warns that it cannot log in.

## Security notes

This is a teaching project. It is honest about what it does and does not protect:

- PINs are salted and hashed with PBKDF2-HMAC-SHA256; the database never holds the PIN itself, and comparisons use `hmac.compare_digest`.
- The recovery file **does** hold PINs in plain text by design, so a forgotten login can be recovered. Anyone who can read that file can sign in to the account. Keep it out of version control and off shared machines.
- A failure to write the recovery file is reported on stderr and does not break the banking operation, so a read-only folder still lets you use the app.
- There is no encryption at rest, no network layer, no rate limiting and no lockout after wrong PIN attempts.
- The Aadhar number is stored as a whole number, exactly as entered, and is not masked anywhere.
- The date of birth is a free-text field: the form shows a `DD/MM/YYYY` hint, but the value is stored exactly as typed and is not checked against that format.


## Limitations

- Single machine, single user at a time; no server or multi-user concurrency handling beyond SQLite's own locking.
- Amounts are whole rupees; there is no paise support.
- The interface is fixed at 1000 × 690 pixels and uses Segoe UI and Consolas, so it looks best on Windows. Tk falls back to its own fonts elsewhere, and the fixed size means a very small screen may clip the page.
- The mini statement is a fixed ten entries; there is no date range or export.
- `run.cmd` and `run-tests.cmd` are Windows batch files. On macOS and Linux run the Python commands directly.

## Disclaimer

ICC Bank is fictional. This software moves no real money and must not be used to store real account details. It exists to demonstrate a clean split between interface and core logic, with a test suite covering both.
