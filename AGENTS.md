# Macintosh Mini

A Maclock alarm clock rebuilt around a Raspberry Pi Zero 2 W running Basilisk II or SheepShaver, so
the tiny Mac boots System 7 or Mac OS 8. This repo holds the installer (`setup.sh` and
`maclock-build/`), the breakout board and the printed parts. The Mac OS software (Maclock Status,
Maclock Setup) and the recipe for our Mac OS 8.1 disk are in github.com/wr/maclock-software.

**This file is current state only. Edit it in place; never append dated entries.** History is
`git log` and Linear. When a fact here stops being true, change or delete it in the same commit.

## Source of truth
- GitHub: github.com/wr/macintosh-mini (public), remote `origin`. Everything committed is public:
  no machine addresses or logins, orders or carts, supplier accounts, customer details or launch
  plans. Plans, specs, reviews and build logs don't belong here either. `docs/superpowers/` holds a
  few older designs; leave them.
- Linear project: Macintosh Mini (id: 1598d0ac-9f10-4eb8-989e-89ffd628cdcd), team Personal
- Branch prefix: wells/
- PR mode: ready

## Shipping
- Owners install and update by running `setup.sh` straight from `main`, and it fetches its helper
  files, chimes and `CHANGELOG.md` from `main` too. **Merging a change to any of those reaches
  every Mini the next time its owner runs the installer.** To test an unmerged branch on a real
  Pi, run that branch's `setup.sh` with `--branch <name>` (the flag only moves where the other
  files come from).
- A change owners should hear about bumps `VERSION` in `setup.sh` and adds a line to
  `CHANGELOG.md` in the same PR. The update menu shows the entries newer than the installed
  version, so write them for owners, one line each.
- Merging is not a release. A release (tag `vX.Y.Z` plus GitHub release notes) happens only when
  a maintainer asks.
- Emulators: CI (`.github/workflows/emulators.yml`) builds Basilisk II and SheepShaver, plain and
  tuned, for every push that touches `setup.sh` or the emulator scripts, publishes a pre-release
  `emulators-<commit>-<settings hash>`, and a bot commits its checksums into `setup.sh` on the
  branch. After changing the upstream pin (`MACEMU_COMMIT`, from kanjitalk755/macemu, not a fork)
  or the build settings, wait for the bot commit and pull before pushing again. Main never
  re-pins: if its pins go stale, CI fails and Pis fall back to compiling (several minutes, close
  to running out of memory). Bump `EMULATORS_RECIPE_REV` when `build-emulator.sh` changes what
  it builds.
- Mac OS 8.1 disk: the image lives only on the Internet Archive (item `macos-8.1-basilisk-ii`);
  its recipe is `disk-image/` in github.com/wr/maclock-software. A new version gets a new file
  name and a re-pin of `DISK_DL_*` in `setup.sh`. Never replace or re-upload an existing version: installers pin its checksum.

## Docs

| | |
|---|---|
| `README.md` | Landing page: what it is, build or buy, the install command. Keep it short and scannable; only fix what would confuse a first-time reader. Detail goes in the build guide or the folder READMEs. |
| Build guide | wells.ee/projects/macintosh-mini/. Its source, drawings included, lives in a separate private repo; edit it there, never copy it back here. |
| `CHANGELOG.md` | Installer changes, read by the update menu. |
| `maclock-build/README.md` | Setting up the Pi by hand: what `setup.sh` does, step by step. |
| `emulators/` | Installing Basilisk II or SheepShaver by hand; the startup chimes. |
| `maclock-pcb/README.md` | The breakout board: BOM and the PCBWay project. |
| `maclock-power/README.md` | The power board behind the rear USB-C socket: charger, 5 V, USB data. |
| `maclock-interposer/README.md` | The GPIO interposer between the Pi and the screen. |
| `maclock-screen-bezel/`, `maclock-usb-jig/`, `maclock-pi-spacer/` | Printed parts, each with its own README. |
| `docs/setup-guide/` | The printed setup guide for finished Macs. |
| `REUSE.toml` | Which licence covers each file. |

