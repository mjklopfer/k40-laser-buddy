# K40 Laser Buddy API and MCP access

The portal is normally at `http://192.168.1.149:8080`. Use the Pi's current
address if it changes. Interactive API reference: `/docs`; schema: `/openapi.json`.

## Activation and client configuration

Open **Configuration → MCP / API / AI access**, enable access and save.
A newly generated key is displayed once. Copy it into your AI client's secret
storage. The Pi stores only its SHA-256 hash in `DATA/ai-access.json` with mode
0600. Rotate the key to revoke the old one; disable access to reject bearer clients.
Do not paste keys into chat or put them in URLs.

* MCP endpoint: `http://192.168.1.149:8080/mcp`
* Transport: Streamable HTTP, stateless JSON responses
* Protocol supported: `2025-06-18` (also accepts `2025-03-26` request headers)
* Header: `Authorization: Bearer <your-access-key>`
* REST base: `http://192.168.1.149:8080/api/v1`

Configure the endpoint and header in a client that supports static bearer tokens.
The portal cannot install or configure an external MCP client for you.
OAuth discovery, public hosting, TLS termination, and cloud-client connectivity
are not provided. Use trusted LAN access or an appropriately secured HTTPS/VPN
deployment. Existing trusted-LAN portal access is unchanged; this switch is not
an authentication wall around the whole website.

## MCP tools

`laser_buddy_api` takes method, path, optional JSON body/query, and optional
base64 job bytes with job name and idempotency key. It exposes the existing
controller, jobs, calibration, master configuration, camera configuration,
diagnostics and activity APIs. It cannot call a shell, arbitrary URL, filesystem
path, or its own access-key configuration.

`camera_snapshot` returns an image or a quiet disabled-camera message.
`api_schema` returns exact endpoint and request schemas.

Example tool arguments (no key in arguments):

```json
{"method":"GET","path":"/api/v1/calibration"}
```

```json
{
  "method":"POST",
  "path":"/api/v1/jobs/JOB_UUID/prepare",
  "body":{
    "smax":1000,"y_scale":1,
    "m4_policy":"reject","air_assist_policy":"external",
    "postprocessing_confirmed":true,
    "machine_revision":"revision from GET /api/v1/machine-config"
  }
}
```

Start still requires `position_and_setup_confirmed: true` and passes the same
online, ownership, source integrity, profile and worker restrictions. This field
must represent operator confirmation, not an AI assumption. Upload/prepare never
starts motion. Aborted jobs return to the top of the queue; restart begins from
the original origin, never from the interrupted packet. Physical recovery is
required after an unconfirmed hardware stop. Software Abort is not a hardware
emergency stop. Existing laser and homing commissioning gates are unchanged.

## Configuration and calibration

`GET/PUT /api/v1/machine-config` reads/writes the validated master JSON file.
Camera defaults to enabled, `source: picamera2`, `camera_index: 0` (the installed
OV5647 CSI camera). `PUT /api/v1/camera/config` updates just that section. Disabled
camera releases hardware and stops browser frame requests; snapshot and stream
endpoints return 204 without an unavailable-camera error.

`GET/PUT /api/v1/calibration` reads/writes active calibration as JSON.
`POST /api/v1/calibration/presets` saves a named preset. Calibration persistence
currently uses JSON values in SQLite, not independent preset files. The API is
the supported editing interface. New setups default to Flat Bed; updates retain
the existing saved mode. Experimental compensation is still not applied.

Prepared jobs retain snapshots; editing settings does not rewrite them. See
[POSTPROCESSING.md](POSTPROCESSING.md) for conversion options and EGV replay scope.

## Logs and actions

The portal's **Event history → Logs and actions** viewer reads:

* `/api/v1/diagnostics/logs?kind=actions&limit=100`
* `/api/v1/diagnostics/logs?kind=gcode&limit=100`

Action logs record timestamp, caller category, endpoint/tool and result status.
They intentionally omit credentials, request bodies and images. G-code exchange
logs record received/sent bytes, connection IDs, peer addresses and disconnects,
including startup queries and job text. Retention is bounded: actions approximately
4 MiB; G-code approximately 6 MiB. These are diagnostic logs, not a permanent
archive. Log viewer returns at most 200 recent entries.

Replay remains available at `POST /api/v1/jobs/{id}/replay` and through MCP, but
its queue-row button is hidden. Waiting jobs have Delete; active jobs have Abort
and cannot be deleted until execution ends.

## Calibration and global stop

- GET /api/v1/jobs?compact=true: queue summary without detailed execution logs or machine snapshots. GET /api/v1/jobs/{id} retrieves full details on demand.
- GET /api/v1/power-calibration: export versioned measurement JSON.
- GET /api/v1/power-lut: export read-only generated LUT JSON.
- POST /api/v1/power-lut: validate/import measurement or LUT JSON, maximum 4 MiB. Optional max_overdrive_percent query saves a selected coverage change atomically. Limits and permissions are not imported.
- POST /api/v1/controller/stop: switch to intake-only, abort active simulation/worker work, disable software laser permission, and latch the worker against delayed starts. Failure returns 503 with an unconfirmed-stop message. Physical stop is not guaranteed by this network API.
- Explicit controller reconnect releases the stop latch only when the worker is idle and its fault has been resolved. Automatic recovery does not release the stop latch.

See [Calibration guide](CALIBRATION_GUIDE.md) for schema details and reproduction.
