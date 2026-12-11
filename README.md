# K40 Laser Buddy (`k40-laser-buddy`)

A Linux / Raspberry Pi project for controlling a K40 laser cutter over a network from LightBurn or other software, with a dashboard and webcam monitoring inside the cutter. Supports Lihuiyu M2/M3 Nano controllers through a queued-job workflow.

The Raspberry Pi **receives job code directly over the network from LightBurn or other compatible software**, and also accepts **uploaded G-code and Ruida RD (`.rd`) files**. Incoming jobs enter a persistent queue. The Pi performs post-processing and translates supported commands into **Lhymicro-GL**, the language used by the stock Lihuiyu M2/M3 Nano controller, using the external MeerK40t dependency. It then manages job execution and sends the resulting controller packets **directly over USB from the Pi to the laser cutter**.

The current direct G-code connection uses a GRBL-compatible TCP capture interface: receiving a transfer queues the job for preparation and execution on the Pi. The dashboard brings post-processing settings, Start, Abort, rerun, job history, camera monitoring, and controller status together. Receiving code is not the same as immediately executing each incoming command.

> **Never operate the laser cutter unattended.** Network access gives you flexibility in where you control the machine; it does not make unattended operation safe. An operating laser cutter can start a fire or cause serious injury. Use common sense—stay nearby and able to intervene immediately. A webcam is a monitoring aid, not a substitute for direct supervision.

