<h1 align="center">Macintosh Mini: turn a Maclock into a working vintage Mac</h1>

<p align="center">
  <a href="https://wells.ee/projects/macintosh-mini/?ref=gh-macintosh-mini">Build guide</a> ⬪
  <a href="#step-2-install-the-software">Install the software</a> ⬪
  <a href="https://shop.wells.ee/products/macintosh-mini/?ref=gh-macintosh-mini">Buy a kit</a> ⬪
  <a href="#donate">Donate</a>
</p>

<p align="center">
  As featured in
  <a href="https://www.hackster.io/news/this-20-clock-is-now-a-working-macintosh-classic-bce736a9e7f9">Hackster.io</a>,
  <a href="https://taoofmac.com/space/links/2026/05/03/1430">Tao of Mac</a>,
  <a href="https://www.adafruitdaily.com/2026/09/21/python-on-microcontrollers-newsletter-circuitpython-goes-turbo-with-new-versions-pi-desktop-overhaul-and-more/">Adafruit</a>,
  and <a href="https://www.techeblog.com/maclock-clock-macintosh-mini-mod/">TechEBlog</a>
</p>

<p align="center">
  <a href="https://www.youtube.com/watch?v=zAbAf5-H5Yo"><img height="300" alt="Macintosh Mini booting into System 7" src="https://github.com/user-attachments/assets/345a346a-67c7-46be-971e-8b5e387e1155" /></a>
  <br />
  <a href="https://www.youtube.com/watch?v=zAbAf5-H5Yo">⏵ Watch the full build on YouTube</a>
</p>

---

## What is it?

A [Maclock](https://www.aliexpress.us/w/wholesale-maclock.html) is a cheap alarm clock built into a shockingly accurate miniature Macintosh shell. This Maclock mod guts one and rebuilds it around a Raspberry Pi Zero running a 68k or PowerPC emulator, so the tiny Mac actually boots System 7 or 8, plays the startup chime, and runs vintage software. Buttons, brightness, sound, Wi-Fi, Bluetooth, and battery all work. If you were looking for the Maclock Raspberry Pi hack, this is it.

## Step 1: Build or buy one

The [build guide](https://wells.ee/projects/macintosh-mini/?ref=gh-macintosh-mini) covers everything from opening the clock to the first boot: parts, assembly, software, and troubleshooting.

You can [buy a DIY kit or a finished build](https://shop.wells.ee/products/macintosh-mini/?ref=gh-macintosh-mini) from my maker shop. Faster than shipping from China, and your purchase supports the continued development of this project.

<p align="center">
  <img height="220" alt="The parts of a Macintosh Mini coming together: the Maclock's shell, the screen, the main board, the interposer and a Raspberry Pi Zero 2 W" src="./docs/maclock-breakout.webp" />
</p>

## Step 2: Install the software

**You will need:**
- A Mac ROM file (`064DC91D` is a common one to search for)
- A Mac OS disk image with System 7.0 to 8.5. The [BlueSCSI image library](https://bluescsi.com/docs/BlueSCSI-Images) has ready-made ones, or skip it: the installer offers [our Mac OS 8.1 disk](https://archive.org/details/macos-8.1-basilisk-ii)

**Prepare the MicroSD card**
1. Flash **Raspberry Pi OS Lite (64-bit)** to a microSD card with [Raspberry Pi Imager](https://www.raspberrypi.com/software/). Set your Wi-Fi network and turn on SSH in its settings.
2. Rename your Mac ROM file to `ROM`, and copy it and your disk image, if you have one, to the Pi's home folder:

   ```bash
   scp ROM yourdisk.hda <user>@<pi_ip>:~/
   ```

3. SSH into the Pi and run the install script. It asks a few questions, like which startup chime to play, then does the rest:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/wr/macintosh-mini/main/setup.sh | bash
   ```

The Pi automatically restarts into Mac OS when it's done.

You can run the same command again to install future updates.

* * *

_Optional:_ If you want to skip the automatic script and install everything yourself, or see exactly what the script changes:

- [Set up the Pi](maclock-build/): display, audio, brightness dial and buttons.
-  [Install the emulator](emulators/): Basilisk II or SheepShaver.

## Getting help

Ask in the help forum on [Wells Workshop on Discord](https://discord.gg/gACNgfyB7k), where other builders can help too. Found a bug or want a feature? Open a [GitHub issue](https://github.com/wr/macintosh-mini/issues).

## Donate

While this project is free and open source, donations are deeply appreciated, and make ongoing development and support possible.
[Donate now](https://www.buymeacoffee.com/wellsworkshop)

## License

Copyright © 2026 Wells Riley.

- **Hardware** (the boards, the bezel and the USB port jig): [CERN-OHL-S-2.0](./LICENSES/CERN-OHL-S-2.0.txt)
- **Software** ([`setup.sh`](./setup.sh) and [`maclock-build/`](./maclock-build/)): [GPL-3.0-or-later](./LICENSES/GPL-3.0-or-later.txt)
- **Everything else** (docs, drawings, photos): [CC BY-SA 4.0](./LICENSES/CC-BY-SA-4.0.txt)
