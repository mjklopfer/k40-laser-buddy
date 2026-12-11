# K40 Laser Buddy user guide

Start with the [README and hazard notice](README.md). This is an experimental
Linux/Raspberry Pi design reference for stock Nano controllers, not a certified
safety controller. Keep a camera out of the laser beamline and reflected beam
paths; a video feed is not a substitute for attending the machine.

## Components and installation scope

The portal receives jobs, stores originals, prepares Nano output, and displays
status. A separate worker owns USB execution. The optional camera service supplies
images. MeerK40t provides the translation driver; source it from
[the upstream repository](https://github.com/meerk40t/meerk40t), with 0.9.9100 the
tested baseline. K40 Whisperer 0.71 source supplies the worker transport; obtain
the external Scorch Works source package. The evaluated [GitHub packaging project](https://github.com/stephenhouser/k40-whisperer) points to the upstream project.
See [third-party notes](THIRD_PARTY.md).

The checked-in deployment scripts describe a development machine and contain
machine-specific users, paths, and staging versions. They are not a portable
one-command installer. Review them before using them on another Pi. Set up:

1. A supported Linux/Pi environment with Python, USB permissions for the service
   account, and OS camera packages if using Picamera2. A virtual environment with
   system-site packages can access the OS-provided Picamera2 installation.
2. An application directory, virtual environment, persistent portal data directory,
   worker data directory, and separate upstream Whisperer source directory.
3. Service units adapted to your account and paths. Configure K40_DATA for both
   portal and camera; do not rely on the development account's fallback path.
4. A single worker with USB access. The portal service should not independently
   open the laser USB device. Do not run a second USB controller application.
5. Network bindings and access appropriate to your LAN. Test without hardware
   execution before enabling the worker on your machine.

The dependency snapshot is an installation record, not a universal platform lock.
Pi-specific camera dependencies come from the OS. Back up data and configuration
before updating; stop services only while no job or transfer is active.

## Connect and choose the machine profile

Open http://PI-ADDRESS:8080/. Select M2 or M3 explicitly; USB bridge identity does
not establish the board model. **PWM control of laser power available** enables
the M3 PWM option. Choose front-panel or M3 PWM power during preparation to match
the machine's physical selector. Front-panel operation is the default.

**K40 Connected** enables live control when USB is present. Deliberately
disconnecting live control leaves the portal available for job intake. **Check
connection** checks USB presence; it does not home or move the head.

Software laser permission is initially off. Once enabled it persists across clean
worker restarts and successful jobs. Faults or interrupted execution clear it;
explicitly configured dangerous automation may subsequently restore permission.
Permission does not itself command laser emission.

## Send a job from LightBurn or another application

For the G-code capture path, create a GRBL Ethernet/TCP device using the Pi's
address and TCP port 2323. Configure LightBurn's S maximum consistently with the
portal, normally 1000. Add the network device manually. A Core license can use
this path; the Ruida path requires an appropriate LightBurn DSP/Pro license and
remains separately testable.

The TCP path captures jobs for the queue; it is not a full live GRBL controller.
A bracketed receipt message says the job was queued and directs you to the portal.
Use the portal to prepare/start/abort execution. Do not assume LightBurn's real-time
controls operate a job subsequently started from the portal.

Alternatively use **Upload a job to the Queue**. Supported inputs include G-code,
Ruida RD, EGV with header, and headerless Lhymicro-GL. Maximum input is 8 MiB.
Uploads do not normally start automatically. Preserve the original file format.
K40 Whisperer can export EGV for upload. Native USB-over-network is a planned
alternative, not an installed connector.

## Prepare and run

1. Select **Prepare Nano** for a supported source. Review the post-processing
   dialog: power source, S normalization, Y scale, M4 policy, and final action.
2. Review position warnings. Nominal bed size is 300 × 200 mm; configure measured
   usable travel for your machine. Reported chassis ranges of X 310–325 mm and
   Y 185–235 mm are contextual notes, not calibration values.
3. Verify origin and positive travel directions. Negative or out-of-bed positions
   produce advisory warnings with a 0.1 mm tolerance; the software does not know every physical offset.
4. Start explicitly with the machine prepared for the job. A disabled Start button
   explains why in its hover text.

G21 uses millimeters; G20 uses inches. G-code F is distance per minute, so mm/s
is F/60 for G21 or F×25.4/60 for G20. G0 uses controller rapid motion and is not
the layer's cutting speed. See the [G-code reference](GCODE_REFERENCE.md).

M4 can be rejected or converted to commanded segment power; GRBL velocity-dependent
power is not reproduced. Front-panel mode uses positive power as laser-on intent
at the panel setting. M8/M9 do not drive air hardware in this build. Experimental
backlash/ignition and related compensation remains unapplied.

Prepared settings are snapshots. Re-preparing a completed job keeps the same queue
item but marks it re-prepared and restores **Start**. **Start Rerun** on an unchanged
completed job makes an exact replay copy. Homing history is not rerun this way.

## Queue, downloads, and position

Execution progresses through Starting, Running, **Finishing**, then Completed.
Finishing means waiting for controller completion. Completed jobs have distinct
status styling; homing labels are purple. Full **Job details** loads into a dialog
on demand. Regular queue refreshes omit bulky execution logs and snapshots.

Download Original returns the received file. Converted EGV is available after
conversion for later upload. The plan download is JSON with execution metadata;
it is different from an EGV file. Inspect RD decodes RD information and is shown
only where relevant.

**Commanded Return to Home** adds a laser-off return to the job's calculated (0,0),
unless the design already ends there. **Stay at Endpoint** adds no return move.
Neither action is limit-switch homing. If steps are missed, a belt slips, or the
head is moved manually, the return goes where the controller *thinks* home is.
See [position-loss notes](RETURN_POSITION.md).

**Home XY** performs the normal controller homing routine and is available only
while idle. Rotary mode adds a yellow warning: normal XY homing may not finish
because the rotary Y axis does not reach the normal limit switch. An X-only
rotary homing routine is not implemented. The physical setup must account for
that; do not interpret the warning as a modified homing protocol.

## Stop and fault recovery

The red **Emergency Stop** button at the top requests a worker/controller stop,
disables software laser permission, and disconnects live control. A persistent
worker stop latch prevents delayed starts or automatic restart. It does not
delete queued work. Active aborted work returns to the queue for a deliberate
restart from the beginning.

This is a software stop, not a guaranteed physical emergency stop. If USB,
network, or the controller is unresponsive, use the physical stop. The portal
reports when a stop request cannot be confirmed.

Resolve faults through the highlighted Service Status entry after checking the
machine and re-establishing its origin. After a global stop, reconnect live
control explicitly. Automatic recovery does not release the global stop latch.

## Power calibration

Use **Configuration → Laser power calibration**. The primary reference is tube
current at 100% request. The default model is a spline LUT; quick two-line and
imported-LUT modes are available. Independent normal/overall PWM ceilings and
overdrive permission bound output. The configured maximum requires complete LUT
coverage at 0.1% steps. The display is read-only; imports are validated atomically.

Follow [the calibration guide](CALIBRATION_GUIDE.md) for measurement instructions,
the example JSON, offline reproduction, and upload/download. The supplied profile
is machine-specific, and its upper range is extrapolated rather than measured.

## Camera, services, and API

Enable/select the camera under Configuration. The development profile uses a Pi
CSI OV5647 at index 0. Disabling it stops frame requests and removes the Internal
Camera panel. MJPEG is available at /api/v1/camera/stream.mjpg. Position the camera
outside the beamline, protect it appropriately, and accept that mounting damage
is the user's responsibility.

Service Status shows worker/network status and connector details. Default ports
are HTTP 8080, G-code TCP 2323, and Ruida UDP 50200 when enabled. USB port paths
such as 1-1.3 describe physical bus topology, not TCP ports. Check the actual
service configuration for deployed bindings.

API documentation is at /docs and in [API_AI.md](API_AI.md). Optional authenticated
MCP/API access is configured in the portal. Enabling it does not secure every
trusted-LAN browser route; HTTPS/VPN and network isolation remain deployment
choices. Do not publish private keys or diagnostic files containing secrets.

All dangerous automation options default off: enable permission on connection,
automatic fault recovery, automatically prepare/start newest intake, restore
permission after worker reset, and home-before-job for flatbed or rotary.

## Troubleshooting

- A connection banner names the failed dashboard request and retries automatically.
  Check Wi-Fi, address, and portal service. Failed writes may have reached the Pi;
  inspect the queue before retrying. User-action errors remain until dismissed.
- A disabled Start has a reason in its hover text. Preparing does not bypass
  disconnected USB, an active job, or a worker fault.
- Completion with an unexpected physical position can indicate lost steps or an
  incorrect starting reference. Controller completion is not position feedback.
- Camera disabled is a normal configuration, not a capture error.
- Existing prepared jobs retain old calibration until re-prepared.

Keep backups of originals, plans, persistent configuration/database and worker
state. The [validation record](VALIDATION.md) distinguishes software tests from
physical verification; the [roadmap](TODO.md) tracks unfinished integrations.

### Camera compatibility

Tested camera: OV5647 CSI on Raspberry Pi with Trixie 64-bit. The current
service uses Picamera2. Other compatible CSI cameras are expected to work
subject to capture-configuration support, but are untested. General USB webcam
support requires an additional capture backend and is planned; an OS-supported
USB camera is not automatically supported by the current portal camera service.

### Camera rotation and mirroring

Under **Configuration → Camera**, select clockwise rotation (0°, 90°, 180°,
or 270°) and optional horizontal/vertical flips, then **Save camera settings**.
For an upside-down mount, start with 180°. Rotation happens first; flips then
refer to the displayed image. Settings persist in the machine configuration
across restarts, apply to the dashboard and MJPEG stream, and remain selected
when changing cameras. Defaults leave the image unchanged. These settings do
not change laser coordinates or job geometry.
