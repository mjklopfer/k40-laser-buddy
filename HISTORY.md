# History

## 2026-12-10 — Startup notices

- Network trace confirmed client 192.168.1.69 reaches TCP2323 and exchanges data.
- Bare G0 startup no longer creates a capture. Added last-rejected-query diagnostics.
- At Mike's request, $H returns a clear homing-not-performed informational message
  and ok instead of a fault, without sending hardware commands or changing origin.
- Exposed the reminder in connector status; 17 targeted tests passed. Live probe
  confirmed no active capture, no error, zero worker packets and laser output blocked.

## 2026-12-10 — LightBurn handshake correction

- Ctrl-X now resets only the TCP capture session and returns the GRBL banner;
  it no longer disconnects a client during its connection handshake.
- Incomplete uploads become interrupted; partial command bytes cannot leak into
  the next job. Completed jobs and hardware worker state remain unchanged.
- Added TCP_NODELAY and connected-peer/reset-count diagnostics.
- All 17 execution/transport tests passed on the Pi, including a new combined
  reset/status/configuration/partial-upload regression test. Actual client
  connection and deployment are recorded separately in VALIDATION.md.

## 2026-12-10 — v0.4 commissioning build

- Added G-code TCP capture, G-code/RD preparation, immutable compiled plans,
  explicit Start, replay copies and a separate single-owner Nano worker.
- Added uncertain-delivery/no-replay faults, abort/recovery state and motion-only
  service configuration. Powered cutting remains blocked.
- Added stored-only experimental calibration presets and plan snapshots.
- Download Original is a queue-row button; PWM label is PWM Capability Available.
- Removed fixed unverified connection text; added USB name and identifier with
  truncated product names. Connector details moved under Status submenus.
- Reviewed all 13 attached design pastes in full plus inline proposals; classified
  applicable ideas, alternative approaches, deferred experiments and incorrect code.
- Recorded front-panel current measurements and proposed power/overdrive mapping.
  These controls remain pending.
- Created a dedicated repository, ignoring caches, jobs, databases and secrets.

See VALIDATION.md for actual deployment/test evidence.

## Earlier foundation — v0.3

Portal/camera service, manual M2/M3 profile and USB enumeration; durable uploads,
history, simulation; queue-only Ruida receiver, offline RD inspection and
Whisperer export/upload client. Thirty automated tests passed.
An earlier supervised standalone motion test moved both axes and appeared to
return to the start; it does not validate the new worker or powered cutting.

## 2026-12-10: configuration and export update deployed

Added master accessory inventory, confirmed postprocessing policies, binary-safe EGV exports with exact local-archive re-upload, submission timestamps, explicit network roles, grouped queue controls and Configuration submenus. Job details now remain open across refresh. Replay remains API-only. Flat Bed is the new-install default; saved modes are preserved. Added isolated flat-bed homing operation, still disabled pending physical commissioning; rotary X-only remains unimplemented.

Added opt-in authenticated MCP/API access with portal-generated key, diagnostics viewer, camera enable/selection configuration, and consolidated Start/Abort/Delete controls. Aborted jobs return to the top of the queue without automatic execution.

## 2026-12-10 — preparation and controller-status update

Added editable Prepare Nano options and automatic front-panel M4 conversion;
per-job power selection and 0–48% PWM scaling with explicit overdrive setting;
connection/intake-only state; recent worker USB traffic; contextual Start reasons;
completed-job styling; fault-only recovery controls; hidden camera panel when off.
Added G-code input/output reference, dependency attribution and deferred USB bridge
plan. 67 isolated tests passed; no physical job executed by deployment.

## Dashboard homing
- Added idle-only Home XY button. Saved rotary mode shows a yellow exclamation and use-at-your-own-risk note. Dashboard explicitly requests ordinary XY homing; it does not spoof switches or implement X-only homing. Automatic connector rotary homing remains suppressed. Normal dedicated homing no longer requires a separate commissioning flag; USB ownership and fault checks remain. No physical motion was tested for this change.

## Homing completion correction
User confirmed XY homing physically finished within two seconds. USB trace showed 238 Busy then 206 Ready; waiting only for 204/236 caused a false 120-second timeout. Dedicated homing now accepts observed post-write Busy-to-Ready. Ready alone is insufficient; ordinary job drain behavior is unchanged. Prominent queue fault banner links directly to worker recovery.

## Dangerous automation options (all default false)

Master `machine-config.json`, available through GET/PUT `/api/v1/machine-config` and the portal Configuration menu, contains:

```json
"dangerous_options": {
  "laser_on_connect": false,
  "auto_recover_worker": false,
  "auto_process_latest_job": false,
  "laser_after_worker_reset": false,
  "home_before_job_flatbed": false,
  "home_before_job_rotary": false
}
```

