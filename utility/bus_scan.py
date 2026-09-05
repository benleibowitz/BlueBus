#!/usr/bin/env python3
"""BlueBus I-Bus module scanner — who is alive on the bus?

Passively listens to the I-Bus for a fixed window and reports which modules
actually transmitted, by address. Answers "did I knock something loose?" after
interior/panel work, and "is BlueBus deaf, or is the bus quiet?" — the question
that otherwise has to be inferred from ERR_RTX (see docs/BUGS.md B13).

This is the passive form of the `TEST BUS` self-test proposed in
docs/IMPROVEMENTS.md; it needs no firmware change because `SET LOG IBUS ON`
already prints every frame.

Ignition must be ON — the bus sleeps with the key out, and an idle bus reads
identically to a disconnected one. A run that reports almost nothing is far more
likely to mean "key off" than "everything is dead".

Usage:
    .venv/bin/python utility/bus_scan.py               # 90s window
    .venv/bin/python utility/bus_scan.py --seconds 30
    .venv/bin/python utility/bus_scan.py --keep-log    # keep the raw capture
    .venv/bin/python utility/bus_scan.py --from-log ~/bluebus-capture-*.log

--from-log re-reads an existing capture instead of touching the port, so any log
taken with IBUS logging on (car_capture.py included) can be scanned after the
fact — no car required.

The IBUS log setting is restored to OFF on exit, since it is noisy and persists
to EEPROM. BT logging is left untouched.
"""
import os
import re
import sys
import time
import collections
from datetime import datetime

try:
    import serial
except ImportError:
    sys.exit("pyserial missing — run with the project venv: .venv/bin/python utility/bus_scan.py")

PORT = next((a for a in sys.argv[1:] if a.startswith("/dev/")), "/dev/ttyUSB0")
KEEP_LOG = "--keep-log" in sys.argv
SECONDS = 90
if "--seconds" in sys.argv:
    SECONDS = int(sys.argv[sys.argv.index("--seconds") + 1])
FROM_LOG = None
if "--from-log" in sys.argv:
    FROM_LOG = os.path.expanduser(sys.argv[sys.argv.index("--from-log") + 1])

LOGPATH = os.path.expanduser(
    "~/bluebus-bus-scan-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".log"
)

# Addresses from firmware/application/lib/ibus.h
NAMES = {
    "00": "GM (body)", "18": "CDC (BlueBus)", "28": "FUH", "30": "CCM",
    "3B": "GT (nav graphics)", "3F": "DIA", "43": "GTF (rear screen)",
    "44": "EWS", "46": "CID (flip-up screen)", "50": "MFL (wheel)",
    "5B": "IHK (HVAC)", "60": "PDC", "68": "RAD (radio)", "6A": "DSP",
    "72": "SM0", "73": "SDRS", "76": "CDCD", "7F": "NAVE",
    "80": "IKE (cluster)", "B0": "SES", "BB": "JNAV", "BF": "GLO (broadcast)",
    "C0": "MID", "C8": "TEL", "CA": "TCU", "D0": "LCM (lights)",
    "E0": "IRIS", "E7": "ANZV", "ED": "VM (video)", "F0": "BMBT (monitor)",
    "FF": "LOC",
}

FRAME = re.compile(r"IBus: (?:RX|TX)\[\d+\]:\s+((?:[0-9A-Fa-f]{2} )+)")


def label(addr):
    return "%s %s" % (addr, NAMES.get(addr, "UNKNOWN"))


def tally(text, talkers, targets):
    """Count one log line's frame, if it holds one. Returns 1 if counted."""
    match = FRAME.search(text)
    if not match:
        return 0
    octets = match.group(1).upper().split()
    if len(octets) < 3:
        return 0
    talkers[octets[0]] += 1
    targets[octets[2]] += 1
    return 1


def main():
    talkers = collections.Counter()
    targets = collections.Counter()
    total = 0

    if FROM_LOG:
        print("Reading %s" % FROM_LOG)
        with open(FROM_LOG, errors="replace") as fh:
            for line in fh:
                total += tally(line, talkers, targets)
        report(total, talkers, targets, live=False)
        return

    if not os.path.exists(PORT):
        sys.exit("%s not present — is the unit plugged in?" % PORT)

    print("Scanning %s for %ds — ignition must be ON." % (PORT, SECONDS))
    with serial.Serial(PORT, 115200, timeout=0.2) as ser, \
            open(LOGPATH, "w", buffering=1) as log:

        def send(cmd):
            ser.write(cmd.encode() + b"\r")
            ser.flush()
            time.sleep(0.8)

        ser.reset_input_buffer()
        send("")
        send("SET LOG IBUS ON")

        buf = b""
        end = time.time() + SECONDS
        try:
            while time.time() < end:
                waiting = ser.in_waiting
                if not waiting:
                    time.sleep(0.05)
                    continue
                buf += ser.read(waiting)
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    text = line.decode("utf-8", "replace").rstrip("\r")
                    if not text.strip():
                        continue
                    log.write(text + "\n")
                    total += tally(text, talkers, targets)
        finally:
            send("SET LOG IBUS OFF")

    report(total, talkers, targets, live=True)

    if KEEP_LOG:
        print("\nRaw capture: %s" % LOGPATH)
    else:
        os.unlink(LOGPATH)


def report(total, talkers, targets, live):
    print("\nFrames parsed: %d%s" % (total, (" over %ds" % SECONDS) if live else ""))
    if total == 0:
        print("\nNothing seen. Ignition off, or BlueBus is not receiving —\n"
              "check GET ERR for ERR_RTX (docs/BUGS.md B13) before assuming the\n"
              "modules are dead.")
    else:
        print("\n=== Talkers (transmitted at least once) ===")
        for addr, count in talkers.most_common():
            print("  %-24s %5d" % (label(addr), count))
        print("\n=== Addressed ===")
        for addr, count in targets.most_common():
            print("  %-24s %5d" % (label(addr), count))
        silent = [a for a in NAMES if a not in talkers and a not in targets]
        print("\nNot seen at all: %s" % ", ".join(sorted(silent)))
        print("(Absence is only meaningful for modules this car actually has —\n"
              "CID/GTF are not fitted on an E38 with a BMBT + GT, for example.)")


if __name__ == "__main__":
    main()
