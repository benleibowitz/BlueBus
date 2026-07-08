#!/usr/bin/env python3
"""BlueBus offline capture terminal (for in-car debugging without Claude/wifi).

Opens the running-application debug console (115200 8N1), mirrors everything to
BOTH your screen and a timestamped logfile (flushed per line, so a hard
power-cut won't lose the tail), and forwards your keystrokes to the device so
you can type CLI commands live (e.g. `GET ERR` while the menu is frozen).

Usage:
    .venv/bin/python utility/car_capture.py            # auto-detect /dev/ttyUSB0
    .venv/bin/python utility/car_capture.py /dev/ttyUSB0

Exit: press Ctrl-]  (that's Control + right-square-bracket). The logfile path is
printed on exit.

Logfile: ~/bluebus-capture-YYYYMMDD-HHMMSS.log
"""
import os
import sys
import termios
import threading
import time
import tty
from datetime import datetime

try:
    import serial
except ImportError:
    sys.exit("pyserial missing — run with the project venv: .venv/bin/python utility/car_capture.py")

VERBOSE = "--verbose" in sys.argv  # show the full DEBUG firehose on the terminal
_ports = [a for a in sys.argv[1:] if not a.startswith("--")]
PORT = _ports[0] if _ports else "/dev/ttyUSB0"
LOGPATH = os.path.expanduser(
    "~/bluebus-capture-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".log"
)
EXIT_KEY = b"\x1d"  # Ctrl-]

BANNER = f"""\
============================================================
 BlueBus capture — logging to:
   {LOGPATH}
 Port: {PORT} @ 115200 8N1
 Exit: Ctrl-]     (logfile is flushed continuously)
 Terminal: DEBUG log lines hidden so typing stays readable
           (full stream still saved to the logfile; --verbose shows all)
------------------------------------------------------------
 Suggested first commands (type them, press Enter):
   SET LOG IBUS ON
   SET LOG UI ON
   SET LOG SYS ON
 Then reproduce the bug. For the frozen-menu case, type
 GET ERR *before* cycling the source.
============================================================
"""

stop = threading.Event()


def reader(ser, logf, quiet):
    """Serial -> logfile (always complete + raw) + terminal.

    In quiet mode the high-volume `[nnn] DEBUG: IBus: RX...` log lines are kept
    out of the *terminal* (they still go to the logfile) so your typing, the
    `OK` replies, and `GET ERR` output stay readable. Leading echoes fused onto
    a log line are preserved so typed characters still show.
    """
    line_buf = bytearray()
    while not stop.is_set():
        data = ser.read(4096)
        if not data:
            time.sleep(0.01)
            continue
        # Logfile: always the full raw stream, in arrival order.
        logf.write(data.decode("utf-8", "replace"))
        logf.flush()
        if not quiet:
            sys.stdout.write(data.decode("utf-8", "replace"))
            sys.stdout.flush()
            continue
        # Quiet terminal: drop DEBUG lines, keep prompts / echoes / OK / output.
        line_buf += data
        while b"\n" in line_buf:
            idx = line_buf.index(b"\n")
            line = bytes(line_buf[:idx + 1])
            del line_buf[:idx + 1]
            if b"DEBUG:" in line:
                # keep any echoed chars before the log line's "[" timestamp
                br = line.find(b"[")
                if br > 0:
                    sys.stdout.write(line[:br].decode("utf-8", "replace"))
            else:
                sys.stdout.write(line.decode("utf-8", "replace"))
        # Trailing partial line: show it unless it's the start of a log line
        # (those begin with "["). Surfaces the "# " prompt and typed echoes.
        if line_buf and not line_buf.lstrip().startswith(b"["):
            sys.stdout.write(line_buf.decode("utf-8", "replace"))
            line_buf.clear()
        sys.stdout.flush()


def main():
    ser = serial.Serial(
        PORT, 115200, bytesize=serial.EIGHTBITS,
        parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_ONE, timeout=0.05,
    )
    logf = open(LOGPATH, "w", buffering=1)  # line-buffered
    logf.write(f"# BlueBus capture start {datetime.now().isoformat()} port={PORT}\n")
    logf.flush()

    sys.stdout.write(BANNER)
    sys.stdout.flush()

    t = threading.Thread(target=reader, args=(ser, logf, not VERBOSE), daemon=True)
    t.start()

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        while not stop.is_set():
            ch = os.read(fd, 1)
            if not ch:
                continue
            if ch == EXIT_KEY:
                break
            # Translate Enter (CR or LF from the terminal) into CR for the CLI
            if ch in (b"\r", b"\n"):
                ser.write(b"\r")
            else:
                ser.write(ch)
    finally:
        stop.set()
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        time.sleep(0.1)
        logf.write(f"\n# BlueBus capture end {datetime.now().isoformat()}\n")
        logf.flush()
        logf.close()
        ser.close()
        sys.stdout.write(f"\n\n# Saved: {LOGPATH}\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
