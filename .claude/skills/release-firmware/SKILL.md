---
name: release-firmware
description: Use when cutting a new BlueBus firmware release — bumps the version (keeping a personal-fork tag so the build is distinguishable from upstream), adds an EEPROM migration if needed, builds the HEX, then hands off to the flash-firmware skill to deploy. Trigger phrases: "cut a release", "new firmware version", "bump the version and build".
---

# Release BlueBus firmware (personal fork)

Encodes `docs/RELEASING.md` plus the **personal-fork versioning** scheme. This skill *prepares a
build*; the `flash-firmware` skill *deploys* it. The two are deliberately separate:

```
release-firmware  ──(produces firmware.hex)──▶  flash-firmware  ──▶  device
   bump version + migrate + build                 venv + bootloader window + verify
```

Run `release-firmware` when you cut a version; run `flash-firmware` any time you write a
build to a unit (including re-flashing the same HEX to another car).

## Versioning scheme — why there's a fork tag

Upstream BlueBus keeps releasing into the `1.4.x` space, so a fork build of `1.4.34` would
otherwise be indistinguishable from the upstream `1.4.34`. The scheme:

- **`MAJOR.MINOR.PATCH`** (`firmware/application/mappings.h:116-118`) tracks the **upstream
  base** you forked from. Only change these when you rebase onto a newer upstream release.
- **`FIRMWARE_FORK_TAG`** (`firmware/application/lib/config.h`, e.g. `"-bl1"`) marks it as
  *your* build. Bump the trailing number for each fork release on the same base
  (`-bl1` → `-bl2` …). When you rebase onto a new upstream version, set MAJOR.MINOR.PATCH
  to that version and reset the tag to `-bl1`.

The displayed string is built in `ConfigGetFirmwareVersionString()` as `"%d.%d.%d%s"` →
e.g. **`1.4.34-bl2`**. It shows in the CLI `VERSION` command, the BMBT nav About menu, and
the single-line About menu.

> **Buffer invariant:** every version-string buffer uses
> `CONFIG_FIRMWARE_VERSION_STRING_SIZE` (config.h). If you ever lengthen the tag, bump that
> one constant — do **not** hardcode a new size in any single caller, or the `snprintf`
> size and the buffers drift apart (that drift previously caused a real overflow; see
> docs/BUGS.md). The BMBT menu field is `BMBT_MENU_STRING_MAX_SIZE` (16) and renders `"FW: %s"`,
> so keep `len("FW: ") + version` ≤ 16 (a 4-char tag like `-bl1` leaves room for `1.4.34`).

## One-time setup (already done — verify it's present)

- `config.h`: `#define FIRMWARE_FORK_TAG "-bl1"` and
  `#define CONFIG_FIRMWARE_VERSION_STRING_SIZE 16`.
- `config.c`: `ConfigGetFirmwareVersionString()` uses both (format `"%d.%d.%d%s"`).
- All version buffers declared `char version[CONFIG_FIRMWARE_VERSION_STRING_SIZE]`
  (cli.c ×3, bmbt.c, menu_singleline.c).

If any of those are missing, restore them before releasing.

## Release steps

1. **Pick the version.**
   - Same upstream base, new fork build → bump `FIRMWARE_FORK_TAG` only (`-bl1`→`-bl2`).
   - Rebased onto new upstream → set `FIRMWARE_VERSION_MAJOR/MINOR/PATCH` in
     `mappings.h:116-118` to the upstream version, reset tag to `-bl1`.

2. **Migration (only if the EEPROM config layout changed).** Add a block in
   `firmware/application/upgrade.c` following the existing 1.4.0 / 1.4.7 pattern;
   `UpgradeVersionCompare()` compares stored vs. running version.

3. **Build.**
   ```bash
   make -C firmware/application
   ```
   Produces the Intel HEX in the build output dir. (Needs XC16 / MPLAB X.)

4. **Deploy + verify** → switch to the **flash-firmware** skill with the HEX path. After
   flashing, `--getfw` should report your fork string, e.g. `1.4.34-bl2`.

5. **Record it.** Note the release in your fork's changelog/commit
   (`[IMP] firmware: …`), keeping the fork tag in the version you cite.

## Notes

- Keep firmware changes you can't compile here (no XC16 on the dev box) in their own commit,
  labelled unverified until built in MPLAB X.
- The fork tag may be truncated in the single-line About display when the serial number is
  long (`aboutText` is a bounded 36-char `snprintf`) — cosmetic only; the CLI `VERSION`
  command shows the full string.
