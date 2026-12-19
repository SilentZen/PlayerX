#!/usr/bin/env python3
"""
Player X configurator - edits PlayerX-mode bindings over the USB serial port.

Needs Python 3 with Tkinter (included with the python.org installer) and pyserial:
    pip install pyserial
Run:
    python playerx_config.py

The board must be in PlayerX mode (plug in with nothing held, LEDs flash pink twice)
or Gamepad mode (B2 held, blue x3). Bindings only take effect in PlayerX mode.
"""
import json
import os
import re
import sys
import time
import tkinter as tk
from tkinter import ttk, messagebox, colorchooser, simpledialog, filedialog

try:
    import serial
    import serial.tools.list_ports
except ImportError:
    tk.Tk().withdraw()
    messagebox.showerror("pyserial missing", "Install it first:\n\n    pip install pyserial")
    sys.exit(1)

APP_TITLE = "Player X configurator"
USB_IDS = {(0x1209, 0x0002): "PlayerX mode", (0x1209, 0x0001): "Gamepad mode"}
INPUTS = 16

# Bindings grid: (input number in the PlayerX protocol, board label) - board order
BIND_ROWS = [(0, "Stick up"), (1, "Stick down"), (2, "Stick left"), (3, "Stick right"),
             (4, "B1"), (5, "B2"), (6, "B3"), (7, "B4"), (8, "B5"), (9, "B6"),
             (10, "B7"), (11, "B8"), (12, "ENT"), (13, "ESC"), (14, "1UP"), (15, "COIN")]

# Lit buttons, in the firmware's "lmap" order (also the names "state" prints)
LED_INPUTS = ["B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "ENT", "ESC", "1UP", "COIN",
              "UP", "DOWN", "LEFT", "RIGHT"]   # stick directions: for lit buttons used as a stick
LED_COUNT = 48          # LEDs on the chain; read from the board ("leds N"), 1-128
LED_MAX = 128
LEDS_PER_BUTTON = 4     # a Plasma button = 4 LEDs; the GUI works in Plasma buttons


