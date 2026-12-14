

import datetime
import hashlib
import hmac
import os
import re
import secrets
import shutil
import sqlite3
import sys
from contextlib import contextmanager
from typing import NamedTuple

__version__ = "2.1.2"
BUILD_STAMP = "2026-12-12"

APP_NAME = "ICC Bank ATM"


MIN_AGE = 10
MOBILE_LENGTH = 10
AADHAR_LENGTH = 12
ACCOUNT_NUMBER_LENGTH = 8
MIN_ACCOUNT_NUMBER = 11111111
MAX_ACCOUNT_NUMBER = 99999999
PIN_LENGTH = 4
MIN_PIN = 1111
MAX_PIN = 9999
STATEMENT_SIZE = 10

MAX_AMOUNT = 2 ** 62

GENDERS = ("Male", "Female", "Others")

# Ledger entry kinds.
KIND_OPENING = "opening"
KIND_DEPOSIT = "deposit"
KIND_WITHDRAWAL = "withdrawal"
KIND_TRANSFER_IN = "transfer_in"
KIND_TRANSFER_OUT = "transfer_out"
KIND_LEGACY = "legacy"

DEBIT_KINDS = frozenset({KIND_WITHDRAWAL, KIND_TRANSFER_OUT})

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DB_PATH = os.environ.get("ATM_DB") or os.path.join(BASE_DIR, "ATMdatabase.db")


RECOVERY_FILE_NAME = "ATM_recovery_login_data.txt"
RECOVERY_PATH_OVERRIDE = os.environ.get("ATM_RECOVERY")
RECOVERY_RULE = "-" * 74
RECOVERY_HEADER = (
    "# " + APP_NAME + " - login recovery data\n"
    "# Keep this file private: anyone who reads it can sign in to the account.\n"
    "# One block is added every time a PIN is created or changed, so the last\n"
    "# block for a user name holds the PIN that works now.\n"
)

LEGACY_TABLE = "transaction_data"
LEGACY_IMPORT_KEY = "legacy_ledger_imported"
HASH_NAME = "pbkdf2_sha256"
HASH_ITERATIONS = 120_000


LEGACY_ENTRY = re.compile(r"^(?P<created_at>\d{4}/\d{2}/\d{2} \d{2}-\d{2}-\d{2}): (?P<description>.*)$")
LEGACY_TRANSFER_OUT = re.compile(r"^(?P<amount>-?\d+) Dr Transferred To (?P<counterparty>.+)$")
LEGACY_TRANSFER_IN = re.compile(r"^(?P<amount>-?\d+) Cr Transaferred From (?P<counterparty>.+)$")
LEGACY_WITHDRAWAL = re.compile(r"^(?P<amount>-?\d+) Dr$")
LEGACY_DEPOSIT = re.compile(r"^(?P<amount>-?\d+) Cr$")
LEGACY_OPENING = re.compile(r"^0 Account Created$")


_PREFIX_MATCH = getattr(re.Pattern, "prefixmatch", None) or re.Pattern.match


def prefix_match(pattern, text):
    """Match ``pattern`` at the start of ``text``.

    Same semantics as ``re.match``, using the Python 3.15 spelling where it
    exists.  Returns a match object or ``None``.
    """
    return _PREFIX_MATCH(pattern, text)



class ATMError(Exception):
    """A problem the person using the app should see and act on."""


class NewAccount(NamedTuple):
    username: str
    pin: int
    account_number: int


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def now_stamp():
    """Timestamp format used by version 1, kept so old and new data match."""
    return datetime.datetime.now().strftime("%Y/%m/%d %H-%M-%S")


def _clean(value):
    """Normalise user input: ``None`` and stray spaces both become clean text."""
    return "" if value is None else str(value).strip()


def _is_digits(value, length=None):
    text = _clean(value)
    if not (text.isascii() and text.isdigit()):
        return False
    return length is None or len(text) == length


def _as_amount(value):
    """Validate a money amount: a whole number greater than zero."""
    text = _clean(value)
    if not text:
        raise ATMError("Enter an amount.")
    if not (text.isascii() and text.lstrip("-").isdigit()):
        raise ATMError("Enter a whole number amount.")
    amount = int(text)
    if amount <= 0:
        raise ATMError("Amount must be greater than zero.")
    if amount > MAX_AMOUNT:
        raise ATMError("That amount is too large.")
    return amount


