

import os
import shutil
import sqlite3
import tempfile
import unittest

import atm_core


class CoreTestCase(unittest.TestCase):
    """Fresh database for every test."""

    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="atm-test-")
        self.addCleanup(shutil.rmtree, self.directory, True)
        original_path = atm_core.DB_PATH
        atm_core.DB_PATH = os.path.join(self.directory, "ATMdatabase.db")
        self.addCleanup(setattr, atm_core, "DB_PATH", original_path)
        atm_core.initialise_database()
        self.next_account = 20000000

    # -- helpers ---------------------------------------------------------
    def register(self, **overrides):
        self.next_account += 1
        details = dict(
            name="Alice",
            gender="Female",
            age=30,
            date_of_birth="01/01/1996",
            mobile="9876543210",
            aadhar="123456789012",
            username="alice",
            account_number=self.next_account,
        )
        details.update(overrides)
        return atm_core.register_user(**details)

    def assertRejected(self, fragment, **overrides):
        with self.assertRaises(atm_core.ATMError) as caught:
            self.register(**overrides)
        self.assertIn(fragment, str(caught.exception))
        return caught.exception

    def stored_pin(self, username):
        with atm_core.get_connection() as connection:
            row = connection.execute(
                "SELECT PIN FROM Registration_data WHERE username = ?", (username,)
            ).fetchone()
        return row["PIN"]

    def ledger(self, username):
        with atm_core.get_connection() as connection:
            rows = connection.execute(
                "SELECT kind, amount, balance_after FROM transactions WHERE username = ? ORDER BY id",
                (username,),
            ).fetchall()
        return [dict(row) for row in rows]

    def ledger_total(self, username):
        """Add credits and subtract debits, the way a passbook balances."""
        total = 0
        for row in self.ledger(username):
            if row["amount"] is None:  # version 1 entries carry no separate amount
                continue
            total += -row["amount"] if row["kind"] in atm_core.DEBIT_KINDS else row["amount"]
        return total

    # -- registration ----------------------------------------------------
    def test_registration_creates_a_zero_balance_account(self):
        account = self.register()
        self.assertEqual(account.username, "alice")
        self.assertTrue(atm_core.user_exists("alice"))
        self.assertEqual(atm_core.get_balance("alice"), 0)
        self.assertEqual(len(str(account.pin)), 4)
        self.assertTrue(1000 <= account.pin <= 9999)
        self.assertEqual(self.ledger("alice")[0]["kind"], atm_core.KIND_OPENING)

    def test_registration_stores_a_hash_not_the_pin(self):
        account = self.register()
        stored = self.stored_pin("alice")
        self.assertNotEqual(stored, account.pin)
        self.assertNotIn(str(account.pin), str(stored))
        self.assertTrue(str(stored).startswith("pbkdf2_sha256$"))

    def test_registration_rejects_non_numeric_aadhar(self):
       
        self.assertRejected("Aadhar", aadhar="12345678901a")
        self.assertFalse(atm_core.user_exists("alice"))

    def test_registration_field_checks(self):
        self.assertRejected("name", name="   ")
        self.assertRejected("gender", gender=None)
        self.assertRejected("Age", age="thirty")
        self.assertRejected("underage", age=9)
        self.assertRejected("mobile", mobile="98765")
        self.assertRejected("mobile", mobile="987654321x")
        self.assertRejected("Aadhar", aadhar="12345")
        self.assertRejected("username", username="  ")
        self.assertRejected("username", username="ali ce")
        self.assertRejected("account number", account_number="123")

    def test_registration_rejects_duplicate_username(self):
        self.register()
        self.assertRejected("already taken", username="alice", account_number=30000001)
        self.assertRejected("already taken", username="ALICE".lower(), account_number=30000002)

    def test_registration_rejects_duplicate_account_number(self):
        first = self.register()
        self.assertRejected("already taken", username="bob", account_number=first.account_number)

    def test_registration_can_generate_its_own_account_number(self):
        account = self.register(account_number=None)
        self.assertEqual(len(str(account.account_number)), 8)

    def test_registration_rejects_an_account_number_outside_the_range(self):
       
        self.assertRejected("account number must be between", account_number="00001111")
        self.assertRejected("account number must be between", account_number="00000001")
        self.assertFalse(atm_core.user_exists("alice"))

    # -- login -----------------------------------------------------------
    def test_login_with_the_right_pin(self):
        account = self.register()
        self.assertEqual(atm_core.authenticate("alice", account.pin), "alice")
        self.assertEqual(atm_core.authenticate("alice", str(account.pin)), "alice")

    def test_login_rejects_a_wrong_pin(self):
        account = self.register()
        with self.assertRaises(atm_core.ATMError):
            atm_core.authenticate("alice", account.pin + 1)
        with self.assertRaises(atm_core.ATMError):
            atm_core.authenticate("alice", "")
        with self.assertRaises(atm_core.ATMError):
            atm_core.authenticate("nobody", account.pin)

    def test_login_rejects_none_for_an_account_with_no_pin(self):
        
        self.register()
        with atm_core.get_connection() as connection:
            connection.execute("UPDATE Registration_data SET PIN = NULL WHERE username = 'alice'")
        with self.assertRaises(atm_core.ATMError):
            atm_core.authenticate("alice", "None")
        self.assertEqual(atm_core.accounts_missing_pin(), ["alice"])

    # -- deposits and withdrawals ---------------------------------------
    def test_deposit_adds_money_and_writes_the_ledger(self):
        account = self.register()
        self.assertEqual(atm_core.deposit("alice", 500), 500)
        self.assertEqual(atm_core.deposit("alice", "250"), 750)
        self.assertEqual(atm_core.get_balance("alice"), 750)
        self.assertEqual(self.ledger_total("alice"), 750)
        self.assertEqual([row["kind"] for row in self.ledger("alice")],
                         [atm_core.KIND_OPENING, atm_core.KIND_DEPOSIT, atm_core.KIND_DEPOSIT])

    def test_deposit_rejects_zero_and_negative_amounts(self):
        self.register()
        for bad in (0, -100, "abc", "", None):
            with self.assertRaises(atm_core.ATMError):
                atm_core.deposit("alice", bad)
        self.assertEqual(atm_core.get_balance("alice"), 0)
        self.assertEqual(len(self.ledger("alice")), 1)

    def test_withdrawal_takes_money_out(self):
        self.register()
        atm_core.deposit("alice", 500)
        self.assertEqual(atm_core.withdraw("alice", 200), 300)
        self.assertEqual(self.ledger_total("alice"), 300)

    def test_withdrawal_of_the_exact_balance(self):
        self.register()
        atm_core.deposit("alice", 500)
        self.assertEqual(atm_core.withdraw("alice", 500), 0)

    def test_withdrawal_over_the_balance_is_refused(self):
        self.register()
        atm_core.deposit("alice", 500)
        with self.assertRaises(atm_core.ATMError) as caught:
            atm_core.withdraw("alice", 501)
        self.assertIn("Insufficient balance", str(caught.exception))
        self.assertEqual(atm_core.get_balance("alice"), 500)

    def test_negative_withdrawal_cannot_add_money(self):
        # Version 1 only checked `amount > balance`, so -500 passed and
        # `balance - (-500)` credited the account.
        self.register()
        atm_core.deposit("alice", 500)
        with self.assertRaises(atm_core.ATMError):
            atm_core.withdraw("alice", -500)
        self.assertEqual(atm_core.get_balance("alice"), 500)
        self.assertEqual(len(self.ledger("alice")), 2)

    def test_deposit_rejects_an_amount_too_large_for_the_database(self):
       
        self.register()
        with self.assertRaises(atm_core.ATMError) as caught:
            atm_core.deposit("alice", 10 ** 30)
        self.assertIn("too large", str(caught.exception))
        self.assertEqual(atm_core.get_balance("alice"), 0)
        self.assertEqual(len(self.ledger("alice")), 1)

    def test_balance_cannot_grow_past_the_database_limit(self):
        self.register()
        self.assertEqual(atm_core.deposit("alice", atm_core.MAX_AMOUNT), atm_core.MAX_AMOUNT)
        with self.assertRaises(atm_core.ATMError) as caught:
            atm_core.deposit("alice", 1)
        self.assertIn("too large", str(caught.exception))
        self.assertEqual(atm_core.get_balance("alice"), atm_core.MAX_AMOUNT)

    # -- transfers -------------------------------------------------------
    def test_transfer_moves_money_between_accounts(self):
        self.register()
        self.register(username="bob", name="Bob", gender="Male", account_number=30000001)
        atm_core.deposit("alice", 500)
        self.assertEqual(atm_core.transfer("alice", "bob", 200), 300)
        self.assertEqual(atm_core.get_balance("alice"), 300)
        self.assertEqual(atm_core.get_balance("bob"), 200)
        self.assertEqual([row["kind"] for row in self.ledger("bob")],
                         [atm_core.KIND_OPENING, atm_core.KIND_TRANSFER_IN])
        self.assertEqual([row["kind"] for row in self.ledger("alice")],
                         [atm_core.KIND_OPENING, atm_core.KIND_DEPOSIT, atm_core.KIND_TRANSFER_OUT])

    def test_transfer_to_an_unknown_user_is_reported(self):
       
        self.register()
        atm_core.deposit("alice", 500)
        with self.assertRaises(atm_core.ATMError) as caught:
            atm_core.transfer("alice", "ghost", 100)
        self.assertIn("No account found", str(caught.exception))
        self.assertEqual(atm_core.get_balance("alice"), 500)
        self.assertEqual(len(self.ledger("alice")), 2)

    def test_transfer_to_yourself_is_refused(self):
        self.register()
        atm_core.deposit("alice", 500)
        with self.assertRaises(atm_core.ATMError) as caught:
            atm_core.transfer("alice", "alice", 100)
        self.assertIn("own account", str(caught.exception))
        self.assertEqual(atm_core.get_balance("alice"), 500)

    def test_transfer_over_the_balance_is_refused(self):
        self.register()
        self.register(username="bob", name="Bob", gender="Male", account_number=30000001)
        atm_core.deposit("alice", 500)
        with self.assertRaises(atm_core.ATMError) as caught:
            atm_core.transfer("alice", "bob", 600)
        self.assertIn("Insufficient balance", str(caught.exception))
        self.assertEqual(atm_core.get_balance("alice"), 500)
        self.assertEqual(atm_core.get_balance("bob"), 0)
        self.assertEqual(len(self.ledger("bob")), 1)

    def test_transfer_of_zero_is_refused(self):
        self.register()
        self.register(username="bob", name="Bob", gender="Male", account_number=30000001)
        with self.assertRaises(atm_core.ATMError):
            atm_core.transfer("alice", "bob", 0)

    # -- statements ------------------------------------------------------
    def test_statement_shows_entries_and_the_live_balance(self):
        self.register()
        atm_core.deposit("alice", 500)
        atm_core.withdraw("alice", 200)
        text = atm_core.statement_text("alice")
        self.assertIn("Mini Statement of alice:", text)
        self.assertIn("500 Cr | Cash deposit", text)
        self.assertIn("200 Dr | Cash withdrawal", text)
        self.assertIn("Clear Balance Rs.300", text)

    def test_statement_is_limited_to_the_last_entries(self):
        self.register()
        for _ in range(12):
            atm_core.deposit("alice", 100)
        self.assertEqual(atm_core.transaction_count("alice"), 13)  # 12 deposits + opening
        rows = atm_core.recent_transactions("alice", 10)
        self.assertEqual(len(rows), 10)
        self.assertIn("last 10 of 13", atm_core.statement_text("alice"))

    def test_balance_always_matches_the_ledger(self):
        self.register()
        self.register(username="bob", name="Bob", gender="Male", account_number=30000001)
        atm_core.deposit("alice", 1000)
        atm_core.withdraw("alice", 250)
        atm_core.transfer("alice", "bob", 300)
        atm_core.deposit("bob", 50)
        self.assertEqual(atm_core.get_balance("alice"), 450)
        self.assertEqual(atm_core.get_balance("bob"), 350)
        self.assertEqual(self.ledger_total("alice"), 450)
        self.assertEqual(self.ledger_total("bob"), 350)

    # -- PIN changes -----------------------------------------------------
    def test_pin_change_needs_the_current_pin(self):
        account = self.register()
        with self.assertRaises(atm_core.ATMError):
            atm_core.change_pin("alice", account.pin + 1, 4321)
        self.assertEqual(atm_core.authenticate("alice", account.pin), "alice")

    def test_pin_change_rejects_a_bad_new_pin(self):
        account = self.register()
        for bad in (None, "", "12345", "12a4", 12):
            with self.assertRaises(atm_core.ATMError):
                atm_core.change_pin("alice", account.pin, bad)
        self.assertEqual(atm_core.authenticate("alice", account.pin), "alice")

    def test_pin_change_rejects_a_pin_outside_the_allowed_range(self):
        
        account = self.register()
        for bad in ("0000", "0001", "0999"):
            with self.assertRaises(atm_core.ATMError) as caught:
                atm_core.change_pin("alice", account.pin, bad)
            self.assertIn("between", str(caught.exception))
        self.assertEqual(atm_core.authenticate("alice", account.pin), "alice")

    def test_pin_change_replaces_the_pin(self):
        account = self.register()
        self.assertTrue(atm_core.change_pin("alice", account.pin, 4321))
        self.assertEqual(atm_core.authenticate("alice", 4321), "alice")
        with self.assertRaises(atm_core.ATMError):
            atm_core.authenticate("alice", account.pin)

    # -- damaged data ----------------------------------------------------
    def test_balance_is_rebuilt_for_a_user_without_a_balance_row(self):
        self.register()
        with atm_core.get_connection() as connection:
            connection.execute("DELETE FROM accounts WHERE username = 'alice'")
        self.assertEqual(atm_core.get_balance("alice"), 0)
        self.assertEqual(atm_core.deposit("alice", 100), 100)


