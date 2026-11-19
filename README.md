# Cutting / Gutting Dashboard — Raspberry Pi Zero 2W

## 0. Overview

This project runs an **industrial gateway** on a Raspberry Pi Zero 2W for the Cutting/Gutting line:

- **Modbus RTU** (RS485) communicates with physical devices (gutting machines, sensors, etc.).
- **WELLPRO WP8028ADAM** handles CIP (cleaning in place) and people-count buttons over RS485.
- **MQTT** is the central message bus: the RPi publishes the full state as JSON and receives commands.
- **Ecava IntegraXor (IGX)**, hosted on the SCADA server, uses only **two tags**: `machine_state_json` for reading and `machine_command_json` for writing. All machine details travel in the JSON payload rather than individual Ecava tags.
- A **Pygame operator dashboard** (`main.py` / `dashboard.py`) runs fullscreen without a desktop environment (kiosk mode). It displays production KPIs: fish/minute, Good/Bad/Belly, RPM, motor trips, CIP, water/electricity, weather and breaks.

This guide covers a complete installation on a **fresh Raspberry Pi Zero 2W**, followed by day-to-day operation.

**Guide order:**

1. Packages, virtual environment and manual `main.py` check
2. Kiosk mode (automatic startup without a desktop)
3. Serial port setup for the RS485 HAT
4. Development and testing tools
5. Operation and reference (SCADA, dashboard and troubleshooting)

---

## 1. Basic installation

Target: Raspberry Pi Zero 2W, Raspberry Pi OS (Debian Bookworm), user `lastra`, project at `~/dashboard-Cutting-Gutting`, virtual environment at `~/fish-venv`.

### 1.1 Why this approach

Some libraries (`pygame`, `gpiozero`) need the native system libraries (SDL2 with KMSDRM support, GPIO with `lgpio`) to work in kiosk mode. A regular `pip install` in an isolated virtual environment installs generic wheels **without** that support. Installing everything system-wide makes reproducibility and specific version constraints, such as `pymodbus>=3.6,<4`, harder to manage.

**Chosen approach:** install libraries with native bindings through `apt`, create the virtual environment with `--system-site-packages` so it can access them, and use `pip` for pure Python libraries that require a specific version.

### 1.2 System update and apt packages

```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y \
  git \
  python3-venv \
  python3-pygame \
  python3-yaml \
  python3-serial \
  python3-paho-mqtt \
  python3-gpiozero \
  python3-lgpio
```

`python3-lgpio` is the recommended `gpiozero` pin factory on Bookworm. It avoids falling back to the experimental `NativeFactory` when no suitable pin factory is available.

### 1.3 Get the project

```bash
cd ~
git clone <repo-url> dashboard-Cutting-Gutting
cd ~/dashboard-Cutting-Gutting
```

Use the appropriate transfer method for your setup: Git clone, `scp`, USB drive, etc.

### 1.4 Create a virtual environment with access to system packages

```bash
python3 -m venv ~/fish-venv --system-site-packages
source ~/fish-venv/bin/activate
```

### 1.5 Install the remaining libraries with pip

```bash
pip install --upgrade pip
pip install "pymodbus>=3.6,<4"
```

Do **not** reinstall `pygame`, `PyYAML`, `pyserial`, `paho-mqtt` or `gpiozero` through pip: the virtual environment already sees the system packages through `--system-site-packages`.

### 1.6 Grant GPIO, serial and video access

```bash
sudo usermod -aG dialout,video,render,gpio lastra
```

Log out and back in, or reboot, for the new group memberships to take effect:

```bash
groups lastra
# Must include: dialout video render gpio
```

### 1.7 Verify the installation

```bash
python3 -c "import pygame; print('pygame SDL:', pygame.get_sdl_version())"
python3 -c "from gpiozero import Device; print('pin factory:', Device.pin_factory)"
python3 -c "import pymodbus; print('pymodbus:', pymodbus.__version__)"
```

Expected results:

- SDL matches the system version, rather than a separate version bundled in the virtual environment.
- The pin factory is `LGPIOFactory`, rather than `NativeFactory`.
- `pymodbus` satisfies `>=3.6,<4`.

### 1.8 Run main.py manually

Before configuring kiosk mode, check that the program starts from a normal console (desktop session, or SSH with a local display):

1. Review `config.yaml`: Modbus port, enabled devices, and the `mqtt`, `weather` and `dashboard` sections.
2. Run:
   ```bash
   cd ~/dashboard-Cutting-Gutting
   source ~/fish-venv/bin/activate
   python main.py --config config.yaml
   ```
3. Check the logs for Modbus and MQTT connections and JSON publication on `factory/cutting-gutting/scada/state`.

Proceed to kiosk mode only after this check succeeds.

---

