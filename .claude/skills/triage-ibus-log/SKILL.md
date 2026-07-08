---
name: triage-ibus-log
description: Use to triage a BlueBus debug-UART capture (from "SET LOG IBUS ON") — scans for the frame-loss smoking-gun errors and correlates them with reported next/prev or CDC dropout symptoms. Trigger phrases: "triage this log", "what's wrong in this IBUS capture", "analyze the debug log".
---

# Triage an I-Bus debug capture

The firmware already logs the smoking guns for the frame-loss reliability cluster. This
skill turns a raw `SET LOG IBUS ON` capture into a ranked diagnosis. See `docs/BUGS.md` Tier A
for what each error implies.

## Input

A text capture from the debug UART (paste, or a file path). Enable logging on the device
first with `SET LOG IBUS ON`.

## 1. Count the smoking-gun markers

Scan for these and report counts + first/last timestamps:

| Marker | Meaning | docs/BUGS.md |
|--------|---------|---------|
| `TX Buffer Overflow` | TX ring (24 slots) full → frame dropped | A2 |
| `ERR_RTX` | retransmit abandoned after 3 tries | A3 |
| `ERR_COL` | bus collision | A4 / Tier A |
| `ERR_TMO` | loopback / ack timeout | Tier A |
| `OERR` (UART) | RX overflow → bytes lost | A6 |

```bash
# quick pass over a capture file
grep -nE 'TX Buffer Overflow|ERR_RTX|ERR_COL|ERR_TMO|OERR' "$LOG" | sort | uniq -c
```

## 2. Correlate with symptoms

- **next/prev intermittently dead** (A1): look for `ERR_RTX` / `TX Buffer Overflow` bursts
  near the time the user pressed the wheel. A dropped `CDC CHANGE_TRACK` or a missed CDC
  keep-alive (head unit thinks the changer vanished) is the signature.
- **CDC dropout**: clusters of `ERR_TMO` / `OERR` indicate the RX side is losing the poll
  frames, so the unit stops answering and falls off the bus.
- **bursts under load**: many markers in a short span ⇒ bus contention saturating the
  24-slot TX ring — the leading suspect per Tier A.

## 3. Output

- **Summary line:** total of each marker.
- **Timeline:** the worst burst (timestamp window + counts).
- **Most likely root cause:** mapped to a docs/BUGS.md ID with the evidence lines quoted.
- **Next step:** e.g. "capture again with the wheel press timestamped" or "this confirms
  A2 — the ring is overflowing; see docs/IMPROVEMENTS.md for the larger fix."

Be specific and cite the captured lines. If none of the markers appear, say so — the loss
may be upstream (head unit) or a non-frame-loss bug (e.g. the B3 cold-start mode gate).
