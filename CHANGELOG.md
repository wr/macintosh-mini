# Changelog

Notable changes to the macintosh-mini installer (`setup.sh`). Re-running on an
existing Pi shows the entries added since the installed version.

## [1.16.0] - 2026-12-01
- A new install asks which main board your Mac has. The revision is printed on the board. Updating doesn't ask.
- To set it later, run the installer and pick Edit settings, then Main board.

## [1.15.0] - 2026-12-01
- Your Mac's web page can ask for a password. The installer offers to set one when you turn the web page on, and you can set, change or turn it off any time: open Settings on the page and click Set… beside Web page password.
- Forgot it? Turn it off in Maclock Setup on the Mac, or hold the left button for 10 seconds, which also starts Wi-Fi setup again.

## [1.14.0] - 2026-12-01
- Your Mac's web page is now your choice: the installer asks whether you want it, and this update asks once. Setting up Wi-Fi from a phone works either way.
- To change it later, run the installer and pick Edit settings, then Web page.

## [1.13.0] - 2026-11-30
- Your Mac has a web page: on your home Wi-Fi, open its name followed by `.local` (or its address) in a browser. It shows the Mac's screen, which you can use with your mouse and keyboard once you click it, and its settings: name, startup chime, time zone and night dimming.
- The Settings page has a Disks window: add a disk image by uploading it or pasting a link, pick which disk your Mac starts up from, download a copy of one, or delete one.
- The Wi-Fi and ROM setup pages have a new look.

## [1.12.0] - 2026-11-27
- Night dimming has changed: the screen dims to a brightness you choose (or turns off) between two times you choose, or from sunset to sunrise, and turning the dial brings it back until the next night. If you had it on, it now dims to half from sunset to sunrise and no longer turns off at night. To change that, pick Edit settings, then Night dimming.

## [1.11.0] - 2026-11-12
- Speaker auto-mute is now a setting, off on new installs. Only turn it on if your speaker hisses or burbles when nothing is playing.
- Updating keeps what your Mac has. To change it, pick Edit settings, then Speaker auto-mute.

## [1.10.0] - 2026-10-27
- Quieter speaker: no hiss, burble or ticking while the Mac is silent. A faint click about 3 s after a sound is normal.
- The startup chime no longer crackles on Macs set up from a fresh card.

## [1.9.1] - 2026-10-22
- A fresh card no longer stops at "Installing apt packages" when the installer starts right after the Pi's first boot.

## [1.9.0] - 2026-10-21
- No disk image? A new Basilisk II install offers a ready-made Mac OS 8.1 disk. `--get-disk` downloads it without asking.

## [1.8.1] - 2026-10-21
- The Mac starts again on Pis that had lost XWayland, which the emulators need to draw.

## [1.8.0] - 2026-10-21
- AppleTalk printers and file sharing work alongside the internet. On an existing Mac, turn AppleTalk on in Edit settings.
- Basilisk II and SheepShaver get fixes to their AppleTalk networking.
- Emulators arrive ready-built: seconds to install instead of about 8 minutes of compiling.
- Turning the performance option on or off swaps in the matching emulator.

## [1.7.0] - 2026-10-17
- Change Wi-Fi without opening the case: hold the left button for 10 s, then pick your network from your phone.
- A Mac with no ROM shows a QR code for adding one from your phone.
- Setup shows its steps on the Mac's screen and plays a sound when it's ready, connected or stuck.
- `--hotspot-setup` prepares a Mac for someone else to finish from their phone.
- `.local` names work with the performance option on.

## [1.6.1] - 2026-10-05
- Audio 4 dB down, so the startup chime doesn't crackle.

## [1.6.0] - 2026-10-05
- Finds `.img`, `.hfv` and `.sparsebundle` disk images too.

## [1.5.0] - 2026-09-16
- Emulator alerts go to the system log instead of a dialog nobody can click.
- A cleaner boot screen, without login and status lines.
- Black-and-white installer theme, after the System 7 Installer.
- Restarting at night dims the screen for ten minutes instead of coming up dark.
- Brightness dial turns the right way: clockwise brightens.
- Bluetooth stays on with the performance option (`--no-bluetooth` turns it off).

## [1.4.0] - 2026-09-11
- Console and emulator boot in landscape, rotated from the first frame.
- Emulator runs under labwc instead of cage — no rotation flash.
- Updater applies display changes on re-run, not just fresh installs.

## [1.3.0] - 2026-09-04
- Dim the screen from sunset to sunrise (#22).
- Keep the hostname after a reboot on cloud-init images (#20).
- Keep the wi-fi radio awake so the Pi stays reachable (#19).

## [1.2.0] - 2026-08-25
- Fix backlight flicker and the brightness dial (#18).
- Don't crash when a graphics group is missing (#17).

## [1.1.0] - 2026-06-08
- Prompt for the BasiliskII model id (Mac IIci vs Quadra).

## [1.0.0] - 2026-05-28
- First versioned installer; BasiliskII (68k) added as the default core (#8, #9, #10).

[1.6.1]: https://github.com/wr/macintosh-mini/compare/v1.6.0...v1.6.1
[1.6.0]: https://github.com/wr/macintosh-mini/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/wr/macintosh-mini/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/wr/macintosh-mini/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/wr/macintosh-mini/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/wr/macintosh-mini/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/wr/macintosh-mini/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/wr/macintosh-mini/releases/tag/v1.0.0