V1_SCHEMA = """
CREATE TABLE Registration_data(
    Name text,
    gender text,
    age integer,
    dob integer,
    Mobile_No text,
    Aadhar_No integer,
    username text,
    Account_number integer,
    PIN integer
);
CREATE TABLE transaction_data(
    username text,
    account_balance integer,
    transactions text
);
"""

V1_LEDGER = (
    "2024/01/01 10-00-00: 0 Account Created|"
    "2024/01/02 11-00-00: 500 Cr|"
    "2024/01/03 09-30-00: 200 Dr|"
    "2024/01/04 10-00-00: 100 Dr Transferred To bob|"
)


class LegacyMigrationTestCase(unittest.TestCase):
    """A database written by version 1 must keep its users, PINs and history."""

    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="atm-v1-")
        self.addCleanup(shutil.rmtree, self.directory, True)
        original_path = atm_core.DB_PATH
        atm_core.DB_PATH = os.path.join(self.directory, "ATMdatabase.db")
        self.addCleanup(setattr, atm_core, "DB_PATH", original_path)
        self.build_v1_database()

    def build_v1_database(self):
        connection = sqlite3.connect(atm_core.DB_PATH)
        connection.executescript(V1_SCHEMA)
        connection.execute(
            "INSERT INTO Registration_data VALUES (?,?,?,?,?,?,?,?,?)",
            ("Alice", "Female", 30, "01/01/1996", "9876543210", 123456789012, "alice", 87654321, 1234),
        )
        connection.execute(
            "INSERT INTO transaction_data VALUES (?,?,?)", ("alice", 400, V1_LEDGER)
        )
        connection.execute(
            "INSERT INTO Registration_data VALUES (?,?,?,?,?,?,?,?,?)",
            ("Carol", "Female", 30, "01/01/1996", "9876543210", 123456789013, "carol", 87654322, None),
        )
        connection.execute("INSERT INTO transaction_data VALUES (?,?,?)", ("carol", 0, ""))
        connection.commit()
        connection.close()

    def test_version_one_data_is_imported(self):
        imported = atm_core.initialise_database()
        self.assertEqual(imported, 2)
        self.assertTrue(os.path.exists(atm_core.DB_PATH + ".v1-backup"))
        self.assertEqual(atm_core.get_balance("alice"), 400)
        self.assertEqual(len(atm_core.recent_transactions("alice", 20)), 4)

    def test_version_one_plain_text_pin_still_works_then_becomes_a_hash(self):
        atm_core.initialise_database()
        self.assertEqual(atm_core.authenticate("alice", 1234), "alice")
        self.assertTrue(str(self.stored_pin("alice")).startswith("pbkdf2_sha256$"))
        self.assertEqual(atm_core.authenticate("alice", 1234), "alice")

    def test_version_one_entries_keep_their_wording(self):
        atm_core.initialise_database()
        text = atm_core.statement_text("alice")
        self.assertIn("2024/01/02 11-00-00: 500 Cr", text)
        self.assertIn("200 Dr", text)
        self.assertIn("100 Dr Transferred To bob", text)
        self.assertIn("Clear Balance Rs.400", text)

    def test_version_one_entries_are_read_as_the_right_kind(self):
        atm_core.initialise_database()
        kinds = [row["kind"] for row in atm_core.recent_transactions("alice", 20)]
        self.assertEqual(kinds, [atm_core.KIND_OPENING, atm_core.KIND_DEPOSIT,
                                 atm_core.KIND_WITHDRAWAL, atm_core.KIND_TRANSFER_OUT])

    def test_migration_runs_only_once(self):
        atm_core.initialise_database()
        self.assertEqual(atm_core.initialise_database(), 0)
        self.assertEqual(atm_core.transaction_count("alice"), 4)

    def test_migrated_accounts_still_work(self):
        atm_core.initialise_database()
        self.assertEqual(atm_core.deposit("alice", 100), 500)
        self.assertEqual(atm_core.withdraw("alice", 500), 0)

    def test_version_one_account_with_a_null_pin_cannot_log_in(self):
        atm_core.initialise_database()
        for guess in ("None", "", "0"):
            with self.assertRaises(atm_core.ATMError):
                atm_core.authenticate("carol", guess)
        self.assertEqual(atm_core.accounts_missing_pin(), ["carol"])

    def stored_pin(self, username):
        with atm_core.get_connection() as connection:
            row = connection.execute(
                "SELECT PIN FROM Registration_data WHERE username = ?", (username,)
            ).fetchone()
        return row["PIN"]


