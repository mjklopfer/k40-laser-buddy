# Current-linearized power conversion — M3 equivalence unmeasured

Machine-specific front-panel PWM measurements supplied by Mike, dated 2026-07-20:

| Panel setting % | Tube current mA |
| ---: | ---: |
| 10 | 4 |
| 20 | 8 |
| 30 | 12.5 |
| 48 | 19 |
| 50 | 19.5 |
| 60 | 22.5 |
| 70 | 24.5 |

Mike's working sustained limit is 48% panel setting / 19 mA, not an independently
established tube rating. Higher points are test/calibration evidence.
Drive current is the requested proxy; optical watts are not needed.

## Implemented mapping

Machine JSON stores `power_mapping.reference_current_ma = 19` and
`power_mapping.allow_overdrive = false`. The former panel-reference setting is
migrated through the calibration curve: 48% panel becomes 19 mA. The UI exposes
the current reference and a read-only calculated PWM value.

1. Normalize G-code S against S maximum (1000 by default) to requested percent.
2. Round to the nearest 0.1% request (ties upward), then target current equals
   requested percent / 100 times the current reference.
3. Look up PWM using an inverse monotone cubic Hermite spline (PCHIP), fitted
   through all measured points with current as input and PWM as output. (0,0)
   is a modeling anchor below the first measured point. Above 24.5 mA, use the
   spline's terminal tangent, explicitly labeled extrapolated. Extending an
   unconstrained cubic beyond measurements risks overshoot or turnback.
4. Currently emit M3 duty equal to panel-equivalent percent, by explicit user
   instruction. This equivalence is assumed, not measured on the M3 output.

50% request targets 9.5 mA; 100% targets 19 mA and maps to 48% PWM.
The default cached LUT contains 1,351 entries from 0–135%; the configured maximum determines its length. Overdrive disabled rejects
requests above 100%; enabled permits up to the configured maximum. All output is capped at 76%
PWM. Nonfinite, negative, and above-maximum requests are rejected before rounding.

The cubic fit changes the earlier linear extrapolation: at 135%, 25.65 mA
would require about 76.5167% PWM. The 76% cap yields about 25.5588 mA in this
model, so the last few entries saturate. Target and modeled output current
are reported separately, with a cap flag. The cap is not automatically raised.
No timed overdrive/duty-cycle policy is implemented. These extended values are
estimates, not additional measurements or a verified tube rating.

Prepare Nano captures mapping, power choice and example conversions in each
plan. Already prepared jobs retain their own values. Front-panel mode bypasses
software duty control: positive power means laser-on intent at the physical
panel setting; S0/M5 still mean off. Software firing permission remains separate
and does not change the calibration.

The model identifier is `inverse-pchip-v1-terminal-tangent`. Prepared examples
record it; already prepared packets are unchanged until re-preparation.
Software tests check every LUT row for monotonicity, current reconstruction,
caps, knots, rounding, and compiler integration. This is not a physical test.
The 0.1% request resolution does not guarantee physical accuracy or hardware
PWM resolution. Low-end ignition and M3 duty-to-current calibration remain
unmeasured. Recheck after tube, PSU, board or wiring changes.

## Configuration and portability

See [Calibrating your own machine](CALIBRATION_GUIDE.md) for spline measurements,
quick two-point calibration, JSON import/export, limits, and offline reproduction.
The normal current reference is the primary control. Quick mode derives two
line equations from its entered points; imported LUT mode uses validated PWM
rows. Imported tables must cover the configured maximum at every 0.1% step.
Limits are independent of uploaded table contents.
