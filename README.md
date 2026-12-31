<!-- ========================================================= -->
<!--                        HERO IMAGE                         -->
<!-- ========================================================= -->

<img width="1536" height="1024" alt="SystempiMainBnr" src="https://github.com/user-attachments/assets/780a4c7d-c3a8-4df4-ae9c-e383d9753907" />

# systempi

Real-time Raspberry Pi system monitoring dashboard for Linux terminals with live telemetry, hardware health analysis, and low-flicker rendering.

---

# FEATURES

- Real-time CPU, RAM, swap, disk, and network monitoring
- Raspberry Pi hardware telemetry through `vcgencmd`
- Power, throttling, undervoltage, and frequency-capping detection
- Dynamic system health, storage health, and stability scoring
- Dynamic "Health Why" explainability diagnostics
- Model-aware thermal thresholds and health scoring for multiple Raspberry Pi generations
- Historical mini-graphs for health and temperature, with network trends in live Balanced and Doctor modes and expanded CPU and RAM trends in Doctor mode
- Live Balanced and Doctor root filesystem free-space monitoring
- Interactive Alerts view in all four dashboard variations, with active conditions and recent session history
- Persistent alert event logging with watch/history support
- Lightweight active alert detection for CPU, RAM, disk, temperature, and Pi power/throttle events
- Raspberry Pi hardware intelligence with model/arch/RAM/top-process insight rows
- Live Balanced mode with independent top CPU and RAM process leaders, five-second sampling, and a compact power and health layout
- Live Doctor mode with independent top-five CPU and RAM process rankings, PIDs, five-second sampling, and theme-aware health status colors
- Doctor mode package update monitoring with responsive local APT state checks and optional repository freshness checks
- Optional Raspberry Pi AI Hat+ / AI Hat+2 Hailo telemetry monitoring with NPU load, temperature, memory, and utilization metrics
- 15 built-in themes including matrix, wasteland, ocean, raspberrypi, mono, amber, crt, vaulttec, synthwave, ice, biohazard, and more
- 4 dashboard variations: Balanced, Compact, Minimal, and Doctor
- Responsive low-flicker partial terminal redraw renderer with dynamic terminal resizing
- Keyboard shortcuts including `a` to toggle Alerts and `q` for instant dashboard exit
- Adaptive dashboard scaling based on terminal width
- Live per-core CPU visualization, disk I/O rates, network throughput, load average, and uptime

---

# DASHBOARD MODES

| Mode | Purpose |
|------|----------|
| Balanced | Full monitoring dashboard with CPU and RAM process leaders |
| Compact | Smaller terminal optimized |
| Minimal | Essential-only clean mode |
| Doctor | Diagnostic, process-ranking, alert, and update-monitoring mode |

Each variation is designed for a different monitoring workflow — from lightweight minimal monitoring to deep diagnostic analysis.

---

# SCREENSHOTS / THEMES

## Balanced Mode — Main Dashboard

```bash
systempi --variation balanced --theme raspberrypi
```

##### Note: `--variant` and `--var` may also be used as aliases for `--variation`.

<p align="center">
<img width="784" height="656" alt="SystempiBalancedRaspberrypi~" src="screenshots/SystemPi-BalancedRaspberrypi.png" />
</p>

---

## Doctor Mode — Diagnostic, Alert & System Insight

```bash
systempi --variation doctor --repo-check --theme vaulttec
```

<p align="center">
<img width="775" height="946" alt="SystempiDoctorVaulttec~" src="screenshots/SystemPi-DoctorVaulttec.png" />
</p>

---

## Compact Mode — Smaller Terminal Optimized

```bash
systempi --variation compact --theme crt
```

<p align="center">
<img width="684" height="350" alt="SystempiCompactCRT~" src="screenshots/SystemPi-CompactCRT.png" />
</p>

---

## Minimal Mode — Essential Clean Monitoring

```bash
systempi --variation minimal --theme ice
```

<p align="center">
<img width="675" height="296" alt="SystempiMinimalICE~" src="screenshots/SystemPi-MinimalICE.png" />
</p>

