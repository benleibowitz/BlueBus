# B5 Labelled Capture — CarPlay ↔ BlueBus toggle (offline, no Claude/wifi needed)

Goal: record the video-source frames while **labelling** what's actually on screen, so we can
prove which `4F` monitor-control pattern means "switched to CarPlay" vs "switched back to
BlueBus." That decides the fix for B5 (menu clicks dead after toggling out of CarPlay).

Background (why we're doing this): you drive CarPlay with the physical knob, so knob-clicks
look identical to BlueBus-menu clicks on the bus. The only safe fix keys on the GT's video
signal — but we must confirm which signal is which by labelling the capture. See `BUGS.md` B5.

**The labelling trick:** in the capture window, *type a short marker and press Enter* right
before each action. It echoes into the log with a timestamp (the device will reply "Command
not found" — that's fine and expected; we only want the timestamped text).

---

## 1. Connect + start capture

```bash
cd ~/dev/BlueBus
sudo chmod a+rw /dev/ttyUSB0        # your password; resets on unplug
.venv/bin/python utility/car_capture.py
```

Logs to `~/bluebus-capture-<timestamp>.log`. Exit any time with **Ctrl-]**.

The terminal now **hides the chatty `DEBUG` log lines** so you can read what you're typing —
you'll still see your input, the `OK` replies, and `GET ERR` output. The **full** stream
(including all the DEBUG frames) is still saved to the logfile. (Add `--verbose` if you ever
want the firehose back on screen.)

## 2. Turn on logging (type each, press Enter)

```
SET LOG UI ON
SET LOG IBUS ON
```

Expect `OK` after each.

---

## 3. The toggle sequence — go slowly, one step at a time

Do these in order. **Type the `mark …` line and press Enter, then do the physical action.**
Leave ~2–3 seconds between steps so the frames are easy to separate in the log.

### Round 1
1. Make sure **CarPlay is ON / on screen**. Type: `mark cp on 1`  ⏎
2. **Turn the knob** a few clicks, then **click** once (navigate CarPlay as normal).
3. Type: `mark tel to bluebus 1`  ⏎  → **press the telephone button** to switch to BlueBus.
4. Confirm the **BlueBus menu (Dashboard/Devices/Settings) is on screen**. Type: `mark bb shown 1`  ⏎
5. **Click Dashboard** (it will probably do nothing — that's the bug we're catching).
6. Type: `get err`  ⏎   (records the reset reason while frozen — should be `External (MCLR)`)

### Round 2
7. Type: `mark tel to carplay 2`  ⏎  → **press telephone** to go back to CarPlay.
8. Confirm **CarPlay is on screen**. Type: `mark cp on 2`  ⏎
9. **Turn the knob** a few clicks + **click** once.
10. Type: `mark tel to bluebus 2`  ⏎  → **press telephone** to show BlueBus.
11. Type: `mark bb shown 2`  ⏎  → **click Dashboard** (expect dead).

### Round 3 (one more, to be sure)
12. Type: `mark tel to carplay 3`  ⏎  → **press telephone** → CarPlay on screen.
13. **Turn the knob** + click once.
14. Type: `mark tel to bluebus 3`  ⏎  → **press telephone** → BlueBus menu.
15. Type: `mark bb shown 3`  ⏎  → **click Dashboard**.

### Recover
16. If BlueBus is still frozen, cycle the source as usual (Mode → Tape → FM → BlueBus) and
    confirm clicks work again. (Optional — just so you're not left stuck.)

---

## 4. Finish

- Exit capture with **Ctrl-]**. Note the saved logfile path it prints.
- (Optional) quiet the console back down:
  ```
  SET LOG UI OFF
  SET LOG IBUS OFF
  ```

Back on wifi: hand me `~/bluebus-capture-*.log` (the newest one) and say "B5 labelled capture."
I'll line up each `mark …` timestamp against the `4F` / telephone-button frames and confirm
which pattern means "to CarPlay" vs "to BlueBus" — then write the fix against that signal.

---

## What I'm looking for in the result (FYI, no action needed)

- After each **`mark tel to bluebus …`**: does the **GT (`3B`)** send a `4F 12`, or only the
  **VM (`0xED`)**? Hypothesis: GT stays quiet when returning to BlueBus.
- After each **`mark tel to carplay …`**: does the **GT** announce `4F 12`? Hypothesis: yes.
- During **`mark cp on …`** knob use: confirm the knob emits `3B .. 68 31 61` menu-selects
  even in CarPlay (expected — that's why we can't fix on clicks).
- At each **`mark bb shown …`** dead click: confirm no BlueBus reaction, `displayMode` stuck.