## 2. Kiosk mode (automatic startup without a desktop)

### 2.1 Boot into the console

```bash
sudo raspi-config
```

Choose `System Options` → `Boot / Auto Login` → **Console Autologin**.

```bash
sudo reboot
```

After rebooting, check that no desktop processes are running:

```bash
htop
# Must NOT appear: Xwayland, labwc, wf-panel-pi, lxterminal
```

### 2.2 Access to graphics devices

```bash
sudo usermod -aG video,render,gpio,i2c,spi lastra
```

Section 1.6 already adds `video`, `render` and `gpio`. This command also adds `i2c` and `spi` if other peripherals need them.

Check that DRM devices exist:

```bash
ls -l /dev/dri
# Must list: card0, renderD128
```

### 2.3 KMSDRM rendering

For kiosk mode, SDL can be configured before importing `pygame`:

```python
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
```

`setdefault` gives priority to an environment variable already supplied by systemd. The current `dashboard.py` uses the SDL driver selected by its environment; it does not explicitly set this default or implement an automatic `fbcon` fallback. Set `SDL_VIDEODRIVER=kmsdrm` in the service environment when required by your installation.

### 2.4 Optional: disable headless screen sharing

If your Raspberry Pi OS Bookworm installation starts a headless Wayland compositor and VNC (`wayvnc`) in console mode, disable it when remote desktop access is unnecessary to free RAM and CPU:

```bash
systemctl list-units | grep -i vnc
sudo systemctl disable --now wayvnc.service
```

Adjust the service name to match the first command's output.

### 2.5 systemd service

```bash
sudo nano /etc/systemd/system/dashboard.service
```

```ini
[Unit]
Description=Dashboard Cutting/Gutting Production
After=multi-user.target

[Service]
Type=simple
User=lastra
WorkingDirectory=/home/lastra/dashboard-Cutting-Gutting
ExecStart=/home/lastra/fish-venv/bin/python3 /home/lastra/dashboard-Cutting-Gutting/main.py
Restart=on-failure
RestartSec=3
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

`ExecStart` must point to the virtual environment interpreter (`~/fish-venv/bin/python3`). systemd does not run `source activate`; supply the correct executable directly.

```bash
sudo systemctl daemon-reload
sudo systemctl enable dashboard.service
sudo systemctl start dashboard.service
```

### 2.6 Final checks

```bash
sudo systemctl status dashboard.service
journalctl -u dashboard.service -f
```

Example startup logs:

```
[DISPLAY] driver=KMSDRM resolution=1920x1080
[WELLPRO] WP8028ADAM ONLINE (Modbus 1)
```

```bash
htop
```

- No `Xwayland`, `labwc` or `lxterminal` processes.
- `python3 ... main.py` is the only significant display process.

To restart the service after changing code or configuration, without rebooting:

```bash
sudo systemctl restart dashboard.service
```

---

## 3. Enable the serial port for the RS485 HAT

The RS485 HAT uses the RPi hardware UART on GPIO14/TXD and GPIO15/RXD. On a fresh installation, the serial interface needs to be enabled; the full PL011 UART may also be assigned to Bluetooth.

### 3.1 Enable serial hardware using raspi-config

```bash
sudo raspi-config
```

Choose `Interface Options` → `Serial Port`.

- “Would you like a login shell to be accessible over serial?” → **No**. Otherwise, a getty process competes with Modbus for the port.
- “Would you like the serial port hardware to be enabled?” → **Yes**.

This adds `enable_uart=1` to `/boot/firmware/config.txt`.

### 3.2 Free the full UART by disabling Bluetooth

On the RPi Zero 2W, the main hardware UART (PL011, `ttyAMA0`) is assigned to Bluetooth by default. Only the mini-UART (`ttyS0`, less reliable at high baud rates) remains on the GPIO pins. To route the full PL011 UART to those pins for Modbus RTU:

```bash
sudo nano /boot/firmware/config.txt
```

Append:

```ini
dtoverlay=disable-bt
```

Then disable the service that manages Bluetooth over UART:

```bash
sudo systemctl disable hciuart
sudo reboot
```

### 3.3 Check after rebooting

```bash
ls -l /dev/serial0
# Must be a symbolic link to /dev/ttyAMA0

