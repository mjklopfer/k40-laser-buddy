# Design decisions and engineering limits

## Architecture

The portal owns intake, configuration, preparation, and job history. The worker
is the single owner of controller USB traffic. Camera capture is independent.
G-code and Ruida input terminate in a common geometry/operation pipeline, using
the pinned MeerK40t driver to generate Nano commands. This avoids maintaining a
second speculative motion or speed encoder.

Receiving/acknowledging a network job is different from executing it. Capture
acknowledgments indicate durable intake. Prepared plans snapshot configuration.
Execution requires an explicit start unless configured automation is enabled.

## Transport and recovery

The stock Nano path uses a CH341 parallel bridge, not a serial G-code endpoint.
USB descriptors do not reliably identify the M2/M3 firmware profile. Keep model
selection explicit. Use upstream framing, CRC, initialization, speed and PWM
routines with regression fixtures rather than inferred opcode substitutions.

Status-ready is not position feedback. Worker completion is based on controller
status; firmware-specific interpretation still requires physical validation.
Uncertain writes must not automatically replay a motion packet. Waits are bounded,
faults are recorded, and recovery does not resume an uncertain stream.

Abort is a best-effort controller stop through the worker. It cannot guarantee
physical stopping when USB, the controller, or power electronics fail. The global
dashboard stop also disables live control and latches out new starts. Automatic
fault recovery does not release that latch.

## Position, modes, and geometry

File zero is the physical job start reference. Optional home-before-job changes
that reference by performing normal limit-switch homing. Commanded Return to Home
only returns to calculated zero. Lost steps, belt slip, collisions, or manual
movement can invalidate that position.

Bounds warnings are advisory and use a 0.1 mm tolerance on the Nano motion grid.
They do not establish all physical offsets or enforce travel limits. Rotary Y
scaling is applied once; do not independently scale the same geometry twice.

Normal XY homing involves Y. A rotary attachment may never reach the normal Y
limit switch. An X-only rotary homing routine remains unimplemented; the UI warns
rather than presenting the normal routine as an X-only solution.

## Power calibration

Requested power specifies a fraction of configured reference current. Default
spline mode generates a 0.1% inverse monotone cubic LUT. Extrapolation uses the
terminal tangent and remains identified as estimation. Quick calibration uses
two continuous straight lines. Imported LUTs must cover the configured maximum.

Zero remains off. Normal and overall PWM ceilings are independent of imported
table data. Overdrive permission is separate from range configuration. Full table
validation precedes atomic configuration replacement. Existing prepared packets
remain unchanged until re-preparation.

Front-panel operation uses on/off intent and bypasses PWM calibration. M3/panel
duty equivalence and low-end ignition behavior need machine-specific measurement.
No optical-watts or general tube-rating claim is implied.

## Deferred improvements

- Live streaming needs explicit ownership, bounded buffering, durable recording,
  origin tracking, and tested disconnect/abort semantics.
- Adjacent collinear segment merging must preserve speed, power, order, geometry,
  and zero-power spans. Benchmark against decoded reference plans.
- Power quantization is a deliberate image-quality tradeoff, not an automatic
  optimization.
- Backlash, ignition lead, acceleration, and raster timing compensation require
  measurements and displacement/bounds tests before activation.
- Layer-boundary front-panel prompts must wait for controller completion, disable
  firing, preserve position, and delay final return until the last section.
- Independent accessory outputs need execution-time scheduling, fault policy and
  appropriate hardware interfaces; no air/exhaust output driver is implemented.
- USB-over-network is an alternative transport, not an additional Nano compiler.
  Desktop client compatibility and ownership require separate validation.
- Authentication and pairing must preserve a single execution owner across
  connector paths. A compatible network listener must not bypass execution policy.

## Upstream code references

The runtime translator and parser come from
[MeerK40t](https://github.com/meerk40t/meerk40t), with 0.9.9100 the tested baseline.
External K40 Whisperer 0.71 supplies the USB transport. The
[K40 Whisperer packaging repository](https://github.com/stephenhouser/k40-whisperer)
was evaluated separately; it is not substituted for the tested external transport.

Additional evaluated approaches are listed in [THIRD_PARTY.md](THIRD_PARTY.md).
Software tests and source review do not establish physical output, stopping
distance, firmware compatibility, or actual position feedback.