def _as_pin(value):
    """Validate a new PIN (existing PINs are never re-validated, so v1 data still works)."""
    text = _clean(value)
    if not text:
        raise ATMError("Enter a PIN.")
    if not (text.isascii() and text.isdigit()):
        raise ATMError("The PIN must contain digits only.")
    if len(text) != PIN_LENGTH:
        raise ATMError(f"The PIN must be exactly {PIN_LENGTH} digits.")
    if not MIN_PIN <= int(text) <= MAX_PIN:
        # Generation never produces 0000-1110, so accepting them here left the
        # two halves of the rule disagreeing.
        raise ATMError(f"Choose a PIN between {MIN_PIN} and {MAX_PIN}.")
    return text


def hash_pin(pin, salt=None, iterations=HASH_ITERATIONS):
    """Return a self-describing ``pbkdf2_sha256$iterations$salt$hash`` string."""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", _clean(pin).encode("utf-8"), salt.encode("utf-8"), iterations
    ).hex()
    return f"{HASH_NAME}${iterations}${salt}${digest}"


def pin_is_hashed(stored):
    return isinstance(stored, str) and stored.startswith(HASH_NAME + "$")


def verify_pin(pin, stored):
    """Check a PIN against a stored hash, or a plain-text value from version 1."""
    if stored is None:
        return False
    text = _clean(pin)
    if not text:
        return False
    if not pin_is_hashed(stored):
        # Version 1 stored the PIN as plain text (often as an integer).
        return hmac.compare_digest(text, _clean(stored))
    try:
        _, iterations, salt, digest = str(stored).split("$")
        candidate = hashlib.pbkdf2_hmac(
            "sha256", text.encode("utf-8"), salt.encode("utf-8"), int(iterations)
        ).hex()
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(candidate, digest)