raspi-gpio get 14,15
# Must show GPIO 14/15 in ALT0 mode (TXD0/RXD0)
```

### 3.4 Test the serial link

With no device connected, perform a local loopback test: disconnect the HAT and jumper TX to RX on the connector.

```bash
python3 -c "
import serial, time
s = serial.Serial('/dev/serial0', 9600, timeout=1)
s.write(b'test')
time.sleep(0.2)
print(s.read(10))
"
```

With the RS485 HAT and a device connected to the bus, use `test_modbus_slave.py` (section 4.2) to verify communication end to end.

### 3.5 Configure the HAT and config.yaml

- Check the HAT's **120 Ω termination resistor** jumper or DIP switch. Enable termination only at a physical end of the RS485 bus.
- If the HAT controls DE/RE direction automatically, no additional GPIO is needed. For manual direction control, wire and configure the dedicated DE/RE pin.
- Set the enabled serial port in `config.yaml`:
  ```yaml
  modbus_port: /dev/serial0
  ```
- Check that user `lastra` belongs to `dialout` (section 1.6) and can open `/dev/serial0`.

---

## 4. Development and testing tools

These scripts run on a **development PC**, with a USB-RS485 adapter connected to the same bus as the devices.

### 4.1 simulator — Modbus RTU simulator

On Windows, launch the `simulator` executable. Its configuration file is `config.yaml` in `/dist`.

The GUI simulates enabled devices in `config.yaml` that are not listed in `REAL_DEVICES`. This lets you test `main.py` without connecting every physical device.

<!-- **simulator.py configuration (top of the file):**

```python
# Physical devices on the bus — excluded from the simulator
REAL_DEVICES: set[str] = {"gutting_left"}
```

**Start with a virtual serial pair** to test alongside main.py on the same machine using socat: -->

```bash
# Linux/RPi only
sudo apt install socat
socat -d -d pty,raw,echo=0 pty,raw,echo=0
# Example output: /dev/pts/3  and  /dev/pts/4
# → simulator on /dev/pts/3, config.yaml modbus_port: /dev/pts/4
```

In the GUI:

- **Serial port**: select the USB-RS485 adapter's COM or tty port.
- **Input Registers**: supplied by the simulator and read by the master.
- **Holding Registers / Coils**: read-only fields showing what `main.py` has written.
- **Active on bus** checkbox: uncheck it to stop the slave responding and simulate a missing device.

> [!NOTE]
> If a physical device is already present on the Modbus bus, disable its simulated counterpart in the application. Otherwise, address collisions may cause it to appear offline in the dashboard.

### 4.2 test_modbus_slave.py — Read a gutting device directly

Reads the gutting device registers once per second (slave 3 by default) and prints them in the terminal. Use it to check RS485 communication without running `main.py`.

```bash
python test_modbus_slave.py
```

Adjust these values at the top of the file if necessary:

```python
client = ModbusSerialClient(port="/dev/serial0", ...)  # or "COM3" on Windows
DEVICE_ID = 3  # slave address of the device under test
```

Typical output:

```
RPM blade/w1/w2 : 2450 / 1200 / 1180
Motor trip/on   : 0 / 1
Uptime (s)      : 3742
FW version      : 0x236
```

---

## 5. Operation and reference

### 5.1 Ecava integration — only two JSON tags

**State tag** (RPi → Ecava):

```text
IGX tag : machine_state_json
Topic   : factory/cutting-gutting/scada/state
Direction: MQTT Subscriber → tag IGX
Type    : string
```

The RPi publishes all values in one retained JSON message:

```json
{
  "timestamp": 1784700000,
  "rpi": {
    "cip": {
      "gutting_left": {
        "enable": true, "on_ms": 500, "off_ms": 8000, "output": false
      }
    }
  },
  "devices": {
    "gutting_left": {
      "connected": true,
      "values": {"rpm_blade": 2450, "motors_trip": 0},
      "parameters": {"eject_delay_ms": 200, "eject_enable": 1}
    }
  }
}
```

**Command tag** (Ecava → RPi):

```text
IGX tag : machine_command_json
Topic   : factory/cutting-gutting/scada/command
Direction: tag IGX → MQTT Publisher
Type    : string
Retain  : false
QoS     : 1
```

CIP command:

```json
{"target": "cip", "device": "gutting_left",
 "parameters": {"enable": 1, "on_ms": 500, "off_ms": 8000},
 "timestamp": 1784700000000}
```

Modbus command:

```json
{"target": "modbus", "device": "gutting_left",
 "parameters": {"eject_enable": 1, "eject_delay_ms": 200},
 "timestamp": 1784700000000}
