# G-code input and Nano output reference

Updated 2026-12-11. This describes K40 Laser Buddy's parser, not native board
firmware. M2/M3 Nano boards accept Lhymicro-GL over CH341 USB, not G-code.
Implementation references: job_compile.py, gcode_bridge.py, nano_worker.py.
Translation dependency: MeerK40t 0.9.9100.

## Profiles and power

| Profile | Accepted power intent | Generated output |
| --- | --- | --- |
| M2 / front panel | Positive S means ON; S0 or M5 means OFF | D/U laser gating; no PWM programming. Physical panel sets current. |
| M3 / front panel | Same as M2; layer percentages do not set current | M3 motion profile with D/U gating and no PWM programming. |
| M3 / PWM | Normalized S selects requested percentage; PWM capability must be enabled | Requested fraction of reference current → selected calibration model → bounded PWM, encoded by MeerK40t's binary AT1 routine with D/U gating. |

Front panel is automatic when PWM capability is unchecked. Otherwise the user
chooses power control in Prepare Nano. Match the physical selector. Preparing
captures the choice and mapping into the job; subsequent settings changes do
not silently alter prepared bytes. Software firing permission is separate and
starts OFF initially, persists across clean restarts, and clears on faults. A global stop separately latches out new starts.

S maximum defaults to 1000: S500 = 50% requested. With the default spline,
that targets 9.5 mA; PWM comes from the inverse lookup. 100% targets 19 mA
and maps to 48% panel-equivalent PWM. Overdrive is disabled by default. Its
maximum is configurable (135% for the supplied profile); the table must cover
that range. Independent normal/overall PWM ceilings apply (48%/76% defaults).
M3/panel equivalence remains unmeasured. See CALIBRATION_GUIDE.md.
No optical-watts conversion or measured M3 transfer is claimed.

## File commands accepted by both profiles

| Input | Pi meaning | Nano translation |
| --- | --- | --- |
| G0 X… Y… | Rapid, laser off regardless of M3/M4/S | Driver laser_off, rapid_mode, absolute native-step move; driver emits rapid/setup stream. |
| G1 X… Y… F… | Linear move at feed; fire only with M3/M4 enabled and S > 0 | Driver speed setup and program-mode orthogonal/diagonal step stream, D/U gating. |
| G2 / G3 X… Y… I… J… F… | Clockwise/counterclockwise XY arc; I/J are relative center offsets | Tessellated into line segments, then same output as G1; no native G2/G3 sent. |
| G20 / G21 | Inches / millimeters | Convert to mm, then round to 0.0254-mm Nano increments. No literal unit command sent. |
| G90 / G91 | Absolute / incremental endpoint coordinates | Resolve to absolute internal coordinates before generating moves. |
| G17, G40, G49, G54, G94, G91.1 | Accepted compatibility declarations | No standalone USB command; XY plane, no compensation, sole local origin, units/minute feed, relative I/J semantics. |
| M3 | Enable commanded laser intent | Does not fire by itself; subsequent positive-power cutting moves use D. |
| M4 | Conditional conversion | Front panel: automatically on/off intent. PWM: reject by default or explicitly accept commanded-power conversion. GRBL velocity-dependent power is not reproduced. |
| M5 / S0 | Disable firing intent / zero power | Subsequent motion is laser-off; driver emits U as required. |
| M8 / M9 | Reject by default; explicit external/manual handling allowed | No air-assist USB/GPIO output. Dialog displays this limitation. |
| M2 / M30 | End program | Final driver laser_off and mode exit; transport waits for completion status. Not homing. |
| F | Feed in selected units/minute | Convert to mm/s; driver generates board-specific speed codes. |
| S | Requested power normalized against configured S maximum | Front panel: on/off only. M3 PWM: mapped duty before driver encoding. |
| X/Y, I/J | Coordinates, arc center offsets | Geometry conversion only; native direction/distance output. |
| N… | Line number | Ignored. |

Motion is modal; omitted X/Y retains its position. Initial parser state is mm,
absolute, G0, laser off and S0. Feed must be provided before G1/G2/G3.
File (0,0) means the physical head position at explicit Start, not machine home.
Y scale is applied once by the Pi; avoid also scaling in the sender.

## Rejected or restricted input

- Z/A/B/C axes, tool changes, M7, dwell G4, probing, G28/G30, G92, G10,
  unsupported offsets, G90.1 and radius-form R arcs are not implemented.
- G54 is compatibility-only; it does not select a calibrated machine offset.
- No expressions, variables, checksums or nested-comment syntax. ASCII input;
  case-insensitive words, semicolon comments, simple parenthesis comments and
  standalone percent lines are accepted.
- Feed range 0.1–500 mm/s is a parser bound, not a verified machine capability.
- Coordinates and scaled endpoints bounded to +/-2000 mm; this is not a bed
  envelope check. Maximum 100,000 generated segments, 4096 characters per line,
  8 MiB input. Arc endpoint radius tolerance 0.05 mm; tessellation target 0.025 mm.
- No executable commands after M2/M30; no motion on the end-program line.
- A program with no movement, or no movement after Nano quantization, is rejected.

## TCP capture protocol (port 2323)

TCP acknowledgement means cached, not executed or fully validated. Complete with
M2, M30 or ;LB:END. Disconnect before completion leaves an interrupted capture.
;LB:BEGIN name optionally names a transfer. Uploads through HTTP need no TCP
marker; use a conventional M5/M2 ending for portable saved jobs.

| Query/control | Current behavior |
| --- | --- |
| $$, $I, $G, $# | Virtual configuration/identity/parser/offset replies, not measured machine state. |
| ? | Virtual capture Idle reply; not physical position or worker execution status. |
| $X | Acknowledges the query; does not clear the worker's physical-recovery fault. |
| $H | Separate mode-aware portal homing callback; reports whether started. Flat-bed commissioning gate and rotary limitation apply. Not a file command. |
| Ctrl-X | Resets/interupts capture and sends banner; does not stop/reset physical Nano. |
| ! / ~ | Unsupported live pause/resume; capture error. Use portal execution controls. |
| Other $ commands | Unsupported, error:20. |

## Wire output and downloads

No one-to-one textual substitution exists. MeerK40t generates mode/speed setup,
direction/distance moves, diagonal stepping, laser gating and binary PWM records.
An observed/tested 2.54-mm positive X rapid contains IB100S1P; reverse contains
IT100S1P. Do not substitute generic L/R labels for the installed driver's axis map.

Our framer emits 34 bytes: A6 00, 30 payload bytes, A6, CRC8 over the payload.
Text records use F padding; binary AT1 records retain binary bytes and zero
padding. Record drain boundaries are retained in the execution plan and EGV.
PWM is not the speculative ASCII PWnnn syntax from supplied examples.

Original download preserves input. Execution-plan download is JSON containing
packets/settings/evidence. Converted EGV download retains the generated stream
and record boundaries; unchanged exports can restore an archived plan on this Pi.
Successful compilation is not hardware validation. USB write return, buffer
completion status and physical laser output are distinct observations.
