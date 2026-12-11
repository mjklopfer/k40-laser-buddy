# K40 Laser Buddy — API and connectors, v0.4

This release captures Ruida and GRBL-like G-code jobs, prepares supported RD/G-code
through MeerK40t, and offers explicit portal Start through a local USB worker.
The installed worker is motion-only: firing and PWM programming remain blocked.
EGV/raw execution is not commissioned; those formats retain upload/inspection/simulation.

## GRBL-like G-code setup

Select Devices → Create Manually → **GRBL → Ethernet/TCP**.
Use **192.168.1.149**, TCP port **2323**, and **S-value Max 1000**.
Set the port after creating/selecting the device: Edit → Device Settings →
Basic Settings → Network Port. LightBurn's default 23 does not match this listener.
Disable auto-homing, Z output and clustering for initial compatibility tests.
No Custom GCode tokens are required or currently accepted.
Retain measured work dimensions; use current-position origin deliberately.
The compiler treats file (0,0) as the physical head position at explicit Start.

Start with Save GCode → portal upload → Prepare Nano. For TCP capture, the job
must end with M2, M30 or ;LB:END. Disconnect is interruption, not completion.
Actual LightBurn handshake/end-marker behavior remains to be acceptance-tested.
Synchronous transfer is a conservative first diagnostic option; no performance
claim is made. Buffered mode can be measured later. S maximum must match the
portal preparation value; the connector currently reports $30=1000.

The endpoint is a capture service, not a full GRBL controller.
Ctrl-X is handled as a capture-session reset: interrupt any incomplete upload,
clear partial input, and return a fresh banner. It does not reset/abort the Nano.
Completed queued jobs are not deleted or replayed by this reset.

At the operator's request, $H is an explicitly documented informational no-op:
the capture service replies that homing was not performed, then acknowledges
handling with ok. It never moves the Nano, changes origin, or marks it homed.
Disable Auto-home in LightBurn to avoid this reminder. Other unsupported commands
still return errors; last_rejected_query identifies rejected system queries.
Bare startup G0 is acknowledged without creating a job.

The endpoint does not execute
as data arrives. Its status is virtual, and LightBurn jog, Home, Pause and Stop
do not control machine execution. Use portal Start/Abort; Abort remains unconfirmed
until the operator checks the machine. M4 is accepted with an explicit warning:
velocity-dependent GRBL power modulation is not reproduced by this compiler.

## LightBurn setup

**Ruida testing status (2026-12-10):** The Pi connector remains available, but
actual LightBurn functional testing is deferred because the user's license is
Core. Ruida requires Pro/DSP support. Use the GRBL TCP connector on port 2323
with Core; no license upgrade is required for that development/testing path.
UDP listener availability and synthetic tests are not end-to-end validation.

After the updated service is activated, open http://192.168.1.149:8080/ and confirm
that the LightBurn connector says **Listening · UDP 50200 · queue only**.

1. In LightBurn, select Devices → Create Manually → Ruida → Ethernet/UDP.
2. Enter `192.168.1.149` and name the profile `K40 Laser Buddy — intake test`.
3. Retain your known work-area dimensions and origin. The emulated query responses
   are virtual; they do not measure the bed or rotary, and must not be used to calibrate it.
4. Use **Send** with a small named vector job. Check the portal for a job from
   `LightBurn/Ruida UDP` in `awaiting_translation`.
5. Download the original and use **Inspect RD** for an offline geometry estimate.

Ruida support must be available in the installed LightBurn edition/license. This
is a Ruida Ethernet profile, not the separate LightBurn Bridge product/discovery wizard.
The Pi may be on Wi-Fi even though LightBurn calls the protocol Ethernet.

LightBurn Start, Frame, Home, jog, firing, file deletion and device-side document
execution are unsupported. Manual/realtime commands receive an error. An ACK
means a datagram was accepted, not that the cutter moved or completed a job.
The portal is authoritative for queued jobs; LightBurn's device file browser is
not integrated with the portal database.

First transfer from an actual LightBurn installation is still an acceptance test.
Automated tests use synthetic Ruida datagrams generated with the installed
MeerK40t codec; they cannot prove compatibility with every LightBurn version.

## API

Additional v0.4 endpoints:

| Method and path | Behavior |
| --- | --- |
| POST /api/v1/jobs?format=gcode | Upload G-code unchanged |
| POST /api/v1/jobs/{id}/prepare | Compile RD/G-code with smax and y_scale snapshot |
| GET /api/v1/jobs/{id}/compiled | Download immutable compiled plan |
| POST /api/v1/jobs/{id}/replay | New unstarted source copy |
| POST /api/v1/controller/recover | Operator-confirmed fault acknowledgement |
| GET or PUT /api/v1/calibration | Read/save stored-only experimental settings |
| POST /api/v1/calibration/presets | Save named stored-only preset |

Start body: {"position_and_setup_confirmed": true}. Recovery body:
{"physical_stop_and_origin_confirmed": true}. No request automatically homes.


Interactive reference: http://192.168.1.149:8080/docs
Machine-readable schema: http://192.168.1.149:8080/openapi.json