@contextmanager
def get_connection():
    """One connection per unit of work; commits on success, rolls back on error."""
    connection = sqlite3.connect(DB_PATH, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def _table_exists(connection, name):
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone()
    return row is not None


def _meta_get(connection, key):
    row = connection.execute("SELECT value FROM schema_meta WHERE key = ?", (key,)).fetchone()
    return None if row is None else row["value"]


def _meta_set(connection, key, value):
    connection.execute(
        "INSERT OR REPLACE INTO schema_meta (key, value) VALUES (?, ?)", (key, str(value))
    )


# --------------------------------------------------------------------------
# Schema and version 1 migration
# --------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta(
    key text PRIMARY KEY,
    value text
);
CREATE TABLE IF NOT EXISTS Registration_data(
    Name text,
    gender text,
    age integer,
    dob text,
    Mobile_No text,
    Aadhar_No integer,
    username text,
    Account_number integer,
    PIN text
);
CREATE TABLE IF NOT EXISTS accounts(
    username text PRIMARY KEY,
    account_balance integer NOT NULL DEFAULT 0,
    updated_at text
);
CREATE TABLE IF NOT EXISTS transactions(
    id integer PRIMARY KEY AUTOINCREMENT,
    username text NOT NULL,
    created_at text NOT NULL,
    kind text NOT NULL,
    amount integer,
    balance_after integer,
    counterparty text,
    note text
);
CREATE INDEX IF NOT EXISTS idx_transactions_username ON transactions(username, id);
CREATE INDEX IF NOT EXISTS idx_registration_username ON Registration_data(username);
CREATE INDEX IF NOT EXISTS idx_registration_account ON Registration_data(Account_number);
"""


def _create_schema():
    with get_connection() as connection:
        connection.executescript(SCHEMA)
        _meta_set(connection, "schema_version", __version__)


def legacy_import_pending():
    """True when a version 1 ``transaction_data`` table has not been imported yet."""
    with get_connection() as connection:
        if not _table_exists(connection, LEGACY_TABLE):
            return False
        return not _meta_get(connection, LEGACY_IMPORT_KEY)


def backup_database(path=None):
    """Copy the database once, before version 1 data is imported."""
    source = DB_PATH if path is None else path
    target = f"{source}.v1-backup"
    if os.path.exists(source) and not os.path.exists(target):
        shutil.copy2(source, target)
        return target
    return None


def _parse_legacy_entry(entry):
    """Turn one ``stamp: description|`` item from a version 1 ledger into a row."""
    text = _clean(entry)
    if not text:
        return None
    match = prefix_match(LEGACY_ENTRY, text)
    if match is None:
       
        return {"created_at": "", "kind": KIND_LEGACY, "amount": None, "counterparty": None, "note": text}
    created_at = match.group("created_at")
    description = match.group("description").strip()
    kind, amount, counterparty = KIND_LEGACY, None, None
    for pattern, detected in (
        (LEGACY_TRANSFER_OUT, KIND_TRANSFER_OUT),
        (LEGACY_TRANSFER_IN, KIND_TRANSFER_IN),
        (LEGACY_WITHDRAWAL, KIND_WITHDRAWAL),
        (LEGACY_DEPOSIT, KIND_DEPOSIT),
        (LEGACY_OPENING, KIND_OPENING),
    ):
        found = prefix_match(pattern, description)
        if found is not None:
            kind = detected
            if detected != KIND_OPENING:
                amount = int(found.group("amount"))
                counterparty = found.groupdict().get("counterparty")
            else:
                amount = 0
            break
    return {"created_at": created_at, "kind": kind, "amount": amount, "counterparty": counterparty, "note": description}


def migrate_legacy_database():
    """Import version 1 balances and ledgers.  Safe to call repeatedly."""
    imported = 0
    with get_connection() as connection:
        if not _table_exists(connection, LEGACY_TABLE):
            return 0
        if _meta_get(connection, LEGACY_IMPORT_KEY):
            return 0
        rows = connection.execute(
            f"SELECT username, account_balance, transactions FROM {LEGACY_TABLE}"
        ).fetchall()
        for row in rows:
            username = _clean(row["username"])
            if not username:
                continue
            existing = connection.execute(
                "SELECT 1 FROM accounts WHERE username = ?", (username,)
            ).fetchone()
            if existing is not None:
                continue
            connection.execute(
                "INSERT INTO accounts (username, account_balance, updated_at) VALUES (?, ?, ?)",
                (username, int(row["account_balance"] or 0), now_stamp()),
            )
            for entry in _clean(row["transactions"]).split("|"):
                parsed = _parse_legacy_entry(entry)
                if parsed is None:
                    continue
                connection.execute(
                    """INSERT INTO transactions
                       (username, created_at, kind, amount, balance_after, counterparty, note)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (username, parsed["created_at"], parsed["kind"], parsed["amount"], None,
                     parsed["counterparty"], parsed["note"]),
                )
            imported += 1
        _meta_set(connection, LEGACY_IMPORT_KEY, "1")
    return imported


def initialise_database():
    """Create missing tables and import a version 1 database once.

    Returns the number of version 1 accounts imported.
    """
    _create_schema()
    if not legacy_import_pending():
        return 0
    backup_database()
    return migrate_legacy_database()


def accounts_missing_pin():
    """Users whose stored PIN is empty - version 1 could wipe a PIN if the
    "new PIN" dialog was cancelled.  Such accounts need a new PIN to log in.
    """
    with get_connection() as connection:
        rows = connection.execute("SELECT username, PIN FROM Registration_data").fetchall()
    return [row["username"] for row in rows if not _clean(row["PIN"])]


# --------------------------------------------------------------------------
# Login recovery file
# --------------------------------------------------------------------------

def recovery_path():
    """Where the plain-text login recovery file is written."""
    if RECOVERY_PATH_OVERRIDE:
        return RECOVERY_PATH_OVERRIDE
    folder = os.path.dirname(os.path.abspath(DB_PATH))
    return os.path.join(folder, RECOVERY_FILE_NAME)


