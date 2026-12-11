# Remaining work

- Commission the worker with supervised, emission-disabled bounded motion/abort tests.
- Validate actual LightBurn GRBL/G-code transfers, EOF, lost ACKs and reconnects.
- Retain the available Ruida queue connector and RD preparation path. Actual
  LightBurn Ruida functional testing is deferred: Mike confirmed a Core license
  on 2026-12-10; resume when a Pro/DSP-enabled installation is available. Listener
  checks and synthetic protocol tests do not constitute LightBurn acceptance.
- Measure the M3-to-panel/current transfer and validate the spline LUT physically; establish any overdrive duty-cycle policy. Software LUT generation/import and quick two-line calibration are implemented.
- Add idle-only bounded controller status exchange; Check connection is presence only.
- Deferred: desktop native Nano USB bridge / VirtualHere trial; see [USB_BRIDGE_PLAN.md](USB_BRIDGE_PLAN.md). Prioritize complete G-code upload and LightBurn GRBL capture into the portal queue.
- Add raster batching only after explicit classification and equivalence tests.
- Validate rotary scale and axis-rate constraints; avoid scaling twice in LightBurn/Pi.
- Develop verified rotary-aware homing; fixed-distance travel is not homing.
- Implement Phase 2 authentication/encrypted proxy consistently across transports.
- Evaluate air/exhaust outputs with execution-time scheduling and fault handling.
- Validate sustained camera/network/USB load, power-loss and recovery behavior.
- Consider preset export/delete, schema migration and provenance hashes.

## Consider: front-panel power changes between operations

Status: not implemented; future feature for consideration.

- Without reliable layer boundaries, use separate jobs so the operator can adjust front-panel power between operations.
- With explicit layer boundaries, finish the current section, turn the laser off, and prompt: **“Set front-panel power for the next operation, then click Continue.”**
- Wait for controller-confirmed section completion before prompting; sending all packets from the Pi is not sufficient.
- Preserve the current position across the pause. Continue runs the next section without homing or restarting completed sections.
- Apply the configured end-of-job action only after the final section. The default Return to Home means returning to the job's starting zero, not running a limit-switch homing sequence.
- Use explicit layer markers or separate files. Do not infer operation boundaries from movement patterns.
- Validate section completion, laser-off state, Continue, Abort, disconnect/restart handling, and final return behavior before enabling this workflow.

See DESIGN_REVIEW.md for the review dispositions and acceptance criteria.
