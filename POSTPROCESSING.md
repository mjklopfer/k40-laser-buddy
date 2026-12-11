# Conversion, machine configuration and exports

Prepare Nano is an offline conversion. Start is separate. Existing prepared
plans retain their settings and calibration snapshots.

## Master configuration

`GET /api/v1/machine-config` returns settings, a revision and effective capabilities.
`PUT /api/v1/machine-config` validates and atomically saves `DATA/machine-config.json`.
The portal has a JSON editor for the same settings. Writes require the existing
`X-K40-Client: bench-v1` header; this is not authentication. Optional bearer authentication and MCP access are documented in [API_AI.md](API_AI.md).

```json
{
  "version": 1,
  "air_assist": {"installed": false, "connection": "none", "port": ""},
  "exhaust": {"installed": false, "connection": "none", "port": ""},
  "m4_policy": "reject"
}
```

Connection types are `none`, `manual`, `gpio` (BCM number), or `relay`
(device/channel description). These are inventory assignments, not enabled
outputs. No accessory output driver is implemented. Effective `controllable`
remains false even if an accessory and port are entered. The disabled air-assist
choice in preparation states that M8/M9 produce no output and require external
handling. This limitation must be confirmed for each conversion.

## Confirming conversion

`POST /api/v1/jobs/{id}/prepare` accepts:

```json
{
  "smax": 1000,
  "y_scale": 1,
  "m4_policy": "reject",
  "air_assist_policy": "external",
  "postprocessing_confirmed": true,
  "machine_revision": "revision returned by GET machine-config"
}
```

M4 policies: `reject` or explicit `segment_power` fallback. Segment power does
not reproduce GRBL velocity-dependent PWM. Air policies: `reject` or `external`.
For RD, these G-code-specific policies do not add accessory execution or prove
equivalent Ruida power behavior. RD interpretation still requires comparison
with the source preview. Stale machine revisions reject preparation.

Calibration is recorded, not applied. The requested-percent/front-panel/current
mapping and laser commissioning remain unfinished. No port assignment, policy
confirmation or imported file enables the worker's laser gate.

## File formats and round trips

* Original download preserves uploaded bytes with a format-appropriate suffix.
* `GET /api/v1/jobs/{id}/compiled` downloads `.nano-plan.json`: a Laser Buddy
  execution-plan format, not a standardized machine interchange format.
* `GET /api/v1/jobs/{id}/converted.egv` downloads `.converted.egv`: an
  LHYMICRO-GL header plus binary-safe MeerK40t driver records. New preparation is
  required for old plans without preserved record boundaries. Binary AT1 PWM
  bytes and host drain markers must not be stripped or text-transcoded.

The Pi saves the matching plan under `DATA/exports/<EGV SHA256>.json`. Uploading
an unchanged EGV exported here restores those exact packets and snapshots into
a new queued job, even after the original queue row is deleted. It never starts
automatically. Keep `DATA/exports` in backups; it is currently retained until
administratively removed. Exports exceeding the 8 MiB upload limit cannot be
round-tripped through the upload endpoint.

This replay path requires the matching local archive. Arbitrary EGV, edited EGV,
and exports on another Pi without that archive are not commissioned for direct
execution. Cross-application M3 PWM compatibility is unverified: some EGV readers
use text decoding and may corrupt binary PWM bytes. JSON remains the authoritative
packet/drain representation. Do not rename JSON to EGV.

## Profile selection and homing

Selecting a calibration preset loads its editor; Save settings makes it active.
The portal shows the saved flat-bed/rotary mode separately. LightBurn homing
messages now consult that saved value, rather than assuming every setup is rotary.

Desired dispatch: flat bed -> XY home; rotary -> X-only home, never rotate Y.
Normal XY homing now has a dedicated worker operation using the fixed Nano home
packet and the same ownership, timeout and abort handling as execution. It is
not activated on the Pi: `K40_ALLOW_HOME` remains off pending a supervised
physical test. Flat Bed is the default for new configuration; existing saved
active profiles are preserved. The inspected Nano drivers expose combined
`IPP` homing, not a verified independent-X routine. The listener returns an
informational message and `ok` when homing is unavailable, without claiming a homed axis. A timer
around combined homing is not an X-only implementation.

## Network visibility

Status lists portal/API/camera HTTP on the browser's port (normally TCP 8080),
G-code capture TCP 2323, Ruida transfer UDP 50200 and rejected realtime requests
on UDP 50207. Listener state and connected G-code peer are separate. USB path
`1-1.3` describes physical USB topology, not a TCP/UDP port. MCP shares the HTTP portal port and is off by default; see API_AI.md.
