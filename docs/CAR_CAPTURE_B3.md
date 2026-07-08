# B3 Capture — next/prev + play/pause dead after switching BlueBus → CarPlay (offline)

Goal: capture the exact I-Bus + Bluetooth state when media control goes dead **after switching
the display from BlueBus to CarPlay** (easier to reproduce than a cold start — same root cause).
Leading theory: the media buttons are gated on BlueBus owning the **display**
(`videoSource == INTERNAL`), so when CarPlay takes the screen they stop working even though
BlueBus still owns the **audio** (see `BUGS.md` B3).

The labelling trick: type a short `mark …` line + Enter before each action; it echoes into the
log with a timestamp (device replies "Command not found" — that's fine and expected).

Terminal note: `car_capture.py` hides the DEBUG flood so you can read your typing; the full
stream still goes to the logfile.

---

## 1. Connect + enable logging

```bash
cd ~/dev/BlueBus
sudo chmod a+rw /dev/ttyUSB0
.venv/bin/python utility/car_capture.py
```
Then type each + Enter:
```
SET LOG IBUS ON
SET LOG BT ON
SET LOG UI ON
```

## 2. Baseline — confirm the buttons WORK in BlueBus first

With the **BlueBus** menu on screen and audio playing:
1. `mark bluebus playpause`  ⏎  → press **play/pause** (should work — pauses/resumes).
2. `mark bluebus next`  ⏎  → press **next** on the wheel (should work — track changes).

This gives me a known-good reference to compare against.

## 3. Switch to CarPlay, then exercise the (expected-dead) buttons

1. `mark switch to carplay`  ⏎  → press the **telephone button** to bring up CarPlay.
2. `mark cp playpause 1`  ⏎  → press **play/pause** (expect: nothing).
3. `mark cp next 1`  ⏎  → press **next** (expect: dead on the first tap).
4. `mark cp next 2`  ⏎  → press **next** again (does it work this time? note out loud/in log).
5. `mark cp playpause 2`  ⏎  → press **play/pause** (does it work now?).
6. `mark cp prev 1`  ⏎  → press **previous** once, then again, to double-check the pattern.

While it's dead (before step 4 wakes anything), if you can, type:
```
GET UI
```
to label the current mode in the log.

## 4. Switch back and confirm recovery

1. `mark switch to bluebus`  ⏎  → press the **telephone button** back to the BlueBus display.
2. `mark bb playpause after`  ⏎  → press **play/pause** (should work again).
3. `mark bb next after`  ⏎  → press **next** (should work again).

If you can, repeat steps 3–4 once more so the pattern is confirmed twice.

## 5. Finish

- Exit with **Ctrl-]**; note the saved `~/bluebus-capture-*.log` path.
- (Optional) quiet the console: `SET LOG IBUS OFF`, `SET LOG BT OFF`, `SET LOG UI OFF`.

Back on wifi: hand me the newest `~/bluebus-capture-*.log` and say "B3 CarPlay-switch capture."

---

## What I'll look for (FYI)

- At `switch to carplay`: does a GT `4F 12` set `videoSource` EXTERNAL, and do the media
  buttons then stop (gate at `bmbt.c:2999` / `3141`)?
- Whether the wheel next/prev still puts `RAD→CDC CHANGE_TRACK` (`68 .. 18 38 0A`) on the bus
  while in CarPlay — i.e. the input reaches us but we drop it on the `videoSource` gate.
- Whether *any* tap flips `videoSource` back to INTERNAL (and if so, does it also yank the
  display back to BlueBus — which you wouldn't want).
- BT/AVRCP state, to rule out "BlueBus isn't the audio source right now."
