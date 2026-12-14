

import os
import sqlite3
import subprocess
import sys
import traceback

try:
    from tkinter import (
        BOTH,
        Button,
        END,
        Entry,
        Frame,
        IntVar,
        Label,
        LEFT,
        Radiobutton,
        RIGHT,
        StringVar,
        TclError,
        Tk,
        X,
    )
except ImportError as error:  # a Python built without Tk
    raise SystemExit(
        f"This program needs tkinter, which this Python does not include ({error}).\n"
        "Install Python from https://www.python.org/downloads/ with the default "
        "options, and make sure the 'tcl/tk and IDLE' component is ticked."
    ) from error

import atm_core
from atm_core import ATMError

__version__ = atm_core.__version__
BUILD_STAMP = atm_core.BUILD_STAMP

WINDOW_WIDTH = 1000
WINDOW_HEIGHT = 690

MALE = 1
FEMALE = 2
OTHERS = 3
GENDER_NAMES = {MALE: "Male", FEMALE: "Female", OTHERS: "Others"}

# --------------------------------------------------------------------------
# Palette.  One dark surface, a slightly lighter surface for fields and tiles,
# one accent colour, and colour only where it carries meaning.
# --------------------------------------------------------------------------
BACKDROP_COLOUR = "#0e1116"   # the window itself
SURFACE_COLOUR = "#171c24"    # fields and panels
SURFACE_ALT = "#1e242e"       # tiles and chips
SURFACE_HOVER = "#262d39"     # tiles and chips under the pointer
BORDER_COLOUR = "#2a313d"     # hairlines
TEXT_COLOUR = "#e8ebf2"
MUTED_COLOUR = "#8b95a8"
HINT_COLOUR = "#5a6375"       # grey example text inside an empty field
ACCENT = "#4f8cff"
ACCENT_HOVER = "#6ea1ff"
SUCCESS = "#3ddc97"
SUCCESS_BG = "#122e26"
DANGER = "#ff7a7a"
DANGER_BG = "#331b1f"
INFO_BG = "#1a2130"

PAD = 28                      # outer padding of every page
FIELD_WIDTH = 34              # characters, so forms do not stretch the page
DATE_HINT = "DD/MM/YYYY"

UI_FONT = "Segoe UI"
MONO_FONT = "Consolas"

# kind -> (background, foreground) of the message strip
BANNER_STYLES = {
    "info": (INFO_BG, TEXT_COLOUR),
    "success": (SUCCESS_BG, SUCCESS),
    "error": (DANGER_BG, DANGER),
}

BUTTON_STYLES = {
    "primary": dict(bg=ACCENT, fg="#ffffff", hover=ACCENT_HOVER, padx=22, pady=10, bold=True),
    "ghost": dict(bg=SURFACE_COLOUR, fg=TEXT_COLOUR, hover=SURFACE_HOVER, padx=20, pady=10, bold=False),
    "danger": dict(bg=DANGER_BG, fg=DANGER, hover="#43222a", padx=20, pady=10, bold=False),
    "chip": dict(bg=SURFACE_ALT, fg=MUTED_COLOUR, hover=SURFACE_HOVER, padx=14, pady=6, bold=False),
    "link": dict(bg=BACKDROP_COLOUR, fg=ACCENT, hover=ACCENT_HOVER, padx=0, pady=4, bold=False),
}


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def font(size, weight="normal", family=UI_FONT):
    """A font tuple; Tk falls back to its own family when ``family`` is missing."""
    return (family, size, weight)


def indian_group(number):
    """Group digits the Indian way: 1,23,45,678 rather than 12,345,678."""
    digits = str(abs(int(number)))
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    parts.append(tail)
    return ",".join(parts)


def money(amount):
    """``Rs.12,500`` for any whole number the app can store."""
    return f"Rs.{indian_group(amount)}"


def short_stamp(stamp):
    """``2026/12/12 10-30-00`` -> ``2026-12-12 10:30`` for the ledger rows."""
    text = str(stamp or "").strip()
    if not text:
        return ""
    pieces = text.split(" ")
    date = pieces[0].replace("/", "-")
    clock = pieces[1][:5].replace("-", ":") if len(pieces) > 1 else ""
    return f"{date} {clock}".strip()


def entry_value(entry):
    """What the person typed, or "" while the grey hint is still showing."""
    text = entry.get().strip()
    return "" if text == getattr(entry, "_hint_text", None) else text


