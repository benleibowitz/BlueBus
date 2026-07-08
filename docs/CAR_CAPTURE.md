# In-Car Capture Runbook (offline — no Claude/wifi needed)

Goal: record a debug-UART trace of the two intermittent bugs so they can be analysed
later. Everything here runs from your laptop with the USB cable — no network required.

Bring: laptop (with this repo checked out), the USB cable. Park somewhere you can safely
cycle the ignition and press the wheel/radio buttons.

Bugs being captured (see `BUGS.md`):
- **B3** — on startup, wheel + radio next/prev are dead until a "priming" press.
- **B5** — BlueBus menu clicks freeze; recovered by cycling source (Mode → Tape → FM → BlueBus).

---

## 1. Connect + grant port access

Plug the USB cable into the BlueBus. Then, in a terminal:

```bash
cd ~/dev/BlueBus
ls /dev/ttyUSB*                     # expect /dev/ttyUSB0
sudo chmod a+rw /dev/ttyUSB0        # your password; resets when you unplug
```

## 2. Start the capture

```bash
.venv/bin/python utility/car_capture.py
```

- It mirrors everything to your screen **and** to `~/bluebus-capture-<timestamp>.log`
  (flushed continuously, so a power-cut won't lose it).
- You can type CLI commands right in this window.
- **Exit any time with `Ctrl-]`** (Control + right-square-bracket). It prints the saved path.

## 3. Turn logging on (once — it persists in the unit)

Type these, each followed by Enter:

```
SET LOG IBUS ON
SET LOG UI ON
SET LOG SYS ON
```

You should see `OK` after each. These persist in the unit's EEPROM, so they stay on across
restarts — which is exactly what we want for the cold-start capture.

---

## 4. Capture B3 (startup dead next/prev)

The point is to record a **fresh boot** with logging already on, plus your first presses.

1. With the capture running and logging on, **turn the ignition OFF**, wait ~10 s.
2. **Turn the ignition ON** (and start as usual). You'll see the unit boot in the log.
3. As soon as you normally would, **press steering-wheel NEXT once**. Note out loud / in the
   log whether the track changed. (Type a quick marker first if you like, e.g. press Enter to
   leave a blank `#` line, or type `GET UI` so there's a labelled point in the log.)
4. Press **wheel NEXT / PREV a few more times**, then try **radio NEXT / PREV**. Note which
   worked and which didn't.

What we'll look for later: whether the first `CHANGE_TRACK` arrives before the unit goes
active, and whether `ERR_RTX` / `TX Buffer Overflow` appear around the dead presses.

---

## 5. Capture B5 (menu clicks freeze) — the key one

1. Enter the BlueBus menu and click around (Dashboard / Devices / Settings) until clicks
   **stop responding**.
2. **BEFORE cycling the source**, type in the capture window:

   ```
   GET ERR
   ```

   Read the **"Last Unexpected Reset Reason"** line it prints. Jot down what it says (or just
   leave it in the log). This is the decider:
   - Still says **External (MCLR)** and the screen did **not** reboot → it's a **state hang**.
   - Says **Watchdog Timeout** / **Brown-out** → it was a **reset**, not a hang.
3. Also note: while frozen, did the **display ever visibly reboot / flash the boot screen**?
   (Yes/No — this alone largely answers hang-vs-reset.)
4. Now recover as usual: **Mode → Tape → FM → BlueBus**, confirm clicks work again.
5. If you can, repeat once more to catch it twice.

---

## 6. Finish

- Exit the capture with **`Ctrl-]`**. Note the saved logfile path it prints.
- (Optional) turn logging back off so the console isn't chatty day-to-day:
  ```
  SET LOG IBUS OFF
  SET LOG UI OFF
  SET LOG SYS OFF
  ```
  (You can also just leave the capture running, type these, then exit.)

Back home / on wifi: hand the `~/bluebus-capture-*.log` file(s) to Claude and say which bug
each covers. That trace decides the exact failing branch before any code change.

---

## Fallback (if the Python script won't run)

Plain `screen` with logging (already installed):

```bash
screen -L -Logfile ~/bluebus-capture.log /dev/ttyUSB0 115200
# type the SET LOG / GET ERR commands the same way
# quit screen: Ctrl-A then K then y
```

Each firmware log line is already timestamped in milliseconds, so either method is fine.