def _write_recovery(connection, username, pin, note):
    """Add one block of known login details to the recovery file.

    Called while the PIN is still known in the clear - the database only keeps
    a salted hash - and never allowed to break the banking transaction: a
    read-only folder is reported on stderr and the account still works.
    """
    row = connection.execute(
        "SELECT Name, Account_number FROM Registration_data WHERE username = ? LIMIT 1",
        (username,),
    ).fetchone()
    name = "" if row is None else _clean(row["Name"])
    account = "" if row is None else row["Account_number"]
    block = (
        f"{RECOVERY_RULE}\n"
        f"Name       : {name}\n"
        f"Username   : {_clean(username)}\n"
        f"Account No : {account}\n"
        f"PIN        : {_clean(pin)}\n"
        f"Recorded   : {now_stamp()}\n"
        f"Note       : {note}\n"
    )
    path = recovery_path()
    try:
        new_file = not os.path.exists(path)
        with open(path, "a", encoding="utf-8") as handle:
            if new_file:
                handle.write(RECOVERY_HEADER)
            handle.write(block)
    except OSError as error:
        print(
            f"Warning: could not update the recovery file at {path}: {error}",
            file=sys.stderr,
        )
    return path


def recovery_records():
    """The latest known login details per user name, read back from the file."""
    path = recovery_path()
    if not os.path.exists(path):
        return {}
    records = {}
    current = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text or text.startswith("#") or set(text) == {"-"}:
                if current.get("Username"):
                    records[current["Username"]] = current
                current = {}
                continue
            if ":" not in text:
                continue
            key, _, value = text.partition(":")
            current[key.strip()] = value.strip()
    if current.get("Username"):
        records[current["Username"]] = current
    return records


def recovery_text():
    """The whole recovery file as text ("" when nothing has been written)."""
    path = recovery_path()
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


# --------------------------------------------------------------------------
# Accounts
# --------------------------------------------------------------------------

def user_exists(username):
    username = _clean(username)
    if not username:
        return False
    with get_connection() as connection:
        row = connection.execute(
            "SELECT 1 FROM Registration_data WHERE username = ? LIMIT 1", (username,)
        ).fetchone()
    return row is not None


def account_number_exists(account_number):
    number = int(account_number)
    with get_connection() as connection:
        row = connection.execute(
            "SELECT 1 FROM Registration_data WHERE Account_number = ? LIMIT 1", (number,)
        ).fetchone()
    return row is not None


def generate_account_number():
    """A random eight digit account number that is not already in use."""
    span = MAX_ACCOUNT_NUMBER - MIN_ACCOUNT_NUMBER + 1
    for _ in range(100):
        candidate = secrets.randbelow(span) + MIN_ACCOUNT_NUMBER
        if not account_number_exists(candidate):
            return candidate
    raise ATMError("Could not find an unused account number. Please try again.")