def pb_count():
    """Plasma buttons on the chain."""
    return max(1, LED_COUNT // LEDS_PER_BUTTON)


def pb_label(led):
    """First LED -> Plasma button number shown in the GUI (1-based)."""
    return "none" if led == LED_NONE else str(led // LEDS_PER_BUTTON + 1)


def pb_led(label):
    """Plasma button number -> first LED."""
    return LED_NONE if label in ("", "none") else (int(label) - 1) * LEDS_PER_BUTTON
# LEDSpicer element names per lit button (rename freely in the exported file)
LEDSPICER_NAMES = ["P1_BUTTON1", "P1_BUTTON2", "P1_BUTTON3", "P1_BUTTON4", "P1_BUTTON5", "P1_BUTTON6",
                   "P1_BUTTON7", "P1_BUTTON8", "P1_ENTER", "P1_ESCAPE", "P1_START", "P1_COIN",
                   "P1_UP", "P1_DOWN", "P1_LEFT", "P1_RIGHT"]
LED_NONE = 255

# ---- LED colour profiles (kept in led_profiles.json next to this script) ----
# LED values tuned for APA102s. Each profile: idle (half strength) and pressed
# (full) colour for the 12 lit buttons: B1-B4 top row, B5-B8 bottom row, then
# ENT, ESC, 1UP, COIN in warm white.
COL = {
    "red": (255, 0, 0), "orange": (255, 40, 0), "yellow": (255, 110, 0), "green": (0, 255, 0),
    "lime": (120, 255, 0), "teal": (0, 255, 120), "cyan": (0, 180, 255), "blue": (0, 0, 255),
    "purple": (110, 0, 255), "magenta": (255, 0, 160), "hotpink": (255, 0, 60), "deepred": (255, 0, 20),
    "ice": (140, 190, 255), "lightblue": (40, 120, 255), "deeppurple": (60, 0, 255),
    "white": (255, 180, 120), "silver": (60, 45, 30),
}
PROFILE_COUNT = 8

# APA102 green/blue are much stronger than red, so LED values and screen colours
# differ (LED warm white 255,180,120 would paint peach). Swatches show what the LED
# will look like; picking a colour converts back to LED values.
LED_GAIN = (1.0, 255 / 180, 255 / 120)      # calibrated so LED warm white looks white
LED_GAMMA = 2.2


def led_to_screen(rgb):
    """LED values -> screen colour: hue corrected for channel strength,
    brightness from how hard the LED is driven (with eye gamma)."""
    lin = [g * v / 255.0 for v, g in zip(rgb, LED_GAIN)]
    m = max(lin)
    if m <= 0:
        return [0, 0, 0]
    level = max(rgb) / 255.0
    return [int(round(255 * (c / m * level) ** (1 / LED_GAMMA))) for c in lin]


def screen_to_led(rgb):
    """Screen colour picked in the chooser -> LED values that look like it."""
    p = [(v / 255.0) ** LED_GAMMA for v in rgb]
    level = max(p)
    if level <= 0:
        return [0, 0, 0]
    raw = [c / g for c, g in zip(p, LED_GAIN)]
    k = level * 255 / max(raw)
    return [max(0, min(255, int(round(c * k)))) for c in raw]


def swatch_hex(led_rgb):
    return "#%02x%02x%02x" % tuple(led_to_screen(led_rgb))
PROFILE_FILE = "led_profiles.json"


def _profile(name, eight):
    idle, press = [], []
    for c in eight + ["white"] * 8:              # ENT, ESC, 1UP, COIN, then the 4 stick directions
        full = COL[c]
        press.append(list(full) if c != "silver" else list(COL["white"]))
        idle.append([v // 2 for v in full] if c != "silver" else list(full))
    return {"name": name, "idle": idle, "press": press}


OFF = [0, 0, 0]


def _console_profile(name, lit):
    """Console colours: only the buttons in 'lit' (input index -> LED colour) light,
    shown white while pressed; every other button and the base colour stay off."""
    idle = [list(lit.get(i, OFF)) for i in range(16)]
    press = [[255, 255, 255] if i in lit else list(OFF) for i in range(16)]
    return {"name": name, "idle": idle, "press": press, "base": list(OFF)}


# Input order: B1-B8 = 0-7, ENT 8, ESC 9, 1UP 10, COIN 11, then stick directions.
# Xbox mode: B1 A, B2 B, B3 X, B4 Y, ESC Guide.
XBOX_COLOURS = {0: (0, 255, 0), 1: (255, 0, 0), 2: (0, 80, 255), 3: (255, 200, 0), 9: (255, 255, 255)}
# Switch mode: B1 B, B2 A, B3 Y, B4 X, ESC Home. Same colour per letter as Xbox
# (A green, B red, X blue, Y yellow), so the colours follow the Switch letters.
SWITCH_COLOURS = {0: (255, 0, 0), 1: (0, 255, 0), 2: (255, 200, 0), 3: (0, 80, 255), 9: (255, 255, 255)}


def default_profiles():
    return [
        _profile("Rainbow", ["red", "orange", "yellow", "green", "cyan", "blue", "purple", "hotpink"]),
        _profile("Fighter", ["ice", "cyan", "blue", "purple", "yellow", "orange", "red", "magenta"]),
        _profile("Neon", ["hotpink", "magenta", "purple", "blue", "cyan", "teal", "lime", "yellow"]),
        _profile("Xbox match", ["green", "red", "blue", "yellow", "white", "white", "silver", "silver"]),
        _profile("Fire and ice", ["ice", "lightblue", "blue", "deeppurple", "yellow", "orange", "red", "deepred"]),
        _profile("Classic white", ["white"] * 8),
        _console_profile("Xbox", XBOX_COLOURS),
        _console_profile("Switch", SWITCH_COLOURS),
    ]


def profile_path():
    here = os.path.dirname(os.path.abspath(__file__))
    if os.access(here, os.W_OK):
        return os.path.join(here, PROFILE_FILE)
    return os.path.join(os.path.expanduser("~"), "." + PROFILE_FILE)


def load_profiles():
    try:
        with open(profile_path(), "r", encoding="utf-8") as f:
            data = json.load(f)["profiles"]
        good = [p for p in data if len(p.get("idle", [])) in (12, 16) and len(p.get("press", [])) in (12, 16)]
        if 1 <= len(good) <= PROFILE_COUNT:
            good += default_profiles()[len(good):]   # older files: add the newer built-in profiles
            for p in good:                       # older files: 12 buttons, add the stick directions
                while len(p["idle"]) < 16:
                    p["idle"].append([v // 2 for v in COL["white"]])
                while len(p["press"]) < 16:
                    p["press"].append(list(COL["white"]))
            return good
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return default_profiles()


def save_profiles(profiles):
    with open(profile_path(), "w", encoding="utf-8") as f:
        json.dump({"version": 1, "profiles": profiles}, f, indent=1)


# PlayerX presets (same as the firmware's k and g commands)
# order: up, down, left, right, B1-B8, ENT, ESC, 1UP, COIN
PRESET_KEYBOARD = [218, 217, 216, 215, 128, 130, 32, 129, 122, 120, 105, 111, 176, 177, 115, 99]
PRESET_GAMEPAD = [220, 221, 222, 223] + list(range(230, 242))


def build_actions():
    """code -> name for every action the firmware understands."""
    a = {0: "(none)"}
    named = {
        128: "Left Ctrl", 129: "Left Shift", 130: "Left Alt", 131: "Left GUI/Win",
        132: "Right Ctrl", 133: "Right Shift", 134: "Right Alt", 135: "Right GUI/Win",
        176: "Enter", 177: "Esc", 178: "Backspace", 179: "Tab", 193: "Caps Lock",
        209: "Insert", 210: "Home", 211: "Page Up", 212: "Delete", 213: "End", 214: "Page Down",
        215: "Arrow Right", 216: "Arrow Left", 217: "Arrow Down", 218: "Arrow Up",
        220: "Pad Up", 221: "Pad Down", 222: "Pad Left", 223: "Pad Right",
        224: "Pad Z+", 225: "Pad Z-",
        250: "PC Volume Up", 251: "PC Volume Down", 252: "Alt1 (shift layer)", 253: "Alt2 (shift layer)",
    }
    for i in range(12):
        named[194 + i] = "F%d" % (i + 1)
    for i in range(16):
        named[230 + i] = "Pad Button %d" % (i + 1)
    a.update({k: "Key " + v if k < 220 and k not in (250, 251, 252, 253) else v for k, v in named.items()})
    for c in range(32, 127):
        ch = chr(c)
        if ch == " ":
            a[c] = "Key Space"
        elif "a" <= ch <= "z":
            a[c] = "Key " + ch.upper()
        elif "A" <= ch <= "Z":
            a[c] = "Key Shift+" + ch
        else:
            a[c] = "Key '%s'" % ch
    return a


ACTIONS = build_actions()


def action_label(code):
    name = ACTIONS.get(code, "Code")
    return "%s  [%d]" % (name, code)


ACTION_LABELS = [action_label(c) for c in sorted(ACTIONS, key=lambda c: (
    0 if c == 0 else 1 if c >= 220 else 2 if c >= 128 else 3, ACTIONS[c]))]


def label_code(label):
    m = re.search(r"\[(\d+)\]\s*$", label)
    return int(m.group(1)) if m else 0


class Board:
    """Line-based access to the Player X serial console."""

    def __init__(self):
        self.ser = None

    def open(self, port):
        self.close()
        self.ser = serial.Serial(port, 115200, timeout=0.05)
        self.ser.dtr = True
        time.sleep(0.15)
        self.ser.reset_input_buffer()

    def close(self):
        if self.ser:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None

    @property
    def is_open(self):
        return self.ser is not None and self.ser.is_open

    def cmd(self, text, quiet=0.35, total=3.0):
        """Send one command line, return the reply (echo stripped)."""
        if not self.is_open:
            raise IOError("not connected")
        self.ser.reset_input_buffer()
        self.ser.write((text + "\r").encode("ascii"))
        buf = b""
        start = last = time.time()
        while time.time() - start < total:
            chunk = self.ser.read(256)
            if chunk:
                buf += chunk
                last = time.time()
            elif buf and time.time() - last > quiet:
                break
        lines = buf.decode("ascii", "replace").replace("\r", "").split("\n")
        if lines and lines[0].strip() == text.strip():
            lines = lines[1:]                      # drop the echoed command
        return "\n".join(l for l in lines if l.strip())

# ---------- look: dark theme in the style of CustomTkinter ----------
C_BG = "#242424"        # window
C_PANEL = "#2b2b2b"     # frames / tabs
C_FIELD = "#343638"     # entries, combos, spinboxes
C_BORDER = "#565b5e"
C_TEXT = "#dce4ee"
C_MUTED = "#9a9a9a"
C_ACCENT = "#1f6aa5"    # buttons, selected tab, checks
C_ACCENT_HOVER = "#144870"
C_DISABLED = "#6e6e6e"
C_OK = "#2fa572"
C_WARN = "#e0a030"
C_ERR = "#ff5c5c"


def apply_theme(root):
    """ttk 'clam' themed with the CustomTkinter dark palette."""
    import tkinter.font as tkfont
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            f = tkfont.nametofont(name)
            fam = "Segoe UI" if sys.platform == "win32" else f.actual("family")
            f.configure(family=fam, size=10)
        except tk.TclError:
            pass
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=C_BG, foreground=C_TEXT, fieldbackground=C_FIELD,
                 bordercolor=C_BORDER, lightcolor=C_PANEL, darkcolor=C_PANEL,
                 troughcolor="#4a4d50", selectbackground=C_ACCENT, selectforeground="white",
                 insertcolor=C_TEXT, arrowcolor=C_TEXT, focuscolor=C_ACCENT)
    st.map(".", foreground=[("disabled", C_DISABLED)])
    st.configure("TFrame", background=C_BG)
    st.configure("TLabel", background=C_BG, foreground=C_TEXT)
    st.configure("TLabelframe", background=C_BG, bordercolor="#3a3a3a", lightcolor=C_BG, darkcolor=C_BG,
                 relief="solid", borderwidth=1)
    st.configure("TLabelframe.Label", background=C_BG, foreground=C_TEXT, font=("TkDefaultFont", 10, "bold"))
    st.configure("TButton", background=C_ACCENT, foreground="white", bordercolor=C_ACCENT,
                 lightcolor=C_ACCENT, darkcolor=C_ACCENT, focusthickness=0, padding=(10, 4), relief="flat")
    st.map("TButton",
           background=[("disabled", "#2f4a63"), ("pressed", C_ACCENT_HOVER), ("active", C_ACCENT_HOVER)],
           lightcolor=[("pressed", C_ACCENT_HOVER), ("active", C_ACCENT_HOVER)],
           darkcolor=[("pressed", C_ACCENT_HOVER), ("active", C_ACCENT_HOVER)],
           bordercolor=[("pressed", C_ACCENT_HOVER), ("active", C_ACCENT_HOVER)],
           foreground=[("disabled", "#9fb3c6")])
    for w in ("TEntry", "TCombobox", "TSpinbox"):
        st.configure(w, fieldbackground=C_FIELD, background=C_FIELD, foreground=C_TEXT,
                     bordercolor=C_BORDER, lightcolor=C_FIELD, darkcolor=C_FIELD, arrowcolor=C_TEXT, padding=3)
        st.map(w, fieldbackground=[("readonly", C_FIELD), ("disabled", C_PANEL)],
               foreground=[("readonly", C_TEXT), ("disabled", C_DISABLED)],
               bordercolor=[("focus", C_ACCENT)], background=[("active", "#4a4d50"), ("pressed", "#4a4d50")],
               selectbackground=[("readonly", C_FIELD)], selectforeground=[("readonly", C_TEXT)])
    st.configure("TCheckbutton", background=C_BG, foreground=C_TEXT, indicatorbackground=C_FIELD,
                 indicatorforeground="white", upperbordercolor=C_BORDER, lowerbordercolor=C_BORDER)
    st.map("TCheckbutton", background=[("active", C_BG)],
           indicatorbackground=[("selected", C_ACCENT), ("active", "#4a4d50")])
    st.configure("TRadiobutton", background=C_BG, foreground=C_TEXT, indicatorbackground=C_FIELD)
    st.map("TRadiobutton", background=[("active", C_BG)], indicatorbackground=[("selected", C_ACCENT)])
    st.configure("TNotebook", background=C_BG, bordercolor="#3a3a3a", lightcolor=C_BG, darkcolor=C_BG,
                 tabmargins=(4, 4, 4, 0))
    st.configure("TNotebook.Tab", background="#4a4d50", foreground=C_TEXT, bordercolor=C_BG,
                 lightcolor="#4a4d50", darkcolor="#4a4d50", padding=(16, 5))
    st.map("TNotebook.Tab", background=[("selected", C_ACCENT), ("active", "#5a5d60")],
           lightcolor=[("selected", C_ACCENT)], darkcolor=[("selected", C_ACCENT)],
           foreground=[("selected", "white")])
    st.configure("Horizontal.TScale", background=C_ACCENT, troughcolor="#4a4d50", bordercolor=C_BG,
                 lightcolor=C_ACCENT, darkcolor=C_ACCENT, sliderthickness=14)
    st.configure("Vertical.TScrollbar", background="#4a4d50", troughcolor=C_BG, bordercolor=C_BG,
                 arrowcolor=C_TEXT, lightcolor="#4a4d50", darkcolor="#4a4d50")
    try:
        apply_rounded(root, st)
    except tk.TclError:
        pass                                   # keep the square look if image elements fail
    root.configure(background=C_BG)
    # classic Tk widgets and popups (combobox lists, Toplevels, Text)
    root.option_add("*Toplevel.background", C_BG)
    root.option_add("*TCombobox*Listbox.background", C_FIELD)
    root.option_add("*TCombobox*Listbox.foreground", C_TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", C_ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "white")
    root.option_add("*Menu.background", C_PANEL)
    root.option_add("*Menu.foreground", C_TEXT)


# ---------- rounded corners: image elements drawn at start-up (no files needed) ----------
def _hex(c):
    c = c.lstrip("#"); return [int(c[i:i + 2], 16) for i in (0, 2, 4)]


def _mix(a, b, t):
    return "#%02x%02x%02x" % tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


def _rr_cover(px, py, w, h, r, inset):
    """Coverage (0..1) of pixel centre px,py by a rounded rect inset by `inset` (4x4 supersampling)."""
    tot = 0
    for sx in (0.125, 0.375, 0.625, 0.875):
        for sy in (0.125, 0.375, 0.625, 0.875):
            x, y = px + sx, py + sy
            x0, y0, x1, y1, rr = inset, inset, w - inset, h - inset, max(r - inset, 0)
            if x < x0 or y < y0 or x > x1 or y > y1:
                continue
            cx = min(max(x, x0 + rr), x1 - rr); cy = min(max(y, y0 + rr), y1 - rr)
            if (x - cx) ** 2 + (y - cy) ** 2 <= rr * rr:
                tot += 1
    return tot / 16.0


def rounded_image(w, h, r, fill, outline=None, bg=None, bw=1, check=False):
    """PhotoImage of an anti-aliased rounded rectangle, blended onto bg."""
    bg = _hex(bg or C_BG); f = _hex(fill); o = _hex(outline) if outline else f
    img = tk.PhotoImage(width=w, height=h)
    rows = []
    for y in range(h):
        row = []
        for x in range(w):
            outer = _rr_cover(x, y, w, h, r, 0)
            inner = _rr_cover(x, y, w, h, r, bw) if outline else outer
            col = _mix(bg, o, outer) if outer > 0 else _mix(bg, bg, 0)
            if inner > 0:
                col = _mix(_hex(col), f, inner)
            if check:                                   # white tick
                d = _seg_dist(x + 0.5, y + 0.5, [(w * 0.26, h * 0.52), (w * 0.43, h * 0.70), (w * 0.75, h * 0.32)])
                a = max(0.0, min(1.0, 1.25 - d))
                if a > 0:
                    col = _mix(_hex(col), (255, 255, 255), a)
            row.append(col)
        rows.append("{" + " ".join(row) + "}")
    img.put(" ".join(rows))
    return img


def _seg_dist(x, y, pts):
    best = 99.0
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, ((x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2) ** 0.5)
    return best


def apply_rounded(root, st):
    R = 6
    S = 2 * R + 4
    imgs = root._round_imgs = {}

    def mk(key, *a, **k):
        imgs[key] = rounded_image(*a, **k)
        return imgs[key]

    # buttons
    st.element_create("Round.button", "image", mk("btn", S, S, R, C_ACCENT),
                      ("disabled", mk("btn_d", S, S, R, "#2f4a63")),
                      ("pressed", mk("btn_p", S, S, R, C_ACCENT_HOVER)),
                      ("active", mk("btn_a", S, S, R, C_ACCENT_HOVER)),
                      border=R, sticky="nsew", padding=(4, 1))
    st.configure("TButton", padding=(8, 3))
    st.layout("TButton", [("Round.button", {"sticky": "nsew", "children": [
        ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
    # entry / combobox / spinbox fields
    st.element_create("Round.field", "image", mk("fld", S, S, R, C_FIELD, C_BORDER),
                      ("disabled", mk("fld_d", S, S, R, C_PANEL, "#3a3a3a")),
                      ("focus", mk("fld_f", S, S, R, C_FIELD, C_ACCENT)),
                      border=R, sticky="nsew", padding=(R // 2 + 1, 2))
    st.layout("TEntry", [("Round.field", {"sticky": "nsew", "children": [
        ("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})]})])
    st.layout("TCombobox", [("Round.field", {"sticky": "nsew", "children": [
        ("Combobox.downarrow", {"side": "right", "sticky": "ns"}),
        ("Combobox.padding", {"sticky": "nsew", "children": [("Combobox.textarea", {"sticky": "nsew"})]})]})])
    st.layout("TSpinbox", [("Round.field", {"side": "top", "sticky": "we", "children": [
        ("null", {"side": "right", "sticky": "", "children": [
            ("Spinbox.uparrow", {"side": "top", "sticky": "e"}),
            ("Spinbox.downarrow", {"side": "bottom", "sticky": "e"})]}),
        ("Spinbox.padding", {"sticky": "nsew", "children": [("Spinbox.textarea", {"sticky": "nsew"})]})]})])
    for w in ("TCombobox", "TSpinbox"):
        st.configure(w, background=C_FIELD, bordercolor=C_FIELD, lightcolor=C_FIELD, darkcolor=C_FIELD)
        st.map(w, background=[("active", C_FIELD), ("pressed", C_FIELD)], bordercolor=[])
    # frames and the notebook page
    st.element_create("Round.frame", "image", mk("frm", 2 * 8 + 4, 2 * 8 + 4, 8, C_BG, "#3d3d3d"),
                      border=8, sticky="nsew")
    st.layout("TLabelframe", [("Round.frame", {"sticky": "nsew"})])
    # the notebook itself draws nothing; each page is a rounded box (Page.TFrame) under the tabs
    st.layout("TNotebook", [("Notebook.client", {"sticky": "nsew"})])
    st.configure("TNotebook", borderwidth=0, bordercolor=C_BG, lightcolor=C_BG, darkcolor=C_BG)
    st.layout("Page.TFrame", [("Round.frame", {"sticky": "nsew"})])
    # notebook tabs
    st.element_create("Round.tab", "image", mk("tab", S, S, R, "#4a4d50"),
                      ("selected", mk("tab_s", S, S, R, C_ACCENT)),
                      ("active", mk("tab_a", S, S, R, "#5a5d60")),
                      border=R, sticky="nsew")
    st.element_create("Round.tabbtn", "image", imgs["tab"], ("active", imgs["tab_a"]), border=R, sticky="nsew",
                      padding=(4, 1))
    st.layout("Tab.TButton", [("Round.tabbtn", {"sticky": "nsew", "children": [
        ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
    st.configure("Tab.TButton", foreground=C_TEXT, padding=(8, 3))
    st.map("Tab.TButton", foreground=[], background=[])
    st.layout("TNotebook.Tab", [("Round.tab", {"sticky": "nsew", "children": [
        ("Notebook.padding", {"side": "top", "sticky": "nsew", "children": [
            ("Notebook.label", {"side": "top", "sticky": ""})]})]})])
    st.configure("TNotebook", tabmargins=(4, 4, 4, 4))
    st.configure("TNotebook.Tab", padding=(16, 5))
    st.map("TNotebook.Tab", padding=[], expand=[])
    # check boxes
    st.element_create("Round.check", "image", mk("chk", 18, 18, 4, C_FIELD, C_BORDER, bw=2),
                      ("selected", mk("chk_s", 18, 18, 4, C_ACCENT, check=True)),
                      ("active", mk("chk_a", 18, 18, 4, "#4a4d50", C_BORDER, bw=2)),
                      sticky="")
    st.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nsew", "children": [
        ("Round.check", {"side": "left", "sticky": ""}),
        ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
            ("Checkbutton.label", {"sticky": "nsew"})]})]})])
    st.configure("TCheckbutton", padding=(2, 2), focusthickness=0)
    # slider: round knob on a rounded track
    imgs["trough"] = rounded_image(16, 6, 3, "#4a4d50")
    st.element_create("Round.htrough", "image", imgs["trough"], border=(4, 0), sticky="ew")
    st.element_create("Round.knob", "image", mk("knob", 16, 16, 8, C_ACCENT),
                      ("active", mk("knob_a", 16, 16, 8, "#3b8ed0")), sticky="")
    st.layout("Horizontal.TScale", [("Round.htrough", {"sticky": "ew", "children": [
        ("Round.knob", {"side": "left", "sticky": ""})]})])


def apply_icon(win):
    """Window / taskbar icon (tools/playerx_icon.png, .ico on Windows)."""
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        if sys.platform == "win32" and os.path.exists(os.path.join(here, "playerx_icon.ico")):
            win.iconbitmap(default=os.path.join(here, "playerx_icon.ico"))
        png = os.path.join(here, "playerx_icon.png")
        if os.path.exists(png):
            win._icon_img = tk.PhotoImage(file=png)
            win.iconphoto(True, win._icon_img)
    except tk.TclError:
        pass


class _Tabs:
    """Tab bar made of buttons (selected = blue), showing one page at a time."""
    def __init__(self, bar, pages, on_change):
        self.pages = [p for _, p in pages]
        self.btns = []
        self.cur = 0
        self.on_change = on_change
        for i, (name, _) in enumerate(pages):
            b = ttk.Button(bar, text=name, style="Tab.TButton", width=10, command=lambda i=i: self.select(i))
            b.pack(side="left", padx=(0, 4))
            self.btns.append(b)
        self.select(0)

    def select(self, i=None):
        if i is None:
            return self.cur
        self.cur = i
        for k, (b, p) in enumerate(zip(self.btns, self.pages)):
            b.configure(style="TButton" if k == i else "Tab.TButton")
            if k == i:
                p.tkraise()
        self.on_change()

    def index(self, i):
        return i


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        apply_theme(self)
        apply_icon(self)
        self.board = Board()
        self.shift = 0
        self.volume = 20
        self.rows = {}                      # slot -> [primary, alt1, alt2] vars
        self.hidden = [[0, 0, 0] for _ in range(INPUTS)]   # values of slots not shown
        self._build()
        self.refresh_ports()
        self.set_bindings(PRESET_KEYBOARD, [0] * INPUTS, [0] * INPUTS)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---------- layout ----------
    def _build(self):
        pad = {"padx": 4, "pady": 3}

        top = ttk.Frame(self)
        top.pack(fill="x", **pad)
        logo = os.path.join(os.path.dirname(os.path.abspath(__file__)), "playerx_logo.png")
        try:
            self._logo = tk.PhotoImage(file=logo)
            ttk.Label(top, image=self._logo).pack(side="left", padx=(4, 6))
        except tk.TclError:
            pass                                       # no logo file: header without it
        ttk.Label(top, text="Player X", font=("TkDefaultFont", 13, "bold")).pack(side="left")
        ttk.Label(top, text="configurator", foreground=C_MUTED,
                  font=("TkDefaultFont", 10)).pack(side="left", padx=(5, 18), pady=(4, 0))
        ttk.Label(top, text="Port:").pack(side="left")
        self.port_var = tk.StringVar()
        self.port_box = ttk.Combobox(top, textvariable=self.port_var, width=36, state="readonly")
        self.port_box.pack(side="left", padx=4)
        ttk.Button(top, text="Refresh", command=self.refresh_ports).pack(side="left")
        self.conn_btn = ttk.Button(top, text="Connect", command=self.toggle_connect)
        self.conn_btn.pack(side="left", padx=4)
        self.status = ttk.Label(top, text="Not connected", foreground=C_MUTED)
        self.status.pack(side="left", padx=8)

        # Layout (grid): row 0 = boxed tab bar, row 1 = page box | right-hand column.
        # Same grid row, so the page box and the first right-hand box start at the same height.
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=4)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)
        bar = ttk.Frame(body, style="Page.TFrame", padding=6)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", padx=4, pady=(3, 6))
        tab_b = ttk.Frame(body, style="Page.TFrame", padding=6)
        tab_l = ttk.Frame(body, style="Page.TFrame", padding=6)
        for t in (tab_b, tab_l):
            t.grid(row=1, column=0, sticky="nsew", padx=4, pady=(0, 3))
        side = self.side = ttk.Frame(body)
        side.grid(row=1, column=1, sticky="n", padx=4, pady=(0, 3))
        self.nb = _Tabs(bar, [("Bindings", tab_b), ("LEDs", tab_l)], self._swap_side)

        grid = self.bind_frame = ttk.LabelFrame(tab_b, text="PlayerX-mode bindings")
        grid.pack(fill="both", expand=True, **pad)
        for col, head in enumerate(["Button", "Primary", "Alt1 layer", "Alt2 layer"]):
            ttk.Label(grid, text=head, font=("TkDefaultFont", 9, "bold")).grid(row=0, column=col, sticky="w", padx=4)
        for r, (slot, label) in enumerate(BIND_ROWS):
            ttk.Label(grid, text=label).grid(row=r + 1, column=0, sticky="w", padx=4)
            vars_ = []
            for col in range(3):
                v = tk.StringVar()
                cb = ttk.Combobox(grid, textvariable=v, values=ACTION_LABELS, width=24, state="readonly", height=25)
                cb.grid(row=r + 1, column=1 + col, padx=2, pady=1)
                vars_.append(v)
            self.rows[slot] = vars_

        # ---- right-hand column: page actions (swap with the tab), then USB mode and Board ----
        def section(title):
            box = ttk.Frame(side, style="Page.TFrame", padding=(6, 4, 6, 6))
            ttk.Label(box, text=title, font=("TkDefaultFont", 10, "bold")).pack(anchor="w", padx=4, pady=(0, 2))
            return box

        def btn_grid(parent, items, cols=2):
            for i, (text, cmd) in enumerate(items):
                ttk.Button(parent, text=text, command=cmd).grid(row=i // cols, column=i % cols, sticky="ew", padx=3, pady=3)
            for c in range(cols):
                parent.columnconfigure(c, weight=1, uniform="b")

        self.side_bind = section("Bindings")
        bb = ttk.Frame(self.side_bind)
        bb.pack(fill="x", padx=4, pady=4)
        btn_grid(bb, [("Read from board", self.read_board), ("Apply to board", self.apply_board),
                      ("Save to flash", self.save_board), ("Revert to saved", self.revert_board),
                      ("Default Gamepad", lambda: self.preset("g")), ("Default Keyboard", lambda: self.preset("k")),
                      ("Clear Alt layers", self.clear_alts)])
        self.alt1_toggle = tk.BooleanVar()
        self.alt2_toggle = tk.BooleanVar()
        ttk.Checkbutton(self.side_bind, text="Alt1 is a toggle (off = hold)",
                        variable=self.alt1_toggle).pack(anchor="w", padx=6, pady=2)
        ttk.Checkbutton(self.side_bind, text="Alt2 is a toggle (off = hold)",
                        variable=self.alt2_toggle).pack(anchor="w", padx=6, pady=(2, 6))

        self.side_led = section("LED map")
        lb = ttk.Frame(self.side_led)
        lb.pack(fill="x", padx=4, pady=4)
        btn_grid(lb, [("Read LED map", self.read_lmap), ("Apply LED map", self.apply_lmap),
                      ("Save to flash", self.save_lmap), ("Clear all", self.clear_lmap),
                      ("LED setup wizard...", self.led_wizard), ("Export LEDSpicer...", self.export_ledspicer)])
        self.press_find = tk.BooleanVar()
        ttk.Checkbutton(self.side_led, text="Highlight the row of the button I press", variable=self.press_find,
                        command=self.poll_buttons).pack(anchor="w", padx=6, pady=(2, 6))

        self.side_bind.pack(fill="x", pady=(0, 6))

        modef = self.side_mode = section("USB mode")
        modef.pack(fill="x", pady=(0, 6))
        self.mode_box = ttk.Combobox(modef, state="readonly", width=40, values=[
            "PlayerX - keyboard/joystick + remapping (pink x2)",
            "Gamepad - HID gamepad + serial (blue x3)",
            "Xbox - XInput controller (green x4)",
            "Switch - HORI pad for Nintendo Switch (red x5)"])
        self.mode_box.current(0)
        self.mode_box.pack(fill="x", padx=6, pady=(6, 2))
        mb = ttk.Frame(modef)
        mb.pack(fill="x", padx=4)
        btn_grid(mb, [("Switch now", self.switch_mode), ("Set as default", self.set_default_mode)])
        self.mode_info = ttk.Label(modef, text="", foreground=C_MUTED, wraplength=300, justify="left")
        self.mode_info.pack(anchor="w", padx=6, pady=(2, 6))

        extra = section("Board")
        extra.pack(fill="x")
        ttk.Label(extra, text="Opposite directions (SOCD)").pack(anchor="w", padx=6, pady=(6, 0))
        sr = ttk.Frame(extra)
        sr.pack(fill="x", padx=6, pady=2)
        self.socd = ttk.Combobox(sr, state="readonly", width=28,
                                 values=["0 - neutral", "1 - last pressed wins", "2 - right/down win (original)"])
        self.socd.current(0)
        self.socd.pack(side="left", fill="x", expand=True)
        ttk.Button(sr, text="Set", command=self.set_socd).pack(side="left", padx=(4, 0))

        ttk.Label(extra, text="Debounce").pack(anchor="w", padx=6, pady=(4, 0))
        dr = ttk.Frame(extra)
        dr.pack(fill="x", padx=6, pady=2)
        self.debounce_box = ttk.Combobox(dr, state="readonly", width=28, values=[
            "Standard - wait until steady (3 ms)",
            "Instant - fight-stick style",
            "Off - raw switches"])
        self.debounce_box.current(0)
        self.debounce_box.pack(side="left", fill="x", expand=True)
        ttk.Button(dr, text="Set", command=self.set_debounce).pack(side="left", padx=(4, 0))

        ttk.Label(extra, text="PlayerX keyboard keys").pack(anchor="w", padx=6, pady=(4, 0))
        kr = ttk.Frame(extra)
        kr.pack(fill="x", padx=6, pady=2)
        self.nkro_box = ttk.Combobox(kr, state="readonly", width=28, values=[
            "All at once (NKRO)",
            "6 at a time (most compatible)"])
        self.nkro_box.current(0)
        self.nkro_box.pack(side="left", fill="x", expand=True)
        ttk.Button(kr, text="Set", command=self.set_nkro).pack(side="left", padx=(4, 0))
        eb = ttk.Frame(extra)
        eb.pack(fill="x", padx=4, pady=(2, 6))
        btn_grid(eb, [("Save all to flash", lambda: self.simple("s")), ("Enter DFU", self.enter_dfu)])

        self._build_led_tab(tab_l, pad)

        logf = self.log_box = ttk.Frame(self, style="Page.TFrame", padding=(6, 4, 6, 6))
        logf.pack(fill="both", padx=8, pady=(3, 6))
        head = ttk.Frame(logf)
        head.pack(fill="x", padx=4)
        ttk.Label(head, text="Log", font=("TkDefaultFont", 10, "bold")).pack(side="left")
        ttk.Button(head, text="Pop out console", command=self.open_console).pack(side="right", pady=(0, 3))
        self.log = self._log_text(logf, height=5)
        self.log.pack(fill="both", expand=True, padx=4, pady=(0, 2))
        self.console = None

    def _log_text(self, parent, **kw):
        return tk.Text(parent, width=110, state="disabled", font=("Consolas", 9),
                       bg="#1d1e1e", fg=C_TEXT, insertbackground=C_TEXT, relief="flat",
                       highlightthickness=1, highlightbackground="#3a3a3a", highlightcolor=C_ACCENT, **kw)

    # ---------- pop-out console ----------
    def open_console(self):
        """Move the log into its own window with a command line to the board."""
        if self.console is not None:
            self.console.lift()
            return
        w = self.console = tk.Toplevel(self)
        w.title("Player X console")
        w.geometry("900x520")
        box = ttk.Frame(w, style="Page.TFrame", padding=6)
        box.pack(fill="both", expand=True, padx=8, pady=8)
        txt = self._log_text(box, height=24)
        sb = ttk.Scrollbar(box, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        old = self.log.get("1.0", "end-1c")
        txt.configure(state="normal"); txt.insert("end", old + ("\n" if old else "")); txt.see("end")
        txt.configure(state="disabled")
        line = ttk.Frame(w)
        line.pack(side="bottom", fill="x", padx=8, pady=(0, 8))
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        ttk.Label(line, text=">").pack(side="left", padx=(2, 4))
        self.con_var = tk.StringVar()
        ent = ttk.Entry(line, textvariable=self.con_var, font=("Consolas", 10))
        ent.pack(side="left", fill="x", expand=True)
        ttk.Button(line, text="Send", width=7, command=self.console_send).pack(side="left", padx=4)
        ttk.Button(line, text="Help", width=7, command=lambda: self.console_send("help")).pack(side="left")
        ttk.Button(line, text="Clear", width=7, command=self.console_clear).pack(side="left", padx=4)
        ttk.Button(line, text="Dock", width=7, command=self.close_console).pack(side="left")
        ent.bind("<Return>", lambda e: self.console_send())
        ent.bind("<Up>", lambda e: self.console_hist(-1))
        ent.bind("<Down>", lambda e: self.console_hist(1))
        ent.focus_set()
        self.con_hist, self.con_pos = getattr(self, "con_hist", []), None
        self.con_text = txt
        self.log_box.pack_forget()                 # main window gets shorter while the console is out
        w.protocol("WM_DELETE_WINDOW", self.close_console)

    def close_console(self):
        if self.console is None:
            return
        self.console.destroy()
        self.console = None
        self.con_text = None
        self.log_box.pack(fill="both", padx=8, pady=(3, 6))
        self.log.see("end")

    def console_send(self, text=None):
        text = (text if text is not None else self.con_var.get()).strip()
        if not text or not self.need_conn():
            return
        if not self.con_hist or self.con_hist[-1] != text:
            self.con_hist.append(text)
        self.con_pos = None
        self.con_var.set("")
        self.run(text)

    def console_hist(self, step):
        if not self.con_hist:
            return "break"
        n = len(self.con_hist)
        self.con_pos = (n if self.con_pos is None else self.con_pos) + step
        self.con_pos = max(0, min(n, self.con_pos))
        self.con_var.set(self.con_hist[self.con_pos] if self.con_pos < n else "")
        return "break"

    def console_clear(self):
        for t in (self.log, getattr(self, "con_text", None)):
            if t is not None:
                t.configure(state="normal"); t.delete("1.0", "end"); t.configure(state="disabled")

    def _swap_side(self):
        """Right-hand column shows the actions for the open tab."""
        if not hasattr(self, "side_mode"):
            return
        led = self.nb.index(self.nb.select()) == 1
        show, hide = (self.side_led, self.side_bind) if led else (self.side_bind, self.side_led)
        hide.pack_forget()
        show.pack(fill="x", pady=(0, 6), before=self.side_mode)

    # ---------- LEDs tab ----------
    def _swatch(self, parent, rgb, on_pick):
        sw = tk.Label(parent, width=6, relief="flat", bg=swatch_hex(rgb), cursor="hand2",
                      highlightthickness=1, highlightbackground=C_BORDER)
        sw.rgb = list(rgb)

        def pick(_e=None):
            res, _ = colorchooser.askcolor(color=sw.cget("bg"), title="Colour (as it should look on the LEDs)")
            if res:
                sw.rgb = screen_to_led([int(x) for x in res])
                sw.configure(bg=swatch_hex(sw.rgb))
                on_pick(sw)
        sw.bind("<Button-1>", pick)
        return sw

    LEDMODE_KEYS = ["main", "xbox", "switch"]
    LEDMODE_LABELS = ["PlayerX & Gamepad (main LEDs)", "Xbox mode", "Switch mode"]

    def _build_led_tab(self, tab, pad):
        sel = ttk.Frame(tab)
        sel.pack(fill="x", **pad)
        ttk.Label(sel, text="LEDs for").pack(side="left", padx=4)
        self.ledmode_box = ttk.Combobox(sel, state="readonly", width=30, values=self.LEDMODE_LABELS)
        self.ledmode_box.current(0)
        self.ledmode_box.pack(side="left", padx=2)
        self.ledmode_box.bind("<<ComboboxSelected>>", lambda e: self.set_ledmode())
        ttk.Button(sel, text="Use main LEDs", command=self.ledmode_shared).pack(side="left", padx=4)
        self.ledmode_lbl = ttk.Label(sel, text="", foreground=C_MUTED)
        self.ledmode_lbl.pack(side="left", padx=6)
        self.show_ledmode("main", None)

        top = ttk.Frame(tab)
        top.pack(fill="x", **pad)
        ttk.Label(top, text="Base colour").pack(side="left", padx=4)
        self.base_sw = self._swatch(top, (254, 255, 0), lambda sw: self.simple("led %d %d %d" % tuple(sw.rgb)))
        self.base_sw.pack(side="left", padx=2)
        ttk.Label(top, text="   Brightness").pack(side="left")
        self.bright = tk.IntVar(value=3)
        ttk.Scale(top, from_=0, to=31, variable=self.bright, length=110).pack(side="left", padx=4)
        self.bright_lbl = ttk.Label(top, width=3, text="3")
        self.bright_lbl.pack(side="left")
        self.bright.trace_add("write", lambda *a: self.bright_lbl.configure(text=str(int(self.bright.get()))))
        ttk.Button(top, text="Set", width=5, command=self.set_bright).pack(side="left", padx=2)
        ttk.Label(top, text="   Plasma buttons").pack(side="left")
        self.count_var = tk.StringVar(value=str(pb_count()))
        ttk.Spinbox(top, from_=1, to=LED_MAX // LEDS_PER_BUTTON, width=4,
                    textvariable=self.count_var).pack(side="left", padx=4)
        ttk.Button(top, text="Set", width=5, command=self.set_led_count).pack(side="left", padx=2)

        tools = ttk.Frame(tab)
        tools.pack(fill="x", **pad)
        ttk.Button(tools, text="LED test (walk all)", command=lambda: self.simple("ledtest")).pack(side="left", padx=(4, 0))
        ttk.Label(tools, text="   Light Plasma button").pack(side="left")
        self.find_var = tk.StringVar(value="1")
        self.find_spin = ttk.Spinbox(tools, from_=1, to=pb_count(), width=4, textvariable=self.find_var)
        self.find_spin.pack(side="left", padx=4)
        ttk.Button(tools, text="Light", command=self.light_pb).pack(side="left", padx=2)
        ttk.Button(tools, text="Stop", command=lambda: self.simple("ledfind off")).pack(side="left")
        ttk.Separator(tools, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(tools, text="Plasma demo", command=self.plasma_demo).pack(side="left")

        plas = ttk.Frame(tab)
        plas.pack(fill="x", **pad)
        ttk.Label(plas, text="PC LED effects (Plasma)").pack(side="left", padx=4)
        self.plasma_box = ttk.Combobox(plas, state="readonly", width=44, values=[
            "Mixed - effect under button presses (default)",
            "Full - effect controls every LED, presses included",
            "Off - ignore effects from the PC"])
        self.plasma_box.current(0)
        self.plasma_box.pack(side="left", padx=2)
        ttk.Button(plas, text="Set", command=self.set_plasma_mode).pack(side="left", padx=2)

        self.profiles = load_profiles()
        prof = ttk.Frame(tab)
        prof.pack(fill="x", **pad)
        ttk.Label(prof, text="Colour profile").pack(side="left", padx=4)
        self.profile_box = ttk.Combobox(prof, state="readonly", width=22)
        self.profile_box.pack(side="left", padx=2)
        self.profile_box.bind("<<ComboboxSelected>>", lambda e: self.use_profile())
        ttk.Button(prof, text="Rename...", command=self.rename_profile).pack(side="left", padx=4)
        ttk.Button(prof, text="Save colours to profile", command=self.save_profile).pack(side="left")
        ttk.Button(prof, text="Reset profiles", command=self.reset_profiles).pack(side="left", padx=4)
        self.refresh_profile_box(0)

        grid = ttk.LabelFrame(tab, text="Input -> LED map")
        grid.pack(fill="both", expand=True, **pad)
        heads = ["", "Input", "Plasma button", "Idle", "Pressed", ""]
        for half in range(2):                    # two columns of 8: B1-B8 | ENT..COIN, stick
            base = half * 7
            for col, head in enumerate(heads):
                ttk.Label(grid, text=head, font=("TkDefaultFont", 9, "bold")).grid(
                    row=0, column=base + col, sticky="w", padx=3)
        ttk.Separator(grid, orient="vertical").grid(row=0, column=6, rowspan=9, sticky="ns", padx=10)
        self.led_rows = []
        self.first_boxes = []
        for i, name in enumerate(LED_INPUTS):
            base, r = (0, i + 1) if i < 8 else (7, i - 7)
            mark = ttk.Label(grid, text="", width=2, foreground=C_ERR)
            mark.grid(row=r, column=base)
            ttk.Label(grid, text=name).grid(row=r, column=base + 1, sticky="w", padx=3)
            led = tk.StringVar(value="none")
            fb = ttk.Combobox(grid, textvariable=led, width=6, state="readonly",
                              values=["none"] + [str(n) for n in range(1, pb_count() + 1)])
            fb.grid(row=r, column=base + 2, padx=4, pady=1)
            self.first_boxes.append(fb)
            cnt = tk.StringVar(value=str(LEDS_PER_BUTTON))      # always 4 LEDs
            idle = self._swatch(grid, (254, 255, 0), lambda sw: None)
            idle.grid(row=r, column=base + 3, padx=4, pady=1)
            press = self._swatch(grid, (255, 255, 255), lambda sw: None)
            press.grid(row=r, column=base + 4, padx=4, pady=1)
            ttk.Button(grid, text="Show", width=6,
                       command=lambda r=i: self.show_row(r)).grid(row=r, column=base + 5, padx=2)
            self.led_rows.append({"mark": mark, "led": led, "count": cnt, "idle": idle, "press": press, "sent": None})
        if LED_COUNT != 48:
            self.apply_led_count(LED_COUNT)

        ttk.Label(tab, text="Base colour lights Plasma buttons not in the map. Swatches show the colour as it looks on the LEDs; Save to flash keeps it.",
                  foreground=C_MUTED).pack(anchor="w", padx=8, pady=(0, 4))

    def plasma_demo(self, frame=0):
        """5 s rainbow in pimoroni/plasma-python's SERIAL frame format."""
        if frame == 0 and not self.need_conn():
            return
        if not self.board.is_open:
            return
        import colorsys
        pixels = bytearray()
        for i in range(LED_COUNT):
            r, g, b = colorsys.hsv_to_rgb(((i * 4 + frame * 3) % 256) / 256.0, 1.0, 1.0)
            pixels += bytes((int(r * 255), int(g * 255), int(b * 255), 254))
        try:
            self.board.ser.write(b"LEDS" + bytes(pixels) + b"\x00\x00\x00\xff")
        except Exception as e:
            self.write_log("! " + str(e))
            return
        if frame == 0:
            self.write_log("Plasma demo: streaming a rainbow for 5 s (LEDs return to normal 2 s later)")
        if frame < 150:
            self.after(33, lambda: self.plasma_demo(frame + 1))

    # ---------- LED setup wizard ----------
    def led_wizard(self):
        if not self.need_conn():
            return
        LedWizard(self)

    PLASMA_MODES = ["mixed", "full", "off"]

    def set_plasma_mode(self):
        if self.need_conn():
            self.run("plasma " + self.PLASMA_MODES[self.plasma_box.current()])

    # ---------- LEDSpicer ----------
    def ledspicer_xml(self, port="/dev/ttyACM0"):
        """LEDSpicer config with an Adalight device for the Player X. Each button LED
        is its own RGB element (NAME_1..NAME_4) and each button is a group (NAME),
        so profiles can light a whole button. Channels count from 1, 3 per LED."""
        elems, groups, used = [], [], set()
        for i, name in enumerate(LEDSPICER_NAMES):
            first, count = self.row_values(i)[:2]
            if first == LED_NONE:
                elems.append("\t\t\t<!-- %s (%s): no LEDs mapped -->" % (name, LED_INPUTS[i]))
                continue
            members = []
            for k in range(count):
                led = first + k
                if led >= LED_COUNT or led in used:
                    continue
                used.add(led)
                en = "%s_%d" % (name, k + 1)
                c = led * 3 + 1
                elems.append('\t\t\t<element name="%s" red="%d" green="%d" blue="%d" />%s'
                             % (en, c, c + 1, c + 2, "" if k else "  <!-- %s -->" % LED_INPUTS[i]))
                members.append(en)
            if members:
                groups.append('\t\t<group name="%s">\n%s\n\t\t</group>' % (
                    name, "\n".join('\t\t\t<element name="%s" />' % m for m in members)))
        for led in range(LED_COUNT):          # unmapped LEDs, so LEDSpicer knows every channel
            if led not in used:
                c = led * 3 + 1
                elems.append('\t\t\t<element name="SPARE_%d" red="%d" green="%d" blue="%d" />' % (led + 1, c, c + 1, c + 2))
        return """<?xml version="1.0" encoding="UTF-8"?>
<!-- Player X firmware as an Adalight device (PlayerX or Gamepad mode).
     Generated from the board's LED map by the Player X configurator.
     Each button is a group (e.g. P1_BUTTON1) of its LED elements (P1_BUTTON1_1..4).
     Names are free: rename them to match your profiles, in both places.
     When LEDSpicer stops it sends all-off, which hands the LEDs back to the
     firmware's own colours. -->
<LEDSpicer
	version="1.1"
	type="Configuration"
	fps="30"
	port="16161"
	colors="basicColors"
	logLevel="Info"
	userId="1000"
	groupId="1000"
	craftProfile="True"
>
	<devices>
		<device name="Adalight" port="%s" leds="%d">
%s
		</device>
	</devices>
	<layout
		defaultProfile="default"
	>
%s
	</layout>
</LEDSpicer>
""" % (port, LED_COUNT * 3, "\n".join(elems), "\n".join(groups))

    def export_ledspicer(self):
        if not any(self.row_values(i)[0] != LED_NONE for i in range(len(LED_INPUTS))):
            if not messagebox.askyesno(APP_TITLE, "No buttons have LEDs mapped yet (run the LED setup wizard first).\n"
                                       "Export anyway?"):
                return
        path = filedialog.asksaveasfilename(parent=self, title="Save LEDSpicer config",
                                            initialfile="ledspicer.conf", defaultextension=".conf",
                                            filetypes=[("LEDSpicer config", "*.conf"), ("All files", "*.*")])
        if not path:
            return
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(self.ledspicer_xml())
        self.write_log("LEDSpicer config written to " + path)
        messagebox.showinfo(APP_TITLE, "Saved. On the Linux machine, set the port in the file if the\n"
                                       "Player X isn't /dev/ttyACM0, then use it as /etc/ledspicer.conf.")

    # ---------- colour profiles ----------
    def refresh_profile_box(self, select=None):
        names = ["%d  %s" % (i + 1, p["name"]) for i, p in enumerate(self.profiles)]
        self.profile_box["values"] = names
        if select is not None:
            self.profile_box.current(select)

    def set_swatch(self, sw, rgb):
        sw.rgb = [int(v) for v in rgb]
        sw.configure(bg=swatch_hex(sw.rgb))

    def apply_led_count(self, n):
        """Use a new chain length (in LEDs) everywhere: Plasma button lists, Light, exports."""
        global LED_COUNT
        LED_COUNT = max(LEDS_PER_BUTTON, min(LED_MAX, int(n)))
        vals = ["none"] + [str(k) for k in range(1, pb_count() + 1)]
        for fb in getattr(self, "first_boxes", []):
            fb.configure(values=vals)
        if hasattr(self, "find_spin"):
            self.find_spin.configure(to=pb_count())
        if hasattr(self, "count_var"):
            self.count_var.set(str(pb_count()))

    def light_pb(self):
        try:
            n = int(self.find_var.get())
        except ValueError:
            return
        if 1 <= n <= pb_count():
            self.simple("ledfind %d %d" % ((n - 1) * LEDS_PER_BUTTON, LEDS_PER_BUTTON))

    def set_led_count(self):
        if not self.need_conn():
            return
        try:
            n = int(self.count_var.get())
        except ValueError:
            return
        if not 1 <= n <= LED_MAX // LEDS_PER_BUTTON:
            messagebox.showwarning(APP_TITLE, "Plasma buttons must be 1 to %d." % (LED_MAX // LEDS_PER_BUTTON))
            return
        reply = self.run("leds %d" % (n * LEDS_PER_BUTTON))
        if reply and "leds" in reply:
            self.apply_led_count(n * LEDS_PER_BUTTON)
            self.write_log("%d Plasma buttons (%d LEDs) set; Save to flash keeps it." % (n, n * LEDS_PER_BUTTON))

    def use_profile(self):
        p = self.profiles[self.profile_box.current()]
        for i, row in enumerate(self.led_rows):
            self.set_swatch(row["idle"], p["idle"][i])
            self.set_swatch(row["press"], p["press"][i])
        self.write_log("Colour profile '%s' loaded." % p["name"])
        if "base" in p:                          # profiles that also set the base colour
            self.base_sw.rgb = list(p["base"])
            self.base_sw.configure(bg=swatch_hex(p["base"]))
            if self.board.is_open:
                self.simple("led %d %d %d" % tuple(p["base"]))
        if self.board.is_open:
            self.apply_lmap()

    def save_profile(self):
        i = self.profile_box.current()
        p = self.profiles[i]
        if not messagebox.askyesno(APP_TITLE, "Save the current button colours into profile '%s'?" % p["name"]):
            return
        p["idle"] = [list(r["idle"].rgb) for r in self.led_rows]
        p["press"] = [list(r["press"].rgb) for r in self.led_rows]
        if "base" in p:
            p["base"] = list(self.base_sw.rgb)
        self.store_profiles("Saved colours to profile '%s'." % p["name"])

    def rename_profile(self):
        i = self.profile_box.current()
        name = simpledialog.askstring(APP_TITLE, "New name for profile %d:" % (i + 1),
                                      initialvalue=self.profiles[i]["name"], parent=self)
        if name and name.strip():
            self.profiles[i]["name"] = name.strip()[:30]
            self.refresh_profile_box(i)
            self.store_profiles("Renamed profile %d to '%s'." % (i + 1, self.profiles[i]["name"]))

    def reset_profiles(self):
        if messagebox.askyesno(APP_TITLE, "Replace all %d profiles with the built-in colour sets?" % PROFILE_COUNT):
            self.profiles = default_profiles()
            self.refresh_profile_box(0)
            self.store_profiles("Profiles reset to the built-in colour sets.")

    def store_profiles(self, msg):
        try:
            save_profiles(self.profiles)
            self.write_log(msg + "  (" + profile_path() + ")")
        except OSError as e:
            messagebox.showerror(APP_TITLE, "Could not save profiles:\n%s" % e)

    def row_values(self, r):
        row = self.led_rows[r]
        led = pb_led(row["led"].get())
        return [led, LEDS_PER_BUTTON] + row["idle"].rgb + row["press"].rgb

    def set_row(self, r, vals):
        row = self.led_rows[r]
        row["led"].set(pb_label(vals[0]))
        for key, rgb in (("idle", vals[2:5]), ("press", vals[5:8])):
            row[key].rgb = list(rgb)
            row[key].configure(bg=swatch_hex(rgb))
        row["sent"] = list(vals)

    # ---------- own LEDs for Xbox / Switch ----------
    def show_ledmode(self, key, state):
        if key == "main":
            text = "Xbox and Switch use these unless they have their own"
        elif state == "own LEDs":
            text = "%s has its own LEDs. Save to flash keeps them" % key.capitalize()
        else:
            text = "%s uses the main LEDs until you change something here" % key.capitalize()
        self.ledmode_lbl.configure(text=text)

    def parse_ledmode(self, reply):
        m = re.search(r"ledmode (main|xbox|switch)(?: \((own LEDs|same as main)\))?", reply or "")
        if not m:
            return False
        self.ledmode_box.current(self.LEDMODE_KEYS.index(m.group(1)))
        self.show_ledmode(m.group(1), m.group(2))
        m = re.search(r"led (\d+) (\d+) (\d+)", reply)
        if m:
            rgb = [int(x) for x in m.groups()]
            self.base_sw.rgb = rgb
            self.base_sw.configure(bg=swatch_hex(rgb))
        m = re.search(r"bright (\d+)", reply)
        if m:
            self.bright.set(int(m.group(1)))
        return True

    def set_ledmode(self):
        key = self.LEDMODE_KEYS[self.ledmode_box.current()]
        if not self.board.is_open:
            self.ledmode_box.current(0)
            self.show_ledmode("main", None)
            self.need_conn()
            return
        if self.parse_ledmode(self.run("ledmode " + key)):
            self.read_lmap()
            self.write_log("Editing the LEDs for %s. Changes show on the stick now; Save to flash keeps them."
                           % self.LEDMODE_LABELS[self.LEDMODE_KEYS.index(key)])
        else:
            self.ledmode_box.current(0)
            self.write_log("This firmware has no per-mode LEDs (update to v1.1 or later).")

    def ledmode_shared(self):
        key = self.LEDMODE_KEYS[self.ledmode_box.current()]
        if key == "main":
            self.write_log("Pick Xbox mode or Switch mode first.")
            return
        if not self.need_conn():
            return
        if self.parse_ledmode(self.run("ledmode %s shared" % key)):
            self.read_lmap()
            self.write_log("%s now uses the main LEDs (Save to flash keeps it)." % key.capitalize())

    def read_lmap(self):
        if not self.need_conn():
            return
        reply = self.run("lmap")
        if reply is None:
            return
        got = 0
        for line in reply.split("\n"):
            parts = line.split()
            if len(parts) >= 10 and parts[0] == "lmap" and parts[1].isdigit():
                r = int(parts[1])
                if r < len(self.led_rows):
                    self.set_row(r, [int(x) for x in parts[2:10]])
                    got += 1
        if got != len(self.led_rows):
            self.write_log("Note: board sent %d of %d LED map rows (older firmware?)" % (got, len(self.led_rows)))

    def apply_lmap(self):
        if not self.need_conn():
            return
        n = 0
        for r in range(len(self.led_rows)):
            vals = self.row_values(r)
            if vals != self.led_rows[r]["sent"]:
                self.run("lmap %d %s" % (r, " ".join(map(str, vals))), quiet=0.1)
                self.led_rows[r]["sent"] = vals
                n += 1
        self.write_log("LED map: %d row(s) sent (press Save to flash to keep)." % n)

    def save_lmap(self):
        if not self.need_conn():
            return
        self.apply_lmap()
        self.run("s")

    def clear_lmap(self):
        if not self.need_conn():
            return
        self.run("lmap clear")
        self.read_lmap()

    def show_row(self, r):
        if not self.need_conn():
            return
        vals = self.row_values(r)
        if vals[0] == LED_NONE:
            messagebox.showinfo(APP_TITLE, "Pick a Plasma button for this input first.")
            return
        self.run("ledfind %d %d" % (vals[0], vals[1]))

    def poll_buttons(self):
        if not self.press_find.get():
            for row in self.led_rows:
                row["mark"].configure(text="")
            return
        if self.board.is_open:
            try:
                reply = self.board.cmd("state", quiet=0.05, total=0.4)
            except Exception:
                reply = ""
            names = set(reply.replace("\n", " ").split())
            for i, row in enumerate(self.led_rows):
                row["mark"].configure(text="\u25b6" if LED_INPUTS[i] in names else "")
        self.after(250, self.poll_buttons)

    # ---------- helpers ----------
    def write_log(self, text):
        for t in (self.log, getattr(self, "con_text", None)):
            if t is None:
                continue
            t.configure(state="normal")
            t.insert("end", text.rstrip() + "\n")
            t.see("end")
            t.configure(state="disabled")

    def need_conn(self):
        if not self.board.is_open:
            messagebox.showwarning(APP_TITLE, "Connect to the board first.")
            return False
        return True

    def run(self, text, **kw):
        self.write_log("> " + (text if len(text) < 90 else text[:87] + "..."))
        try:
            reply = self.board.cmd(text, **kw)
        except Exception as e:
            self.write_log("! " + str(e))
            messagebox.showerror(APP_TITLE, str(e))
            return None
        if reply:
            self.write_log(reply)
        return reply

    def get_bindings(self):
        vals = [list(h) for h in self.hidden]
        for slot, r in self.rows.items():
            vals[slot] = [label_code(v.get()) for v in r]
        return [v[0] for v in vals], [v[1] for v in vals], [v[2] for v in vals]

    def set_bindings(self, keys, a1, a2):
        for i in range(INPUTS):
            self.hidden[i] = [keys[i], a1[i], a2[i]]
        for slot, r in self.rows.items():
            for col, src in enumerate((keys, a1, a2)):
                code = src[slot]
                if code not in ACTIONS:
                    ACTIONS[code] = "Code"
                r[col].set(action_label(code))

    # ---------- port ----------
    def refresh_ports(self):
        items, pick = [], None
        for p in serial.tools.list_ports.comports():
            tag = USB_IDS.get((p.vid, p.pid))
            label = "%s - %s" % (p.device, tag or (p.description or ""))
            items.append(label)
            if tag and pick is None:
                pick = label
        self.port_box["values"] = items
        if pick:
            self.port_var.set(pick)
        elif items and not self.port_var.get():
            self.port_var.set(items[0])

    def toggle_connect(self):
        if self.board.is_open:
            self.disconnect()
        else:
            self.connect()

    def disconnect(self):
        self.board.close()
        self.conn_btn.configure(text="Connect")
        self.status.configure(text="Not connected", foreground=C_MUTED)

    def connect(self):
        if self.board.is_open:
            return
        port = self.port_var.get().split(" - ")[0]
        if not port:
            messagebox.showwarning(APP_TITLE, "No serial port selected.")
            return
        try:
            self.board.open(port)
        except Exception as e:
            messagebox.showerror(APP_TITLE, "Could not open %s:\n%s" % (port, e))
            return
        self.conn_btn.configure(text="Disconnect")
        ver = self.board.cmd("v")
        info = self.board.cmd("info")
        fw = re.search(r"fw (\S+ \([^)]*\))", info)
        m = re.search(r"\bmode (\w+)", info)
        self.status.configure(text="%s  -  %s mode  -  fw %s" % (port, m.group(1) if m else "?", fw.group(1) if fw else "?"),
                              foreground=C_OK)
        self.write_log("Connected to %s: %s / %s" % (port, ver, info))
        m = re.search(r"led (\d+) (\d+) (\d+)", info)
        if m:
            rgb = [int(x) for x in m.groups()]
            self.base_sw.rgb = rgb
            self.base_sw.configure(bg=swatch_hex(rgb))
        m = re.search(r"leds (\d+)", info)
        if m:
            self.apply_led_count(int(m.group(1)))
        m = re.search(r"bright (\d+)", info)
        if m:
            self.bright.set(int(m.group(1)))
        m = re.search(r"plasma (mixed|full|off)", info)
        if m:
            self.plasma_box.current(self.PLASMA_MODES.index(m.group(1)))
        m = re.search(r"socd (\d)", info)
        if m:
            self.socd.current(int(m.group(1)))
        m = re.search(r"debounce (standard|instant|off)", info)
        if m:
            self.debounce_box.current(self.DEBOUNCE_MODES.index(m.group(1)))
        m = re.search(r"keys (nkro|6kro)", info)
        if m:
            self.nkro_box.current(0 if m.group(1) == "nkro" else 1)
        m = re.search(r"ledmode (main|xbox|switch)", info)
        if m:
            self.parse_ledmode(self.run("ledmode") if m.group(1) != "main" else "ledmode main")
        self.update_mode_info(info)
        m = re.search(r"\bmode (\w+)", info)
        if m and m.group(1).lower() in self.MODE_KEYS:
            self.mode_box.current(self.MODE_KEYS.index(m.group(1).lower()))
        if "mode PlayerX" not in info:
            self.write_log("Note: bindings only take effect in PlayerX mode (plug in with nothing held).")
        self.read_board()
        self.read_lmap()

    # ---------- actions ----------
    def read_board(self):
        if not self.need_conn():
            return
        reply = self.run("d")
        if reply is None:
            return
        line = next((l for l in reply.split("\n") if l.startswith("a ")), "")
        nums = [int(x) for x in line.split()[1:] if x.isdigit()]
        if len(nums) < INPUTS * 3 + 2:
            messagebox.showerror(APP_TITLE, "Unexpected reply to 'd':\n" + reply)
            return
        self.set_bindings(nums[:INPUTS], nums[INPUTS:2 * INPUTS], nums[2 * INPUTS:3 * INPUTS])
        self.shift, self.volume = nums[3 * INPUTS], nums[3 * INPUTS + 1]
        self.alt1_toggle.set(bool(self.shift & 4))
        self.alt2_toggle.set(bool(self.shift & 8))

    def apply_board(self):
        if not self.need_conn():
            return
        keys, a1, a2 = self.get_bindings()
        shift = (self.shift & ~0x0C) | (4 if self.alt1_toggle.get() else 0) | (8 if self.alt2_toggle.get() else 0)
        line = "a " + " ".join(str(x) for x in keys + a1 + a2 + [shift, self.volume])
        reply = self.run(line)
        if reply and "Bound %d" % (3 * INPUTS + 2) in reply:
            self.shift = shift
            self.write_log("Applied (not saved yet - press Save to flash to keep it).")

    def save_board(self):
        if not self.need_conn():
            return
        self.apply_board()
        self.run("s")

    def revert_board(self):
        if not self.need_conn():
            return
        self.run("l")
        self.read_board()

    def preset(self, letter):
        keys = PRESET_GAMEPAD if letter == "g" else PRESET_KEYBOARD
        if self.board.is_open:
            self.run(letter)
            self.read_board()
        else:
            _, a1, a2 = self.get_bindings()
            self.set_bindings(keys, a1, a2)

    def clear_alts(self):
        keys, _, _ = self.get_bindings()
        self.set_bindings(keys, [0] * INPUTS, [0] * INPUTS)

    def simple(self, text):
        if self.need_conn():
            self.run(text)

    def set_bright(self):
        if self.need_conn():
            self.run("bright %d" % int(self.bright.get()))

    def set_socd(self):
        if self.need_conn():
            self.run("socd %d" % self.socd.current())

    DEBOUNCE_MODES = ["standard", "instant", "off"]

    def set_debounce(self):
        if self.need_conn():
            self.run("debounce " + self.DEBOUNCE_MODES[self.debounce_box.current()])
            self.write_log("Debounce applies now; Save all to flash keeps it.")

    def set_nkro(self):
        if not self.need_conn():
            return
        reply = self.run("nkro " + ("on" if self.nkro_box.current() == 0 else "off"))
        if reply and "after a restart" in reply and messagebox.askyesno(
                APP_TITLE, "The keyboard type changes when the board restarts.\n\nRestart it now?"):
            try:
                self.write_log("> reboot")
                self.board.cmd("reboot", total=0.4)
            except Exception:
                pass
            self.board.close()
            self.conn_btn.configure(text="Connect")
            self.status.configure(text="Board restarting...", foreground=C_WARN)
            self.after(3000, self.reconnect)

    MODE_KEYS = ["playerx", "gamepad", "xbox", "switch"]

    def update_mode_info(self, info):
        cur = re.search(r"\bmode (\w+)", info or "")
        dflt = re.search(r"default (\w+)", info or "")
        self.mode_info.configure(text="now: %s   default (nothing held): %s" % (
            cur.group(1) if cur else "?", dflt.group(1) if dflt else "?"))

    def switch_mode(self):
        if not self.need_conn():
            return
        i = self.mode_box.current()
        name = self.MODE_KEYS[i]
        if i >= 2 and not messagebox.askyesno(APP_TITLE,
                "%s mode has no serial port, so this tool can't reach the board while it's in it.\n\n"
                "To come back: unplug and replug (returns to the default mode),\n"
                "or hold B1 (PlayerX) / B2 (Gamepad) while plugging in.\n\nSwitch now?" % name.title()):
            return
        try:
            self.write_log("> mode " + name)
            self.write_log(self.board.cmd("mode " + name, total=0.6))
        except Exception:
            pass
        self.board.close()
        self.conn_btn.configure(text="Connect")
        self.status.configure(text="Board restarting in %s mode..." % name.title(), foreground=C_WARN)
        if i < 2:
            self.after(3500, self.reconnect)

    def reconnect(self, tries=6):
        self.refresh_ports()
        if self.board.is_open:
            return
        if any(USB_IDS.get((p.vid, p.pid)) for p in serial.tools.list_ports.comports()):
            self.connect()
        elif tries > 0:
            self.after(1000, lambda: self.reconnect(tries - 1))
        else:
            self.status.configure(text="Board not found - press Refresh, then Connect", foreground=C_MUTED)

    def set_default_mode(self):
        if not self.need_conn():
            return
        name = self.MODE_KEYS[self.mode_box.current()]
        self.run("defaultmode " + name)
        self.update_mode_info(self.board.cmd("info"))

    def enter_dfu(self):
        if not self.need_conn():
            return
        if not messagebox.askyesno(APP_TITLE, "Reboot the board into the DFU bootloader?\n\n"
                                   "Flash it with your DFU tool. Unplugging without flashing\n"
                                   "returns to this firmware."):
            return
        try:
            self.board.cmd("dfu", total=0.5)
        except Exception:
            pass
        self.board.close()
        self.conn_btn.configure(text="Connect")
        self.status.configure(text="Entering DFU...", foreground=C_WARN)
        self.after(4000, self.check_dfu)

    def check_dfu(self):
        """If the board's COM port is back, the ROM bootloader bounced straight back."""
        if any(USB_IDS.get((p.vid, p.pid)) for p in serial.tools.list_ports.comports()):
            self.status.configure(text="Board restarted instead of entering DFU", foreground=C_ERR)
            messagebox.showwarning(APP_TITLE, "The board came straight back instead of staying in DFU,\n"
                                   "so this chip's bootloader refuses the software entry.\n\n"
                                   "Use BOOT0 instead: hold BOOT0 high while plugging in.")
        else:
            self.status.configure(text="Board is in DFU mode - ready to flash", foreground=C_WARN)
            self.write_log("In DFU. If you unplug without flashing, it returns to this firmware.")

    def on_close(self):
        self.board.close()
        self.destroy()


class LedWizard(tk.Toplevel):
    """Builds the button -> LED map by asking which button each lit LED block is on.

    For each lit button: 1) "Press <button>" (confirms the button), 2) its expected
    block of LEDs lights white, 3) press the button those LEDs are actually on, and
    that button gets the block. Nothing is sent until Finish."""

    POLL_MS = 90

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("LED setup wizard")
        self.transient(app)
        self.resizable(False, False)
        self.n = len(LED_INPUTS)
        self.size = LEDS_PER_BUTTON
        self.before = {i: app.row_values(i)[0] for i in range(self.n)}   # first LED before
        self.claimed = {}                      # button -> first LED, set in this run
        self.skipped = set()                   # first LEDs that aren't on any button
        self.queue = list(range(self.n))
        self.target = None
        self.phase = None
        self.block = None
        self.prev = set()
        self.done = False

        self.head = ttk.Label(self, font=("TkDefaultFont", 14, "bold"))
        self.head.pack(padx=16, pady=(14, 4))
        self.body = ttk.Label(self, wraplength=420, justify="center")
        self.body.pack(padx=16, pady=4)
        self.prog = ttk.Label(self, foreground=C_MUTED)
        self.prog.pack(pady=4)
        bar = ttk.Frame(self)
        bar.pack(pady=(6, 12))
        self.skip_btn = ttk.Button(bar, text="Skip", command=self.skip)
        self.skip_btn.pack(side="left", padx=4)
        ttk.Button(bar, text="Cancel", command=self.cancel).pack(side="left", padx=4)
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.next_button()
        self.after(self.POLL_MS, self.poll)

    # --- flow ---
    def next_button(self):
        while self.queue and self.queue[0] in self.claimed:
            self.queue.pop(0)
        if not self.queue:
            return self.finish()
        self.target = self.queue[0]
        if self.target >= 12 and self.expected_block() is None:
            return self.finish()                  # no LEDs left for the stick directions
        self.phase = "confirm"
        self.send("ledfind off")
        self.head.configure(text="Press %s" % LED_INPUTS[self.target])
        self.body.configure(text="Press the %s button on the board." % LED_INPUTS[self.target])
        self.skip_btn.configure(text="Skip this button (no LEDs)")
        self.show_progress()

    def expected_block(self):
        used = set(self.claimed.values()) | self.skipped
        first = self.before.get(self.target, LED_NONE)
        if first != LED_NONE and first not in used and first + self.size <= LED_COUNT:
            return first
        for f in range(0, LED_COUNT - self.size + 1, self.size):
            if f not in used:
                return f
        return None

    def show_block(self):
        self.block = self.expected_block()
        if self.block is None:
            return self.finish()
        self.phase = "pick"
        self.send("ledfind %d %d" % (self.block, self.size))
        last = self.block + self.size - 1
        self.head.configure(text="Plasma button %d is lit white" % (self.block // self.size + 1))
        self.body.configure(text="Press the button this lit Plasma button is on.\n"
                                 "(Expected: %s. If they're on another button, press that one.)"
                                 % LED_INPUTS[self.target])
        self.skip_btn.configure(text="Not on a button - next one")

    def pressed(self, b):
        if self.phase == "confirm":
            if b == self.target:
                self.show_block()
            else:
                self.body.configure(text="That was %s. Press the %s button."
                                    % (LED_INPUTS[b], LED_INPUTS[self.target]))
        elif self.phase == "pick":
            for k, v in list(self.claimed.items()):
                if v == self.block:
                    del self.claimed[k]
            self.claimed[b] = self.block
            if b in self.queue:
                self.queue.remove(b)
            self.app.write_log("Wizard: %s -> Plasma button %d" % (LED_INPUTS[b], self.block // self.size + 1))
            self.next_button()

    def skip(self):
        if self.phase == "confirm":                   # button has no LEDs
            self.claimed[self.target] = LED_NONE
            self.queue.pop(0)
            self.next_button()
        elif self.phase == "pick":                    # block isn't under a button
            self.skipped.add(self.block)
            self.show_block()

    def show_progress(self):
        done = sum(1 for v in self.claimed.values() if v != LED_NONE)
        self.prog.configure(text="%d of %d buttons mapped" % (done, self.n))

    # --- board I/O ---
    def send(self, cmd):
        try:
            self.app.board.cmd(cmd, quiet=0.05, total=0.4)
        except Exception as e:
            self.app.write_log("! " + str(e))

    def poll(self):
        if self.done or not self.winfo_exists():
            return
        if not self.app.board.is_open:
            return self.cancel()
        try:
            reply = self.app.board.cmd("state", quiet=0.04, total=0.3)
        except Exception:
            reply = ""
        now = {i for i, n in enumerate(LED_INPUTS) if n in reply.replace("\n", " ").split()}
        for b in sorted(now - self.prev):
            self.pressed(b)
            break                                     # one press per poll
        self.prev = now
        if not self.done:
            self.after(self.POLL_MS, self.poll)

    def finish(self):
        self.done = True
        self.send("ledfind off")
        for b in range(self.n):
            if b in self.claimed:
                row = self.app.led_rows[b]
                first = self.claimed[b]
                row["led"].set(pb_label(first))
        self.app.apply_lmap()
        self.app.run("s")
        self.app.write_log("LED map built by the wizard and saved.")
        messagebox.showinfo(APP_TITLE, "LED map done and saved to flash.\nPress buttons to check.", parent=self)
        self.destroy()

    def cancel(self):
        self.done = True
        self.send("ledfind off")
        self.app.write_log("Wizard cancelled, nothing changed.")
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
