# Player X firmware

Firmware and a desktop configurator for the **Pimoroni Player X** USB arcade controller board.
Remap every button, pick between four USB controller modes, and light each button in its own colour,
on Windows, Linux, macOS and Raspberry Pi.

<p align="center">
  <img src="docs/images/player_x_photo.jpg" alt="A finished Player X arcade stick with its buttons lit" width="49%">
  <img src="docs/images/player_x_render.jpg" alt="Rendered Player X arcade stick: black case, purple carbon panel, red ball top" width="49%">
</p>
<p align="center"><sub>The real thing (left) and the 3D model (right): Sanwa-style stick, 12 clear 30 mm buttons, purple carbon-look panel.</sub></p>

**[Download everything (PlayerX_release.zip)](https://github.com/SilentZen/PlayerX/raw/main/PlayerX_release.zip)**: firmware, tools and manuals in one file.

## What's here

| File | What it is |
| --- | --- |
| `PlayerX_release.zip` | All of the files below in one download |
| `firmware/playerx.bin` | The firmware (v1.1) |
| `docs/Player_X_user_manual.pdf` | User manual |
| `docs/remap_quick_reference.pdf` | Command-line remapping reference |
| `tools/playerx_config.py` | Configurator (GUI) |
| `tools/remap.py` | One-line remapping from a terminal |
| `tools/serial_term.py` | Serial console to the board |
| `tools/playerx.py` | Python module the tools use; import it in your own scripts |

## What's new in v1.1

- **Nintendo Switch fixed**: the original Switch now accepts the stick in Switch mode.
- **Own LEDs for Xbox and Switch modes**, set up from the configurator's new **LEDs for** choice.
- **Xbox and Switch colour profiles**: A green, B red, X blue, Y yellow, following each console's letters.
- **Gentler start-up**: the mode flash runs at about 10% brightness. In Xbox and Switch modes only
  B1-B4 light, red until the console connects, then green.

## Features

- **Four USB modes**, chosen by holding a button while plugging in: PlayerX (keyboard + joystick, fully remappable), Gamepad, Xbox 360 (XInput) and Nintendo Switch.
- **Remap all 16 inputs** (stick + 12 buttons) to keys, gamepad buttons, volume or Alt layers, stored on the board.
- **Lit buttons** in *Plasma buttons* (groups of 4 LEDs): idle and pressed colours per button, eight colour profiles, a setup wizard, 1 to 32 Plasma buttons, and separate LEDs for Xbox and Switch modes.
- **PC lighting effects** from Pimoroni Plasma scripts or LEDSpicer.
- **Fight-stick options**: SOCD handling, instant debounce, NKRO keyboard.
- **Safe updates**: Book Mode enters the bootloader without touching the firmware.

## Quick start

1. Flash `firmware/playerx.bin` (see [Installing the firmware](#installing-the-firmware)).
2. Install the tools' one dependency and start the configurator:

   ```bash
   python3 -m pip install pyserial
   python3 tools/playerx_config.py        # Windows: python tools\playerx_config.py
   ```

   On Linux also install Tkinter (`sudo apt install python3-tk`) and add yourself to the
   `dialout` group (`sudo usermod -aG dialout $USER`, then log in again).
3. Pick the Player X under **Port**, press **Connect**, and start remapping.

## Choosing a mode

Hold a button while plugging in the USB cable; the buttons flash to confirm.

| Hold while plugging in | Mode | Flashes | Use it for |
| --- | --- | --- | --- |
| Nothing, or B1 | PlayerX | pink x2 | PC, Mac, Pi, emulators; fully remappable |
| B2 | Gamepad | blue x3 | Games that want a plain USB gamepad |
| B3 | Xbox | green x4 (B1-B4) | Windows games that only support Xbox pads |
| B4 | Switch | red x5 (B1-B4) | Nintendo Switch |
| B1 to B8 together | Book Mode (firmware update) | 1UP blue | Installing new firmware |

In Xbox and Switch modes B1-B4 then stay red until the console or PC connects, turn green for a
second, and your own colours come on. The default mode (nothing held) can be changed in the configurator. Buttons are named as printed
on the board: **B1-B8**, **ENT**, **ESC**, **1UP**, **COIN**.

## Configurator

![Configurator, Bindings tab](docs/images/configurator_bindings.png)

- **Bindings tab**: pick a key, gamepad button or action for each input, with optional Alt1 / Alt2 layers. **Apply to board** to try, **Save to flash** to keep. **Default Gamepad** / **Default Keyboard** load presets.
- **LEDs tab**: Plasma buttons, colours, profiles, the LED setup wizard and PC effects.
- **Right-hand panel**: USB mode, SOCD, debounce (Standard / Instant / Off) and keyboard type (NKRO or 6-key).
- **Log / console**: **Pop out console** opens a terminal to the board (type `help`).

## Button lighting

![Configurator, LEDs tab](docs/images/configurator_leds.png)

1. Set **Plasma buttons** to how many your build has (default 12) and press **Set**.
2. Run the **LED setup wizard** once: it lights one Plasma button at a time and you press the button it's under.
3. Pick a **colour profile**, or click any swatch to change a colour, then **Save to flash**.

**Xbox and Switch modes can have their own LEDs.** Set **LEDs for** to *Xbox mode* or *Switch mode*,
change the colours (profiles **7 Xbox** and **8 Switch** match each console's button letters), then
**Save to flash**. **Use main LEDs** puts a mode back to the shared colours. Until you change it, a mode
uses the main LEDs.

Builds with lit buttons instead of a stick can light UP, DOWN, LEFT and RIGHT too.
*PC LED effects* sets how Plasma / LEDSpicer effects mix in: Mixed, Full or Off.

![Six of the built-in colour profiles](docs/images/colour_profiles.jpg)

## Remapping from the command line

For quick changes or per-game scripts, `tools/remap.py` remaps in one command (PlayerX mode).
Full details are in `docs/remap_quick_reference.pdf`.

```bash
python3 tools/remap.py                          # show bindings
python3 tools/remap.py B1=z B2=x ENT=enter      # bind and save
python3 tools/remap.py ESC=alt1 B1=a/f1         # hold ESC: B1 sends F1
python3 tools/remap.py --preset gamepad         # load a preset
python3 tools/remap.py --nosave B5=space        # try without saving
python3 tools/remap.py --keys                   # list action names
```

## Installing the firmware

> **First install:** a board still running its original Pimoroni firmware has no Book Mode.
> Hold the small **X** button on the board while plugging in the USB cable to enter the bootloader,
> then flash as in step 2. Every update after that can use Book Mode.

1. Enter update (DFU) mode: **Book Mode** (hold B1-B8 while plugging in; laying a book across
   them makes it easy) or **Enter DFU** in the configurator. The board shows up as *STM32 BOOTLOADER*
   (USB `0483:df11`).
2. Flash `firmware/playerx.bin` with [dfu-util](https://dfu-util.sourceforge.net/):

   ```bash
   dfu-util -d 0483:df11 -a 0 -s 0x08000000:leave -D firmware/playerx.bin
   ```

   On Windows, dfu-util needs the WinUSB driver for *STM32 BOOTLOADER* (install it once with Zadig).
   On Linux, run it with `sudo` or add a udev rule for `0483:df11`.
3. Unplug and replug. Settings are kept (settings from older versions are converted automatically).

If the board won't start at all, hold the small **X** button while plugging in to reach the bootloader.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| Configurator can't find the board | Replug in PlayerX or Gamepad mode (hold B1), then **Refresh** |
| Button changes do nothing | Bindings only act in PlayerX mode; **Apply**, then **Save to flash** |
| Lights on the wrong buttons | Run the LED setup wizard again |
| Keys drop when many are held | Set keyboard keys to *All at once (NKRO)* |
| Keyboard not working in a BIOS / KVM | Set keyboard keys to *6 at a time* |
| Two boards on one PC mix up buttons | Use Gamepad mode or the gamepad preset on both |

The user manual (`docs/Player_X_user_manual.pdf`) covers all of this in more detail.

## Credits

The firmware is built on [TinyUSB](https://github.com/hathach/tinyusb); see `THIRD_PARTY_NOTICES.txt`.