def register_user(name, gender, age, date_of_birth, mobile, aadhar, username, account_number=None):
    """Validate the registration form, create the account and return its PIN.

    Raises :class:`ATMError` with a specific message for the first bad field.
    Version 1 silently accepted a 12 character Aadhar number that was not
    numeric, because the mobile number was re-validated twice by mistake.
    """
    name = _clean(name)
    gender = _clean(gender)
    date_of_birth = _clean(date_of_birth)
    username = _clean(username)

    if not name:
        raise ATMError("Enter the account holder's name.")
    if gender not in GENDERS:
        raise ATMError("Select a gender.")
    if not _is_digits(age):
        raise ATMError("Age must be a whole number.")
    if int(_clean(age)) < MIN_AGE:
        raise ATMError(f"You are underage. Wait {MIN_AGE - int(_clean(age))} more year(s).")
    if not _is_digits(mobile, MOBILE_LENGTH):
        raise ATMError(f"The mobile number must be exactly {MOBILE_LENGTH} digits.")
    if not _is_digits(aadhar, AADHAR_LENGTH):
        raise ATMError(f"The Aadhar number must be exactly {AADHAR_LENGTH} digits.")
    if not username:
        raise ATMError("Enter a username.")
    if any(character.isspace() for character in username):
        raise ATMError("The username cannot contain spaces.")
    if user_exists(username):
        raise ATMError("That username is already taken. Try a new one.")
    if account_number is None or _clean(account_number) == "":
        account_number = generate_account_number()
    elif not _is_digits(account_number, ACCOUNT_NUMBER_LENGTH):
        raise ATMError(f"The account number must be exactly {ACCOUNT_NUMBER_LENGTH} digits.")
    account_number = int(_clean(account_number))
    if not MIN_ACCOUNT_NUMBER <= account_number <= MAX_ACCOUNT_NUMBER:
        
        raise ATMError(
            f"The account number must be between {MIN_ACCOUNT_NUMBER} and {MAX_ACCOUNT_NUMBER}."
        )
    if account_number_exists(account_number):
        raise ATMError("That account number is already taken. Try a new one.")

    pin = secrets.randbelow(MAX_PIN - MIN_PIN + 1) + MIN_PIN
    with get_connection() as connection:
        connection.execute(
            """INSERT INTO Registration_data
               (Name, gender, age, dob, Mobile_No, Aadhar_No, username, Account_number, PIN)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (name, gender, int(_clean(age)), date_of_birth, _clean(mobile), int(_clean(aadhar)),
             username, account_number, hash_pin(pin)),
        )
        connection.execute(
            "INSERT INTO accounts (username, account_balance, updated_at) VALUES (?, 0, ?)",
            (username, now_stamp()),
        )
        _record(connection, username, KIND_OPENING, 0, 0)
        _write_recovery(connection, username, pin, "account created")
    return NewAccount(username=username, pin=pin, account_number=account_number)


def authenticate(username, pin):
    """Return the username when the PIN is correct, otherwise raise ATMError."""
    username = _clean(username)
    pin = _clean(pin)
    if not username or not pin:
        raise ATMError("Enter both the username and PIN.")
    with get_connection() as connection:
        row = connection.execute(
            "SELECT rowid, PIN FROM Registration_data WHERE username = ? LIMIT 1", (username,)
        ).fetchone()
        if row is None or not verify_pin(pin, row["PIN"]):
            raise ATMError("Invalid username or PIN.")
        if not pin_is_hashed(row["PIN"]):
           
            connection.execute(
                "UPDATE Registration_data SET PIN = ? WHERE rowid = ?", (hash_pin(pin), row["rowid"])
            )
    return username


def change_pin(username, current_pin, new_pin):
    """Replace a PIN after checking the current one.

    The new PIN must be four digits: version 1 wrote ``NULL`` over the PIN when
    the "new PIN" dialog was cancelled, after which the account could be opened
    by typing the word "None" (``str(None)`` matched the stored ``NULL``).
    """
    username = _require_user(username)
    with get_connection() as connection:
        row = connection.execute(
            "SELECT rowid, PIN FROM Registration_data WHERE username = ? LIMIT 1", (username,)
        ).fetchone()
        if row is None or not verify_pin(current_pin, row["PIN"]):
            raise ATMError("The current PIN is incorrect.")
        new_pin = _as_pin(new_pin)
        connection.execute(
            "UPDATE Registration_data SET PIN = ? WHERE rowid = ?", (hash_pin(new_pin), row["rowid"])
        )
        _write_recovery(connection, username, new_pin, "PIN changed")
    return True


def _require_user(username):
    """Normalise a username and make sure it belongs to a registered user."""
    username = _clean(username)
    if not username:
        raise ATMError("No user is signed in.")
    if not user_exists(username):
        raise ATMError(f"No account found for '{username}'.")
    return username


# --------------------------------------------------------------------------
# Balances and ledger
# --------------------------------------------------------------------------

def _balance(connection, username):
    """Read a balance, creating a zero row for a registered user that has none."""
    row = connection.execute(
        "SELECT account_balance FROM accounts WHERE username = ?", (username,)
    ).fetchone()
    if row is None:
        connection.execute(
            "INSERT INTO accounts (username, account_balance, updated_at) VALUES (?, 0, ?)",
            (username, now_stamp()),
        )
        return 0
    return int(row["account_balance"])


def _set_balance(connection, username, amount):
    if not 0 <= int(amount) <= MAX_AMOUNT:
        raise ATMError("That would make the balance too large to store.")
    connection.execute(
        "UPDATE accounts SET account_balance = ?, updated_at = ? WHERE username = ?",
        (int(amount), now_stamp(), username),
    )


def _record(connection, username, kind, amount, balance_after, counterparty=None):
    if kind == KIND_TRANSFER_OUT:
        note = f"Transferred to {counterparty}"
    elif kind == KIND_TRANSFER_IN:
        note = f"Transferred from {counterparty}"
    elif kind == KIND_OPENING:
        note = "Account created"
    elif kind == KIND_WITHDRAWAL:
        note = "Cash withdrawal"
    elif kind == KIND_DEPOSIT:
        note = "Cash deposit"
    else:
        note = kind
    connection.execute(
        """INSERT INTO transactions
           (username, created_at, kind, amount, balance_after, counterparty, note)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (username, now_stamp(), kind, int(amount), int(balance_after), counterparty, note),
    )


