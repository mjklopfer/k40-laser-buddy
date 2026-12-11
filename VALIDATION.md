# Version 0.4 deployment — December 10, 2026 (America/Los_Angeles)

## TCP handshake correction

- 17 targeted execution/transport tests passed on the Pi after adding Ctrl-X
  capture-session reset and a partial-upload isolation regression test.
- Activated updated listener; first live probe reached the old process while
  systemd restart was pending. Subsequent live network probe passed banner,
  Ctrl-X banner, bare ?, $I, $$ and $G. Advertised S maximum1000; homing disabled.
- Worker remained idle with zero packets sent and laser_allowed=false.
- Actual LightBurn connection is not yet confirmed: an initial Ready report was
  followed by Disconnected / Transfer Failed. The Pi showed no connected peer,
  no new reset beyond our probe, and no received Ruida datagrams. Device type and
  Network Port configuration are being checked. No job was started by our probe.

- Final staged suite: **51 passed**, one Starlette/httpx deprecation warning.
- JavaScript syntax check passed after the Status menu and USB identity UI edits.
- Sudo activation succeeded; portal, worker and camera services are active.
- Live API reports 0.4.0; Ruida UDP 50200 and G-code TCP 2323 are listening.
- Worker is idle, enabled, sent_packets=0, laser_allowed=false; no deployment motion.
- Camera is live at 960×720 with observed frame age 0.1 seconds.
- USB product: USB UART-LPT; VID:PID 1a86:5512; port 1-1.3; no serial reported.
- Served HTML includes Status submenus, PWM Capability Available and USB name/ID.
  Fixed command-exchange-unverified text is absent. No visual browser assertion made.
- Backup: /home/mklopfer/k40-controller/backups/pre-v04-20261211-012455
  (Pi-generated timestamp differs from local calendar date).
- Tests use fake USB. New worker physical motion/abort, actual LightBurn client
  transfers, powered cutting, and proposed power conversion remain unverified.
- Initial startup connection refusals in the installer log occurred while uvicorn
  started; the bounded wait subsequently passed all activation checks.

The following v0.3/earlier notes are historical, not current capability statements.

# Bench deployment verification — December 10, 2026

Pi: lasercutterpi, Wi-Fi 192.168.1.149. Portal: http://192.168.1.149:8080/.

## Version 0.3 API and connectors

- 30 tests passed on the Pi using Python 3.13 and MeerK40t 0.9.9100.
- Tests cover queue/API behavior, exact-byte downloads, client no-overwrite, UDP
  checksums, split packets, competing peers, repeats, timeout/size limits,
  interrupted transfers, storage failures, blocked controls, and RD inspection.
- A running loopback staging server received a synthetic Ruida job over UDP,
  queued it, served an exact-byte download, and returned the expected 2.54 mm
  offline geometry estimate through the desktop API client. Staging then stopped.
- The integration harness initially used exact float equality; it passed with
  1e-9 mm tolerance, consistent with the unit test. No production fix was needed.
- No USB, motion, homing, or laser commands were sent by these tests.
- Actual LightBurn transfer remains unverified. RD-to-Nano compilation, live
  execution and hardware abort are not implemented.
- v0.3 activated on the Pi after the first activation stopped before copying files.
  Retried the installer using the existing sudo authorization; it completed with
  portal/camera active and the queue-only Ruida listener reporting ready.
  Rollback copy: `/home/mklopfer/k40-controller/backups/pre-connectors-20261210-235600`.
- Prior supervised sudo-free motion test completed all four steps with status 204.
  Mike observed movement and an apparent return to the starting position.
  Precise positioning and homing were not tested. Rotary-aware homing remains a TODO.

## Earlier foundation checks (historical)

- OpenCV 4.10.0, Picamera2, wxPython, PyUSB and MeerK40t 0.9.9100 import checks passed.
- Initial API tests: 8 passed, expanded to 12 in v0.2 and 30 in v0.3. A test-client HTTPX deprecation warning remains; it did not fail tests.
- Real HTTP upload preserved input; duplicate request reused the job ID.
- Real HTTP lifecycle progressed ready -> simulating -> canceled.
- Hardware start returned HTTP 403.
- k40-portal and k40-camera system services active and enabled for startup.
- Portal systemd PrivateDevices=yes verified. USB enumeration is available; no hardware execution backend is present.
- Camera delivered fresh 960x720 JPEG frames; measured frame ages 0.1–0.2 seconds.
  Frame age is not a measured end-to-end display latency. View was very dark; illumination,
  focus, field of view, mounting and usefulness during cutting remain unverified.
- Browser check showed connected portal, live camera status, M3 selection and PWM wiring reported.
- Pi temperature during checks approximately 37.6–38.6 C. Sustained-load testing is not complete.
- Temporary port-8081 test service stopped after verification.

## Outstanding

2026-12-10 Ruida status: live Pi inspection confirmed UDP 50200 and 50207
listeners, no listener error, and zero accepted/rejected Ruida datagrams. The
queue-only connector remains available. Mike confirmed LightBurn Core, so actual
Ruida functional testing is deferred until Pro/DSP support is available. GRBL
TCP remains the active LightBurn test path. No Ruida machine-control acceptance
or successful LightBurn Ruida transfer is claimed.