Laser options grant software firing permission; they do not emit a firing command. Connection enable/reconnect and worker restart/recovery are distinct triggers. Automatic worker recovery clears an idle fault without asserting physical verification. It never retries the failed job. These opt-ins can permit subsequent jobs despite unknown physical position.

Automatic processing selects the newest completed input, including the newest queued job when enabled, and claims it persistently before conversion/start. It does not fall back to older jobs, retry failed attempts, execute incomplete transfers, or auto-run replay copies. Existing compiled plans retain their settings. Uncompiled G-code/RD uses saved `preparation_defaults` (power_control, smax, y_scale, air_assist_policy), master m4_policy, and the calibration/mapping snapshot. Uncompiled EGV/raw remains unsupported and produces a logged preparation error. Save defaults before enabling automation. If configuration changes during conversion, automatic Start stops. Disabling an option does not abort a job already started.

Home-before-job is selected independently for flatbed and rotary from the saved mode. Both use normal XY homing under the same worker USB ownership, before job packets. Rotary homing may never finish without manual Y limit-switch activation. Timeout faults the operation; cutting is not sent. There is no switch spoofing or X-only homing. Homing changes the job origin to home; jobs must be positioned accordingly.

The dashboard shows enabled dangerous options prominently. Actions are recorded in the activity log. All options remain false on deployment. Home-start text now becomes Completed and clears after eight seconds, or points to fault review.

Completed prepared jobs offer Start Rerun using a new history entry and the saved plan. Dashboard displays Finishing for the internal draining state. Preparation dialog renamed Prepare Nano: Post-processing Settings and field hover help explains fixed values. USB messages simplified.

## Return to job start
Newly prepared G-code/RD plans finish with laser off and a rapid return to job coordinate (0,0). This uses tracked Nano coordinates after scaling/rounding, not limit-switch homing. If the file already ends at the start, no extra move is emitted. Abort/fault stops packet execution rather than attempting the return. Existing plans/reruns remain unchanged; prepare again to add the return. With home-before-job enabled, the job start is the homed position.

## End positioning and negative-coordinate advisory
Preparation defaults and per-job conversion offer Return to Home (default, job zero without switch homing) or Stay at endpoint. Prepared plans retain the choice. Conversion records negative resolved X/Y bounds after unit conversion, relative/absolute resolution and Y scaling. Queue rows show a yellow exclamation and bounds, including older plans using their existing bounds. Hover explains checking design placement against axis limits. Advisory only: no blocking or coordinate rewriting.

## Configurable bed dimensions
`machine-config.json` now has `bed_size: {"width_mm": 300, "height_mm": 200}`. Keep nominal K40 defaults at 300 × 200 mm. Mike reports approximately X 310–325 mm and Y 185–235 mm depending on chassis and alignment; these are reference notes, not measurements of this machine or configured defaults. Measure usable travel before adjusting. Preparation records negative and beyond-far-limit job-coordinate advisories; queue warnings do not block execution. Physical offsets and axis orientation still matter.

Completed GRBL transfers now return [MSG:Job received and placed in the queue. Use the K40 Laser Buddy portal to finish processing.] after the normal acknowledgement. Front-panel preparation fixes S maximum to its saved input-format value and explains its validation-only role.

Completed G-code/RD jobs can be prepared again in the same queue entry. Successful preparation marks Queued/re-prepared and Start, preserves up to 20 prior run records, and resets run timestamps. Unchanged completed plans offer Start Rerun. Per-execution tokens allow a re-prepared entry to execute again while duplicate delivery of the same start remains idempotent.

## 2026-12-11 — calibration and queue review (local/staging)

- Replace direct PWM scaling with a 0.1% current-request LUT using inverse monotone cubic interpolation and terminal-tangent extrapolation.
- Add quick two-line calibration, measurement/LUT JSON import/export, configurable maximum overdrive (135% default), independent PWM ceilings, and read-only preview.
- Reject malformed/incomplete LUTs and preserve prior calibration on failed imports.
- Use current-at-100% as the primary control; migrate the previous panel reference.
- Lazy-load job details in a dialog; compact queue summaries omit execution logs and machine snapshots.
- Color homing queue labels purple and document loss-of-position behavior of commanded return.
- Preserve software laser permission across clean restarts; faults/interrupted execution clear it.
- Changes remain staged until activation; no calibration or motion test was performed on the laser.

- Add red dashboard-wide STOP / ABORT, persistent no-restart latch, and explicit reconnect release.
- Show contextual network failures near the top; transient refresh alerts clear after reconnection.
- Apply a 0.1 mm advisory boundary tolerance and suppress negative-zero display artifacts.
- Add public user/calibration guides and remove private provenance from release-facing files.

- 2026-12-11: Added persistent camera rotation and horizontal/vertical mirroring in Configuration; transforms apply before JPEG encoding to both preview and stream.