## Web pages
`mac-setup.service` serves the Wi-Fi and ROM setup pages and, once the Mac runs, the Settings page
with the Mac's screen and the Disks window (port 80, `maclock-build/mac_setup_web.py`). The
`web_*.css` and `web_*.js` files come from the Macintosh Mini ESP32 repo (`main/`; `web_disks.css`
and `web_screen.css` are its `web_screen.css` in two parts). Change the look there first and copy
it over, so the two builds' pages stay alike; each file's first lines say what the Pi's copy adds.
The Settings page is the owner's choice: the installer asks (new installs, and the first update from
a version that didn't ask), `WEB=0` in `/etc/mac-setup.conf` turns it off, and the setup pages are
served either way. The page can ask for a password (`web_auth.py`; "Web page password" in Settings, off by
default, set at `/password` apart from Save; the installer offers one whenever the owner turns the
page on, and hands it to `mac-setup web-password` on its input): `/var/lib/mac-setup/web-password` holds a salted hash
and a random key, and a browser that signs in gets the key as its cookie, so setting the password
again signs every browser out. `do_GET` and `do_POST` check it before anything but the hotspot's
pages and signing in; a new request must come after that check. A forgotten password is turned off
by the left button's 10 seconds (with Wi-Fi setup) or in Maclock Setup (`'MW'` and `'Mw'` in
`mini_link.py`), which can turn it off but never set one. The pages are plain HTTP, so this keeps
other people on the Wi-Fi out; it hides nothing from someone listening to the network. The Mac's disks are the `disk` lines in the emulator's prefs (`mac_disks.py`). The screen is read
from the emulator's own memory (`/proc/<pid>/mem`, found by matching it against the window, at
every colour depth; from the window itself only if that fails) and the mouse and keys go to the window through XTEST
(`mac_screen.py`), by a reader that runs as the Mac's owner only while a page is open: root can't
open the display. Reading the whole window costs 45 ms on a Zero 2 W; the memory, under 1 ms.

## Board revisions
- Rev 2027.01 is three boards, none built or tested yet, all red. An earlier 2027.01 design, with
  a boost, cutoff and battery gauge on the main board, was never built; this one took its name.
  - `maclock-power/` replaces the clock's charging board behind the rear USB-C socket: BQ24075
    charger, cell protection and a 5 V boost, so it sends a steady 5 V (from USB or the cell,
    and from USB alone with no cell) and the socket's USB data pair down one 6-wire PicoBlade
    lead (5V GND D+ D- GND 5V, wired 1:1). 1.6 mm thick. Nothing reports the cell's charge.
  - `maclock-pcb/` is one board for the Pi and ESP32-P4 builds with no battery parts: a
    TPS22918 load switch that the power switch controls, the amp, a TCA9554 input chip (0x20, on
    3.0 V) and a 10-pin link (D+ D- SDA SCL GND 5V 5V GND INT AUDIO). The MAX17048 gauge (0x36)
    and the charging-status lines are gone, so software has no battery level to read.
  - The GPIO interposer in `maclock-interposer/` has an 8-pin socket that sits on the link's
    pins 3 to 10 (the USB pair stands free, so the rear socket is power only on a Pi), I²C
    pull-ups to the Pi's 3.3 V on GPIO 10/11, INT on GPIO 27, 1.6 mm. It
    takes a Pi Zero 2 W or a Pi 3 A+: its Pi socket (J1, 7.1 mm) sits 6 mm below the screen's, just
    above J2, so a 3 A+ fits under the rear shell's handle (checked in the shell, as is the ESP32-P4
    stack since its board moved 5.18 mm lower). It is 52.06 mm wide like the P4 interposer's
    bottom strip and has no screw holes: two printed spacers (`maclock-pi-spacer/`) screw into the Pi's
    top holes and rest on the screen's board; nothing may overlap the main board's window
    (a plastic piece rises 28 mm through it). The screen's own socket is only 3.9 mm tall and the main
    board's back sits 1.2 mm in front of the screen's board, so pins stay short: 3 mm on the
    interposers' screen header (J3), 4 mm on the main board's link header (J4) into a 3.55 mm socket
    (J2). Standard 6 mm pins bottom out on the screen or hit the interposer. An interposer's J2
    plugs straight onto the main board's J4, so when either moves, the pins must still line up:
    the Pi interposer's pin 1 (SDA) lands on J4's pin 3, the P4 interposer's pin 1 on pin 1.