def get_balance(username):
    username = _require_user(username)
    with get_connection() as connection:
        row = connection.execute(
            "SELECT account_balance FROM accounts WHERE username = ?", (username,)
        ).fetchone()
    return 0 if row is None else int(row["account_balance"])


def deposit(username, amount):
    """Add cash and return the new balance.  Amounts must be greater than zero."""
    username = _require_user(username)
    amount = _as_amount(amount)
    with get_connection() as connection:
        balance = _balance(connection, username)
        balance += amount
        _set_balance(connection, username, balance)
        _record(connection, username, KIND_DEPOSIT, amount, balance)
    return balance


def withdraw(username, amount):
    """Pay out cash and return the new balance.

    Version 1 only compared the amount with the balance, so a negative amount
    (which the dialog allowed) *increased* the balance.
    """
    username = _require_user(username)
    amount = _as_amount(amount)
    with get_connection() as connection:
        balance = _balance(connection, username)
        if amount > balance:
            raise ATMError(f"Insufficient balance. Available: Rs.{balance}.")
        balance -= amount
        _set_balance(connection, username, balance)
        _record(connection, username, KIND_WITHDRAWAL, amount, balance)
    return balance


def transfer(sender, receiver, amount):
    """Move money between two accounts in a single transaction.

    Returns the sender's new balance.  Version 1 quietly did nothing when the
    receiver did not exist, because the lookup swallowed its own error and
    returned ``None``.
    """
    sender = _require_user(sender)
    receiver = _clean(receiver)
    if not receiver:
        raise ATMError("Enter the receiver's username.")
    if receiver == sender:
        raise ATMError("You cannot transfer money to your own account.")
    receiver = _require_user(receiver)
    amount = _as_amount(amount)
    with get_connection() as connection:
        sender_balance = _balance(connection, sender)
        if amount > sender_balance:
            raise ATMError(f"Insufficient balance. Available: Rs.{sender_balance}.")
        receiver_balance = _balance(connection, receiver) + amount
        sender_balance -= amount
        _set_balance(connection, sender, sender_balance)
        _set_balance(connection, receiver, receiver_balance)
        _record(connection, sender, KIND_TRANSFER_OUT, amount, sender_balance, receiver)
        _record(connection, receiver, KIND_TRANSFER_IN, amount, receiver_balance, sender)
    return sender_balance


def recent_transactions(username, limit=STATEMENT_SIZE):
    """The last ``limit`` ledger entries, oldest first."""
    username = _require_user(username)
    with get_connection() as connection:
        rows = connection.execute(
            """SELECT created_at, kind, amount, balance_after, counterparty, note
               FROM transactions WHERE username = ? ORDER BY id DESC LIMIT ?""",
            (username, int(limit)),
        ).fetchall()
    return [dict(row) for row in reversed(rows)]


def transaction_count(username):
    username = _require_user(username)
    with get_connection() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS total FROM transactions WHERE username = ?", (username,)
        ).fetchone()
    return int(row["total"])


def statement_text(username):
    """A plain-text mini statement: the last few entries plus the live balance."""
    username = _require_user(username)
    rows = recent_transactions(username)
    total = transaction_count(username)
    heading = f"Mini Statement of {username}:"
    if total > len(rows):
        heading += f"  (last {len(rows)} of {total})"
    lines = [heading, "-" * 46]
    if not rows:
        lines.append("No transactions recorded yet.")
    for row in rows:
        if row["balance_after"] is None:
           
            lines.append(f"{row['created_at']}: {row['note']}")
            continue
        direction = "Dr" if row["kind"] in DEBIT_KINDS else "Cr"
        lines.append(
            f"{row['created_at']}: {row['amount']} {direction} | {row['note']} | Bal: Rs.{row['balance_after']}"
        )
    lines.append("-" * 46)
    lines.append(f"Clear Balance Rs.{get_balance(username)} - as on {now_stamp()}")
    return "\n".join(lines)