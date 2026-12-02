# Manual install

Everything the [installer](../setup.sh) sets up on the Pi, step by step: the display, audio, backlight, brightness dial and buttons. You don't need this page if you ran the installer. It's for setting the Pi up by hand, or seeing what the installer changed. To build a Macintosh Mini, start with the [build guide](https://wells.ee/projects/macintosh-mini/).

Start from a fresh install of [Raspberry Pi OS Lite (64-bit)](https://www.raspberrypi.com/software/) with SSH turned on. When this page is done, [install the emulator](../emulators/).

## 1. Display, audio and backlight

Install the tools this step uses, then Waveshare's overlays for the display. [28DPI-DTBO.zip](https://files.waveshare.com/wiki/2.8inc-DPI-LCD/28DPI-DTBO.zip), from the [Waveshare wiki](https://www.waveshare.com/wiki/2.8inch_DPI_LCD), is the latest as of this writing.

```bash
sudo apt-get install -y device-tree-compiler unzip
wget https://files.waveshare.com/wiki/2.8inc-DPI-LCD/28DPI-DTBO.zip
unzip 28DPI-DTBO.zip && sudo cp 28DPI-DTBO/*.dtbo /boot/firmware/overlays/
```

Two stock overlays get in the way, so this repo replaces both:

- The stock `waveshare-28dpi-3b-4b` overlay claims GPIO 10 and 11 (I2C for touch) and GPIO 18 (backlight driver). [`waveshare-28dpi-3b-4b-notouch.dts`](./waveshare-28dpi-3b-4b-notouch.dts) strips those fragments, freeing the pins.
- The stock `audremap,pins_18_19` overlay hands the audio firmware both GPIO 18 and 19, even though only 19 is wired to the amp. That claim on 18 blocks every PWM driver from using it for the backlight:

  ```
  pinctrl-bcm2835: pin gpio18 already requested by 3f00b840.mailbox;
                   cannot claim for pwm_gpio@12
  ```

  [`audremap-pin19.dts`](./audremap-pin19.dts) maps audio to GPIO 19 alone, which leaves 18 free.

Compile and install both:

```bash
for o in waveshare-28dpi-3b-4b-notouch audremap-pin19; do
  curl -fLO https://raw.githubusercontent.com/wr/macintosh-mini/main/maclock-build/$o.dts
  dtc -I dts -O dtb -o $o.dtbo $o.dts
  sudo cp $o.dtbo /boot/firmware/overlays/
done
```

Add this to the end of `/boot/firmware/config.txt`. Keep the first and last lines: the installer looks for them, so a later update replaces this block instead of adding a second copy.

```ini
# >>> macintosh-mini >>>
# Display — custom overlay (no touch, no kernel backlight)
dtoverlay=waveshare-28dpi-3b-4b-notouch
dtoverlay=waveshare-28dpi-3b
dtoverlay=waveshare-28dpi-4b
#dtoverlay=waveshare-touch-28dpi
# rotate=90 sets the DRM panel-orientation, honored at init by the console
# and by labwc (emulator), so the first frame is already rotated
dtoverlay=vc4-kms-dpi-2inch8,rotate=90

# Audio — PWM on GPIO 19 only, which is the one physically wired
dtparam=audio=on
dtoverlay=audremap-pin19
disable_audio_dither=1

# Backlight — kernel software PWM on GPIO 18
dtoverlay=pwm-gpio,gpio=18

# Boot speed
initial_turbo=30
boot_delay=0
disable_splash=1
# <<< macintosh-mini <<<
```

Then reboot:

```bash
sudo reboot
```

Once you reboot your Pi, the display is set up, but the backlight stays off until the dial service is running (step 3).

Then turn the Pi's audio output down 4 dB. At full scale the amp on the breakout runs out of swing and the loudest notes of the startup chime crackle:

```bash
amixer -c Headphones sset PCM -- -4dB
sudo alsactl store
```

---

## 2. Buttons and brightness dial

Two helpers drive the brightness dial and the two buttons on the front:

- [`brightness_control.py`](./brightness_control.py) samples the dial every 1 ms, decodes the gray code, and sets the backlight through the kernel `pwm-gpio` driver on GPIO 18 (`/sys/class/pwm`).
- [`button_handler.py`](./button_handler.py) handles the buttons. By default the right button (SW1, GPIO 27) shuts the Pi down, and the left button (SW2, GPIO 26) restarts the emulator, quits to a prompt when pressed twice, or starts Wi-Fi setup from a phone when held for 10 seconds (the installer sets that up; see [`mac_setup.py`](./mac_setup.py)). Edit the `COMMANDS`, `DOUBLE_COMMANDS` and `HOLD_COMMANDS` dicts to change them.

Install both to `/usr/local/bin/`, with [`night_schedule.py`](./night_schedule.py), which the dial script needs for night dimming (step 3), and [`mini_board.py`](./mini_board.py), which tells both which main board the Mac has (see [Which main board](#which-main-board)). Neither helper starts without it:

```bash
curl -fL -o brightness_control.py https://raw.githubusercontent.com/wr/macintosh-mini/main/maclock-build/brightness_control.py
curl -fL -o night_schedule.py     https://raw.githubusercontent.com/wr/macintosh-mini/main/maclock-build/night_schedule.py
curl -fL -o button_handler.py     https://raw.githubusercontent.com/wr/macintosh-mini/main/maclock-build/button_handler.py
curl -fL -o mini_board.py         https://raw.githubusercontent.com/wr/macintosh-mini/main/maclock-build/mini_board.py

sudo apt-get install -y python3-lgpio
sudo install -m755 brightness_control.py /usr/local/bin/brightness_control.py
sudo install -m644 night_schedule.py     /usr/local/bin/night_schedule.py
sudo install -m755 mini_board.py         /usr/local/bin/mini_board.py
sudo install -m755 button_handler.py     /usr/local/bin/button_handler.py
```

The left button runs two small scripts. Install them too. `sheepshaver-restart.sh` restarts whichever emulator is installed; the name is historical.

```bash
sudo tee /usr/local/bin/sheepshaver-restart.sh >/dev/null <<'EOF'
#!/bin/bash
# Left button: stop the emulator, play the crash sound, relaunch.
systemctl stop getty@tty1.service
sleep 0.5
[[ -f /usr/local/bin/crash.wav ]] && aplay -q /usr/local/bin/crash.wav 2>/dev/null
systemctl start getty@tty1.service
EOF

sudo tee /usr/local/bin/macintosh-quit.sh >/dev/null <<'EOF'
#!/bin/bash
# Left button, pressed twice: quit the emulator (exit 143), so the launcher
# drops to a Pi prompt instead of relaunching.
pkill -TERM -x BasiliskII 2>/dev/null
pkill -TERM -x SheepShaver 2>/dev/null
EOF

sudo chmod 755 /usr/local/bin/sheepshaver-restart.sh /usr/local/bin/macintosh-quit.sh
```

### Which main board

The installer asks which main board the Mac has, by the revision printed on the board, and records it as a `BOARD` line in `/etc/macintosh-mini.conf`. Nothing tries to work it out from the pins.

| `BOARD=` | Where the dial and buttons are |
|---|---|
| `2026.02`, `2026.05`, `2026.09`, `2026.11`, or no line | On the Pi's own pins, as described above. Nothing extra runs. |
| `2027.01` | On the main board's input chip, read over I²C. See below. |

A Mac that was set up before the installer asked has no line, which means the Pi's own pins. To change the board later, run the installer and pick Edit settings, then Main board. By hand, change the line and restart; going to or from rev 2027.01 also means switching its two services on or off (step 3), which the installer does for you. Setting up by hand, add the line yourself. Keep it to one line: if there are several, the last one counts.

Get this right. Rev 2027.01 uses the same three pins for different things: with `BOARD` naming an older board on a rev 2027.01 Mac, turning the dial can shut the Mac down, because the old power-button pin is the input chip's interrupt line there. With `BOARD=2027.01` on an older board there is no dial and no buttons, and the log says the input chip isn't answering.

### Rev 2027.01 main board

On the rev 2027.01 main board the dial and buttons are not on the Pi's pins. They are on an input chip (a TCA9554) on the main board, next to a battery gauge (a MAX17048), and the Pi reads both over a software I²C bus on GPIO 10 (data) and GPIO 11 (clock), with the chip's interrupt line on GPIO 27.

- [`mini_board.py`](./mini_board.py) runs once at start-up, and only when `BOARD=2027.01`. It loads [`maclock-2027.dts`](./maclock-2027.dts), which sets up the bus and the kernel's driver for the input chip, checks that a real chip answers, sets up the gauge, and writes the outcome to `/run/maclock/board`.
- The two helpers above then use the input chip, and never the Pi's own pins. If no chip answered (the chip runs from the battery, so a Pi on its own USB with no battery connected is one way), there is no dial and no buttons until the next start-up; the screen still lights.
- [`mini_battery.py`](./mini_battery.py) writes the battery's charge, its voltage, and whether it is charging or full to `/run/maclock/battery`. Nothing shows it yet.

To set it up by hand:

```bash
for f in mini_battery.py maclock-2027.dts; do
  curl -fL -o "$f" "https://raw.githubusercontent.com/wr/macintosh-mini/main/maclock-build/$f"
done
sudo install -m755 mini_battery.py /usr/local/bin/
sudo apt-get install -y device-tree-compiler
dtc -q -I dts -O dtb -o maclock-2027.dtbo maclock-2027.dts
sudo install -m644 maclock-2027.dtbo /boot/firmware/overlays/
grep -v '^BOARD=' /etc/macintosh-mini.conf | sudo tee /etc/macintosh-mini.conf.new >/dev/null    # drop any line an install left
echo BOARD=2027.01 | sudo tee -a /etc/macintosh-mini.conf.new
sudo mv /etc/macintosh-mini.conf.new /etc/macintosh-mini.conf
```

Don't add the overlay to `config.txt`: `mini_board.py` loads it. If you wire a rev 2027.01 board to the Pi by hand, fit the three resistors its interposer has (2.2 kΩ from GPIO 10 and from GPIO 11 to 3.3 V, 10 kΩ from GPIO 27 to 3.3 V). The Pi's own pull-ups are left on as well, but they are much weaker and haven't been tried on this bus.

None of this has run on a rev 2027.01 board yet. None had been built when it was written, and the board's own files are not on `main` yet: [`maclock-pcb/`](../maclock-pcb/) is still rev 2026.11.

---

## 3. Systemd services

Service files: [`brightness-control.service`](./brightness-control.service), [`button-handler.service`](./button-handler.service).

```bash
curl -fL -o brightness-control.service https://raw.githubusercontent.com/wr/macintosh-mini/main/maclock-build/brightness-control.service
curl -fL -o button-handler.service     https://raw.githubusercontent.com/wr/macintosh-mini/main/maclock-build/button-handler.service

sudo install -m644 brightness-control.service /etc/systemd/system/brightness-control.service
sudo install -m644 button-handler.service     /etc/systemd/system/button-handler.service

sudo systemctl daemon-reload
sudo systemctl enable --now brightness-control button-handler
```

For a rev 2027.01 main board, add [`mini-board.service`](./mini-board.service) and [`mini-battery.service`](./mini-battery.service) the same way and switch them on. Leave them off on any other board (the installer does); switched on there by mistake, each still does nothing unless the settings say `BOARD=2027.01`:

```bash
for f in mini-board.service mini-battery.service; do
  curl -fL -o "$f" "https://raw.githubusercontent.com/wr/macintosh-mini/main/maclock-build/$f"
  sudo install -m644 "$f" "/etc/systemd/system/$f"
done
sudo systemctl daemon-reload
sudo systemctl stop brightness-control button-handler    # they hold the pins the input chip's bus needs
sudo systemctl enable --now mini-board mini-battery
sudo systemctl start brightness-control button-handler
```

### Night dimming (optional)

The dial script can dim the screen at night:

- When night starts, it remembers the level and goes down to the one you set, unless the screen is already dimmer. Level 0 turns the screen off.
- When night ends, it goes back to the level it remembered.
- In between the dial wins: turn it at night and the screen stays where you put it until the next night starts.

Night starts and ends at the times you set, or at sunset and sunrise. Those are worked out on the Pi, offline, for the reference city of the system timezone, from the coordinates in tzdata's zone tables. Either way the times are the timezone's, and stock Pi OS images are set to Europe/London, so set yours first. The installer shows the zone and offers a picker; by hand:

```bash
sudo timedatectl set-timezone America/New_York   # timedatectl list-timezones
sudo tee /etc/default/brightness-control >/dev/null <<'EOF'
NIGHT_DIM=1
NIGHT_FROM=22:00
NIGHT_UNTIL=07:00
NIGHT_LEVEL=20
LAT=
LON=
EOF
```

The dial script reads the file again whenever it changes, so there's nothing to restart.

| Setting | What it does |
| --- | --- |
| `NIGHT_DIM` | `1` turns night dimming on. |
| `NIGHT_FROM` | When the screen dims: `HH:MM`, or `sunset`. |
| `NIGHT_UNTIL` | When it comes back: `HH:MM`, or `sunrise`. |
| `NIGHT_LEVEL` | How dim, 0 to 100. `0` turns the screen off. |
| `LAT`, `LON` | Optional. Your latitude and longitude in decimal degrees (north and east positive), if the timezone's city is far from you. |

Edge cases:

- Where sunset and sunrise aren't known (a timezone with no city, such as UTC, or a day when the sun stays up or down), `sunset` means 19:00 and `sunrise` 07:00.
- The Pi has no clock battery, so the schedule waits until NTP has set the time.
- A start during the night dims at once, except to level 0: the screen is never turned off just after power-on. It turns off from the next night on.
- Changing the level during the night applies at once, if the screen is brighter than the new level.

---

## 4. Speaker auto-mute (optional)

Only for a speaker that hisses or burbles while nothing is playing, which means a rev 2026.09 board or earlier. Leave it off on rev 2026.11: that board is quiet already, and auto-mute makes it pop. The installer asks, with No preselected, and `--auto-mute` or `--no-auto-mute` answers for you. An update keeps what the Mac has; to change it, run the installer and pick Edit settings, then Speaker auto-mute.

The Pi's audio PWM on GPIO 19 runs even when nothing plays. Sitting at half duty, it carries noise from the Pi's own 3.3 V into the amp: hiss, the burble on battery, and a ticking while the Wi-Fi setup hotspot is up. On rev 2026.09, letting go of the pin (input, no pull) silences all of it. Measured with a mic beside the speaker, the hotspot ticking goes away, and with the emulator busy and silent the background drops 12 to 16 dB. Letting go clicks faintly. Taking the pin back is silent, because the filter after the pin holds its level meanwhile. Driving the pin low instead pops loudly both ways.

Rev 2026.11 feeds the pin into a buffer powered from the board's own 3.0 V regulator. A pin that's let go leaves the buffer's input floating, so its output jumps to one rail, and the speaker pops each time the pin is let go or taken back, about as loud as the startup chime.

Two pieces do it:

- [`audio_gate_plugin.c`](./audio_gate_plugin.c) is an ALSA plugin that every player goes through. It passes sound on untouched, and whenever it's handed something other than silence it sends a byte to `/run/audio-gate.sock`. Players write ahead of the hardware, the emulators by about 0.19 s, so that's before the speaker plays it.
- [`audio_gate.py`](./audio_gate.py) listens there. It connects the pin within about 10 ms of a byte and lets go 3 seconds after the last one.

Watching the sound as it plays, with ALSA's `file` plugin and no compiled code, is too late: on the Pi it cut up to 60 ms from the start of each sound.

```bash
sudo apt-get install -y libasound2-dev
for f in audio_gate_plugin.c audio_gate.py audio-gate.socket audio-gate.service asound.conf; do
  curl -fL -o $f https://raw.githubusercontent.com/wr/macintosh-mini/main/maclock-build/$f
done
cc -O2 -fPIC -DPIC -shared -o libasound_module_pcm_audiogate.so audio_gate_plugin.c -lasound

sudo install -D -m644 libasound_module_pcm_audiogate.so /usr/local/lib/alsa-lib/libasound_module_pcm_audiogate.so
sudo install -m755 audio_gate.py /usr/local/bin/audio_gate.py
sudo install -m644 audio-gate.socket audio-gate.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now audio-gate.socket audio-gate.service
sudo install -m644 asound.conf /etc/asound.conf
```

Install [`asound.conf`](./asound.conf) last: from then on every player goes through the plugin. If the gate isn't running, the plugin's bytes go nowhere and sound plays as before. Without the plugin in `asound.conf`, the gate never lets go.

To turn it off, stop the gate first, which connects the pin again, then delete `/etc/asound.conf`. The other way round, a sound in between could play to a pin that's been let go.

```bash
sudo systemctl disable --now audio-gate.socket audio-gate.service
sudo rm /etc/asound.conf
```

---

## 5. Keep the Wi-Fi awake

The Pi Zero 2 W ships with Wi-Fi power saving on. The radio parks itself when nothing is talking to it, so the Pi falls off the network while idle and is slow to answer when you come back: SSH hangs for a while before it wakes up. The installer turns power saving off unless you pass `--wifi-powersave`.

Turn it off in three places, so it holds whether NetworkManager is driving the link or not:

```bash
# 1. NetworkManager's default for new connections
printf '[connection]\nwifi.powersave = 2\n' \
  | sudo tee /etc/NetworkManager/conf.d/99-wifi-powersave-off.conf

# 2. every saved Wi-Fi profile (Raspberry Pi Imager names yours "preconfigured")
nmcli -t -f UUID,TYPE connection show | awk -F: '$2 == "802-11-wireless" { print $1 }' |
  while read -r uuid; do sudo nmcli connection modify "$uuid" 802-11-wireless.powersave 2; done

# 3. a boot-time unit, for anything NetworkManager does not manage
sudo tee /etc/systemd/system/wifi-powersave-off.service <<'UNIT'
[Unit]
Description=Disable Wi-Fi power saving
Wants=sys-subsystem-net-devices-wlan0.device
After=sys-subsystem-net-devices-wlan0.device NetworkManager.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=-/usr/sbin/iw dev wlan0 set power_save off

[Install]
WantedBy=multi-user.target
UNIT

sudo systemctl daemon-reload
sudo systemctl enable --now wifi-powersave-off
```

Apply it to the running radio too, so you do not have to reboot, and check it took:

```bash
sudo iw dev wlan0 set power_save off
sudo iw dev wlan0 get power_save
```

You want `Power save: off`. `iw` lives in `/usr/sbin`, which is not on a normal user's `PATH` over SSH, hence the `sudo`.

Do **not** restart NetworkManager to apply this. It drops the Wi-Fi, which cuts the SSH session you are running these commands over.

---

## 6. Install the emulator

The Pi side is done. Next, [install the emulator](../emulators/).

---

## Design notes

**No hardware PWM for the backlight.** The Pi's PWM peripheral has two channels and the analogue audio output uses both of them, so the backlight cannot have one. Enabling a hardware PWM channel does work — the backlight dims perfectly — but it kills sound for the rest of the boot, and disabling it again does not bring sound back:

```
aplay: pcm_write:2178: write error: Input/output error
```

The kernel `pwm-gpio` driver sidesteps this. It toggles GPIO 18 from an hrtimer and never touches the PWM peripheral, so audio keeps both channels. At 1 kHz it costs under 4% CPU and shows no visible flicker down to 5% brightness, even with all four cores pinned.

**Sample the dial, do not chase its edges.** The encoder bounces hard — one flick throws hundreds of transitions, some as close together as 19 microseconds. Sampling the two pins every 1 ms steps over that chatter. Decoding every edge instead, which is what the kernel `rotary-encoder` driver does, reads the direction backwards on roughly one flick in five.

Measured across ten flicks, five each way, on a healthy unit:

| decoder                  | flicks decoded correctly |
| ------------------------ | ------------------------ |
| every edge               | 8 / 10                   |
| sampled 250 us to 6 ms   | 10 / 10                  |

Anything in that sampling range works, so 1 ms is a middle choice that costs about 4% of one core.

**A worn encoder cannot be fixed in software.** If the dial jumps around or moves the wrong way, capture the raw pins and decode the capture offline before touching the code. On a good encoder each flick nets 8 to 10 counts in one direction. A bad one nets one or two, with no consistent sign, and no sample rate rescues it — the direction is simply not in the signal. Mushy detents are the tell. Clean the contacts or replace the encoder.

`ENC_A` and `ENC_B` get no pull-up and no filter cap on the breakout board — they lean on the Pi's internal ~50 kΩ — and that turns out to be fine. Adding a 10 kΩ pull-up was tried and reverted: against a contact that has gone resistive it makes the low level *worse*, and the 100 nF that usually goes with it has a time constant longer than the gaps between real transitions. Sampling every 1 ms is the fix; the hardware needs nothing.

---

## Known issues

**cloud-init owns the hostname, and `hostnamectl` alone will not stick.** Current Pi OS images ship cloud-init, whose `update_hostname` module runs on *every* boot and rewrites the name from its own config. Set the hostname by hand and it comes back as the old one after a reboot.

Editing `hostname:` in `/boot/firmware/user-data` does not help either. cloud-init caches user-data per instance and does not re-read that file unless the instance ID changes, so it keeps applying the name it first saw. The fix is to tell it to stop managing the hostname:

```bash
printf 'preserve_hostname: true\n' \
  | sudo tee /etc/cloud/cloud.cfg.d/99-preserve-hostname.cfg
sudo hostnamectl set-hostname <your-name>
sudo sed -i 's/^127\.0\.1\.1[[:space:]].*/127.0.1.1\t<your-name>/' /etc/hosts
```

The last line puts the new name in `/etc/hosts` too. Without it, `sudo` can complain that it can't resolve the host.

If the old name comes back in `/etc/hosts` after a reboot, that is cloud-init's `manage_etc_hosts`, which comes from the image's user-data and outranks anything in `cloud.cfg.d`. Comment the module out of the list in `/etc/cloud/cloud.cfg`:

```
# - update_etc_hosts
```

The setup script does all of this for you when you give it a hostname.

**Audio buzz at low brightness.** On rev 2026.09 boards and earlier, the onboard analogue audio is PWM on a digital pin next to the display's, so it picks up interference. Speaker auto-mute ([step 4](#4-speaker-auto-mute-optional)) silences it between sounds; under sound it's still there, and a USB DAC fixes that. Rev 2026.11 boards don't buzz at any brightness.

**Audio burbles on battery.** On rev 2026.09 boards, running from the internal 18650 puts a constant burble in the speaker. It gets louder as the brightness goes up, and changes when the charge cable is plugged in.

The Maclock's charging board does not boost the cell to 5 V. Its output is the cell itself: about 4.15 V with no load and about 4.00 V with the Pi running, and the same with the charge cable plugged in. The Pi runs from that and makes its own 3.3 V from it with far less margin than it has on 5 V. The PWM audio pin switches between that 3.3 V and ground, so noise on the Pi's 3.3 V rides straight into the amp. Holding GPIO 19 low with the emulator still running (`pinctrl set 19 op dl`; `pinctrl set 19 a5` restores it) drops the burble to the noise floor, so the amp's own supply and ground are clean. The Pi does not flag the low supply either: `vcgencmd get_throttled` reported `0x0` while it ran at 4.00 V.

Rev 2026.11 rebuilds the audio signal on the board from its own low-noise 3.0 V regulator, which takes the Pi's supply out of the path. Measured with a mic on battery and on the charge cable, it's as quiet with the audio pin connected as with it let go, at every brightness. It stays quiet as the battery runs down, apart from a moment of static just before the Mini cuts out. On rev 2026.09 and earlier, Speaker auto-mute ([step 4](#4-speaker-auto-mute-optional)) keeps the speaker quiet between sounds, and turning the brightness down helps during them.
