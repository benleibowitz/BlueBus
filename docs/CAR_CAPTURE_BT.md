# BT Dropout Capture — B8 / B11 / B12 (offline, no Claude/wifi needed)

Goal: decide **why Bluetooth dies and won't come back**. Right now there are five
confirmed-in-code defects (`BUGS.md` B8-B12) and **no evidence** which one caused the
2026-08-23 incident. Three questions to answer, in order:

1. Does the firmware on the device actually match the code we read? (We never got a
   `VERSION` off it — every `file:line` below could be describing code you aren't running.)
2. Do the deterministic bugs (B10, B12) reproduce? If yes, the reading is validated.
3. When it next fails: was the BM83 **powered off** (B11) or **alive and refusing** (B8 /
   something else)?

**Most of this is 10 minutes in the driveway.** Only Part 4 needs you to wait for a failure.

---

## 0. Connect

```bash
cd ~/dev/BlueBus
ls /dev/ttyUSB*                     # expect /dev/ttyUSB0 — if empty, fix USB first
sudo chmod a+rw /dev/ttyUSB0        # your password; resets on unplug
.venv/bin/python utility/car_capture.py
```

Exit is **Ctrl-]**. Everything is mirrored to `~/bluebus-capture-<timestamp>.log`, flushed
per line, so a hard power-cut won't lose the tail. The logs contain binary — search them
with **`grep -a`**, not plain `grep`.

Ignition needs to be **on** (position 1 or higher) for most of this — several BT paths
early-return when the firmware thinks the ignition is off.

> ⚠️ **Do not run `RESET BT` yet.** It zeroes the very counters we're about to read.

---

## 1. Baseline snapshot — do this FIRST

Type these at the `#` prompt:

```
VERSION
GET ERR
```

**Paste both replies back verbatim.** `VERSION` is the one that unblocks everything else —
if it doesn't end in `-bl4`, the device is running older code and the B8-B12 line numbers
may not apply to it at all.

`GET ERR` is EEPROM-backed, so **the power-cycle you did to recover it did not destroy this
evidence.** It still holds whatever the last incident wrote. The lines that matter:

| Line | What a non-zero value means |
|---|---|
| `BM83 Command NAKs: N (Last: XX -> YY)` | The module was **awake and refusing commands**. Points away from B11. |
| `BM83 Music Cmd w/o AVRCP` | The B7 half-connection condition recurred. |
| `BM83 Max Link DB` | `1` = the phone landed in link database 1 (B7's H2 really happens here). |
| `Last Unexpected Reset Reason` | Only holds the *most recent* value — this bench boot may have overwritten it with `External (MCLR)`. Don't over-read it. |

**`BM83 Command NAKs: 0` is the interesting result**, not the boring one: a powered-off
module doesn't NAK, it just stops answering. Zero NAKs alongside a dead radio supports B11.

---

## 2. Arm the logging (the important step)

```
SET LOG BT ON
SET LOG SYS ON
```

This **persists to EEPROM** (`lib/config.c:872-880`) and survives power cycles — so once you
set it, the next failure gets recorded whether or not the laptop is attached at the time.
The failure is intermittent; arming this now is what makes Part 4 possible.

Turn it off later with `SET LOG BT OFF` if the log noise bothers you.

---

## 3. Three deterministic tests — do these today

These don't need a failure. They confirm whether your firmware behaves the way the code
reads, which is the missing link in every diagnosis so far.

### Test A — B12: does the header lie? (30 seconds, no laptop needed)

1. Get the phone connected to BlueBus normally.
2. Turn **Bluetooth off** on the iPhone.
3. Look at the BlueBus header on the nav screen.

- Still shows **"Ben's iPhone"** → **B12 confirmed.** The header never checks connection
  state (`ui/bmbt.c:729-734`), so it names paired-device 0 regardless. This is why "BlueBus
  said it was connected" was misleading — **stop treating that display as a signal.**
- Shows **"No Device"** → B12 does not reproduce; tell me, the reading is wrong somewhere.

### Test B — B10: is "select a device" a no-op?

With the phone still disconnected (BT off on the phone):

1. BMBT → **Devices**.
2. Tap your phone in the list.

- **Nothing happens at all** (no connection attempt in the log, no state change) → **B10
  confirmed** (`ui/bmbt.c:3541` guard vs `deviceIndex` reset to 0). The obvious in-car
  workaround is dead for you, which is worth knowing.
- It attempts to connect → B10 doesn't apply to your setup.

### Test C — B8: does BlueBus ever reach out on its own?

This one wants the laptop attached with `SET LOG BT ON` already set.

1. Get connected.
2. Turn **Bluetooth off on the iPhone** and leave it off for **2 full minutes**.
3. Watch the log.

The phone is off, so **anything in the log is BlueBus-initiated** — no iOS auto-reconnect to
confuse it.

- **No link-back attempts at all** in those 2 minutes → **B8 confirmed.** BlueBus stood down
  permanently after your last pairing and is relying entirely on the phone to reconnect.
- Repeated connection attempts → B8 isn't firing on this build.

Label the steps as you go: type `mark bt off` / `mark waiting` and press Enter. Unknown text
echoes into the log with a timestamp (the device replies "Command not found" — expected).

---

## 4. When it next fails — the one that settles B11

Leave the logging armed and drive normally. When the failure happens, **before power-cycling
anything**, plug the laptop in and start `car_capture.py`.

Then in the capture window:

```
VERSION
GET ERR
```

and search the log:

```bash
grep -a "BT: Power Off" ~/bluebus-capture-*.log
grep -a -E "BT: (Power Off|Standby On|Device Disconnected|Device Connected)" ~/bluebus-capture-*.log
```

### The decision

| What the log shows | Verdict |
|---|---|
| `BT: Power Off` and **no boot lines after it** | **B11 confirmed.** The module powered off and nothing turns it back on (watchdog deleted at `handler_bt.c:895`, no boot event from `bt_bm83.c:873-877`). Fix = restore the watchdog. |
| No `BT: Power Off` anywhere, module unresponsive | **Silent wedge** — the module locked up while still reporting powered-on. Different fix; a restored watchdog wouldn't help. |
| `BT: Device Disconnected` present, then no link-back attempts | **B8** is what's costing you the reconnect. |
| Non-zero `BM83 Command NAKs` with a recent MMI action | Module was alive and refusing — points at a fifth thing none of B8-B12 covers. |

Also note, in plain words: could the phone see BlueBus in its Bluetooth list at all? "Not
discoverable even in pairing mode" is the single strongest B11 indicator, and only you can
observe it.

---

## Recovery, any time

Cut power to the BlueBus (fuse / disconnect) for a few seconds and re-power. That resets the
**PIC**, which is the only thing that re-initializes the BM83. Ignition cycles, menu actions,
and phone-side changes do not.

The `GET ERR` counters survive this — capture them first if you can, but don't sit in a cold
car to preserve evidence that's already in EEPROM.