class RecoveryFileTestCase(unittest.TestCase):
    """The plain-text login recovery file written next to the database."""

    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="atm-recovery-")
        self.addCleanup(shutil.rmtree, self.directory, True)

        original_path = atm_core.DB_PATH
        atm_core.DB_PATH = os.path.join(self.directory, "ATMdatabase.db")
        self.addCleanup(setattr, atm_core, "DB_PATH", original_path)

        original_recovery = atm_core.RECOVERY_PATH_OVERRIDE
        atm_core.RECOVERY_PATH_OVERRIDE = None
        self.addCleanup(setattr, atm_core, "RECOVERY_PATH_OVERRIDE", original_recovery)

        atm_core.initialise_database()

    def register(self, username="alice", account_number=20000001):
        return atm_core.register_user(
            name=username.title(),
            gender="Female",
            age=30,
            date_of_birth="01/01/1996",
            mobile="9876543210",
            aadhar="123456789012",
            username=username,
            account_number=account_number,
        )

    def test_the_file_sits_next_to_the_database(self):
        self.assertEqual(
            atm_core.recovery_path(),
            os.path.join(self.directory, atm_core.RECOVERY_FILE_NAME),
        )

    def test_there_is_nothing_to_recover_before_an_account_exists(self):
        self.assertFalse(os.path.exists(atm_core.recovery_path()))
        self.assertEqual(atm_core.recovery_records(), {})
        self.assertEqual(atm_core.recovery_text(), "")

    def test_a_new_account_writes_its_login_details(self):
        account = self.register()
        text = atm_core.recovery_text()
        self.assertIn("Keep this file private", text)
        records = atm_core.recovery_records()
        self.assertIn("alice", records)
        self.assertEqual(records["alice"]["Name"], "Alice")
        self.assertEqual(records["alice"]["Username"], "alice")
        self.assertEqual(records["alice"]["Account No"], str(account.account_number))
        self.assertEqual(records["alice"]["PIN"], str(account.pin))
       
        self.assertEqual(atm_core.authenticate("alice", records["alice"]["PIN"]), "alice")

    def test_a_pin_change_is_written_and_becomes_the_current_one(self):
        account = self.register()
        atm_core.change_pin("alice", account.pin, 4321)
        records = atm_core.recovery_records()
        self.assertEqual(records["alice"]["PIN"], "4321")
        self.assertEqual(records["alice"]["Note"], "PIN changed")
        self.assertEqual(atm_core.authenticate("alice", "4321"), "alice")
       
        self.assertIn(str(account.pin), atm_core.recovery_text())

    def test_two_accounts_are_both_recorded(self):
        self.register("alice", 20000001)
        self.register("bob", 20000002)
        self.assertEqual(sorted(atm_core.recovery_records()), ["alice", "bob"])

    def test_a_failed_write_does_not_break_the_account(self):
       
        atm_core.RECOVERY_PATH_OVERRIDE = self.directory  # a folder, not a file
        account = self.register()
        self.assertTrue(atm_core.user_exists("alice"))
        self.assertEqual(atm_core.authenticate("alice", account.pin), "alice")


if __name__ == "__main__":
    unittest.main(verbosity=2)