```

RPi acknowledgement topic: `factory/cutting-gutting/scada/ack`.

The `timestamp` makes each command value unique so Ecava publishes successive commands even when their parameters are identical.

### 5.2 HTML interface (ecava_machine_control.html)

The page reads the JSON state directly. Commands must be Base64-encoded before calling IntegraXor's `setTag()`:

```javascript
getTag("machine_state_json")
setTag("machine_command_json", btoa(JSON.stringify(command)))
```

The RPi automatically detects and decodes `base64(JSON)`. It also accepts raw JSON sent from MQTT Explorer or another MQTT client.

The `*_actual` and `*_cmd` keys in JavaScript are internal UI identifiers. They are **not** additional tags to create in Ecava.

The operator interface is in English, including connection status, validation messages, break settings and counter reset controls.

### 5.3 Safety and Modbus

- MQTT commands are non-retained.
- Each value is validated before writing.
- Modbus registers are read back after writing.
- Only one thread accesses RS485.
- Waveshare CIP outputs are locked OFF.
- The supervisor commands WELLPRO outputs OFF at startup and shutdown.
- Input Registers are read every second.
- Parameters are read every 10 seconds.

### 5.4 Pygame production dashboard

#### Choose and launch a dashboard

All five layouts run through `main.py` and share the same configuration and machine connections. Select the layout with `--dashboard`; omitting this option selects `1`.

From the Raspberry Pi terminal, activate the virtual environment:

```bash
cd ~/dashboard-Cutting-Gutting
source ~/fish-venv/bin/activate
```

If `dashboard.service` is running, stop it before launching a foreground instance so that only one application accesses the display and machine connections:

```bash
sudo systemctl stop dashboard.service
```

Run **one** of these commands:

| Layout | Description | Command |
| --- | --- | --- |
| `1` (default) | Standard production dashboard | `python3 main.py --config config.yaml --dashboard 1` |
| `2` | System overview with mirrored left/right production panels | `python3 main.py --config config.yaml --dashboard 2` |
| `old` | Previous dashboard layout | `python3 main.py --config config.yaml --dashboard old` |
| `light` | Minimal production dashboard with a dark theme | `python3 main.py --config config.yaml --dashboard light` |
| `cycle` | Operation / Maintenance: touch anywhere to switch screens (no automatic rotation) | `python3 main.py --config config.yaml --dashboard cycle` |

For a windowed display in a graphical session, append `--windowed`:

```bash
python3 main.py --config config.yaml --dashboard 2 --windowed
```

Append `--no-mqtt` to disable MQTT for that run. This option does not disable Modbus or GPIO. To switch layouts, stop the foreground process with **Ctrl+C**, then run the desired command. To return to the configured service after stopping the foreground process:

```bash
sudo systemctl start dashboard.service
```

#### Select the layout used at startup

To choose which dashboard starts automatically, edit the `ExecStart` command in `dashboard.service` and add `--dashboard` followed by the desired layout (`1`, `2`, `old`, `light` or `cycle`). Open the service file with:

```bash
sudo nano /etc/systemd/system/dashboard.service
```

For example, append `--dashboard cycle` to the existing `ExecStart` line to start the touch-controlled dashboard. If a `--dashboard` option is already present, replace its value. Save the file, then run the `daemon-reload` and restart commands below. The service must also be enabled to start at boot:

```bash
sudo systemctl enable dashboard.service
```

Alternatively, set the command through a systemd override. If an override already defines `ExecStart`, update it because it takes precedence over the main service file:

```bash
sudo systemctl edit dashboard.service
```

For example, use the rotating dashboard with the installation paths from this README:

```ini
[Service]
ExecStart=
ExecStart=/home/lastra/fish-venv/bin/python3 /home/lastra/dashboard-Cutting-Gutting/main.py --config /home/lastra/dashboard-Cutting-Gutting/config.yaml --dashboard cycle
```

The empty `ExecStart=` clears the original command. Replace `cycle` with `1`, `2`, `old` or `light` as needed, then apply the change:

```bash
sudo systemctl daemon-reload
sudo systemctl restart dashboard.service
sudo systemctl status dashboard.service
```

#### Displayed information and screenshots

The English dashboard emphasizes operator KPIs: fish/minute, people present, Good, Bad and Belly ejections. Each gutting machine has a rolling productivity graph. Motor trips trigger a red banner, while RPM remains visible in the machine cards. The compact CIP area shows only the four WELLPRO CIP outputs. Water and electricity appear at the bottom with icons and daily/monthly consumption.

Cutting machine feedback reserves WELLPRO inputs DI_05 (`cutting_motors_on`) and DI_06 (`cutting_motors_trip`), disabled until wired. DO_04 is the Water Intake CIP output. Its status appears near CIP, and a cutting motor trip enters the global red alarm banner. Match the terminals and polarity to the actual wiring.

Throughput is calculated from changes in `fish_counter` over `dashboard.productivity_window_s`. To display staffing from Modbus, add `people_count` to the chosen device's `input_registers`, then configure `dashboard.people_device` and `dashboard.people_key`.

Good, Bad and Belly are displayed as percentages of the corresponding total fish count, with the raw count below each percentage. The same calculation is used for the overall total and each gutting machine separately.


When the dashboard is launched in the foreground from an interactive SSH session, press **Space** in that terminal to save a screenshot immediately; Enter is not required. The same shortcut still works from a keyboard connected to the display.

When the dashboard runs as a systemd service, its standard input is not connected to SSH. Trigger a screenshot with:

```bash
sudo systemctl kill --signal=SIGUSR1 --kill-who=main dashboard.service
```

Files are written as timestamped PNGs to `dashboard.screenshot_dir` (`screenshots/` by default, relative to the service working directory). A confirmation appears for three seconds and the full path is written to the service log. Use `journalctl -u dashboard.service -n 20` to retrieve that path remotely.

### 5.5 Water and electricity meters

The installed models are **Acrel ADL400-D** (`electricity_meter`) and
**DAE U-100B** (`water_meter`). Both remain disabled until commissioned.
Their slave IDs are editable in `config.yaml`:
`devices.electricity_meter.slave` (currently 10) and
`devices.water_meter.slave` (currently 11). These values do not change the
physical meter's address. Set the YAML to match the actual device.

For Acrel, read-only FC03 telemetry follows the published ADL400 table:
import energy at 0x000A (uint32, 0.01 kWh), total active power at 0x016A
(int32, 0.0001 kW), PT/CT ratios at 0x008D/0x008E. Words are MSW first.
The reader applies PT x CT and publishes `power_kw` and `energy_total_kwh`.
Compare readings with the installed meter display/manual before enabling it
in production, since register maps can vary by revision.
Source: <https://www.acrelenergy.com/uploads/file/adl400-manual.pdf>.

DAE U-100B has integrated RS485 Modbus RTU at **9600 baud, 8N1**; the
default address is the last two serial-number digits, according to its datasheet.
Set `devices.water_meter.slave` to the actual address derived from the SN or
configured on the meter, avoiding addresses already used on this bus.
U-100B uses US gallons/GPM; U-100BM is the metric display variant.
The U-b Modbus Reference 1.2b specifies FC03 telemetry with integer data,
MSW first: flow at 0-1, positive cumulative volume at 2-3, combined
information/temperature at 6 (high/low byte), pressure at 7 (0.001 MPa), and
diagnostic code at 8. The working meter script confirms reverse volume at 4-5
and signed int32 flow at 0-1. Each poll uses one FC03 request with
`address=0, count=9` (registers 0 through 8); separate requests fail on the
installed meter. These registers are configured in `config.yaml`.
The reader also splits register 6 into `water_info` and `water_temperature_c`.

The configured P1 assumption is US gallons/GPM: flow raw x 0.01 GPM x
3.785411784 gives `flow_l_min`; cumulative raw x 1 US gal x 0.003785411784
gives `water_total_m3` (and `water_reverse_m3` for reverse volume).
If P1 is metric, change the respective scales to
0.016666666666666666 (0.001 m3/h to L/min) and 0.001 (m3).
Compare against the LCD before enabling `water_meter`; its slave ID must
match the installed meter. Daily/monthly consumption is not the lifetime total.
Source: <https://daecontrol.com/wp-content/uploads/2026/06/U-b-Modbus-Reference-1.2b.pdf>.

Ecava shows the meter models and Acrel's cumulative import index.
The existing MQTT JSON includes the decoded readings without new Ecava tags.
Daily/monthly consumption is not the cumulative index: those fields stay `null`
(`--` in dashboards) until period tracking or meter-specific history is added.

### 5.6 Time, weather and rate per worker

The dashboard displays a large clock. By default, the lightweight `WeatherManager` thread calls Open-Meteo every 10 minutes using the coordinates in `weather`, retrieving `temperature_2m` and `weather_code`. No API key is required. The supplied coordinates are for Taiping; replace them if the machine is elsewhere.

Weather can also be supplied through `mqtt.weather_topic` (default: `factory/cutting-gutting/weather`). The payload can be `{"temperature_c":27.4,"condition":"cloudy"}` or a plain temperature. Retained messages provide a value at startup.

Rate per worker is calculated in real time as `total_fish_per_minute / people_present`. It shows `--` when the people count is missing or zero. Until a Modbus register is available, publish the count as a retained message on `factory/cutting-gutting/people_count`, either as a scalar (`7`) or JSON (`{"people_count":7}`).

### 5.7 Breaks and counter reset

The four default break times are defined in `schedule.breaks`. Ecava sends updates with a `target: system` command. The RPi sorts and validates them, then saves them to `runtime_settings.json`. Pygame displays the next break and time remaining, automatically moving to the first break of the following day after the final break.

Ecava's reset command captures current counters as software offsets. It resets displayed statistics and graphs without writing Modbus registers or changing CIP settings. Offsets persist and are included in the MQTT state JSON.

### 5.8 Quick troubleshooting

| Symptom | Likely cause | Action |
|---|---|---|
| `pygame.error: kmsdrm not available` in desktop mode | The compositor already owns the DRM device | Switch to Console Autologin (section 2.1) |
| `kmsdrm not available` even in console mode | pygame uses bundled SDL2 in a virtual environment without `--system-site-packages` | Repeat sections 1.2–1.4 |
| `fbcon not available` too | `/dev/dri` is missing or the KMS overlay is disabled | Check `dtoverlay=vc4-kms-v3d` in `/boot/firmware/config.txt` |
| `PinFactoryFallback` → `NativeFactory` | Missing `lgpio` / `RPi.GPIO` / `pigpio`, or an isolated virtual environment | Install `python3-lgpio` (section 1.2) and recreate the environment with `--system-site-packages` |
| No Modbus communication on `/dev/serial0` | UART is disabled or still assigned to Bluetooth | Repeat sections 3.1–3.3; check `dtoverlay=disable-bt` and that `hciuart` is disabled |
| `PermissionError` on `/dev/serial0` or `/dev/ttyAMA0` | The user is not in `dialout` | Run `sudo usermod -aG dialout lastra`, then log in again |
| RAM usage grows over several days | A leak in Modbus/MQTT reconnection logic outside `dashboard.py` | Inspect retry loops in `main.py` and the shared state module |


### People per machine (cycle dashboard)

The statistics page shows PEOPLE PRESENT for LEFT and RIGHT. Publish a complete
reading on the configured MQTT `people_topic` (default
`factory/cutting-gutting/people_count`):

```json
{"left": 4, "right": 3}
```

Both values must be non-negative JSON integers. The system page uses their sum
for PEOPLE and the total rate per worker. Missing or invalid readings are not
assumed to be zero. The display shows `--` when no per-machine count is available.
It can also read `people_count` (or the existing presence aliases) from each
side's vision/gutting device. Legacy global payloads (`7`, `{"people_count": 7}`,
`{"workers": 7}`) still work; a new global-only reading clears the previous MQTT
per-machine breakdown. No equal split of a global total is inferred.


### WELLPRO WP8028ADAM commissioning

The WELLPRO is the Modbus RTU I/O module on the shared RS485 bus, at address
**1**, **9600 8N1**. The module defaults to these settings. Before connecting
both devices to the bus, set the HSCS-380 (15 W) dehumidifier to **2** and check
that FC03 at address 0 returns four words from slave 2. The high byte of word 1
should report address 2. The supervisor reads the dehumidifier configuration
over Modbus. Apply the address on the device during commissioning.

| Input | Function | Output | Function |
|---|---|---|---|
| DI_01 | People LEFT + | DO_01 | CIP gutting left |
| DI_02 | People LEFT - | DO_02 | CIP cutting |
| DI_03 | People RIGHT + | DO_03 | CIP gutting right |
| DI_04 | People RIGHT - | DO_04 | CIP water intake |
| DI_05 | Cutting motors ON, disabled until wired | DO_05–DO_08 | Spare, driven off |
| DI_06 | Cutting motors TRIP, disabled until wired | | |

In `gpio.inputs` and `gpio.cip`, `pin` is the zero-based Modbus offset within
its own input or output bank. The supervisor uses FC02 for inputs and
FC15 (0x0F) for outputs. Wire using the module's terminal markings and
electrical diagram. Verify input polarity and the output interface against the
actual solenoid loads before enabling CIP. [WELLPRO WP8028ADAM manual](https://eletrodex.org/eletrodex/Loja_Tray/Datasheets/PlacasModulos/Modulos/WellPro/WP8028ADAM.pdf)

The supervisor commands the outputs off before starting the CIP cycles, before
resuming after a communication failure, and during normal shutdown. Software
cannot guarantee de-energization if the RS485 link is lost. CIP timing and
the sampling of buttons depend on the time needed for the other Modbus requests.

Each side's people counter starts at zero when the supervisor starts. Hold a
button until the press is registered, then release it. The minimum stable input
time is 100 ms. Holding the button produces one count. A button held at startup
or reconnection is ignored until released and pressed again. The dashboards and
MQTT/Ecava use `rpi.people_gpio` and `rpi.people_gpio_total`. If the module goes
offline, both counts display as unknown until valid samples are available.

### CIP durations: seconds in configuration and operator screens

Ecava ON/OFF fields and all Pygame dashboards show **seconds (s)**.
The WELLPRO configuration uses `on_s` and `off_s`, for example:

```yaml
cip:
  gutting_left: {pin: 0, active_high: true, enable: true, on_s: 2, off_s: 10}