---

## Alerts View — Active Alerts & Recent History

Press `a` in any live dashboard to open Alerts, and press `a` again to return. Active alerts and recovered incidents use the current theme's status colors.

Shown in the Synthwave theme with an active high-CPU warning and recent recovered incidents.

<p align="center">
<img width="730" height="567" alt="SystemPi Alerts View" src="screenshots/SystemPi-Alerts.png" />
</p>

---

## Wasteland Theme

```bash
systempi --variation balanced --theme wasteland
```

Shown during a short four-core CPU stress test.

<p align="center">
<img width="774" height="655" alt="SystempiBalancedWasteland~" src="screenshots/SystemPi-BalancedWastelandStressed.png" />
</p>

---

## Biohazard Theme

```bash
systempi --variation doctor --repo-check --theme biohazard
```

Shown during a short four-core CPU stress test.

<p align="center">
<img width="775" height="943" alt="SystempiDoctorBiohazard~" src="screenshots/SystemPi-DoctorBiohazard.png" />
</p>

---

## Ocean Theme

```bash
systempi --variation balanced --theme ocean
```

<p align="center">
<img width="775" height="656" alt="SystempiBalancedOcean~" src="screenshots/SystemPi-BalancedOcean.png" />
</p>

---

## Synthwave Theme

```bash
systempi --variation doctor --repo-check --theme synthwave
```

<p align="center">
<img width="775" height="945" alt="SystempiDoctorSynthwave~" src="screenshots/SystemPi-DoctorSynthwave.png" />
</p>

---

# INSTALLATION

```bash
git clone https://github.com/WastelandSYS/systempi.git
cd systempi
chmod +x install.sh uninstall.sh
sudo ./install.sh
```

The installer refuses unrelated shortcuts and unsafe install paths. Reinstalling preserves the record of dependencies SystemPi installed directly. It cannot recover entries already lost on an earlier reinstall.

Launch with:

```bash
systempi
```

---

# UNINSTALLATION

Choose one of the following from your SystemPi repository folder.

Remove SystemPi and its dependency record, keeping all packages installed:

```bash
sudo ./uninstall.sh
```

Or remove SystemPi and also request cleanup of recorded dependencies:

```bash
sudo ./uninstall.sh --remove-deps
```

With `--remove-deps`, each removal requires a successful APT simulation listing only that package. Skipped or failed entries remain in `/usr/local/lib/systempi/installed-packages` for review or retry, and the command exits with an error. Successful cleanup removes the record.

Both options remove the installed script and recognized SystemPi shortcut. Your cloned repository folder is kept.

---

# USAGE / Variations

Default launch:

```bash
systempi
```

Press `q` at any time to exit the live dashboard. Press `a` to switch between the dashboard and Alerts in any of the four interactive variations.

One-shot snapshot mode (render once and exit):

```bash
systempi --once
```

Compact mode:

```bash
systempi --variation compact
```

Minimal mode:

```bash
systempi --variation minimal
```

Balanced mode:

```bash
systempi --variation balanced
```

Live interactive Balanced shows the leading CPU process and leading RAM process independently, with RAM measured in MiB and CPU 100% representing one logical core. Both rankings refresh every five seconds. The network trend sits beside Net Total, and compatible power flags share rows when space permits.

Disk Free in live Balanced and Doctor reports available space on the root filesystem (`/`) in GiB, using the same sample as Disk Usage.

Doctor mode (diagnostic-focused):

```bash
systempi --variation doctor
```

Doctor mode with optional repository freshness checking:

```bash
systempi --variation doctor --repo-check
```

Live interactive Doctor shows separate top CPU and RAM process lists (up to five each, depending on terminal size). CPU 100% represents one logical CPU core; RAM percentages represent system memory usage. Process rankings refresh every five seconds, with unavailable or stale samples labelled. Cooling, power, storage and alert assessments use the active theme’s health colors.

The live Doctor layout pairs compatible network, power and optional AI HAT rows when space permits, retaining stacked rows in narrower terminals.