class ATMApp:
    """All screens of the ATM, drawn inside one Tk root."""

    def __init__(self, root):
        self.root = root
        self.root.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}")
        self.root.minsize(WINDOW_WIDTH, WINDOW_HEIGHT)
        self.root.resizable(False, False)
        self.root.configure(bg=BACKDROP_COLOUR)

        self.username = StringVar(master=root)
        self.frame = None
        self.body = None
        self.banner = None
        self.banner_state = None      # (text, kind) - survives a screen rebuild
        self.balance_label = None

        # Fields of the current form page, so a submit handler can read them.
        self.amount_entry = None
        self.receiver_entry = None
        self.current_pin_entry = None
        self.new_pin_entry = None
        self.confirm_pin_entry = None

    # ---------------------------------------------------------------- helpers
    def _screen(self, title):
        """Replace whatever is on screen with a fresh dark page."""
        for child in self.root.winfo_children():
            child.destroy()
        self.root.title(title)
        self.banner_state = None
        self.balance_label = None
        self.amount_entry = None
        self.receiver_entry = None
        self.current_pin_entry = None
        self.new_pin_entry = None
        self.confirm_pin_entry = None

        self.frame = Frame(
            self.root, width=WINDOW_WIDTH, height=WINDOW_HEIGHT, bg=BACKDROP_COLOUR
        )
        self.frame.pack(fill=BOTH, expand=True)

        self._top_bar(self.frame)
        self._banner_strip(self.frame)

        self.body = Frame(self.frame, bg=BACKDROP_COLOUR)
        self.body.pack(fill=BOTH, expand=True, padx=PAD, pady=(PAD - 6, PAD))
        return self.body

    def _top_bar(self, parent):
        """Brand on the left, who is signed in (and Logout) on the right."""
        bar = Frame(parent, bg=BACKDROP_COLOUR)
        bar.pack(fill=X, padx=PAD, pady=(18, 0))

        brand = Frame(bar, bg=BACKDROP_COLOUR)
        brand.pack(side=LEFT)
        Label(brand, text="ICC", bg=BACKDROP_COLOUR, fg=ACCENT,
              font=font(20, "bold")).pack(side=LEFT)
        Label(brand, text="BANK", bg=BACKDROP_COLOUR, fg=TEXT_COLOUR,
              font=font(20, "bold")).pack(side=LEFT, padx=(6, 0))
        Label(brand, text="ATM", bg=SURFACE_ALT, fg=MUTED_COLOUR,
              font=font(8, "bold"), padx=8, pady=3).pack(side=LEFT, padx=(12, 0))

        right = Frame(bar, bg=BACKDROP_COLOUR)
        right.pack(side=RIGHT)
        if self.username.get():
            Label(right, text=f"Signed in as {self.username.get()}",
                  bg=BACKDROP_COLOUR, fg=MUTED_COLOUR,
                  font=font(10)).pack(side=LEFT, padx=(0, 14))
            self._button(right, "Logout", self.handle_logout, kind="ghost").pack(side=LEFT)

        Frame(parent, bg=BORDER_COLOUR, height=1).pack(fill=X, padx=PAD, pady=(14, 0))

    def _banner_strip(self, parent):
        """The in-window message strip that replaces every pop-up dialog."""
        self.banner = Label(
            parent, text="", anchor="w", justify=LEFT, bd=0,
            font=font(10), padx=14, pady=9, bg=BACKDROP_COLOUR, fg=BACKDROP_COLOUR,
        )
        self.banner.pack(fill=X, padx=PAD, pady=(12, 0))
        self._paint_banner()

    def _paint_banner(self):
        if self.banner is None:
            return
        if not self.banner_state:
            self.banner.configure(text="", bg=BACKDROP_COLOUR, fg=BACKDROP_COLOUR)
            return
        text, kind = self.banner_state
        background, foreground = BANNER_STYLES.get(kind, BANNER_STYLES["info"])
        self.banner.configure(text=text, bg=background, fg=foreground)

    def notify(self, text, kind="info"):
        """Show a message inside the window.  ``kind`` is info, success or error."""
        self.banner_state = (str(text), kind)
        self._paint_banner()

    def clear_banner(self):
        self.banner_state = None
        self._paint_banner()

    def banner_text(self):
        """The message currently on screen ("" when the strip is empty)."""
        return self.banner_state[0] if self.banner_state else ""

    def banner_kind(self):
        return self.banner_state[1] if self.banner_state else ""

    def _button(self, parent, text, command, kind="primary"):
        """A flat button with a hover state, in one of the styles above."""
        style = BUTTON_STYLES.get(kind, BUTTON_STYLES["primary"])
        button = Button(
            parent, text=text, command=command,
            font=font(10, "bold" if style["bold"] else "normal"),
            bg=style["bg"], fg=style["fg"],
            activebackground=style["hover"], activeforeground=style["fg"],
            bd=0, relief="flat", highlightthickness=0,
            padx=style["padx"], pady=style["pady"], cursor="hand2",
        )
        if kind == "link":
            # A link has no block behind it, so only the text colour changes.
            button.bind("<Enter>", lambda event: button.configure(fg=ACCENT_HOVER))
            button.bind("<Leave>", lambda event: button.configure(fg=style["fg"]))
        else:
            button.bind("<Enter>", lambda event: button.configure(bg=style["hover"]))
            button.bind("<Leave>", lambda event: button.configure(bg=style["bg"]))
        return button

    def _field(self, parent, label_text, show=None, placeholder=None):
        """A label with a dark entry underneath it; returns the entry."""
        Label(parent, text=label_text, bg=BACKDROP_COLOUR, fg=MUTED_COLOUR,
              font=font(9, "bold"), anchor="w").pack(fill=X, pady=(0, 6))
        entry = Entry(
            parent, width=FIELD_WIDTH, font=font(12), bg=SURFACE_COLOUR, fg=TEXT_COLOUR,
            insertbackground=TEXT_COLOUR, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BORDER_COLOUR,
            highlightcolor=ACCENT, show=show or "",
        )
        entry.pack(fill=X, ipady=8)
        if placeholder:
            self._hint(entry, placeholder)
        return entry

    def _hint(self, entry, text):
        """Show grey example text in an empty field, like a shadow.

        The hint is cleared the moment the field is focused and put back when
        it is left empty, so it never travels into the database: read such a
        field with :func:`entry_value` rather than ``entry.get()``.
        """
        entry._hint_text = text
        entry.insert(0, text)
        entry.configure(fg=HINT_COLOUR)

        def clear(_event=None):
            if entry.get().strip() == text:
                entry.delete(0, END)
                entry.configure(fg=TEXT_COLOUR)

        def restore(_event=None):
            if not entry.get().strip():
                entry.delete(0, END)
                entry.insert(0, text)
                entry.configure(fg=HINT_COLOUR)

        entry.bind("<FocusIn>", clear)
        entry.bind("<FocusOut>", restore)
        return entry

    def _attempt(self, action, on_success=None):
        """Run a banking action and report whatever went wrong in the strip."""
        try:
            result = action()
        except ATMError as error:
            self.notify(str(error), "error")
            return None
        except Exception:
            traceback.print_exc()
            self.notify("Something went wrong. Please see the console for details.", "error")
            return None
        if on_success is not None:
            on_success(result)
        return result

    def _heading(self, parent, title, subtitle=None):
        """Page title with an optional line of muted text under it."""
        Label(parent, text=title, bg=BACKDROP_COLOUR, fg=TEXT_COLOUR,
              font=font(22, "bold"), anchor="w").pack(fill=X)
        if subtitle:
            Label(parent, text=subtitle, bg=BACKDROP_COLOUR, fg=MUTED_COLOUR,
                  font=font(10), anchor="w").pack(fill=X, pady=(6, 0))

    def _form_page(self, window_title, title, subtitle):
        """Scaffold shared by the deposit / withdraw / transfer / PIN pages."""
        body = self._screen(window_title)
        self._heading(body, title, subtitle)
        form = Frame(body, bg=BACKDROP_COLOUR, width=430)
        form.pack(anchor="w", pady=(24, 0))
        return body, form

    def _amount_style(self, row):
        """Text and colour for the amount column of a ledger row."""
        if row.get("balance_after") is None or row.get("amount") is None:
            return "", MUTED_COLOUR
        if row.get("kind") == atm_core.KIND_OPENING:
            return "\u2014", MUTED_COLOUR
        if row.get("kind") in atm_core.DEBIT_KINDS:
            return f"- {money(row['amount'])}", DANGER
        return f"+ {money(row['amount'])}", SUCCESS

    def _ledger_row(self, parent, row):
        """One transaction line: stamp, description, amount, balance after."""
        line = Frame(parent, bg=BACKDROP_COLOUR)
        line.pack(fill=X, pady=3)
        Label(line, text=short_stamp(row.get("created_at")), bg=BACKDROP_COLOUR,
              fg=MUTED_COLOUR, font=font(9, family=MONO_FONT), width=17,
              anchor="w").pack(side=LEFT)
        Label(line, text=row.get("note") or row.get("kind") or "", bg=BACKDROP_COLOUR,
              fg=TEXT_COLOUR, font=font(10), anchor="w").pack(side=LEFT, fill=X, expand=True)
        text, colour = self._amount_style(row)
        Label(line, text=text, bg=BACKDROP_COLOUR, fg=colour,
              font=font(10, "bold", MONO_FONT), width=14,
              anchor="e").pack(side=LEFT)
        balance = "\u2014" if row.get("balance_after") is None else money(row["balance_after"])
        Label(line, text=balance, bg=BACKDROP_COLOUR, fg=MUTED_COLOUR,
              font=font(9, family=MONO_FONT), width=14,
              anchor="e").pack(side=LEFT)
        return line

    # ------------------------------------------------------------ home screen
    def show_home(self):
        """The login page: brand and promises on the left, the form on the right."""
        self.username.set("")
        body = self._screen(atm_core.APP_NAME)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=0)
        body.columnconfigure(2, weight=0)
        body.rowconfigure(0, weight=1)

        hero = Frame(body, bg=BACKDROP_COLOUR)
        hero.grid(row=0, column=0, sticky="nsew", padx=(0, 44))

        Label(hero, text="SECURE ATM & INTERNET BANKING", bg=BACKDROP_COLOUR,
              fg=ACCENT, font=font(9, "bold"), anchor="w").pack(fill=X, pady=(20, 0))
        Label(hero, text="Your money,\nmoving safely.", bg=BACKDROP_COLOUR,
              fg=TEXT_COLOUR, font=font(30, "bold"), justify=LEFT,
              anchor="w").pack(fill=X, pady=(12, 0))
        Label(hero, text="Sign in with your username and four digit PIN to reach your\naccount.",
              bg=BACKDROP_COLOUR, fg=MUTED_COLOUR, font=font(11), justify=LEFT,
              anchor="w").pack(fill=X, pady=(12, 0))

        for promise in (
            "Withdraw, deposit and transfer cash ",
            "Mini statement of  transactions",
            "PIN protected accounts",
        ):
            line = Frame(hero, bg=BACKDROP_COLOUR)
            line.pack(fill=X, pady=(10, 0))
            Label(line, text="\u2022", bg=BACKDROP_COLOUR, fg=ACCENT,
                  font=font(11, "bold")).pack(side=LEFT, padx=(0, 10))
            Label(line, text=promise, bg=BACKDROP_COLOUR, fg=MUTED_COLOUR,
                  font=font(10), anchor="w").pack(side=LEFT, fill=X, expand=True)

        Label(hero, text=f"Version {__version__}  \u00b7  build {BUILD_STAMP}",
              bg=BACKDROP_COLOUR, fg=HINT_COLOUR,
              font=font(9)).pack(side="bottom", anchor="w", pady=(0, 4))

        Frame(body, bg=BORDER_COLOUR, width=1).grid(row=0, column=1, sticky="ns", pady=10)

        form = Frame(body, bg=BACKDROP_COLOUR)
        form.grid(row=0, column=2, sticky="nsew", padx=(44, 0))

        Label(form, text="Sign in", bg=BACKDROP_COLOUR, fg=TEXT_COLOUR,
              font=font(18, "bold"), anchor="w").pack(fill=X, pady=(20, 2))
        Label(form, text="Welcome back. Enter your details to continue.",
              bg=BACKDROP_COLOUR, fg=MUTED_COLOUR, font=font(10),
              anchor="w").pack(fill=X, pady=(0, 22))

        holder = Frame(form, bg=BACKDROP_COLOUR)
        holder.pack(fill=X)
        Label(holder, text="User Name", bg=BACKDROP_COLOUR, fg=MUTED_COLOUR,
              font=font(9, "bold"), anchor="w").pack(fill=X, pady=(0, 6))
        enUser = Entry(
            holder, width=FIELD_WIDTH, font=font(12), bg=SURFACE_COLOUR, fg=TEXT_COLOUR,
            insertbackground=TEXT_COLOUR, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BORDER_COLOUR,
            highlightcolor=ACCENT,
        )
        enUser.pack(fill=X, ipady=8)

        pin_holder = Frame(form, bg=BACKDROP_COLOUR)
        pin_holder.pack(fill=X, pady=(16, 0))
        Label(pin_holder, text="PIN", bg=BACKDROP_COLOUR, fg=MUTED_COLOUR,
              font=font(9, "bold"), anchor="w").pack(fill=X, pady=(0, 6))
        enPass = Entry(
            pin_holder, width=FIELD_WIDTH, font=font(12), bg=SURFACE_COLOUR,
            fg=TEXT_COLOUR, insertbackground=TEXT_COLOUR, relief="flat", bd=0,
            show="*", highlightthickness=1, highlightbackground=BORDER_COLOUR,
            highlightcolor=ACCENT,
        )
        enPass.pack(fill=X, ipady=8)

        loginButton = self._button(
            form, "Login", lambda: self.handle_login(enUser, enPass), kind="primary"
        )
        loginButton.pack(fill=X, pady=(24, 0))

        signupButton = self._button(
            form, "New user? Create an account", self.show_registration, kind="link"
        )
        signupButton.pack(fill=X, pady=(14, 0))

        forgotButton = self._button(
            form, "Forgot your PIN?", self.show_recovery, kind="link"
        )
        forgotButton.pack(fill=X, pady=(6, 0))

        
        for entry in (enUser, enPass):
            entry.bind("<Return>", lambda event: self.handle_login(enUser, enPass))
        enUser.focus_set()
        return body

    def handle_login(self, user_entry, pin_entry):
        """Check the credentials; a correct login opens the dashboard directly."""
        def done(username):
            self.username.set(username)
            self.show_account()

        self._attempt(lambda: atm_core.authenticate(user_entry.get(), pin_entry.get()), done)

    # ------------------------------------------------------ recovery screen
    def show_recovery(self):
        """Forgot-PIN page: where the recovery file is and how to open it."""
        body = self._screen("Forgot PIN")
        self._heading(
            body, "Forgot your PIN?",
            "Every PIN this app creates is also written to a recovery file, so a "
            "forgotten login can be looked up.",
        )

        path = atm_core.recovery_path()
        panel = Frame(body, bg=SURFACE_COLOUR, highlightthickness=1,
                      highlightbackground=BORDER_COLOUR)
        panel.pack(fill=X, pady=(22, 0))
        Label(panel, text="RECOVERY FILE", bg=SURFACE_COLOUR, fg=MUTED_COLOUR,
              font=font(8, "bold"), anchor="w").pack(fill=X, padx=20, pady=(14, 0))
        Label(panel, text=path, bg=SURFACE_COLOUR, fg=TEXT_COLOUR,
              font=font(11, family=MONO_FONT), anchor="w", justify=LEFT,
              wraplength=820).pack(fill=X, padx=20, pady=(4, 0))
        Label(
            panel,
            text=(
                "Open it in Notepad and find your user name. The last block for that "
                "user name holds the PIN that works now; the blocks above it are older "
                "PINs. Accounts registered before this file existed have no entry, "
                "because only a hash of their PIN is stored."
            ),
            bg=SURFACE_COLOUR, fg=MUTED_COLOUR, font=font(10), anchor="w",
            justify=LEFT, wraplength=820,
        ).pack(fill=X, padx=20, pady=(8, 0))
        Label(
            panel,
            text="Keep this file private: anyone who can read it can sign in.",
            bg=SURFACE_COLOUR, fg=DANGER, font=font(9, "bold"), anchor="w",
            justify=LEFT, wraplength=820,
        ).pack(fill=X, padx=20, pady=(8, 14))

        actions = Frame(body, bg=BACKDROP_COLOUR)
        actions.pack(fill=X, pady=(22, 0))
        self._button(actions, "Open recovery file", self._open_recovery_file,
                     kind="primary").pack(side=LEFT)
        self._button(actions, "Back to login", self.show_home,
                     kind="ghost").pack(side=LEFT, padx=(10, 0))
        return body

    def _open_recovery_file(self):
        """Open the recovery file in whatever program the desktop uses."""
        path = atm_core.recovery_path()
        if not os.path.exists(path):
            self.notify(
                "There is no recovery file yet. It is created the first time an "
                f"account is registered: {path}",
                "error",
            )
            return
        try:
            if hasattr(os, "startfile"):
                os.startfile(path)                      
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])       
            else:
                subprocess.Popen(["xdg-open", path])   
        except OSError as error:
            self.notify(f"Could not open the file ({error}). Open it yourself: {path}",
                        "error")
            return
        self.notify("Opened the recovery file.", "info")

    # ---------------------------------------------------- registration screen
    def show_registration(self):
        varGen = IntVar()  
        body = self._screen("Registration")
        self._heading(body, "Create your account",
                      "Fill in the details below. A four digit PIN is generated for you.")

        form = Frame(body, bg=BACKDROP_COLOUR)
        form.pack(anchor="w", pady=(20, 0))
        form.columnconfigure(0, weight=0, uniform="reg")
        form.columnconfigure(1, weight=0, uniform="reg")

        def cell(row, column):
            holder = Frame(form, bg=BACKDROP_COLOUR)
            holder.grid(row=row, column=column, sticky="ew",
                        padx=(0, 16) if column == 0 else (16, 0), pady=(0, 12))
            return holder

        def field_label(holder, text):
            Label(holder, text=text, bg=BACKDROP_COLOUR, fg=MUTED_COLOUR,
                  font=font(9, "bold"), anchor="w").pack(fill=X, pady=(0, 6))

        def field_entry(holder):
            entry = Entry(
                holder, width=FIELD_WIDTH, font=font(12), bg=SURFACE_COLOUR,
                fg=TEXT_COLOUR, insertbackground=TEXT_COLOUR, relief="flat", bd=0,
                highlightthickness=1, highlightbackground=BORDER_COLOUR,
                highlightcolor=ACCENT,
            )
            entry.pack(fill=X, ipady=7)
            return entry

        holder = cell(0, 0)
        field_label(holder, "Name")
        enName = field_entry(holder)

        holder = cell(0, 1)
        field_label(holder, "Gender")
        genRow = Frame(holder, bg=BACKDROP_COLOUR)
        genRow.pack(fill=X, pady=(3, 0))
        for text, value in (("Male", MALE), ("Female", FEMALE), ("Others", OTHERS)):
            Radiobutton(
                genRow, text=text, variable=varGen, value=value,
                bg=BACKDROP_COLOUR, fg=TEXT_COLOUR, activebackground=BACKDROP_COLOUR,
                activeforeground=TEXT_COLOUR, selectcolor=SURFACE_ALT,
                highlightthickness=0, bd=0, font=font(10),
            ).pack(side=LEFT, padx=(0, 14))

        holder = cell(1, 0)
        field_label(holder, "Age")
        enAge = field_entry(holder)

        holder = cell(1, 1)
        field_label(holder, "Date of Birth")
        enDob = field_entry(holder)
        self._hint(enDob, DATE_HINT)

        holder = cell(2, 0)
        field_label(holder, "Mobile No")
        enCno = field_entry(holder)

        holder = cell(2, 1)
        field_label(holder, "Aadhar No")
        enAdhar = field_entry(holder)

        holder = cell(3, 0)
        field_label(holder, "User Name")
        enUsername = field_entry(holder)

        holder = cell(3, 1)
        field_label(holder, "Account No")
        acRow = Frame(holder, bg=BACKDROP_COLOUR)
        acRow.pack(fill=X)
        enAcNo = Entry(
            acRow, width=FIELD_WIDTH - 12, font=font(12), bg=SURFACE_COLOUR,
            fg=TEXT_COLOUR, insertbackground=TEXT_COLOUR, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BORDER_COLOUR,
            highlightcolor=ACCENT,
        )
        enAcNo.pack(side=LEFT, fill=X, expand=True, ipady=7)
        getNewAcNo = self._button(
            acRow, "Get New", lambda: self.fill_account_number(enAcNo), kind="chip"
        )
        getNewAcNo.pack(side=LEFT, padx=(8, 0))

        buttonRow = Frame(body, bg=BACKDROP_COLOUR)
        buttonRow.pack(fill=X, pady=(14, 0))

        submitButton = self._button(
            buttonRow, "Create Account",
            lambda: self.handle_registration(
                enName, varGen, enAge, enDob, enCno, enAdhar, enUsername, enAcNo
            ),
            kind="primary",
        )
        submitButton.pack(side=LEFT)

        resetButton = self._button(buttonRow, "Reset", self.show_registration, kind="ghost")
        resetButton.pack(side=LEFT, padx=(10, 0))

        backButton = self._button(buttonRow, "Back to login", self.show_home, kind="ghost")
        backButton.pack(side=LEFT, padx=(10, 0))

        enName.focus_set()
        return body

    def fill_account_number(self, entry):
        """Suggest a free account number in the form."""
        def done(account_number):
            entry.delete(0, END)
            entry.insert(0, account_number)

        self._attempt(atm_core.generate_account_number, done)

    def handle_registration(self, name_entry, gender_variable, age_entry, dob_entry,
                            mobile_entry, aadhar_entry, username_entry, account_entry):
        def action():
            return atm_core.register_user(
                name_entry.get(),
                GENDER_NAMES.get(gender_variable.get()),
                age_entry.get(),
                entry_value(dob_entry),
                mobile_entry.get(),
                aadhar_entry.get(),
                username_entry.get(),
                account_entry.get(),
            )

        def done(account):
            self.show_home()
            self.notify(
                f"Account created. Username {account.username} \u00b7 "
                f"Account number {account.account_number} \u00b7 "
                f"Your PIN is {account.pin}. Note it down before you sign in. "
                f"It is also saved in {atm_core.RECOVERY_FILE_NAME} next to the database.",
                "success",
            )

        self._attempt(action, done)

    # ------------------------------------------------------- dashboard screen
    def show_account(self):
        """The dashboard: greeting, live balance, action tiles, recent activity."""
        if not self.username.get():
            self.show_home()
            return None
        username = self.username.get()
        body = self._screen("Account")

        head = Frame(body, bg=BACKDROP_COLOUR)
        head.pack(fill=X)

        greeting = Frame(head, bg=BACKDROP_COLOUR)
        greeting.pack(side=LEFT, anchor="n")
        Label(greeting, text=f"Welcome back, {username}", bg=BACKDROP_COLOUR,
              fg=TEXT_COLOUR, font=font(22, "bold"), anchor="w").pack(fill=X)
        Label(greeting, text="What would you like to do today?", bg=BACKDROP_COLOUR,
              fg=MUTED_COLOUR, font=font(10), anchor="w").pack(fill=X, pady=(6, 0))

        panel = Frame(head, bg=SURFACE_COLOUR, highlightthickness=1,
                      highlightbackground=BORDER_COLOUR)
        panel.pack(side=RIGHT, anchor="n")
        Label(panel, text="AVAILABLE BALANCE", bg=SURFACE_COLOUR, fg=MUTED_COLOUR,
              font=font(8, "bold"), anchor="w").pack(fill=X, padx=18, pady=(12, 0))
        try:
            balance = atm_core.get_balance(username)
        except ATMError:
            balance = None
        self.balance_label = Label(
            panel, text="\u2014" if balance is None else money(balance),
            bg=SURFACE_COLOUR, fg=TEXT_COLOUR, font=font(20, "bold"), anchor="w",
        )
        self.balance_label.pack(fill=X, padx=18, pady=(2, 14))

        tiles = Frame(body, bg=BACKDROP_COLOUR)
        tiles.pack(fill=X, pady=(22, 0))
        for column in range(3):
            tiles.columnconfigure(column, weight=1, uniform="tiles")

        def tile(row, column, title, description, command):
            block = Frame(tiles, bg=SURFACE_ALT, highlightthickness=1,
                          highlightbackground=BORDER_COLOUR, cursor="hand2")
            block.grid(row=row, column=column, sticky="nsew", padx=5, pady=5)
            heading = Label(block, text=title, bg=SURFACE_ALT, fg=TEXT_COLOUR,
                            font=font(11, "bold"), anchor="w", cursor="hand2")
            heading.pack(fill=X, padx=16, pady=(13, 3))
            caption = Label(block, text=description, bg=SURFACE_ALT, fg=MUTED_COLOUR,
                            font=font(9), anchor="w", cursor="hand2")
            caption.pack(fill=X, padx=16, pady=(0, 13))

            for widget in (block, heading, caption):
                widget.bind("<Button-1>", lambda event, run=command: run())
                widget.bind("<Enter>", lambda event, widgets=(block, heading, caption):
                            [w.configure(bg=SURFACE_HOVER) for w in widgets])
                widget.bind("<Leave>", lambda event, widgets=(block, heading, caption):
                            [w.configure(bg=SURFACE_ALT) for w in widgets])
            return block

        tile(0, 0, "Balance Enquiry", "See your clear balance", self.handle_balance_enquiry)
        tile(0, 1, "Mini Statement", "Last ten transactions", self.handle_mini_statement)
        tile(0, 2, "Change PIN", "Pick a new four digit PIN", self.handle_change_pin)
        tile(1, 0, "Cash Withdrawal", "Take money out", self.handle_withdrawal)
        tile(1, 1, "Cash Deposit", "Put money in", self.handle_deposit)
        tile(1, 2, "Cash Transfer", "Send money to another user", self.handle_transfer)

        activity = Frame(body, bg=BACKDROP_COLOUR)
        activity.pack(fill=BOTH, expand=True, pady=(24, 0))

        activity_head = Frame(activity, bg=BACKDROP_COLOUR)
        activity_head.pack(fill=X, pady=(0, 8))
        Label(activity_head, text="Recent activity", bg=BACKDROP_COLOUR,
              fg=TEXT_COLOUR, font=font(12, "bold"), anchor="w").pack(side=LEFT)
        self._button(activity_head, "View full statement", self.handle_mini_statement,
                     kind="link").pack(side=RIGHT)

        Frame(activity, bg=BORDER_COLOUR, height=1).pack(fill=X, pady=(0, 8))

        rows = []
        try:
            rows = atm_core.recent_transactions(username, 5)
        except ATMError as error:
            self.notify(str(error), "error")
        if not rows:
            Label(activity, text="No transactions yet. Start with a cash deposit.",
                  bg=BACKDROP_COLOUR, fg=MUTED_COLOUR, font=font(10),
                  anchor="w").pack(fill=X, pady=10)
        for row in rows:
            self._ledger_row(activity, row)
        return body

    # -------------------------------------------------------- action screens
    def handle_balance_enquiry(self):
        """Balance page: the clear balance in large type."""
        if not self.username.get():
            self.show_home()
            return None
        username = self.username.get()
        body = self._screen("Balance Enquiry")
        self._heading(body, "Balance Enquiry", "Your clear balance, straight from the ledger.")

        panel = Frame(body, bg=SURFACE_COLOUR, highlightthickness=1,
                      highlightbackground=BORDER_COLOUR)
        panel.pack(anchor="w", pady=(24, 0))
        Label(panel, text="AVAILABLE BALANCE", bg=SURFACE_COLOUR, fg=MUTED_COLOUR,
              font=font(8, "bold"), anchor="w").pack(fill=X, padx=24, pady=(16, 0))

        try:
            balance = atm_core.get_balance(username)
        except ATMError as error:
            self.notify(str(error), "error")
            balance = None
        Label(panel, text="\u2014" if balance is None else money(balance),
              bg=SURFACE_COLOUR, fg=TEXT_COLOUR,
              font=font(30, "bold"), anchor="w").pack(fill=X, padx=24, pady=(4, 0))
        Label(panel, text=f"As on {short_stamp(atm_core.now_stamp())}", bg=SURFACE_COLOUR,
              fg=MUTED_COLOUR, font=font(9), anchor="w").pack(fill=X, padx=24, pady=(2, 16))

        self._button(body, "Back to dashboard", self.show_account,
                     kind="ghost").pack(anchor="w", pady=(24, 0))
        return body

    def handle_mini_statement(self):
        """Statement page: the last ten ledger entries in a table."""
        if not self.username.get():
            self.show_home()
            return None
        username = self.username.get()
        body = self._screen("Mini Statement")
        self._heading(body, "Mini Statement", f"Last ten transactions of {username}.")

        table = Frame(body, bg=BACKDROP_COLOUR)
        table.pack(fill=BOTH, expand=True, pady=(22, 0))

        header = Frame(table, bg=BACKDROP_COLOUR)
        header.pack(fill=X)
        for text, width, anchor in (
            ("DATE", 17, "w"),
            ("DESCRIPTION", 0, "w"),
            ("AMOUNT", 14, "e"),
            ("BALANCE", 14, "e"),
        ):
            options = dict(bg=BACKDROP_COLOUR, fg=MUTED_COLOUR, font=font(8, "bold"),
                           anchor=anchor)
            if width:
                options["width"] = width
            label = Label(header, text=text, **options)
            if width:
                label.pack(side=LEFT)
            else:
                label.pack(side=LEFT, fill=X, expand=True)
        Frame(table, bg=BORDER_COLOUR, height=1).pack(fill=X, pady=(8, 8))

        try:
            rows = atm_core.recent_transactions(username)
            balance = atm_core.get_balance(username)
        except ATMError as error:
            self.notify(str(error), "error")
            rows, balance = [], None

        if not rows:
            Label(table, text="No transactions recorded yet.", bg=BACKDROP_COLOUR,
                  fg=MUTED_COLOUR, font=font(10), anchor="w").pack(fill=X, pady=10)
        for row in rows:
            self._ledger_row(table, row)

        if balance is not None:
            Frame(table, bg=BORDER_COLOUR, height=1).pack(fill=X, pady=(10, 8))
            footer = Frame(table, bg=BACKDROP_COLOUR)
            footer.pack(fill=X)
            Label(footer, text="Clear Balance", bg=BACKDROP_COLOUR, fg=MUTED_COLOUR,
                  font=font(10, "bold"), anchor="w").pack(side=LEFT)
            Label(footer, text=money(balance), bg=BACKDROP_COLOUR, fg=TEXT_COLOUR,
                  font=font(12, "bold"), anchor="e").pack(side=RIGHT)

        self._button(body, "Back to dashboard", self.show_account,
                     kind="ghost").pack(anchor="w", pady=(18, 0))
        return body

    def _quick_amounts(self, parent, entry):
        """Chips that fill the amount field with a common figure."""
        chips = Frame(parent, bg=BACKDROP_COLOUR)
        chips.pack(fill=X, pady=(12, 0))
        for value in (500, 1000, 2000, 5000):
            self._button(
                chips, f"Rs.{indian_group(value)}",
                lambda chosen=value: self._fill_amount(entry, chosen),
                kind="chip",
            ).pack(side=LEFT, padx=(0, 8))
        return chips

    def _fill_amount(self, entry, value):
        entry.delete(0, END)
        entry.insert(0, str(value))

    def handle_deposit(self):
        """Cash deposit page."""
        body, form = self._form_page(
            "Cash Deposit", "Cash Deposit", "Enter the amount you want to deposit."
        )
        self.amount_entry = self._field(form, "Amount (Rs.)")
        self._quick_amounts(form, self.amount_entry)

        actions = Frame(form, bg=BACKDROP_COLOUR)
        actions.pack(fill=X, pady=(26, 0))
        self._button(actions, "Deposit", self.submit_deposit, kind="primary").pack(side=LEFT)
        self._button(actions, "Back to dashboard", self.show_account,
                     kind="ghost").pack(side=LEFT, padx=(10, 0))

        self.amount_entry.bind("<Return>", lambda event: self.submit_deposit())
        self.amount_entry.focus_set()
        return body

    def submit_deposit(self):
        if self.amount_entry is None:
            return
        amount = entry_value(self.amount_entry)

        def done(balance):
            self.show_account()
            self.notify(f"Cash deposited. New balance {money(balance)}.", "success")

        self._attempt(lambda: atm_core.deposit(self.username.get(), amount), done)

    def handle_withdrawal(self):
        """Cash withdrawal page."""
        body, form = self._form_page(
            "Cash Withdrawal", "Cash Withdrawal", "Enter the amount you want to take out."
        )
        self.amount_entry = self._field(form, "Amount (Rs.)")
        self._quick_amounts(form, self.amount_entry)

        actions = Frame(form, bg=BACKDROP_COLOUR)
        actions.pack(fill=X, pady=(26, 0))
        self._button(actions, "Withdraw", self.submit_withdrawal,
                     kind="primary").pack(side=LEFT)
        self._button(actions, "Back to dashboard", self.show_account,
                     kind="ghost").pack(side=LEFT, padx=(10, 0))

        self.amount_entry.bind("<Return>", lambda event: self.submit_withdrawal())
        self.amount_entry.focus_set()
        return body

    def submit_withdrawal(self):
        if self.amount_entry is None:
            return
        amount = entry_value(self.amount_entry)

        def done(balance):
            self.show_account()
            self.notify(f"Cash withdrawn. New balance {money(balance)}.", "success")

        self._attempt(lambda: atm_core.withdraw(self.username.get(), amount), done)

    def handle_transfer(self):
        """Cash transfer page: receiver and amount on one screen."""
        body, form = self._form_page(
            "Cash Transfer", "Cash Transfer",
            "Send money to another account holder of this bank.",
        )
        self.receiver_entry = self._field(form, "Receiver's user name")
        amount_holder = Frame(form, bg=BACKDROP_COLOUR)
        amount_holder.pack(fill=X, pady=(16, 0))
        self.amount_entry = self._field(amount_holder, "Amount (Rs.)")
        self._quick_amounts(form, self.amount_entry)

        actions = Frame(form, bg=BACKDROP_COLOUR)
        actions.pack(fill=X, pady=(26, 0))
        self._button(actions, "Transfer", self.submit_transfer, kind="primary").pack(side=LEFT)
        self._button(actions, "Back to dashboard", self.show_account,
                     kind="ghost").pack(side=LEFT, padx=(10, 0))

        for entry in (self.receiver_entry, self.amount_entry):
            entry.bind("<Return>", lambda event: self.submit_transfer())
        self.receiver_entry.focus_set()
        return body

    def submit_transfer(self):
        if self.receiver_entry is None or self.amount_entry is None:
            return
        receiver = entry_value(self.receiver_entry)
        amount = entry_value(self.amount_entry)

        def done(balance):
            self.show_account()
            self.notify(
                f"Transferred {money(amount)} to {receiver}. New balance {money(balance)}.",
                "success",
            )

        self._attempt(lambda: atm_core.transfer(self.username.get(), receiver, amount), done)

    def handle_change_pin(self):
        """Change PIN page: current PIN, new PIN and its confirmation."""
        body, form = self._form_page(
            "Change PIN", "Change PIN",
            "Your new PIN must be four digits and cannot start below 1111.",
        )
        self.current_pin_entry = self._field(form, "Current PIN", show="*")
        self.new_pin_entry = self._field(form, "New PIN", show="*")
        self.confirm_pin_entry = self._field(form, "Confirm new PIN", show="*")

        actions = Frame(form, bg=BACKDROP_COLOUR)
        actions.pack(fill=X, pady=(26, 0))
        self._button(actions, "Change PIN", self.submit_change_pin,
                     kind="primary").pack(side=LEFT)
        self._button(actions, "Back to dashboard", self.show_account,
                     kind="ghost").pack(side=LEFT, padx=(10, 0))

        for entry in (self.current_pin_entry, self.new_pin_entry, self.confirm_pin_entry):
            entry.bind("<Return>", lambda event: self.submit_change_pin())
        self.current_pin_entry.focus_set()
        return body

    def submit_change_pin(self):
        if None in (self.current_pin_entry, self.new_pin_entry, self.confirm_pin_entry):
            return
        current = entry_value(self.current_pin_entry)
        new = entry_value(self.new_pin_entry)
        confirm = entry_value(self.confirm_pin_entry)
        if not new or new != confirm:
            self.notify("The new PIN and the confirmation do not match.", "error")
            return

        def done(_result):
            self.show_account()
            self.notify(
                "PIN changed successfully. The recovery file has been updated with "
                "the new PIN.",
                "success",
            )

        self._attempt(lambda: atm_core.change_pin(self.username.get(), current, new), done)

    # ------------------------------------------------------------- session
    def handle_logout(self):
        self.username.set("")
        self.show_home()
        self.notify("You have been signed out.", "info")