- The shop sells rev 2026.11 (blue; on-board amp with its own quiet 3.0 V supply, HUANO dial laid
  flat, PicoBlade plugs; files at `ea41efe`), and the PCBWay shared project builds it. Its GPIO
  interposer (1×7 socket, 7.1 mm) is at `e557f70`.
- The earlier boards that were built and sold say rev 2026.09 on the silk (`fad641b`). Anything
  about those boards means 2026.09, even where it says "2026.10": rev 2026.10 was never built.
- Rev 2027.01 (a main board for the Pi and ESP32-P4 builds, a power board and new interposers) is
  not on `main`: it isn't built or tested. An earlier 2027.01 design had an input chip and a battery
  gauge on the main board; it was never built, and installer 1.16.0's software for it is gone
  (`remove_input_chip_software` in `setup.sh` takes it off Macs that have it).
- The Pi reads the dial and buttons on the same pins on every board, 2027.01 included: dial A on
  GPIO 11, dial B on 10, the right button (SW1) on 27 and the left (SW2) on 26, each closing to
  ground against the Pi's own pull-ups. Sound is PWM on GPIO 19 on all of them. No board tells the
  Pi the battery's level.
- The installer asks which board a new Mac has and records `BOARD=<rev>` in
  `/etc/macintosh-mini.conf` (2026.02, 2026.05, 2026.09 and 2026.11 are the released boards; no line
  means it was never asked). Nothing depends on it yet. If something must, ask for it there: never
  work the board out from the pins, since the screen's touch controller shares GPIO 10 and 11.