```

Default durations: ON 2 s = 2000 ms; OFF 10 s = 10000 ms. Accepted range: 0.1–60 seconds,
with up to three decimal places. Modbus CIP bounds use `min_s`/`max_s`
in YAML; the loader converts these to native register units.
The MQTT/Modbus protocol and GPIO scheduler retain integer milliseconds
(`on_ms`/`off_ms`); Ecava converts on read/write. Do not send seconds under
an `_ms` key. Legacy GPIO configuration with `_ms` is still readable, but
do not specify both units for the same duration. Ejection timings remain ms.


### Belt speed telemetry and replacement VFD profiles

Two drives are configured in `config.yaml`: `vfd_infeed` uses the Schneider
ATV320U07N4C profile (Belt Infeed, proposed slave 8), and `vfd_pocket` currently
uses the Fuji FRENIC Mini C2 profile (Belt Pocket, proposed slave 9).
Set each drive's Modbus address and match the existing RTU bus: 9600 baud, 8N1.
These IDs are proposals; change `slave` if the installed addresses differ.
This implementation only reads speed; no VFD commands or setpoints are exposed.

The `device_profiles` section stores both register maps without creating extra
slaves. Change only `devices.vfd_pocket.profile` to select the replacement:

```yaml
devices:
  vfd_pocket:
    profile: frenic_mini_c2  # change to atv320 when repaired
    slave: 9