def use_utf8_console():
    """Print text in any script, whatever code page the console uses.

    Python 3.15 makes file I/O UTF-8 by default (PEP 686), but a Windows
    console still reports its own code page; reconfiguring the two streams
    keeps ``print`` from raising UnicodeEncodeError for a name typed in, say,
    Devanagari or Bengali.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def main(argv=None):
    use_utf8_console()
    arguments = sys.argv[1:] if argv is None else list(argv)
    if "--version" in arguments or "-V" in arguments:
        print(f"{atm_core.APP_NAME} ATM {__version__} (build {BUILD_STAMP})")
        return 0

    print(f"{atm_core.APP_NAME} ATM {__version__} (build {BUILD_STAMP}) - database: {atm_core.DB_PATH}")
    try:
        imported = atm_core.initialise_database()
    except (sqlite3.Error, OSError) as error:
        # A missing folder, a read-only disk or a locked file used to end the
        # program with a traceback before any window appeared.
        print(f"Could not open the database at {atm_core.DB_PATH}: {error}")
        print("Check that the folder exists and is writable, or set ATM_DB to another path.")
        return 1
    if imported:
        print(f"Imported {imported} account(s) from a version 1 database.")
    stranded = atm_core.accounts_missing_pin()
    if stranded:
        print("Warning: these accounts have no PIN and cannot log in: " + ", ".join(stranded))

    try:
        root = Tk()
    except TclError as error:
        print(f"Could not open a window ({error}).")
        print("This program needs a graphical desktop and a Tk-enabled Python.")
        print("On Windows, double-click run.cmd; elsewhere run: python ATMmain.py")
        return 1

    app = ATMApp(root)
    app.show_home()
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
