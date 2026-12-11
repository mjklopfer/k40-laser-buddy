# Commanded Return to Home

This option returns to the **calculated job origin**, not the limit switches.
It goes back to where the controller thinks the origin/home is.

Missed motor steps, belt slip, hitting a travel limit, or moving the head manually
can make the calculated position differ from its physical position. A commanded
return cannot correct that error. A separate homing operation establishes the
physical reference again.

The origin is the head position when the job starts, unless home-before-job is
enabled. It is not necessarily the machine's physical home corner. If the design
already finishes at calculated (0,0), no extra return move is appended.

**Stay at Endpoint** adds no return move; the design's own commands determine
the final position. Completion status confirms the command sequence finished,
not that the physical head reached the calculated position.

Position warnings use a 0.1 mm tolerance at the Nano motion grid around the origin
and configured far limits. This suppresses round-off noise and tiny deviations;
it is advisory and does not enforce physical travel limits.