```

Reload by restarting the supervisor after editing the YAML. The same
`vfd_pocket` MQTT/device name, slave address, and calibration settings remain.
The loader copies the selected profile, then applies device-local settings.
Unknown profile names are rejected at startup. Deploy `config_loader.py` and
`modbus_manager.py` with this YAML; the old loader does not support profiles.

**Schneider profile:** FC03 reads logical addresses **3202 (RFR)**, signed 16-bit, 0.1 Hz, and
**8604 (RFRD)**, signed 16-bit, 1 RPM. Use these addresses directly in pymodbus;
do not subtract one or add a 40000 register prefix. The separate
`telemetry_holding_blocks` / `telemetry_holding_registers` mappings are polled
every cycle and are not part of writable `holding_registers`.
Schneider documents both speed variables here:
<https://www.se.com/it/it/faqs/FAQ000268509/>.

**Fuji profile:** FC03 reads **M09 = 0x0809 = 2057**, an unsigned 16-bit
output-frequency value in **0.01 Hz** (5000 means 50.00 Hz).
Group M is 0x08 and the low byte is the decimal function-code number.
This profile reads frequency only; motor RPM remains unavailable (`--`).
On the Fuji keypad set `y01` to the configured slave (currently 9),
`y04=2` (9600 baud), `y05=0` (8 data bits), **`y06=3`** (no parity,
one stop bit) and `y10=0` (Modbus RTU). `y06=0` means two stop bits in RTU
and does not match this bus. This software does not write these drive settings.
Fuji sources: [RS-485 manual, tables 3.2 and data format 22](https://americas.fujielectric.com/files/RS-485_Users_Manual_24A7-E-0082.pdf),
[C2 communication supplement, M09 support](https://fujielectricspain.com/wp-content/uploads/2023/08/FRENIC-MEGA_Eco_Multi_Ace_MiniC2-RS-485-User_s-Manual-Supplement-versionFRENIC-MiniC2_a-1.pdf),
[C2 link function settings](https://www.fujielectric.com/products/drives_inverters/ac_drives_lv/product_series/frenic-mini-c2_download__pr1.html).

Ecava displays Infeed estimated **motor RPM**, both output frequencies in Hz,
and Pocket speed in **pocket/min**. With the ATV320, motor RPM is estimated by the drive, not a
measurement of conveyor roller RPM. To calibrate Pocket, set
`devices.vfd_pocket.pockets_per_motor_revolution` to the effective number of
pockets advanced per motor revolution, including reduction/transmission ratios.
For a wheel advancing N pockets per wheel turn and a reduction G motor turns
per wheel turn, this factor is N/G. The calculation is
`abs(motor_rpm) * pockets_per_motor_revolution` (one decimal place).
For the frequency-only Fuji profile, set
`devices.vfd_pocket.pockets_per_min_per_hz` to a calibrated coefficient:
`pocket/min = frequency_hz * pockets_per_min_per_hz`. For example, a measured
174 pocket/min at 50 Hz gives 3.48; this is an example, not the installed belt's
calibration. Frequency does not account for motor slip, so verify against actual
pocket motion. An RPM coefficient alone cannot supply Fuji motor speed.
When motor RPM and its coefficient are available, that conversion takes
priority; otherwise the Hz coefficient is used if configured. Keep both
calibration fields outside the profiles so drive swaps do not erase them.
Until the applicable factor is known, leave it `null`: Pocket speed remains `--`, and
Ecava indicates that calibration is pending. Offline VFD readings also show `--`.
The default cycle dashboard shows Belt Pocket speed on Operation.
The existing MQTT SCADA JSON automatically includes both VFD devices;
no new Ecava tags are needed. Deploy the updated Python/config and HTML to use
the feature. The Python simulator supports both telemetry registers; an older
prebuilt `simulator.exe` needs rebuilding to include these changes.

### Productivity target (Operation)

Ecava Machine Control exposes a common LEFT/RIGHT target in **fish/min** under
Production schedule. Apply an integer from 0 to 10000; **0 hides the line**
(default). This is a visual production goal, not a motor/VFD speed command.
The RPi stores it in `runtime_settings.json` and publishes
`rpi.productivity_setpoint` in the existing SCADA JSON state. Both Operation
speed graphs show an orange target line; their shared scale includes the target.
The existing SCADA command JSON accepts:
`{"target":"system","device":"rpi","parameters":{"productivity_setpoint":250}}`.
Deploy both the RPi Python changes and the updated Ecava HTML to use this setting.

If a side stays strictly below the productivity target for more than 60 continuous
seconds, its Operation productivity number blinks red once per second. Monitoring
continues on Maintenance. Reaching the target, disabling/changing the target,
resetting counters, or losing that side's vision connection resets the timer.
Each side is monitored independently.

### Windows simulator and executable

The Tk simulator uses the datastore API from PyModbus 3.11.3. Install its
dedicated dependencies rather than installing the latest PyModbus:

```powershell
python -m pip install -r requirements-simulator.txt
python .\simulator.py
```

Build the executable with the fish/Modbus application icon:

```powershell
python -m PyInstaller --noconfirm simulator.spec
Copy-Item config.yaml dist\config.yaml
```

Keep the editable YAML beside `dist\simulator.exe`. Invalid register entries
report their YAML path at load time. The `coils` map belongs directly under
the device, alongside `holding_registers`, not inside it.

### Water Intake CIP

Water Intake (water admission) uses WELLPRO **DO_04**. Like the other CIP channels, it defaults to enabled, 2 s ON / 10 s OFF. Configure `gpio.cip.water_intake` in `config.yaml`. All dashboard variants and both Ecava pages expose the fourth channel.

State: `rpi.cip.water_intake` in the retained SCADA state JSON. Command on `factory/cutting-gutting/scada/command`: `{ "target": "cip", "device": "water_intake", "parameters": { "enable": 1, "on_ms": 2000, "off_ms": 10000 } }`. Direct commands also use `factory/cutting-gutting/cip/water_intake/set`. Ecava operator values are seconds; MQTT uses milliseconds.

In the Python simulator, the WELLPRO tab emulates Modbus address 1. Toggle the DI values and observe the DO values written by the supervisor. The separate CIP / People (local) tab runs standalone cycles without serial traffic.

### Diagnose people-count buttons

With the supervisor running, use `journalctl -u machine-supervisor.service -f`
and check that each button logs the expected `[PEOPLE]` name, side and delta.
For raw input changes, stop the supervisor and run
`python diagnose_people_gpio.py --config config.yaml --duration 30` from the
project directory with its virtual environment active. On the WELLPRO this
monitor only sends FC02 reads on the configured RS485 port. Use the terminal
mapping above to compare the input, application log and displayed counter.


## HSCS-380 dehumidifier (15 W)

`devices.dehumidifier` is configured at slave 2 on the shared 9600 8N1 bus.
The Windows commissioning port COM14 is not used on the RPi: polling uses
`machine.modbus_port` (currently `/dev/serial0`). Set the physical dehumidifier to address 2 before connecting the WELLPRO at address 1.
Read-only FC03 polling reads exactly four words at address 0 every cycle:

- 0: high byte = start humidity H1, low byte = stop humidity H2 (82/70 confirmed).
- 1: high byte = reported address, low byte = baud code (0/1/2 = 2400/4800/9600).
- 2: raw diagnostic, possibly an alarm word; its meaning remains unconfirmed.
- 3: high byte = temperature °C, low byte = humidity % RH, based on field captures.

The collector publishes the original words plus decoded fields in
`devices.dehumidifier.values` in the existing MQTT SCADA JSON. Fish-AWS and the
bundled Ecava control page display measurements, thresholds and raw diagnostics.
No local RPi dashboard card or writable Modbus parameters are added.
A nonzero diagnostic produces an unconfirmed warning; zero does not certify
absence of alarms. `running` and `fault_code` remain null until identified.
An unsuccessful poll sets `connected` false; the Ecava card hides its old values.
Registers beyond 3 are not polled. No hardware validation has been performed
by the automated tests; decoding is checked against the supplied captures.


The `cycle` layout starts on **Operation** and stays on the selected screen.
Tap anywhere to switch to **Maintenance**, then tap again to return. A left mouse
click works too. There is no timed rotation; production monitoring continues on
both pages. Touch-generated mouse duplicates are ignored, with a 250 ms debounce.
