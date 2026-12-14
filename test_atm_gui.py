

import os
import re
import shutil
import sys
import tempfile
import types
import unittest

import atm_core


def _real_tk_works():
    try:
        import tkinter

        root = tkinter.Tk()
        root.destroy()
        return True
    except Exception:
        return False


REAL_TK = _real_tk_works()


class _Widget:
    """Minimal stand-in for a Tk widget."""

    def __init__(self, master=None, cnf=None, **options):
        self.master = master
        self.options = dict(cnf or {})
        self.options.update(options)
        self.children = []
        if isinstance(master, _Widget):
            master.children.append(self)

    def place(self, **options):
        self.options.update(options)

    def pack(self, **options):
        self.options.update(options)

    def pack_info(self):
        return dict(self.options)

    def place_info(self):
        return dict(self.options)

    def grid(self, **options):
        self.options.update(options)

    def grid_info(self):
        return dict(self.options)

    def place_forget(self):
        pass

    def pack_forget(self):
        pass

    def grid_forget(self):
        pass

    def configure(self, **options):
        self.options.update(options)

    config = configure

    def cget(self, key):
        return self.options.get(key, "")

    def bind(self, sequence=None, func=None, add=None):
        self.options.setdefault("bindings", {})[sequence] = func

    def focus_set(self):
        pass

    focus = focus_set

    def winfo_children(self):
        return list(self.children)

    def winfo_width(self):
        return self.options.get("width", 0)

    def winfo_height(self):
        return self.options.get("height", 0)

    winfo_reqwidth = winfo_width
    winfo_reqheight = winfo_height

    def destroy(self):
        for child in list(self.children):
            child.destroy()
        if isinstance(self.master, _Widget) and self in self.master.children:
            self.master.children.remove(self)

    def mainloop(self, n=0):
        return None

    def update(self):
        pass

    update_idletasks = update

    def withdraw(self):
        pass

    def deiconify(self):
        pass

    def protocol(self, name=None, func=None):
        pass

    def title(self, value=None):
        if value is not None:
            self.options["title"] = value
        return self.options.get("title", "")

    def geometry(self, value=None):
        if value is not None:
            self.options["geometry"] = value
        return self.options.get("geometry", "")

    def resizable(self, width=None, height=None):
        pass

    def minsize(self, width=None, height=None):
        pass

    def columnconfigure(self, index, **options):
        self.options.setdefault("columns", {})[index] = options

    def rowconfigure(self, index, **options):
        self.options.setdefault("rows", {})[index] = options

    def pack_propagate(self, flag):
        pass

    def grid_propagate(self, flag):
        pass


class _Entry(_Widget):
    def get(self):
        return self.options.get("text", "")

    def insert(self, index, text):
        self.options["text"] = self.options.get("text", "") + str(text)

    def delete(self, first, last=None):
        self.options["text"] = ""


class _Button(_Widget):
    def invoke(self):
        command = self.options.get("command")
        if command is not None:
            command()


class _Variable:
    default = 0

    def __init__(self, master=None, value=None, name=None):
        self.value = self.default if value is None else value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class _StringVariable(_Variable):
    default = ""


class _IntVariable(_Variable):
    default = 0


class _BooleanVariable(_Variable):
    default = False


class _TclError(Exception):
    pass


def _install_stub_tkinter():
    tk = types.ModuleType("tkinter")
    tk.Widget = _Widget
    tk.Tk = _Widget
    tk.Frame = _Widget
    tk.Label = _Widget
    tk.Radiobutton = _Widget
    tk.Entry = _Entry
    tk.Button = _Button
    tk.StringVar = _StringVariable
    tk.IntVar = _IntVariable
    tk.BooleanVar = _BooleanVariable
    tk.TclError = _TclError
    tk.END = "end"
    tk.TkVersion = 8.6
    for constant in ("W", "E", "N", "S", "X", "Y", "LEFT", "RIGHT", "TOP",
                     "BOTTOM", "BOTH"):
        setattr(tk, constant, constant)

    sys.modules["tkinter"] = tk


