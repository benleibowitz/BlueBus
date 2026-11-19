# Calling setup + open mic issue — handoff (2026-11-15)

## Settled: the right calling settings for this car

The car has the **BlueBus telephone adapter** fitted and the **SES module removed**
(https://www.bluebus.dev/telephone-adapters). Settings → Calling must be:

- **Handsfree: On.** This also gates the BMBT phone LED: every red/green LED write
  checks `ConfigGetTelephonyFeaturesActive()` (HFP `0x36` or self-play `0x63`,
  `lib/config.c:461`). Handsfree Off = dark LED.
- **Mode: TCU.** During a call this cuts S/PDIF (`SPDIF_RST = 0`) and plays the call
  through the board amp into the adapter (`handler/handler_bt.c:272+`, timer at `:975`).
  Music still goes over S/PDIF to the DSP.
  - Default / Analog → silent calls (audio routed to S/PDIF or DSP radio input, not the
    adapter). Analog also flips the DSP to radio input mid-call (`handler_bt.c:322-328`).
  - Menu order: Default → TCU → No Mute → Analog → Default.

Confirmed in car 2026-11-15: TCU + Handsfree On gives call audio **and** the LED.

## Car history that matters for the mic (2026-11-16)

- **Carphonics CarPlay** was fitted first, in the TV-tuner module slot in the trunk. It came
  with a Carphonics **"modified OEM microphone"**: the E38 3-pin OEM mic, re-cabled. That mic
  is almost certainly the **3.5mm male jack now plugged into the BlueBus** (J4).
  Carphonics' own Bluetooth was junk, so BlueBus was added for calls/BT audio.
- **v2 board mic wiring** (`hardware/v2/BlueBus.sch`): J4 tip (3.5mm) → `BT_MIC_L` → BM83
  `MICP1`, biased from BM83 `MICBIAS` via R26/R27 (1k+1k). J3 pin 3 (`TEL_MIC_L_OUT`, TEL
  harness/adapter, 10k pull-up to 12V = OEM-mic supply) joins the same node through C40
  (47µF). **Both mic paths are wired together, with no jack switch**; two mics on it load each other.
- **Two call paths exist.** With the phone **plugged into CarPlay**, iOS sends calls through
  CarPlay (its mic input, now empty because the mic moved to BlueBus), not BlueBus HFP. That
  alone would explain "no mic when the phone is plugged in". Phone on Bluetooth only → call
  goes through BlueBus → mic on J4.

- **What the Carphonics install video says** (E38 / DSP case): the kit's mic lead is a
  **3.5mm (green) plug** meant for the mic input of their CD-changer emulator or Bluetooth
  dongle. On cars with the old telephone prep, the other end **plugs into the white 3-pin mic
  connector in the trunk**, so the factory cabin mic is used. In the "Bluetooth dongle"
  setups, Carphonics **disables the CarPlay module's phone audio**, so calls go over the
  phone's Bluetooth device instead. The video explicitly names BlueBus as such a
  device. So the 3.5mm plug now in J4 is probably the factory cabin mic, through Carphonics'
  adapter lead, and in the intended setup calls should go through BlueBus even with CarPlay plugged in.
- **E38-specific Carphonics video (2026-11-16):** the white 3-pin mic connector sits **next to
  the amp at the back of the trunk**; the install *unplugs it from the factory side* and plugs
  it into the Carphonics lead. If the installer followed that, the cabin mic reaches J4 only,
  and the TCU-harness mic wire to J3-3 is an open stub, which is harmless. So a double connection is
  **unlikely**; the question below only matters if solo tests still fail.
- **Open question (now low priority): is the cabin mic connected twice?** Check in the trunk whether the white 3-pin mic
  connector goes to the Carphonics lead (3.5mm → J4) **or** is still in the TCU harness
  that the BlueBus TEL adapter connects to J3 pin 3. If the same mic reaches both J3-3
  (12V/10k supply) and J4 (BM83 MICBIAS), the two supplies and loads fight. Wire it to one
  path only, preferably J4.
  **No-disassembly check:** voicemail test with the 3.5mm plug **in** vs **out** of J4
  (same Mic Gain each time). Out = silent → mic is on J4 only, so no double connection. Out =
  works → mic reaches J3-3 through the adapter; if it's also louder out than in, it was doubled
  (or the J4 lead was a dead load), so leave it out. With a multimeter: DC volts on
  the *unplugged* 3.5mm plug, tip to sleeve, ignition on. A few volts means the J3-side
  12V/10k supply is reaching that lead, i.e. the mic is on both paths.

- **Siri test, 2026-11-16:** Siri understood commands but gave **no spoken response** in the
  car. Siri over HFP opens SCO, and BlueBus treats SCO as a call
  (`HandlerGetIBusTELStatus()`, `handler_common.c:49`), i.e. the same TCU path where call audio
  *is* audible. So a silent Siri means it was **not** going through BlueBus (CarPlay or the
  phone itself), and the test proved nothing about the J4/J3 mic. Redo with the phone **unplugged,
  in the glovebox**: Siri should then answer through the car speakers, and the
  BMBT may show "Voice Assistant" (`bt_bm83.c:1109`).

- **Note: the Carphonics unit is _wireless_ CarPlay** (Bluetooth handshake, then Wi-Fi), so
  "plugged in" below means **connected to CarPlay**. To take CarPlay out of a test, turn the
  iPhone's **Wi-Fi off in Settings** (not Control Center) or disable the car under Settings →
  General → CarPlay; Bluetooth to BlueBus stays up.
- **Confirmed:** the phone *was* connected to CarPlay during the silent-Siri test, so CarPlay
  owns Siri when plugged in, and its audio output isn't reaching the speakers. If plugged-in calls also
  lose the mic, the fix is routing, not BlueBus: pick BlueBus in the iPhone call-screen audio
  picker, or set the Carphonics module's phone-link audio off / to Bluetooth (ask Carphonics).

- **Part A result (2026-11-18, Wi-Fi off / CarPlay off):** "Hey Siri" heard only via the phone's
  own mic, with no reply over the radio, so iOS kept a *phone-started* Siri on the phone. That's inconclusive about
  the car mic. Start Siri **from the car** instead: **hold the steering-wheel voice/talk button**
  (`IBUS_MFL_BTN_EVENT_VOICE_HOLD` → `BTCommandToggleVoiceRecognition`, `handler_ibus.c:1523`)
  or hold the BMBT TEL button (`ui/bmbt.c:3248`). That makes the BM83 open VR → SCO → car mic.

- **Wheel-button Siri result (2026-11-18):** chime through the car speakers + phone icon on the
  BMBT, then **no Siri response**. So SCO opens and the **downlink/TCU path works**; the
  **uplink (mic) delivers nothing Siri can hear**. Mic Gain *does* apply here: SCO open → call
  status → `handler_bt.c:259-268` steps the gain up.
  Next: Mic Gain to max, retry, speaking loudly at the headliner mic. Still nothing → mic not
  reaching J4 or **under-powered**. An *unmodified* OEM E38 mic expects a TCU-style supply
  (BlueBus gives that on J3-3: 12V/10k), not the BM83's ~2V plug-in bias on J4. That's why
  Carphonics sells a *modified* OEM mic (£25). Ask whether the modified mic was actually fitted.

- **Confirmed 2026-11-18:** the Carphonics *modified* OEM mic **is** fitted, so it's suited to J4's
  plug-in bias and under-powering is unlikely. Remaining suspects: gain too low, or a connection
  fault (3.5mm plug not fully seated in J4, lead/white-connector fault). Max-gain test pending.

- **Max-gain result (2026-11-18): the mic works.** At +43 and at +20 dB, Siri (started from the wheel
  button) heard a *loud* voice at the cabin mic and answered through the car. At gain 0 it heard
  nothing. So the wiring is good and it's a **level problem**; the cause is not wiring or CarPlay. Remaining: pick the gain with the
  voicemail test at a *normal* voice, engine running (too much gain → road noise/echo).
  (Talking into the phone itself also worked; iOS may mix in its own mic, so ignore that data point.)

- **Wheel-button Siri, 2026-11-19:** CarPlay **off** → Siri hears the cabin mic, answers over the
  speakers and carries out requests, so **BlueBus is working end to end**. CarPlay **on** → chime
  (SCO opens), then within a second music resumes and Siri is gone. iOS gives Siri to the
  active CarPlay session, so the HFP voice link closes and BlueBus leaves call mode. CarPlay's Siri then has
  no mic (the lead is in J4) and its audio isn't routed, so it dies silently. **This is iOS/CarPlay behaviour, not
  firmware.** Open: does a *call* with CarPlay on also get pulled to CarPlay? Then ask Carphonics.

- **CarPlay-screen Siri (mic icon), 2026-11-19:** hears the user and acts (sets a nav address)
  but **no spoken reply over the radio**. So CarPlay's audio channel (Siri voice, probably nav
  prompts too) **isn't wired into the car**; only media reaches the speakers, via BlueBus A2DP.
  Unknown which mic CarPlay uses (unit-internal or the phone's); test with the phone in the glovebox.
  The fix belongs to the Carphonics side (route CarPlay audio to Bluetooth, or wire its audio out).
  **Correction (same day): nav prompts DO play with CarPlay on.** So one-way audio (media + nav
  prompts) reaches the car, presumably via A2DP to BlueBus; only **two-way voice** (Siri) is lost,
  because CarPlay keeps Siri on its own voice channel instead of HFP. Calls are two-way too, so the
  CarPlay-on call test is the deciding one.

**First test:** call over Bluetooth only (phone **not** plugged in) and compare against
plugged-in. If the mic works unplugged, the problem is CarPlay routing, not BlueBus.

## Open: outgoing microphone absent or very faint

**Solo test methods** (no second person needed):
- **Siri / voice assistant over the car.** Starting Siri while connected routes it over HFP,
  so it hears through the car mic. Dictate a note or a text to yourself: if the words come out
  right, the mic works. Quickest feedback, but Siri tolerates a faint mic better than a
  person on a call does.
- **Leave yourself a voicemail.** Call your own number (or voicemail), say the current Mic Gain
  value out loud, hang up, step the gain, repeat. Play the messages back on the phone
  afterwards to compare levels. This tests the real call path, including the
  gain applied at call start.
- **Engine running / driving** for at least one sample: road noise is the real-world test.

Try in order:

1. **Mic Gain** (Settings → Calling → Mic Gain, EEPROM `0x38`). `0` = BM83 default; each
   step adds gain up to +46 (`BTBM83MicGainTable`, `lib/bt/bt_bm83.c:18`). Applied as N
   `MIC_GAIN_UP` MMI actions at call start (`handler_bt.c:259-268`), so set it before the
   call. Test with a real person listening.
2. **Hardware.** Per the adapter page, the mic path runs through the SES connector, so the
   adapter must be fully seated. Which mic is fitted matters:
   - `84318380338` — best all-round (facelift E38/E39).
   - `84316938762` — common, picks up road noise.
   - `84318380319` — green backing plate, pre-2003.5; "does not work well for most users".
     If this is the fitted one, swapping it is the likely fix.
3. **Clarify "phone plugged in".** If the phone is on USB/CarPlay, calls may route through
   CarPlay (its own mic), not BlueBus HFP. If it means Bluetooth only, ignore.
4. **If still silent at max gain:** connect the unit, `GET BYTE 38`, and capture a test call
   with `SET LOG SYS ON` / `SET LOG BT ON` to confirm the gain-up commands go out.
