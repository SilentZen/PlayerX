#!/usr/bin/env python3
"""Quick button remapping for the Player X from the command line (PlayerX mode).

    python remap.py                          show the current bindings
    python remap.py B1=z B2=x ENT=enter      bind buttons (saved to the board)
    python remap.py B1=ctrl/alt1             primary / Alt1 layer (/ Alt2 layer)
    python remap.py B5=none                  remove a binding
    python remap.py --preset keyboard        load the keyboard preset (or gamepad)
    python remap.py --keys                   list the action names
    python remap.py --port COM7 ...          use this port (else found automatically)
    python remap.py --nosave B1=z            try a change without saving it

Inputs: UP DOWN LEFT RIGHT B1-B8 ENT ESC 1UP COIN (B9-B12 also work)
Actions: a single character (a, 1, /), a key name (enter, esc, space, ctrl, up,
f1 ...), a gamepad button (pad1-pad16, padup ...), volup / voldown, alt1 / alt2,
none, or a raw code number.
Needs pyserial (python -m pip install pyserial).
"""
import sys

import playerx as px

INPUT_NAMES = ["UP", "DOWN", "LEFT", "RIGHT", "B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8",
               "ENT", "ESC", "1UP", "COIN"]

NAMED = {
    "none": 0, "enter": 176, "return": 176, "esc": 177, "escape": 177, "backspace": 178, "tab": 179,
    "space": 32, "capslock": 193,
    "ctrl": 128, "shift": 129, "alt": 130, "gui": 131, "win": 131,
    "rctrl": 132, "rshift": 133, "ralt": 134, "rgui": 135,
    "right": 215, "left": 216, "down": 217, "up": 218,
    "insert": 209, "home": 210, "pageup": 211, "delete": 212, "end": 213, "pagedown": 214,
    "padup": 220, "paddown": 221, "padleft": 222, "padright": 223, "padz+": 224, "padz-": 225,
    "volup": 250, "voldown": 251, "alt1": 252, "alt2": 253,
}
NAMED.update({"f%d" % (i + 1): 194 + i for i in range(12)})
NAMED.update({"pad%d" % (i + 1): 230 + i for i in range(16)})
CODE_NAME = {}
for _n, _c in NAMED.items():
    CODE_NAME.setdefault(_c, _n)


def action_code(text):
    t = text.strip()
    if len(t) == 1 and 33 <= ord(t) < 127:
        return ord(t.lower()) if t.isalpha() else ord(t)
    if t.lower() in NAMED:
        return NAMED[t.lower()]
    if t.isdigit() and 0 <= int(t) <= 255:
        return int(t)
    raise ValueError("unknown action '%s' (try --keys)" % text)


def action_name(code):
    if code in CODE_NAME:
        return CODE_NAME[code]
    if 33 <= code < 127:
        return chr(code)
    return str(code)


def show(b):
    keys, a1, a2 = b[:16], b[16:32], b[32:48]
    print("%-6s %-10s %-10s %s" % ("Input", "Primary", "Alt1", "Alt2"))
    for i, name in enumerate(INPUT_NAMES):
        print("%-6s %-10s %-10s %s" % (name, action_name(keys[i]),
                                       action_name(a1[i]) if a1[i] else "-",
                                       action_name(a2[i]) if a2[i] else "-"))


def main(argv):
    port, save, preset, changes = None, True, None, []
    it = iter(argv)
    for a in it:
        if a in ("-h", "--help"):
            print(__doc__); return 0
        elif a == "--keys":
            print("Key names:", ", ".join(sorted(k for k in NAMED if not k.startswith(("pad", "f")))))
            print("Function keys: f1-f12   Gamepad: pad1-pad16, padup, paddown, padleft, padright")
            print("Or any single character: a-z, 0-9, punctuation")
            return 0
        elif a == "--port":
            port = next(it, None)
        elif a == "--nosave":
            save = False
        elif a == "--preset":
            preset = (next(it, "") or "").lower()
            if preset not in ("keyboard", "gamepad"):
                print("--preset keyboard or --preset gamepad"); return 1
        elif "=" in a:
            name, _, val = a.partition("=")
            name = name.strip().upper()
            name = {"B9": "ENT", "B10": "ESC", "B11": "1UP", "B12": "COIN"}.get(name, name)
            if name not in INPUT_NAMES:
                print("unknown input '%s' (inputs: %s)" % (name, " ".join(INPUT_NAMES))); return 1
            try:
                codes = [action_code(v) for v in val.split("/")][:3]
            except ValueError as e:
                print(e); return 1
            changes.append((INPUT_NAMES.index(name), codes))
        else:
            print("don't understand '%s' (see --help)" % a); return 1

    try:
        px.connect(port)
    except Exception as e:
        print(e); return 1
    try:
        b = px.dump()
        if len(b) < 50:
            print("Board didn't answer with bindings - is it in PlayerX mode with current firmware?")
            return 1
        if preset:
            px.keyboard() if preset == "keyboard" else px.gamepad()
            b = px.dump()
        if changes:
            for i, codes in changes:
                b[i] = codes[0]
                if len(codes) > 1: b[16 + i] = codes[1]
                if len(codes) > 2: b[32 + i] = codes[2]
            px.bind(b)                               # whole table in one go (a ...)
            b = px.dump()
        if preset or changes:
            if save:
                px.save()
                print("Saved to the board.")
            else:
                print("Applied (not saved: unplugging undoes it).")
        show(b)
    finally:
        px.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
