# Calibrating power for your own K40

Requested percentage specifies a fraction of the configured tube-current
reference. A 50% request means half that current; PWM comes from the selected
model. Optical watts are not measured.

Read the [project hazard notice](README.md). Use your machine's established
operating procedure and an already-installed current indication. This guide
does not instruct you to open or probe a laser power supply. Another machine's
current limit is not a rating for your tube.

## Choose a method

| Method | Inputs | Result |
|---|---|---|
| Spline LUT — default | Several PWM/current measurements | Smooth monotonic inverse calibration |
| Quick calibration — two lines | Normal full-scale PWM and an upper point if using overdrive | Two continuous straight lines |
| Imported LUT | Complete versioned JSON table | Supplied PWM at 0.1% request intervals |

All methods share independent PWM ceilings and overdrive permission. Changing
calibration does not enable laser permission or start a job.

## Collect measurements

1. Record the machine, tube/PSU, control source, and test conditions. Measure the
   input path you intend to use. Front-panel and M3 PWM equivalence is currently
   an assumption in the supplied profile.
2. Establish your normal current reference and corresponding PWM ceiling. The
   supplied example is 19 mA at 48% PWM, not a universal K40 rating.
3. Record stable current at several PWM settings within your established range,
   especially where the slope changes. Repeat uncertain observations.
4. Include a (0,0) modeling anchor. Below the first measured point, ignition and
   deadband remain unmeasured.
5. Separately establish an overdrive range and PWM ceiling if needed. Generated
   extrapolated rows are estimates, not additional measurements.
6. Recalibrate after tube, PSU, wiring, or controller-path changes.

PWM and current points must strictly increase. Resolve plateaus, reversals or
measurement variability rather than editing observations just to pass validation.

## Quick calibration

Select **Configuration → Laser power calibration → Quick calibration — two lines**.
Enter the current reference and PWM producing it. The normal line uses zero:

    PWM(request) = normal_point_pwm × request / 100

One measured normal point plus the zero assumption suffices for normal operation.
For overdrive, supply an upper measured point. Convert its current to a request:

    upper_request_percent = 100 × upper_current_mA / reference_current_mA
    slope = (upper_pwm - normal_pwm) / (upper_request_percent - 100)
    PWM(request) = normal_pwm + slope × (request - 100)

The upper point must cover the configured maximum. The portal displays the
equations; you need not calculate coefficients yourself. With overdrive disabled,
only the normal line is used. The supplied quick-mode upper example,
135% request / 75.75% PWM, is extrapolated, not measured.

Two lines are a simple approximation. They do not exactly compensate a nonlinear
response; the multi-point spline is the default for that purpose.

## Spline calibration and JSON

Download **calibration points** or start with
[the example JSON](examples/power-calibration.json). Replace the measurements with
your own. Each pair is **[PWM percent, current mA]**.

    {
      "schema": "k40-laser-buddy.power-calibration",
      "version": 1,
      "reference_current_ma": 19,
      "calibration_points": [[0,0], [10,4], [20,8], [30,12.5],
                             [48,19], [50,19.5], [60,22.5], [70,24.5]]
    }

Choose the file and click **Validate and import JSON**. Measurement import selects
spline mode and regenerates the LUT. It does not import ceilings or permissions.

The generator fits inverse shape-preserving cubic Hermite interpolation (PCHIP):
current is input, PWM is output. Beyond the last measured current it extends the
terminal tangent. It does not indefinitely extend a cubic polynomial.

## Reproduce a LUT offline

From the repository root, using the project's Python environment:

    python tools/build_power_lut.py examples/power-calibration.json power-lut.json --max-overdrive 135 --normal-pwm-limit 48 --pwm-limit 76

This writes a file and performs no USB operations. It requires the same Pydantic
environment as the app. Keep the measurement JSON with the resulting LUT.

**View LUT / curve** displays a read-only plot and JSON; **Download LUT JSON**
exports the table. Every 0.1% entry through the configured maximum must exist.
For a larger imported LUT, enter its range in **Maximum overdrive request %** and
click **Validate and import JSON**. The selected range and table are saved
atomically. Raising a maximum without matching imported coverage is rejected.

Spline mode regenerates coverage, including labeled extrapolation where needed.
Quick mode requires its upper point to cover the maximum. Coverage does not mean
that every row is a measured value.

## File validation and ceilings

LUT JSON has schema k40-laser-buddy.power-lut, version 1, and these fields:

- step_percent: 0.1
- reference_current_ma: matches the configured reference
- max_request_percent: matches the selected maximum
- rows: ordered requested_percent and pwm_percent pairs

Generated target/estimated currents and cap indicators are informational.
Import uses validated PWM only and recomputes estimates. File claims about
permissions or ceilings are ignored.

Missing, duplicate, unordered, nonnumeric, nonfinite, negative or decreasing
entries are rejected. Zero request must have zero PWM. Values above the normal
or overall PWM ceiling are rejected. Invalid imports leave the current
configuration unchanged; imports cannot occur during execution.

The supplied profile uses 135% maximum request, a 48% normal PWM ceiling, and a
76% overall PWM ceiling. Maximum request is configurable from above 100% through
1000%, in 0.1% increments. This software range is not an endorsed operating range.
The implementation retains a hard 76% PWM bound; choose lower ceilings as needed.

The supplied spline predicts 76.52% PWM for 135% request / 25.65 mA. The 76% cap
limits modeled current to about 25.56 mA. The top therefore saturates; the cap is
not silently raised.

## Apply and verify

Save and inspect the preview, then **re-prepare** the job. Existing prepared
packets do not change automatically. Front-panel mode bypasses software PWM
calibration; choose M3 PWM only when that is the selected physical input.

Compare intermediate predictions with physical measurements using your normal
supervised procedure. Software tests do not establish hardware accuracy or tube
limits. A 0.1% request table does not imply 0.1% current accuracy or hardware
PWM resolution.

API: GET /api/v1/power-calibration, GET /api/v1/power-lut, and
POST /api/v1/power-lut (measurement JSON or LUT JSON, maximum 4 MiB).
The optional max_overdrive_percent import query applies the selected range
atomically with the file. Existing API access controls apply.