Doctor mode refreshes its normal `Updates` count when local package state changes. The count still comes from `apt list --upgradable`; SystemPi only uses package-state changes as a trigger to ask APT again. This requires no sudo/root access and does not install, remove, or upgrade packages.

`--repo-check` is opt-in and only valid with Doctor mode. It contacts the APT repositories already configured on the machine, stores isolated user-owned metadata under ~/.cache/systempi/apt/, and refreshes asynchronously every three hours without modifying the system APT cache.

`Updates` means updates currently known to the machine's normal APT metadata. `Repo` means the result from SystemPi's optional private repository freshness check. For example, `Updates 8 available` and `Repo 9 available` means the system currently knows about 8 available updates, while the isolated repository check sees 9 total available packages.

Once + export snapshot:

```bash
systempi --once --export text --output report.txt
systempi --once --export json --output report.json
```

Interactive Alerts:

- Press `a` to open Alerts or return to the dashboard.
- Use Up/Down or `j`/`k` to scroll.
- Press `c`, then `y` to clear completed history, or `n` to cancel. Active alerts are not cleared.

Alerts tracks current conditions and the latest 100 completed incidents during the running session. Monitoring continues while the Alerts view is open; missing measurements are marked as unverified rather than treated as healthy. Session history resets when SystemPi exits. Persistent event logging below is separate and remains optional.

Live alert event logging with watch/history support:

```bash
systempi --watch
systempi --history
```

`--watch` records newly active alert events, and `--history` prints recent events from:

`~/.local/state/systempi/events.log`

Theme selection examples:

```bash
systempi --theme ocean
systempi --theme matrix
systempi --theme wasteland
```

Refresh interval examples:

```bash
systempi --refresh 0.5
systempi --refresh 2
```

Pin network metrics to a specific interface:

```bash
systempi --interface eth0
systempi --interface wlan0
```

Disable ANSI colors:

```bash
systempi --no-color
```

Combine options:

```bash
systempi --variation compact --theme mono --refresh 2 --interface wlan0 --no-color
```

Help menu:

```bash
systempi -h
```

Version information:

```bash
systempi --version
```

Terminal glyph selection:

```bash
systempi --glyphs auto
systempi --glyphs unicode
systempi --glyphs ascii
```

`auto` automatically selects the most compatible glyph set for the active terminal. `unicode` forces full Unicode rendering, while `ascii` uses a plain ASCII fallback for maximum compatibility.

# AVAILABLE THEMES

- default
- matrix
- ocean
- wasteland
- lava
- mono
- girly
- amber
- crt
- vaulttec
- bubblegum
- synthwave
- ice
- biohazard
- raspberrypi

---

# COMPATIBILITY

Designed primarily for Linux systems.

Tested on:

- Raspberry Pi OS
- Raspberry Pi 5
- Raspberry Pi 4B
- Raspberry Pi Zero 2w
- Kali Linux ARM

Notes:

- Raspberry Pi hardware metrics require `vcgencmd`.
- General system metrics require `psutil`, which is installed by `install.sh`.
- Raspberry Pi AI Hat+ / AI Hat+2 telemetry is automatically detected when the Hailo software stack and `hailortcli` are available.
- Optional `--repo-check` support is intended for Debian/APT-based systems and uses the user's configured APT repositories.
- Non-Raspberry Pi systems can still provide standard CPU, memory, disk, and network metrics, but Pi-specific temperature, frequency, and throttling telemetry may show as unavailable.
---

# WHY SYSTEMPI?

systempi was built to make Raspberry Pi monitoring feel modern, responsive, and visually enjoyable instead of cluttered or outdated.

The dashboard focuses on:
- fast live telemetry
- clean terminal aesthetics
- low-flicker rendering
- meaningful hardware insight
- responsive layouts across terminal sizes

---

# LICENSE

Systempi is released under the GNU General Public License v3.0. See [`LICENSE`](LICENSE) for the full license text.

---

# AUTHOR

[WastelandSYS](https://github.com/WastelandSYS)