## KiCad
Three tools, three jobs:
- **Scripted `pcbnew`** (KiCad's bundled Python) makes every board edit: small, single-purpose,
  re-runnable scripts. Run them from a scratch folder and never commit them; commit the resulting
  `.kicad_*` files and say why in the commit message.
- **`kicad-cli`** verifies and exports: ERC, DRC, BOM and fab outputs. It isn't on `PATH`; call it
  inside the KiCad app bundle, and check `<subcommand> --help` first (KiCad 10 flags differ).
- **Konnect** (MCP) opens, views and reads projects. Its board tools need the board open in KiCad's
  PCB editor, not just the project manager. It can't set a pad's net or delete board graphics; do
  those in a `pcbnew` script.

Habits:
- Edit files on disk with KiCad closed. A person may edit in the GUI between turns, so re-read the board
  from disk (and check for `~*.lck`) before every scripted edit.
- DRC gate: `kicad-cli pcb drc --refill-zones --schematic-parity --severity-all <board>`; treat
  every unconnected item as real. ERC: 0 errors. BOM from the schematic, with `--exclude-dnp`.
- After Konnect edits a schematic, run `kicad-cli sch upgrade --force` and re-check ERC.
- Let ground pads join the pour; add free-standing stitching vias, not a stub and via per pad.
- `--refill-zones` fills only in memory. To keep fills in the file, load the board, run the zone
  filler and save in a separate `pcbnew` run (filling in the same run that created the board
  ignores rounded edges), then gate DRC with and without `--refill-zones`.
- J1 and J3 are the same 2-pin PicoBlade. The `Label` field on J1–J3 ("Switch", "Power",
  "Spkr": hidden on the symbols, shown on the board silk) is all that tells them apart; keep it
  when cleaning up fields.
- pcbnew 10 traps: after the first change in a process, getters can return bare `SwigPyObject`s,
  so read everything first, then mutate; iterate `fp.GraphicalItems()` last, in its own run. A
  pad's `(at)` is the hole and the drill offset moves the copper. When swapping a footprint, reuse
  the old one's UUID so the diff stays small.
  `PCB_SHAPE.SetPolyPoints` segfaults (build with `GetPolyShape().NewOutline()` and `Append`), and
  `FOOTPRINT.Flip()` segfaults unless the footprint was added to the board first; run scripts with
  `python3 -u -X faulthandler` so a crash says where.

## Printed parts
Follow airwriter's enclosure pattern (github.com/wr/airwriter, `enclosure/`): one folder per part
with `build123d` pinned in `requirements.txt`, a gitignored `.venv` made with Python 3.14
(build123d won't install on 3.15), `params.py` (every number a named constant whose docstring says
where it came from), the part module, `test_*.py` (unittest) pinning what the part is for,
`export.py`, and `build.sh`, which runs the tests and writes STEP and STL. Keep the bezel in its
original coordinates so its STL stays drop-in. Render and look at a part before calling it done.
build123d traps: `Compound & Box` returns empty (use `part.solids()[0] & probe`); booleans on
coincident faces return nothing (overshoot the cut).

## Printed guides
Start from `docs/setup-guide/` (HTML printed to PDF by headless Chrome in `build.sh`, which needs
the internet for its fonts). A guide reads
as a plain document: one column, headings and paragraphs, no window frames, boxes or side-by-side
columns; the only UI on the page is real screenshots. Typed text is blue as well as monospace.
One double-sided US Letter sheet: setup looks short on the front, the optional parts go on the
back under "Going further", help links at the end. Use the maintainer's wording verbatim where given.
For the folded pack-in, edit `docs/setup-guide/booklet/index.html` and run
`docs/setup-guide/build.sh --booklet`. Print at 100% on Letter, duplex, flipping on the long edge.
The two cards fold to 3¾ × 5 inches and fit the AirWriter scoring guide.

## Licensing
Hardware folders are CERN-OHL-S-2.0, `setup.sh`, `maclock-build/` and the other scripts are
GPL-3.0-or-later, everything else is CC-BY-SA-4.0. `REUSE.toml` maps every file. Adding a file
someone else made (3D model, overlay, sound, icon) means adding its `REUSE.toml` annotation in the
same change; never commit a third-party file without a licence. Lint in a scratch venv:
`pip install 'reuse[charset-normalizer]' && reuse lint` (plain `reuse` fails on macOS).

## Testing on a real Pi
- Ask before using a Pi: it may be shared with other sessions, or be someone's everyday Mac. Use
  the IP; `.local` names may not resolve.
- Run the installer on the Pi itself, detached (`setsid nohup`, in a pty, with `TERM` set): Wi-Fi
  drops SSH under install load and would kill it. Without `TERM`, whiptail fails and `setup.sh`
  exits 0 silently. Keep helper scripts in `~`, not `/tmp`, which the installer's reboot wipes.
- To drive the update menu remotely, give the pty a real size (60 rows by 160 columns) and press
  Enter once at "Update to version".
- A failed `ssh` is not "the emulator stopped": act only on an answer from a successful one.
- A weak charger resets the Pi when the setup hotspot starts; use a good one.
- Timed listening tests that someone records on a phone: chat doesn't reach them in time, so play a
  distinct 1 s ready tone from the speaker, wait 2 s, then the sync beeps and the first state.
- Leave nothing behind: purge any tool you installed for a test.

## Verification
```bash
cd maclock-build && python3 -m unittest            # the Pi helpers and pieces of setup.sh
.github/scripts/test-emulators.sh                  # emulator pin plumbing
cd maclock-screen-bezel && ./build.sh              # tests, then STEP + STL (same for maclock-usb-jig, maclock-pi-spacer)
```
Anything an owner sees or hears on a Mini gets tried on a real Pi before it's called done.

## Layout
```
setup.sh            the installer (curl | bash from main)
maclock-build/      Pi helpers it installs (buttons, brightness, Wi-Fi setup and the Settings web page, the link to Mac OS) and their tests
emulators/          emulator notes and the startup chimes
maclock-pcb/        breakout board (KiCad 10)
maclock-power/       power board behind the rear USB-C socket (KiCad 10)
maclock-interposer/ GPIO interposer between the Pi and the screen (KiCad 10)
maclock-screen-bezel/, maclock-usb-jig/, maclock-pi-spacer/   printed parts (build123d)
docs/setup-guide/   printed setup guide
.github/            emulator CI and the weekly upstream watch
```
