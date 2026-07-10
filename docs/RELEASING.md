# Creating and Uploading a BlueBus Release

## 1. Bump the Version

Edit `firmware/application/mappings.h` lines 116–118:

```c
#define FIRMWARE_VERSION_MAJOR 1
#define FIRMWARE_VERSION_MINOR 4
#define FIRMWARE_VERSION_PATCH 34   // increment this for patch releases
```

## 2. Add Migration Logic (if needed)

If EEPROM config layout changes, add a migration block in `firmware/application/upgrade.c`. The function `UpgradeVersionCompare()` compares stored major/minor/patch against the running firmware version. Follow the existing pattern (e.g. the 1.4.0 and 1.4.7 blocks) to add a block for the new version.

## 3. Build the Firmware

Open the project in MPLAB X and build the `application` configuration, or run:

```bash
make -C firmware/application
```

This produces a `.hex` Intel HEX file in the build output directory.

## 4. Upload to the Device

The upload uses the Python utility tools over USB via the FT231XS USB-to-UART interface. The bootloader runs at **115200 baud, odd parity**.

### Install dependencies (once)

```bash
pip install -r utility/requirements.txt
```

Packages: `pyserial`, `intelhex`, `tk_tools`

### Console upload (recommended for scripting)

```bash
python3 utility/console_firmware_tool.py --firmware path/to/firmware.hex
```

The port is auto-detected (`/dev/ttyUSB*` on Linux, `/dev/tty.usbserial*` on macOS, COMx on Windows). To specify explicitly:

```bash
python3 utility/console_firmware_tool.py --port /dev/ttyUSB0 --firmware firmware.hex
```

### GUI upload

```bash
python3 utility/gui_firmware_tool.py
```

### Other utility commands

```bash
# Check current firmware version
python3 utility/console_firmware_tool.py --getfw

# Check build date
python3 utility/console_firmware_tool.py --getbuild

# Start the application without flashing
python3 utility/console_firmware_tool.py --start
```

## 5. What Happens During Upload

1. The hex file is parsed by `intelhex`
2. Bootloader erases flash (`ProtocolFlashErase` → `FlashErasePage`)
3. Firmware is streamed in chunks (`ProtocolFlashWrite` → `FlashWriteDWORDAddress`)
4. Build date is written automatically from the current date
5. Application boots (`PROTOCOL_CMD_START_APP_REQUEST`)

If the tool times out with "Is the device in bootloader mode?", the device was not in bootloader mode when the connection was made — power-cycle and retry.

## 6. Update the Changelog

Add an entry to `docs/CHANGELOG.md` under the version + `FIRMWARE_FORK_TAG` you just flashed
(fork builds bump `FIRMWARE_FORK_TAG` in `lib/config.h` even without an upstream version bump —
see `CLAUDE.md`). This is the only record of what a given `VERSION` string actually contains.