**Experimental hardware-control software and design reference—not a certified machine control or safety system.** Read the [hazard and liability disclaimer](#laser-hazards-assumption-of-risk-and-liability-disclaimer) before connecting hardware.

[User guide](USER_GUIDE.md) · [G-code specification](GCODE_REFERENCE.md) · [API/MCP reference](API_AI.md) · [Validation](VALIDATION.md) · [Roadmap](TODO.md)

## What it does

- Receives job code directly from LightBurn or other compatible software over the network, alongside manual file uploads, into a persistent queue.
- Converts supported G-code and Ruida RD files into Nano commands using MeerK40t.
- Provides an optional Ruida UDP pathway for receiving jobs into the queue and preparing them for Nano execution.
- Runs prepared jobs through one USB worker, with Start, Abort, rerun, and execution history.
- Shows a Pi CSI camera stream with persistent rotation and horizontal/vertical flip settings for camera mounting orientation. Disabling the camera hides its panel and releases the space for the queue.
- Supports Lihuiyu Nano **M2 and M3** board profiles for laser control, with front-panel power control available for both.
- Supports optional **PWM laser-power control on compatible M3 boards**, when the board capability and physical power-control wiring are configured for it.
- Provides **measured-current power calibration**: record tube current at known PWM settings, then use the calibration to map requested power to a target current and the corresponding PWM control value. Choose a lookup table or a simpler two-line calibration, with configurable normal and overdrive limits. Tube current is the output proxy; optical power is not measured.
- Offers normal XY homing and an optional laser-off return to the job's starting zero after completion.
- Flags negative positions and positions beyond configured bed dimensions with yellow advisory warnings.
- Stores calibration presets for backlash and other experimental compensation factors; these settings are available for development but are not yet applied to motion.
- Records optional air-assist and exhaust hardware, connection type, and port settings. Accessory switching is not implemented; G-code air-assist commands currently require external/manual handling or are rejected.
- Exposes REST and optional authenticated MCP access for configuration, actions, and diagnostics.

## Workflow

```text
LightBurn / compatible software network transfer ─┐
                                                 ├→ Queue → Post-process / translate
G-code / Ruida RD file upload ─────────────────────┘                  ↓
                                                      Start → Pi USB → K40 Nano
                                                                    ↓
                                                      Finishing → Completed

Original / compiled plan / EGV downloads are available from the queue.
```

By default, receiving a job does not run it. Software laser permission is disabled on first startup. Later worker restarts restore the saved setting; faults clear permission unless an explicitly configured automation subsequently re-enables it. Front-panel power is the preparation default, and all six dangerous automation options default to false.

**Prepare Nano: Post-processing Settings** lets you review power handling, input scaling, M4 conversion, and the end-of-job action. **Commanded Return to Home** means a laser-off move to the job's starting zero; it does not run the limit-switch homing routine. **Stay at Endpoint** leaves the head at the file's final position.

A completed prepared job offers **Start Rerun** using its saved plan. Re-preparing a completed job keeps the same queue entry, records the previous run, and changes the button to **Start**.

## Supported paths

| Input or feature | Current scope |
| --- | --- |
| G-code files / GRBL TCP | Supported subset; capture, prepare, then execute on the Pi |
| Ruida RD files / UDP | Implemented job capture, queued preparation, and translation to Nano commands |
| EGV/raw upload | Storage and inspection; execution of an exported EGV depends on its matching locally archived plan; arbitrary EGV is not a general execution path |
| M2 / M3 selection | Manual configuration; shared USB identity does not identify the board model |
| M3 PWM | Encoded through the upstream driver; machine-specific electrical calibration remains necessary |
| Rotary | Saved mode and Y scaling; normal XY homing still involves Y and is not X-only |
| Air assist / exhaust | Inventory/settings only; no accessory output driver |
| Backlash / ignition / experimental compensation | Stored settings, not applied to motion |

See the [user guide](USER_GUIDE.md) for exact operating behavior and limitations. DragonDrop and layer-boundary front-panel power prompts are not integrated.

## Requirements and setup

The development setup uses a Raspberry Pi 3B+, a 64-bit Trixie-based Linux system, Python 3.13, an OV5647 CSI camera, and an M3 Nano. This is a tested reference setup, not a claim of universal compatibility. M2 operation and other machines require their own validation.

**Camera orientation:** In **Configuration → Camera**, save 0°, 90°, 180°, or 270° clockwise rotation and optional horizontal/vertical flips. For an upside-down mount, start with 180°. Settings persist across restarts and apply to the dashboard and MJPEG stream. See [camera rotation and mirroring](USER_GUIDE.md#camera-rotation-and-mirroring).

**Camera compatibility:** Camera monitoring was tested with an **OV5647 CSI camera on Raspberry Pi running Trixie 64-bit**. The implementation uses Picamera2; other CSI cameras supported by that stack are expected to be usable, but have not been tested with this project and must support its capture configuration. Compatibility with Raspberry Pi OS alone does not guarantee compatibility with this camera service. General support for common USB webcams is a planned extension; a generic USB-camera capture backend is not currently implemented.

**MeerK40t 0.9.9100 is the required, tested baseline for this snapshot. Obtain it from the [upstream MeerK40t project](https://github.com/meerk40t/meerk40t).** It is not vendored here; other versions have not been established as compatible. The worker also uses external **K40 Whisperer 0.71** transport code from the Scorch Works project; see [upstream attribution](THIRD_PARTY.md).

Start with [Installation and deployment](USER_GUIDE.md#components-and-installation-scope). The checked-in service units and deployment scripts contain reference-machine paths and account names. Adapt and review them before installation; they are not a universal installer.

> **Network security is your responsibility.** At this point, system-wide access controls are not built into this solution. Its dashboard and laser-control connectors must be protected by the user. The optional MCP/API bearer key protects only selected endpoints; it does not secure the whole system. Restrict access with appropriate firewall rules and network isolation, and add authentication and encrypted transport where needed. Unauthorized or malicious access could operate your equipment and cause injury, fire, or property damage. Do not expose this system directly to the Internet.

The portal normally listens at `http://<pi-address>:8080/`. G-code capture uses TCP **2323**. No service should be exposed directly to the public Internet. Optional MCP/API bearer authentication does not protect every browser or connector endpoint.

> **Camera mounting warning:** Keep the camera, mount, and cables out of the laser beam path and its full travel envelope. Damage to your equipment is a consequence of your own actions and not the responsibility or fault of the authors or contributors of this project.

## Defaults and configuration

The portal manages `machine-config.json` under its configured data directory. Machine configuration can also be read or written through `/api/v1/machine-config`.

| Setting | Default |
| --- | --- |
| Bed size | 300 × 200 mm |
| Active machine mode on a new installation | Flatbed |
| Power control | Front panel |
| G-code S maximum | 1000 |
| Y scale | 1 |
| End-of-job action | Commanded Return to Home: job starting zero |
| PWM request mapping | 0–100% requested → 0–19 mA target → inverse calibration LUT |
| Requests above 100% | Disabled |
| Dangerous automation options | All disabled |

Bed warnings use a 0.1 mm tolerance and are advisory; they do not know a complete physical start offset or prevent overtravel. PWM mapping defaults are development-machine assumptions, not a tube rating or a calibration transferable to another cutter. See [power calibration](POWER_CALIBRATION.md).

## Laser hazards, assumption of risk, and liability disclaimer

> **DANGER — CLASS IV / CLASS 4 LASER HAZARDS**
>
> A K40 laser cutter, like other laser cutters, uses a concentrated beam of light to heat and cut material. Materials processed in a K40 can be combustible or capable of smoldering and igniting. **Laser cutting is inherently dangerous, with or without this software integrated into your workflow.** The beam can ignite the workpiece, debris, or nearby materials; operation requires continuous supervision.
>
> The cutter itself presents a range of potential hazards: **air assist can fan existing flames; inadequate ventilation or extraction can allow hazardous cutting fumes to accumulate; high-voltage components can cause lethal electric shock; exposed or inadequately shielded beams can cause severe eye and skin injury; and missing, bypassed, or ineffective interlocks can permit dangerous exposure or operation.** Air assist does not replace fire supervision, and ventilation does not make every material suitable for laser cutting.
>
> **Even a fraction of a second of exposure to the cutting beam of a CO2 laser can cause severe skin burns. Direct beam exposure or hazardous reflections can cause severe, permanent eye injury. Use all required personal protective equipment (PPE) throughout operation, including laser-protective eyewear rated for the laser wavelength and exposure hazard where required. PPE does not replace an enclosed beam path, effective interlocks, or proper operating procedures.**
>
> Build quality can vary. Fire, laser exposure, fumes, high voltage, unexpected motion, and control failures can cause serious injury, property damage, or death. **These hazards are part of operating the laser cutter in the first place, independently of this software. By choosing to operate it, you take responsibility for understanding and addressing them.**
>
> This solution is provided **free of charge as a concept and design example**, **AS IS and AS AVAILABLE**, without warranties or guarantees of any kind. To the fullest extent permitted by applicable law, the authors and contributors assume no liability for use of this solution, in part or in whole. Evaluate it, modify it for your needs and setup, and independently verify your hardware, wiring, safeguards, software, and operating procedures. You accept sole responsibility for installation, modification, operation, supervision, use, and **potential misuse**.
>
> **To the fullest extent permitted by applicable law, the authors and contributors accept ZERO responsibility—none, zilch, nada—and disclaim all liability for any claim, loss, injury, property damage, death, or other damage arising from or related to this project or any part of it, whether used as supplied, modified, combined with other systems, or misused. The authors and contributors are not liable for ANYTHING you do with it. The authors and contributors disclaim liability for software malfunctions, including defects in the software as designed, constructed, implemented, or supplied, to the fullest extent permitted by applicable law.**
>
> **By downloading, using, modifying, or incorporating this project or any part of it, you acknowledge these hazards, accept the risks, and agree to these terms to the fullest extent permitted by applicable law. If you do not accept them, do not use the project.**

Software Abort of jobs in progress and software emergency-stop functions may fail or be delayed; they do not guarantee that laser emission or motion will stop. The software-malfunction liability disclaimer above includes failures of these functions. Software Abort, software emergency-stop functions, camera monitoring, and software permission switches do not replace physical interlocks or hardware emergency-stop equipment. Do not leave an operating laser cutter unattended. The hazard class of an accessible beam and the classification of a complete enclosed product are not necessarily the same.

## Development, validation, and contributions

The staging suite covers simulated USB behavior, calibration validation, conversion, queue handling, and transport tests. Current results are recorded in the validation log. These tests do not establish safety or validate every controller/firmware combination. Operator observations and remaining physical checks are recorded in [VALIDATION.md](VALIDATION.md).

Run tests in an isolated staging environment with hardware/connectors disabled:

```sh
K40_USB_ENABLED=0 K40_RUIDA_ENABLED=0 K40_GCODE_ENABLED=0 python -m pytest -q
```

Reports should include the board model, software versions, input file or minimal reproduction, preparation settings, and relevant logs. Remove credentials and private data before sharing logs. Do not include a successful motion or laser-emission claim unless it was actually observed.

Use [TODO.md](TODO.md) for planned work and [DESIGN_REVIEW.md](DESIGN_REVIEW.md) for evaluated proposals. The detailed history includes development-specific observations; the user guide describes the current workflow.

## Dependencies and licensing

See [THIRD_PARTY.md](THIRD_PARTY.md) for runtime dependencies and other GitHub projects consulted, and [requirements-installed.txt](requirements-installed.txt) for the development environment's pip snapshot. Preserve upstream notices and comply with each dependency's license.

Copyright (C) 2026 K40 Laser Buddy contributors. This project is licensed under the **GNU General Public License, version 3 or (at your option) any later version** (`GPL-3.0-or-later`); see [LICENSE](LICENSE). It is distributed without warranty. The hazard disclaimer supplements the license's warranty and liability provisions; it does not restrict the rights granted by the license or change third-party licenses. Providing this project free of charge does not prohibit redistribution or commercial use under the GPL.

## Power calibration and position reference

See [Calibration guide](CALIBRATION_GUIDE.md) for the default spline LUT, quick
two-point calibration, read-only curve display, and JSON import/export. The
current reference defines 100% requested power; the configured overdrive maximum
and independent PWM ceilings bound the generated commands.

[Commanded Return to Home](RETURN_POSITION.md) returns to the calculated job
origin. Missed steps, belt slip, or manual movement can invalidate that position;
the return does not run a limit-switch homing cycle.

## LightBurn licensing and Ruida validation

The Ruida job-capture and RD-to-Nano translation pathway is implemented.
End-to-end interoperability with a live LightBurn Ruida connection remains
untested; the development installation has a Core license. This is a validation
item, not an indication that the Ruida intake/translation code is absent.

LightBurn **Core** supports the GRBL/G-code pathway. Selecting a **Ruida** device
requires **LightBurn Pro**, or a legacy license with DSP support. Your LightBurn
license therefore affects which connector you can use; Core users can use the
G-code network-transfer or file-upload workflow. This project does not supply
or unlock a LightBurn license.

## In development / planned: native M2/M3 desktop USB bridge

A separate desktop bridge is planned to let compatible LightBurn versions or
K40 Whisperer use their native M2/M3 USB control through a network connection
to the Pi. This virtual-USB / USB-over-network pathway is **not implemented**
and is not required for the network job-intake, post-processing, translation,
and queue-managed execution described above. See [USB bridge plan](USB_BRIDGE_PLAN.md).

The external K40 Whisperer transport library used by the current Pi USB worker
is a separate dependency; it does not mean the planned desktop bridge exists.

Additional planned work includes applying validated backlash and other motion
compensation, plus air-assist/exhaust output drivers for supported accessory
hardware. Saving a hardware port or calibration value does not currently
activate these functions.
