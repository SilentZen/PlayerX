#!/usr/bin/env python3
"""Minimal serial terminal for the Player X CLI.

    python serial_term.py            auto-detect the Player X (1209:0002 / 1209:0001)
    python serial_term.py COM7       or a port name (/dev/ttyACM0 on Linux)
    python serial_term.py --list     list serial ports

Keys go straight to the board (it echoes them back). Ctrl+] quits.
Needs pyserial:  pip install pyserial
"""
import sys
import threading
import time

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    sys.exit("pyserial is missing: pip install pyserial")

PLAYERX_IDS = {(0x1209, 0x0002): "PlayerX", (0x1209, 0x0001): "Gamepad"}
QUIT = "\x1d"  # Ctrl+]


def find_port():
    for p in list_ports.comports():
        if (p.vid, p.pid) in PLAYERX_IDS:
            return p.device, PLAYERX_IDS[(p.vid, p.pid)]
    return None, None


def list_all():
    for p in list_ports.comports():
        ids = "%04X:%04X" % (p.vid, p.pid) if p.vid is not None else "----:----"
        print("%-14s %s  %s" % (p.device, ids, p.description))


def reader(ser, stop):
    out = sys.stdout
    while not stop.is_set():
        try:
            data = ser.read(ser.in_waiting or 1)
        except (serial.SerialException, OSError):
            print("\n[port closed - board unplugged or rebooted]")
            stop.set()
            break
        if data:
            out.write(data.decode("utf-8", "replace"))
            out.flush()


def keys_windows():
    import msvcrt
    while True:
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):          # arrow/function keys: skip
            msvcrt.getwch()
            continue
        yield ch


def keys_posix():
    import termios
    import tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        while True:
            yield sys.stdin.read(1)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def main():
    args = sys.argv[1:]
    if args and args[0] in ("-l", "--list"):
        list_all()
        return
    if args:
        port, kind = args[0], None
    else:
        port, kind = find_port()
        if not port:
            print("No Player X found (it has serial in PlayerX and Gamepad modes). Ports:")
            list_all()
            sys.exit(1)

    try:
        ser = serial.Serial(port, 115200, timeout=0.1)
    except serial.SerialException as e:
        sys.exit("Can't open %s: %s" % (port, e))
    print("Connected to %s%s. Type commands (try 'help'); Ctrl+] quits."
          % (port, " (%s mode)" % kind if kind else ""))

    stop = threading.Event()
    threading.Thread(target=reader, args=(ser, stop), daemon=True).start()
    ser.write(b"\r")                         # get a fresh prompt
    keys = keys_windows() if sys.platform == "win32" else keys_posix()
    try:
        for ch in keys:
            if stop.is_set() or ch == QUIT:
                break
            if ch == "\x03":                 # Ctrl+C also quits
                break
            if ch == "\n":
                ch = "\r"
            try:
                ser.write(ch.encode("utf-8"))
            except (serial.SerialException, OSError):
                break
    finally:
        stop.set()
        time.sleep(0.15)
        ser.close()
        print("\r\n[disconnected]")


if __name__ == "__main__":
    main()
