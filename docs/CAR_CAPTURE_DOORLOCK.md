# Door-Lock Capture — comfort-unlock on ignition-off misbehaves (E38 / 2001 740i, offline)

Goal: from the **trunk** (laptop wired to the BlueBus, engine off), (1) read your car's **GM
variant** — which decides the fix — and (2) show that the adapter's cached lock flag drifts out
of sync with the real locks, which is what makes the comfort-unlock either do nothing or lock an
already-unlocked car.

**You are at the trunk, not the driver's seat.** This whole runbook is written for that: Phase 1
+ 2 are solo and don't need the ignition key at all — the key fob reaches the car from where you
stand, and `REBOOT` is typed at the laptop. The full ignition-off reproduction (Phase 3) does
need the key, so it's **optional** and written to be done blind/narrated (you don't have to watch
the screen while turning the key — the log is timestamped and flushed per line).

**Leading theory** (from the code): on your E38, ignition-off fires
`IBusCommandGMDoorCenterLockButton` — a **toggle** (locks if unlocked, unlocks if locked), gated
only on the adapter's cached `doorsLocked` flag (`handler_ibus.c:892-909`). That flag only
updates when a GM door-status frame arrives (`handler_ibus.c:748-755`). If it drifts **stale-high**
(car actually unlocked) the toggle **locks** you; if **stale-low** or the command frame drops,
**nothing** happens. Phase 2 shows the flag drifting; Phase 1 tells us which fix is legal.

The labelling trick: type a short `mark …` line + Enter before each action; it echoes into the log
with a timestamp (the device replies "Command not found" — expected).

Terminal note: `car_capture.py` hides the DEBUG flood so your typing stays readable; the full
stream still goes to the logfile.

---

## 1. Connect + enable logging + read the variant  ← the part I actually need

```bash
cd ~/dev/BlueBus
sudo chmod a+rw /dev/ttyUSB0          # if needed (resets on replug)
.venv/bin/python utility/car_capture.py
```
Type each + Enter:
```
SET LOG IBUS ON
SET LOG SYS ON
```
Now surface the GM's identity. Standing at the trunk:
1. `mark reboot for variant`  ⏎
2. Type `REBOOT`  ⏎  (soft-resets the adapter; the USB port stays connected, logging keeps
   going — these settings persist in EEPROM).
3. Press **lock** then **unlock** on the fob once (this wakes the GM so it answers the adapter's
   boot-time identity query).

Watch for a line like `GM: ZKE3_GM5` (or `GM: ZKE3_GM1`) and/or `IBus: GM DI: 25`. That's the
variant:
- **`GM: ZKE3_GM5`** (or DI `25`) → the explicit-unlock fix is available ✅ (my expected case)
- **`GM: ZKE3_GM1`** (or DI `20`–`22`) → no discrete unlock job exists; different fix needed ⚠️

If no `GM:` line appears within ~15 s, press the fob lock/unlock again (bus may have re-slept),
or fall back to reading it from Phase 3's ignition-off frame.

## 2. Flag-tracking test — does the cached lock state follow reality?  (solo, at the trunk)

Still logging. Stand at the trunk, point the fob at the car, and do this slowly, one at a time,
marking each so I can line it up:
1. `mark fob LOCK 1`   ⏎ → press **lock**.   Expect a `Handler: Central Locks locked` line.
2. `mark fob UNLOCK 1` ⏎ → press **unlock**. Expect `Handler: Central Locks unlocked`.
3. `mark fob LOCK 2`   ⏎ → **lock**.
4. `mark fob UNLOCK 2` ⏎ → **unlock**.
5. `mark fob LOCK 3`   ⏎ → **lock**.
6. `mark fob UNLOCK 3` ⏎ → **unlock**.

The tell: if any fob press does **not** produce a matching `Central Locks …` line, the adapter
missed that GM frame — that's exactly how the flag goes stale and the comfort-unlock later fires
the wrong way. Six presses gives me enough to see whether tracking is reliable or lossy.

## 3. (OPTIONAL) Live ignition-off reproduction — needs the key

Only if convenient — Phases 1–2 already give me the variant and the mechanism. You do **not** need
to watch the screen during the key turn; the log records it. Just narrate the physical result
afterward.

> ⚠️ **Safety:** this can make the car lock itself. Keep the fob **on you** (or a window down) so
> you can't get locked out. Driveway, not curbside.

**3a — "does nothing" case:** lock the car with the fob (confirm locked). Then:
`mark B ign-off`  ⏎ → walk over, cycle the ignition **ON (~2 s) then OFF**, come back.
Note the result: `mark B RESULT unlocked` or `mark B RESULT stayed locked`.

**3b — "locks an unlocked car" case:** lock with the fob, then **unlock** with the fob (car now
physically unlocked). Then: `mark A ign-off`  ⏎ → cycle ignition **ON then OFF**, come back.
Note the result: `mark A RESULT locked itself` or `mark A RESULT stayed unlocked`.

Repeat whichever you try **2–3 times** — it's intermittent.

## 4. Finish

- Exit with **Ctrl-]**; note the saved `~/bluebus-capture-*.log` path.
- (Optional) quiet the console: `SET LOG IBUS OFF`, `SET LOG SYS OFF`.

Back on wifi: hand me the newest `~/bluebus-capture-*.log` and say **"door-lock capture."**

---

## What I'll look for (FYI)

- **Variant** (Phase 1): `GM: ZKE3_GM5` / `IBus: GM DI: 25` → GM5, fix = swap the toggle for the
  explicit idempotent `UNLOCK_HIGH` job (`0x42`), which can never lock. `GM1` → different route.
- **Flag tracking** (Phase 2): whether every fob press yields a `Handler: Central Locks …` line,
  or some are missing (stale-flag mechanism).
- **If you do Phase 3:** the last `Central Locks locked/unlocked` before each `ign-off` mark =
  what `doorsLocked` was, plus our TX to the GM. The ignition-off toggle is a DIA job request with
  job byte **`0x14`** (GM5) or **`0x0B`** (GM1) — so that frame *also* reads out the variant, and
  whether we sent anything at all vs. it being dropped (Tier-A frame loss).