Ruida execution/translation integration; actual Whisperer patch or virtual USB client; live Nano
transport; board/firmware-specific PWM, packet-boundary, status, retry and stop verification;
physical installation and broader emission-disabled machine checks; Phase 2 security options.

Physical arm button remains an optional concept, not a build requirement.
User-supplied protocol notes are not treated as verified packet-generation or recovery specifications.

## Configuration/export update validation

58 tests passed in Pi staging (Python 3.13), with an isolated worker socket and fake USB. Covers postprocessing rejection/acceptance, stale master revisions, EGV round-trip after source-row deletion, binary PWM record boundaries, saved mode messages and fixed XY-home packet. JavaScript syntax check passed. No physical motion, homing or firing occurred. One upstream Starlette/httpx deprecation warning remains.

Expanded release suite: **62 tests passed** in isolated Pi staging, including bearer authentication/rotation, MCP tool dispatch, quiet disabled-camera API behavior and abort-to-top-of-queue. Final HTML ID and JavaScript syntax checks passed. Actual AI-client connection and physical homing remain unverified.

Deployment verified on 2026-12-10 (Pacific): portal, worker and camera active; HTTP 200 from Windows; OV5647 index 0 producing fresh 960x720 frames; MCP disabled with no generated key; worker idle with zero sent packets and laser/homing gates off. Browser preview verified Start/Delete top row, no Replay/Cancel button for waiting jobs, persistent expanded Job details, Configuration submenus, enabled camera and saved Flat Bed mode. Backup: `/home/mklopfer/k40-controller/backups/pre-postprocess-20261211-024516`.

## Preparation/dialog and connection update — 2026-12-10

67 tests passed in isolated Pi staging with fake USB; one upstream HTTPX/Starlette
deprecation warning. JavaScript syntax passed. Added tests verify front-panel M4
conversion, M3 PWM scaling snapshots, forced front-panel fallback when capability
is off, 0/50/100/125% mappings, overdrive rejection and output saturation.
No physical execution is part of this deployment. UI/backend changes include
editable preparation, intake-only disconnect, bounded recent worker USB traffic,
cleared stale recovery errors, contextual Start hover text and hidden disabled
camera panel. Physical execution/homing/stop and actual M3 equivalence remain
unverified. Activation must be checked separately on the live services.

## Dashboard Home XY update
- 67 tests passed in isolated Pi staging; JavaScript syntax passed. Normal homing packet tested with fake USB, including operation without the old commissioning flag.
- Dashboard requests normal XY explicitly, retains idle/connection/fault checks, and shows a yellow exclamation plus rotary warning from the saved active mode. No physical homing test performed.

Homing completion fix: 24 execution tests passed on Pi staging, including Busy-to-Ready success, Ready-only timeout, and unchanged ordinary-job completion behavior. Deployment sends no motion. Earlier physical homing success was confirmed by the operator; next homing run with corrected detection remains to be observed.

## Dangerous options and rerun release
78 tests passed on isolated Pi staging. Covers all-false defaults, opt-in transition-driven laser permission, persistent single-attempt auto-processing, flatbed/rotary home selection, home failure preventing job packets, explicit automatic fault recovery, and saved-plan rerun preserving history. JavaScript syntax passed after heading/tooltip edits. No physical execution tested by the deployment.

## Bed size and receipt message
88 tests passed for configurable bed size (300 × 200 mm defaults), saved end action and advisory coordinate warnings. After adding the GRBL bracketed queue-receipt message, all 34 execution/transport tests passed. JavaScript syntax and boundary rendering checks passed. Front-panel S maximum is disabled in preparation with explanatory hover text. No motion was sent by this deployment.

## Re-prepare completed jobs
90 tests passed in isolated Pi staging, including same-entry re-preparation, preserved prior-run details, active-job rejection, and new execution tokens allowing another run while duplicate tokens stay idempotent. JavaScript syntax passed. No motion was sent by this deployment.

## 2026-12-11 — calibration/dashboard release candidate

The isolated Raspberry Pi staging suite passed 111 tests with USB execution and network connectors disabled. Coverage includes spline/quick/imported power mapping, invalid LUT rejection, configurable coverage, compact job details, restart permission persistence, and the global-stop latch. The subsequent 0.1 mm warning-tolerance change passed all 14 targeted position/bounds tests. Portal JavaScript syntax and public-document links passed checks. No motion, emission, or physical stop test was performed.

The offline generator produced a 1,351-entry JSON LUT for the reference profile. Values above the measured current range remain extrapolated estimates. Public documentation was checked for stale calibration controls and source-provenance material. Activation is separate from these test results.

- 2026-12-11 camera orientation: 19 targeted tests passed on isolated Pi staging, covering all 16 rotation/flip combinations, persistence, rejected invalid rotations, and disabled/stale camera behavior. JavaScript syntax passed. No laser hardware actions; live camera activation pending.