if not REAL_TK:
    _install_stub_tkinter()

import ATMmain  


class GuiTestCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="atm-gui-")
        self.addCleanup(shutil.rmtree, self.directory, True)

        original_path = atm_core.DB_PATH
        atm_core.DB_PATH = os.path.join(self.directory, "ATMdatabase.db")
        self.addCleanup(setattr, atm_core, "DB_PATH", original_path)
        atm_core.initialise_database()

        self.root = ATMmain.Tk()
        self.addCleanup(self.root.destroy)
        if REAL_TK:
            self.root.withdraw()
        self.app = ATMmain.ATMApp(self.root)
        self.app.show_home()
        self.next_account = 20000000

    # -- helpers ---------------------------------------------------------
    def register(self, username="alice", **overrides):
        self.next_account += 1
        details = dict(
            name=username.title(),
            gender="Female",
            age=30,
            date_of_birth="01/01/1996",
            mobile="9876543210",
            aadhar="123456789012",
            username=username,
            account_number=self.next_account,
        )
        details.update(overrides)
        return atm_core.register_user(**details)

    def make_entry(self, text=""):
        widget = ATMmain.Entry(self.app.frame, width=20)
        widget.insert(0, text)
        return widget

    def make_gender(self, value):
        variable = ATMmain.IntVar(master=self.app.frame)
        variable.set(value)
        return variable

    def submit_registration(self, name="Alice", gender=1, age="30", dob="01/01/1996",
                            mobile="9876543210", aadhar="123456789012",
                            username="alice", account_number="87654321"):
        self.app.show_registration()
        self.app.handle_registration(
            self.make_entry(name), self.make_gender(gender), self.make_entry(age),
            self.make_entry(dob), self.make_entry(mobile), self.make_entry(aadhar),
            self.make_entry(username), self.make_entry(account_number),
        )

    def sign_in(self, username="alice", pin=None):
        account = None
        if not atm_core.user_exists(username):
            account = self.register(username)
        if account is not None and pin is None:
            pin = account.pin
        self.app.show_home()
        self.app.handle_login(self.make_entry(username), self.make_entry(str(pin)))
        return pin

    def widgets(self, parent):
        """Every widget under ``parent``, however deeply nested."""
        found = []
        for child in parent.winfo_children():
            found.append(child)
            found.extend(self.widgets(child))
        return found

    def texts(self, parent):
        """The text of every label/button under ``parent``."""
        found = []
        for widget in self.widgets(parent):
            try:
                label = widget.cget("text")
            except ATMmain.TclError:
                continue
            if label:
                found.append(label)
        return found

    def type_into(self, entry, text):
        entry.delete(0, ATMmain.END)
        entry.insert(0, text)
        return entry

    
    def test_the_app_has_no_popup_dialogs_at_all(self):
       
        self.assertFalse(hasattr(ATMmain, "messagebox"))
        self.assertFalse(hasattr(ATMmain, "simpledialog"))
        self.assertIsNotNone(self.app.banner)
        self.assertEqual(self.app.banner_text(), "")

    def test_the_old_white_card_is_gone(self):
        self.assertFalse(hasattr(ATMmain, "CARD_COLOUR"))
        self.assertFalse(hasattr(ATMmain, "CARD_PADDING"))

    # -- screens ---------------------------------------------------------
    def test_every_screen_builds(self):
        self.assertGreater(len(self.root.winfo_children()), 0)
        self.app.show_registration()
        self.assertEqual(self.root.title(), "Registration")
        self.register()
        self.app.username.set("alice")
        self.app.show_account()
        self.assertEqual(self.root.title(), "Account")
        for screen in (self.app.handle_deposit, self.app.handle_withdrawal,
                       self.app.handle_transfer, self.app.handle_change_pin,
                       self.app.handle_balance_enquiry, self.app.handle_mini_statement):
            screen()
            self.assertGreater(len(self.root.winfo_children()), 0, screen.__name__)

    def test_new_screen_replaces_the_old_one(self):
        
        for _ in range(3):
            self.app.show_registration()
            self.app.show_home()
        self.assertEqual(len(self.root.winfo_children()), 1)

    def test_every_screen_paints_its_own_dark_background(self):
       
        self.assertFalse(hasattr(ATMmain, "ASSET_DIR"))
        for show in (self.app.show_home, self.app.show_registration):
            show()
            self.assertEqual(self.app.frame.cget("bg"), ATMmain.BACKDROP_COLOUR,
                             show.__name__)
            self.assertEqual(self.app.body.cget("bg"), ATMmain.BACKDROP_COLOUR,
                             show.__name__)

    def test_a_message_from_one_screen_does_not_follow_to_the_next(self):
        self.app.notify("something happened", "info")
        self.assertEqual(self.app.banner_text(), "something happened")
        self.app.show_registration()
        self.assertEqual(self.app.banner_text(), "")
        self.assertEqual(self.app.banner.cget("text"), "")

    def test_a_success_message_is_green_and_an_error_is_red(self):
        self.app.notify("done", "success")
        self.assertEqual(self.app.banner.cget("fg"), ATMmain.SUCCESS)
        self.app.notify("broken", "error")
        self.assertEqual(self.app.banner.cget("fg"), ATMmain.DANGER)

    # -- login -----------------------------------------------------------
    def test_login_with_the_right_pin_opens_the_dashboard_without_a_notice(self):
        
        self.sign_in("alice", None)
        self.assertEqual(self.app.username.get(), "alice")
        self.assertEqual(self.root.title(), "Account")
        self.assertEqual(self.app.banner_text(), "")
        self.assertIn("Welcome back, alice", " ".join(self.texts(self.app.body)))

    def test_login_with_a_wrong_pin_reports_it_and_stays_on_the_home_screen(self):
        account = self.register()
        self.app.show_home()
        self.app.handle_login(self.make_entry("alice"),
                              self.make_entry(str(account.pin + 1)))
        self.assertEqual(self.app.banner_kind(), "error")
        self.assertIn("Invalid username or PIN", self.app.banner_text())
        self.assertEqual(self.root.title(), atm_core.APP_NAME)
        self.assertEqual(self.app.username.get(), "")

    def test_login_with_an_unknown_user_reports_it(self):
        self.app.handle_login(self.make_entry("ghost"), self.make_entry("1234"))
        self.assertEqual(self.app.banner_kind(), "error")
        self.assertEqual(self.root.title(), atm_core.APP_NAME)

    def test_login_with_an_empty_field_reports_it(self):
        self.app.handle_login(self.make_entry(""), self.make_entry(""))
        self.assertEqual(self.app.banner_kind(), "error")
        self.assertIn("username and PIN", self.app.banner_text())

    # -- registration ----------------------------------------------------
    def test_registration_through_the_form_shows_a_working_pin(self):
        self.submit_registration()
        message = self.app.banner_text()
        match = re.search(r"Your PIN is (\d{4})", message)
        self.assertIsNotNone(match, message)
        self.assertEqual(self.app.banner_kind(), "success")
        self.assertTrue(atm_core.user_exists("alice"))
        self.assertEqual(self.root.title(), atm_core.APP_NAME)
        self.assertEqual(atm_core.authenticate("alice", match.group(1)), "alice")

    def test_registration_with_a_bad_aadhar_is_refused(self):
        self.submit_registration(aadhar="12345678901a")
        self.assertIn("Aadhar", self.app.banner_text())
        self.assertEqual(self.app.banner_kind(), "error")
        self.assertFalse(atm_core.user_exists("alice"))

    def test_registration_without_a_gender_is_refused(self):
       
        self.submit_registration(gender=0)
        self.assertIn("gender", self.app.banner_text())
        self.assertFalse(atm_core.user_exists("alice"))

    def test_get_new_account_number_fills_the_field(self):
        self.app.show_registration()
        field = self.make_entry()
        self.app.fill_account_number(field)
        self.assertEqual(len(str(field.get())), 8)
        self.assertEqual(self.app.banner_text(), "")  # no error was reported

    def registration_entries(self):
        """The entries on the registration screen, in the order they are built."""
        return [w for w in self.widgets(self.app.body) if isinstance(w, ATMmain.Entry)]

    def test_the_date_of_birth_field_shows_the_format_as_a_hint(self):
        self.app.show_registration()
        # Name, Age, Date of Birth, Mobile, Aadhar, User Name, Account No
        dob = self.registration_entries()[2]
        self.assertEqual(dob.get(), ATMmain.DATE_HINT)
        self.assertEqual(dob.cget("fg"), ATMmain.HINT_COLOUR)
        
        self.assertEqual(ATMmain.entry_value(dob), "")

    def test_the_date_of_birth_hint_never_reaches_the_database(self):
        self.app.show_registration()
        name, age, dob, mobile, aadhar, username, account = self.registration_entries()
        for entry, text in ((name, "Alice"), (age, "30"), (mobile, "9876543210"),
                            (aadhar, "123456789012"), (username, "alice"),
                            (account, "87654321")):
            self.type_into(entry, text)
        self.app.handle_registration(name, self.make_gender(1), age, dob, mobile,
                                     aadhar, username, account)
        self.assertTrue(atm_core.user_exists("alice"))
        with atm_core.get_connection() as connection:
            row = connection.execute(
                "SELECT dob FROM Registration_data WHERE username = 'alice'"
            ).fetchone()
        self.assertEqual(row["dob"], "")

    def test_a_typed_date_of_birth_is_kept_as_typed(self):
        self.app.show_registration()
        name, age, dob, mobile, aadhar, username, account = self.registration_entries()
        for entry, text in ((name, "Alice"), (age, "30"), (mobile, "9876543210"),
                            (aadhar, "123456789012"), (username, "alice"),
                            (account, "87654321")):
            self.type_into(entry, text)
        self.type_into(dob, "12/05/1996")
        self.app.handle_registration(name, self.make_gender(1), age, dob, mobile,
                                     aadhar, username, account)
        with atm_core.get_connection() as connection:
            row = connection.execute(
                "SELECT dob FROM Registration_data WHERE username = 'alice'"
            ).fetchone()
        self.assertEqual(row["dob"], "12/05/1996")

    # -- dashboard -------------------------------------------------------
    def test_the_dashboard_shows_the_live_balance(self):
        self.sign_in("alice", None)
        atm_core.deposit("alice", 12500)
        self.app.show_account()
        self.assertIsNotNone(self.app.balance_label)
        self.assertEqual(self.app.balance_label.cget("text"), "Rs.12,500")

    def test_every_account_action_is_on_the_dashboard(self):
        self.sign_in("alice", None)
        labels = self.texts(self.app.frame)
        for expected in ("Balance Enquiry", "Mini Statement", "Change PIN",
                         "Cash Withdrawal", "Cash Deposit", "Cash Transfer", "Logout"):
            self.assertIn(expected, labels)

    # -- deposit ---------------------------------------------------------
    def test_deposit_through_the_form(self):
        self.sign_in("alice", None)
        self.app.handle_deposit()
        self.assertIsNotNone(self.app.amount_entry)
        self.type_into(self.app.amount_entry, "500")
        self.app.submit_deposit()
        self.assertEqual(atm_core.get_balance("alice"), 500)
        self.assertEqual(self.app.banner_kind(), "success")
        self.assertIn("500", self.app.banner_text())
        self.assertEqual(self.root.title(), "Account")  # back on the dashboard

    def test_deposit_of_an_enormous_amount_is_reported(self):
        
        self.sign_in("alice", None)
        self.app.handle_deposit()
        self.type_into(self.app.amount_entry, str(10 ** 30))
        self.app.submit_deposit()
        self.assertEqual(self.app.banner_kind(), "error")
        self.assertIn("too large", self.app.banner_text())
        self.assertEqual(atm_core.get_balance("alice"), 0)

    def test_an_empty_deposit_form_changes_nothing(self):
        self.sign_in("alice", None)
        self.app.handle_deposit()
        self.app.submit_deposit()  # nothing typed
        self.assertEqual(self.app.banner_kind(), "error")
        self.assertIn("Enter an amount", self.app.banner_text())
        self.assertEqual(atm_core.get_balance("alice"), 0)

    def test_a_quick_amount_chip_fills_the_field(self):
        self.sign_in("alice", None)
        self.app.handle_deposit()
        self.app._fill_amount(self.app.amount_entry, 2000)
        self.assertEqual(self.app.amount_entry.get(), "2000")

    # -- withdrawal ------------------------------------------------------
    def test_withdrawal_through_the_form(self):
        self.sign_in("alice", None)
        atm_core.deposit("alice", 1000)
        self.app.handle_withdrawal()
        self.type_into(self.app.amount_entry, "400")
        self.app.submit_withdrawal()
        self.assertEqual(atm_core.get_balance("alice"), 600)
        self.assertEqual(self.app.banner_kind(), "success")

    def test_withdrawal_over_the_balance_is_reported(self):
        self.sign_in("alice", None)
        self.app.handle_withdrawal()
        self.type_into(self.app.amount_entry, "500")
        self.app.submit_withdrawal()
        self.assertEqual(self.app.banner_kind(), "error")
        self.assertIn("Insufficient balance", self.app.banner_text())
        self.assertEqual(atm_core.get_balance("alice"), 0)

    def test_negative_withdrawal_is_reported(self):
        self.sign_in("alice", None)
        atm_core.deposit("alice", 500)
        self.app.handle_withdrawal()
        self.type_into(self.app.amount_entry, "-500")
        self.app.submit_withdrawal()
        self.assertEqual(self.app.banner_kind(), "error")
        self.assertEqual(atm_core.get_balance("alice"), 500)

    # -- transfer --------------------------------------------------------
    def test_transfer_through_the_form(self):
        self.sign_in("alice", None)
        self.register(username="bob")
        atm_core.deposit("alice", 500)
        self.app.handle_transfer()
        self.type_into(self.app.receiver_entry, "bob")
        self.type_into(self.app.amount_entry, "200")
        self.app.submit_transfer()
        self.assertEqual(atm_core.get_balance("alice"), 300)
        self.assertEqual(atm_core.get_balance("bob"), 200)
        self.assertEqual(self.app.banner_kind(), "success")

    def test_transfer_to_an_unknown_user_is_reported(self):
        self.sign_in("alice", None)
        atm_core.deposit("alice", 500)
        self.app.handle_transfer()
        self.type_into(self.app.receiver_entry, "ghost")
        self.type_into(self.app.amount_entry, "100")
        self.app.submit_transfer()
        self.assertEqual(self.app.banner_kind(), "error")
        self.assertEqual(atm_core.get_balance("alice"), 500)

    # -- balance and statement -------------------------------------------
    def test_balance_enquiry_page_shows_the_balance(self):
        self.sign_in("alice", None)
        atm_core.deposit("alice", 250)
        self.app.handle_balance_enquiry()
        self.assertEqual(self.root.title(), "Balance Enquiry")
        self.assertIn("Rs.250", self.texts(self.app.body))

    def test_mini_statement_page_lists_the_entries(self):
        self.sign_in("alice", None)
        atm_core.deposit("alice", 250)
        self.app.handle_mini_statement()
        self.assertEqual(self.root.title(), "Mini Statement")
        labels = self.texts(self.app.body)
        self.assertIn("Cash deposit", labels)
        self.assertIn("Clear Balance", labels)
        self.assertIn("Rs.250", labels)

    def test_a_fresh_account_statement_shows_the_opening_entry(self):
        self.sign_in("alice", None)
        self.app.handle_mini_statement()
        labels = self.texts(self.app.body)
        self.assertIn("Account created", labels)
        self.assertIn("\u2014", labels)  # the opening row has no amount

    # -- recovery file ---------------------------------------------------
    def test_the_login_screen_offers_a_forgot_pin_link(self):
        self.assertIn("Forgot your PIN?", self.texts(self.app.frame))

    def test_registering_writes_the_login_recovery_file(self):
        self.submit_registration()
        records = atm_core.recovery_records()
        self.assertIn("alice", records)
        self.assertEqual(atm_core.authenticate("alice", records["alice"]["PIN"]), "alice")
        self.assertIn(atm_core.RECOVERY_FILE_NAME, self.app.banner_text())

    def test_the_forgot_pin_page_shows_where_the_file_is(self):
        self.app.show_recovery()
        self.assertEqual(self.root.title(), "Forgot PIN")
        self.assertIn(atm_core.recovery_path(), self.texts(self.app.body))
        self.assertIn("Keep this file private", " ".join(self.texts(self.app.body)))

    def test_opening_a_recovery_file_that_does_not_exist_is_reported(self):
        self.app.show_recovery()
        self.assertFalse(os.path.exists(atm_core.recovery_path()))
        self.app._open_recovery_file()
        self.assertEqual(self.app.banner_kind(), "error")
        self.assertIn("no recovery file yet", self.app.banner_text())

    # -- change pin ------------------------------------------------------
    def test_change_pin_with_a_wrong_current_pin_is_refused(self):
        pin = self.sign_in("alice", None)
        self.app.handle_change_pin()
        self.type_into(self.app.current_pin_entry, str(pin + 1))
        self.type_into(self.app.new_pin_entry, "4321")
        self.type_into(self.app.confirm_pin_entry, "4321")
        self.app.submit_change_pin()
        self.assertEqual(self.app.banner_kind(), "error")
        self.assertEqual(atm_core.authenticate("alice", pin), "alice")

    def test_a_mismatched_confirmation_keeps_the_old_pin(self):
        pin = self.sign_in("alice", None)
        self.app.handle_change_pin()
        self.type_into(self.app.current_pin_entry, str(pin))
        self.type_into(self.app.new_pin_entry, "4321")
        self.type_into(self.app.confirm_pin_entry, "9999")
        self.app.submit_change_pin()
        self.assertEqual(self.app.banner_kind(), "error")
        self.assertIn("do not match", self.app.banner_text())
        self.assertEqual(atm_core.authenticate("alice", pin), "alice")

    def test_change_pin_works_and_the_new_pin_logs_in(self):
        pin = self.sign_in("alice", None)
        self.app.handle_change_pin()
        self.type_into(self.app.current_pin_entry, str(pin))
        self.type_into(self.app.new_pin_entry, "1357")
        self.type_into(self.app.confirm_pin_entry, "1357")
        self.app.submit_change_pin()
        self.assertEqual(self.app.banner_kind(), "success")
        self.assertEqual(atm_core.authenticate("alice", 1357), "alice")
        # The recovery file must hold the PIN that works now.
        self.assertEqual(atm_core.recovery_records()["alice"]["PIN"], "1357")

    # -- session ---------------------------------------------------------
    def test_logout_returns_to_the_home_screen(self):
        self.sign_in("alice", None)
        self.app.handle_logout()
        self.assertEqual(self.root.title(), atm_core.APP_NAME)
        self.assertEqual(self.app.username.get(), "")
        self.assertEqual(len(self.root.winfo_children()), 1)
        self.assertIn("signed out", self.app.banner_text())

    # -- formatting ------------------------------------------------------
    def test_money_is_grouped_the_indian_way(self):
        self.assertEqual(ATMmain.indian_group(500), "500")
        self.assertEqual(ATMmain.indian_group(12500), "12,500")
        self.assertEqual(ATMmain.indian_group(12345678), "1,23,45,678")
        self.assertEqual(ATMmain.money(1234567), "Rs.12,34,567")

    def test_ledger_stamps_are_shortened_for_the_rows(self):
        self.assertEqual(ATMmain.short_stamp("2026/12/12 10-30-00"), "2026-12-12 10:30")
        self.assertEqual(ATMmain.short_stamp(""), "")


if __name__ == "__main__":
    print(f"tkinter: {'real widgets (hidden window)' if REAL_TK else 'stand-in stub (no display available)'}")
    unittest.main(verbosity=2)
