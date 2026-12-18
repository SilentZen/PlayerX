#!/usr/bin/env python3
"""PlayerX bindings over serial (PlayerX protocol v1.0), for scripts.

Python 3 helper for the Player X's 16 inputs (stick + 12 buttons, board order).
Finds the Player X by USB ID (PlayerX or Gamepad mode); set PLAYERX_PORT to force a port.

    import playerx as px
    px.keyboard()                                  # load the keyboard preset
    px.bind(px.BTN_1, px.key('z'))                 # B1 -> Z
    px.bind(px.BTN_2, px.KEY_LEFT_CTRL, alt1=px.KEY_ESC)
    print(px.dump())                               # 50 numbers: keys, alt1, alt2, shift, volume
    px.save()                                      # keep in flash

Run it directly to print the version and current bindings:
    python playerx.py [PORT]
Needs pyserial:  pip install pyserial
"""
import os
import sys
import time

import serial
from serial.tools import list_ports

PLAYERX_IDS = ((0x1209, 0x0002), (0x1209, 0x0001))

# ---- inputs (board order) ----
JOY_UP, JOY_DOWN, JOY_LEFT, JOY_RIGHT = 0, 1, 2, 3
BTN_1, BTN_2, BTN_3, BTN_4, BTN_5, BTN_6, BTN_7, BTN_8 = 4, 5, 6, 7, 8, 9, 10, 11
BTN_ENT = 12
BTN_ESC = 13
BTN_1UP = 14
BTN_COIN = 15
INPUTS = 16

# ---- actions ----
GAMEPAD_UP, GAMEPAD_DOWN, GAMEPAD_LEFT, GAMEPAD_RIGHT = 220, 221, 222, 223
GAMEPAD_ZPOS, GAMEPAD_ZNEG = 224, 225
for _n in range(16):
    globals()["GAMEPAD_%d" % (_n + 1)] = 230 + _n          # GAMEPAD_1 .. GAMEPAD_16
VOL_UP, VOL_DN = 250, 251
ALT_1, ALT_2 = 252, 253

KEY_LEFT_CTRL, KEY_LEFT_SHIFT, KEY_LEFT_ALT, KEY_LEFT_GUI = 128, 129, 130, 131
KEY_RIGHT_CTRL, KEY_RIGHT_SHIFT, KEY_RIGHT_ALT, KEY_RIGHT_GUI = 132, 133, 134, 135
KEY_RETURN, KEY_ESC, KEY_BACKSPACE, KEY_TAB = 176, 177, 178, 179
KEY_CAPS_LOCK = 193
for _n in range(12):
    globals()["KEY_F%d" % (_n + 1)] = 194 + _n             # KEY_F1 .. KEY_F12
KEY_INSERT, KEY_HOME, KEY_PAGE_UP, KEY_DELETE, KEY_END, KEY_PAGE_DOWN = 209, 210, 211, 212, 213, 214
KEY_RIGHT_ARROW, KEY_LEFT_ARROW, KEY_DOWN_ARROW, KEY_UP_ARROW = 215, 216, 217, 218

VALID_EVENTS = range(13, 255)

_port = None


def find_port():
    """Serial port name of the first Player X found, or None."""
    for p in list_ports.comports():
        if (p.vid, p.pid) in PLAYERX_IDS:
            return p.device
    return None


def connect(port=None):
    """Open the board (auto-detected unless a port is given). Called automatically."""
    global _port
    if _port is not None:
        _port.close()
    port = port or os.environ.get("PLAYERX_PORT") or find_port()
    if not port:
        raise IOError("No Player X found: plug it in in PlayerX or Gamepad mode, or set PLAYERX_PORT")
    _port = serial.Serial(port, 115200, timeout=0.3)
    time.sleep(0.05)
    _port.reset_input_buffer()
    return _port


def close():
    global _port
    if _port is not None:
        _port.close()
        _port = None


def command(text):
    """Send one command line and return the board's reply lines (echo removed)."""
    ser = _port or connect()
    ser.reset_input_buffer()
    ser.write((text + "\r").encode("ascii"))
    data = b""
    while True:                                   # read until the board goes quiet
        chunk = ser.read(256)
        if not chunk:
            break
        data += chunk
    lines = [l.strip() for l in data.decode("ascii", "replace").splitlines()]
    return [l for l in lines if l and l != text]


def read_response(lines):
    return "\n".join(lines)


def version():
    return read_response(command("v"))


def dump():
    """All bindings: 16 keys, 16 alt1, 16 alt2, shift, volume (50 numbers)."""
    for line in command("d"):
        if line.startswith("a "):
            return [int(v) for v in line.split()[1:]]
    return []


def keyboard():
    return "Loaded Keyboard" in read_response(command("k"))


def gamepad():
    return "Loaded Gamepad" in read_response(command("g"))


def dualanalog():
    return "Loaded Dual Analog" in read_response(command("n"))


def key(ch):
    """Action code for a printable key, e.g. key('z')."""
    return ord(ch)


def save():
    return read_response(command("s"))


def load():
    return read_response(command("l"))


def alt_mode(which, toggle):
    """which = 1 or 2; toggle True = toggle, False = hold."""
    return read_response(command("m %d %s" % (which, "t" if toggle else "h")))


def bind(button, event=None, alt1=None, alt2=None):
    """bind(BTN_1, key('z'), alt1=..., alt2=...), or bind([codes...]) to bind in order."""
    if isinstance(button, (list, tuple)):
        return read_response(command("a " + " ".join(str(int(c)) for c in button)))
    if button not in range(INPUTS) or event not in VALID_EVENTS:
        raise ValueError("input must be 0-15 and event 13-254")
    cmd = "b %d %d" % (button, event)
    if alt1 in VALID_EVENTS:
        cmd += " %d" % alt1
        if alt2 in VALID_EVENTS:
            cmd += " %d" % alt2
    return read_response(command(cmd))


if __name__ == "__main__":
    connect(sys.argv[1] if len(sys.argv) > 1 else None)
    print("Port:    ", _port.port)
    print("Version: ", version())
    b = dump()
    if len(b) >= 3 * INPUTS:
        print("Keys:    ", b[:INPUTS])
        print("Alt1:    ", b[INPUTS:2 * INPUTS])
        print("Alt2:    ", b[2 * INPUTS:3 * INPUTS])
        print("Shift/Vol:", b[3 * INPUTS:])
    close()