| Method and path | Behavior |
| --- | --- |
| `GET /api/v1/connectors` | Listener status, active transfer, last error/job and explicit capabilities |
| `GET /api/v1/controller` | USB enumeration, selected profile/mode and execution availability |
| `POST /api/v1/jobs?format=rd` | Cache an exported Ruida file; never execute it |
| `POST /api/v1/jobs?format=egv` or `raw` | Preserve and inspect Whisperer/Lhymicro bytes offline |
| `GET /api/v1/jobs` or `/jobs/{id}` | Queue/history or individual job |
| `POST /api/v1/jobs/{id}/inspect` | Offline RD interpretation in a bounded subprocess; does not enable Start |
| `GET /api/v1/jobs/{id}/download` | Original bytes, format/profile headers and SHA-256 |
| `POST /api/v1/jobs/{id}/simulate` | Explicit EGV/raw lifecycle simulation in Offline mode |
| `POST /api/v1/jobs/{id}/abort` | Cancel simulation or request best-effort worker stop; physical stop unconfirmed |
| `POST /api/v1/jobs/{id}/start` | Explicit confirmed Start of prepared plans; installed worker rejects firing/PWM |
| `GET /api/v1/events` | SSE controller/camera updates |
| `GET /api/v1/camera/stream.mjpg` | Fresh MJPEG stream; connection ends on stale frames |

Writes require `X-K40-Client: bench-v1`. Binary uploads additionally require
`Idempotency-Key`, with optional `X-Job-Name` and `X-Job-Source` headers.
The client header is not authentication. This remains a trusted-LAN development
service. Authentication/encrypted desktop proxy remain Phase 2 work.

## Desktop client and Whisperer export connector

No extra Python packages are needed on the desktop:

```powershell
python laser_buddy_client.py connectors
python laser_buddy_client.py upload drawing.rd
python laser_buddy_client.py jobs
python laser_buddy_client.py inspect JOB_UUID
python laser_buddy_client.py download JOB_UUID saved.rd
python laser_buddy_client.py upload drawing.egv
```

Use `--url http://HOST:8080` before the command, or set `K40_URL`.
Repeated uploads of identical bytes and format deduplicate by default. Use
`upload drawing.rd --new-copy` to intentionally create a new queue entry, or
`--request-id YOUR_ID` to retry a particular submission. Downloads validate the
server's SHA-256 and refuse to overwrite an existing local file.

Whisperer currently uses **export EGV → upload**, either through this client or
the compatible `egv_client.py`. A Whisperer USB/network selector, virtual USB
device, and direct in-application bridge are not implemented.

## Transport and restart behavior

- UDP 50200 accepts checksummed Ruida data. UDP 50207 rejects realtime controls.
- Replies return to the sending address/port, following MeerK40t's UDP approach.
- Only one peer owns an in-progress transfer. Other peers cannot interleave data.
- Partial payloads are fsynced before ACK. The exact accepted wire payload is
  retained; UDP checksums and read-only query traffic are not part of the RD file.
- EOF is required. An incomplete transfer times out after 30 seconds of inactivity,
  or is marked interrupted after service restart. Neither becomes an executable job.
- Maximum transfer/job size is 8 MiB. Evidence is capped at 100 transfer files;
  jobs are capped at 100. Evidence is under `data/ruida-transfers` on the Pi.
- Ruida UDP has no general sequence identifier. A repeated block during a transfer
  is treated as ambiguous and quarantined instead of silently changing geometry.
  A repeated final packet for an already-queued job is ACKed without duplication
  for 30 seconds. Transfers on lossy Wi-Fi may therefore need a complete resend;
  exact retry behavior with actual LightBurn remains to be validated.
- No transfer is automatically resumed or started after restart.

## Service installation and rollback

The portal unit enables intake with `K40_RUIDA_ENABLED=1` and remains
`PrivateDevices=true`. Neither the Ruida receiver nor offline inspector constructs
a USB device, calls an executable spooler, or exposes the stock emulator's control
handler. The stock emulator's Stop handler can home; it is deliberately not used.

For local development, listeners are off unless `K40_RUIDA_ENABLED=1` is set.
`K40_RUIDA_BIND=127.0.0.1` restricts staging listeners to loopback.
Only one portal process may own the fixed UDP ports. A bind failure is reported
in `/connectors`; it does not falsely advertise a listener.

Deployment saves the old app and service unit under the Pi's
`/home/mklopfer/k40-controller/backups/` directory. Restore the saved app/unit,
run `systemctl daemon-reload`, then restart `k40-portal` to roll back. The camera
service is independent and does not need restarting.

## Remaining execution work

1. Verify a real LightBurn file transfer, including its packet boundaries and retries.
2. Compile representative vectors and rasters through MeerK40t to cached Nano output;
   validate speed, origin, units, rotary scaling, and M3 PWM against known-good files.
3. Introduce one shared hardware owner for job streaming and manual actions;
   implement and physically test bounded cancellation and uncertain-delivery handling.
4. Connect explicit portal Start/Abort to that worker. Uploads must remain held.
5. Add the Whisperer network adapter without losing its local USB option.
6. Rotary-aware homing remains a separate TODO. No normal or rotary homing command
   is exposed in this release; manually pressing a limit switch is not the solution.

Sources: [LightBurn manual device creation](https://docs.lightburnsoftware.com/latest/GetStarted/CreateManually/),
[LightBurn Ruida Ethernet guide](https://docs.lightburnsoftware.com/latest/Guides/RuidaEthernet/),
and the installed MeerK40t 0.9.9100 `ruida/emulator.py`, `rdjob.py` and
`network/udp_server.py` source inspected during implementation.
