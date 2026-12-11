# Dependencies, source and attribution

## Runtime code used

**MeerK40t 0.9.9100 is the pinned, tested version for this release.** Obtain it
from the upstream project, https://github.com/meerk40t/meerk40t (including its
official release/package instructions). Users must source MeerK40t from upstream;
this repository does not vendor or replace it. Other versions are unvalidated,
not an asserted minimum-version compatibility range. The installed dependency
snapshot is requirements-installed.txt.

job_compile.py imports LihuiyuDriver, CRC lookup and RDJob; ruida_bridge.py uses
RuidaEmulator's query facilities and codec; rd_inspect.py uses RDJob;
egv_inspect.py uses LihuiyuParser. svgelements/units are imported from MeerK40t.
The application uses these APIs and generated streams rather than claiming the
upstream translator as original code.

**K40 Whisperer 0.71** supplies external nano_library.K40_CLASS for USB initialize,
status, write, stop and release. Original source project: Scorch Works K40 Whisperer.
The external source directory is configured with K40_WHISPERER_SOURCE; it is not
bundled here. Fixed XY home framing was checked against its routine. Preserve
upstream notices and review each dependency's license when packaging/distributing.

Other runtime dependencies include FastAPI/Starlette, Pydantic, Uvicorn, HTTPX,
PyUSB, Raspberry Pi Picamera2 and OpenCV. Consult the pinned package metadata and
upstream notices before distributing their binaries. OS camera packages are not
fully represented by the pip snapshot.

## Referenced/evaluated projects, not incorporated implementations

- https://github.com/K40Nano/K40Nano — Nano protocol/transport reference.
- https://github.com/stephenhouser/k40-whisperer — fork/release discussions;
  external runtime transport currently comes from Scorch Works 0.71.
- https://github.com/JTrantow/LightBurn_to_LinuxCNC — alternative G-code frontend idea.
- https://github.com/hkiam/LaserBridgeOS — network bridge packaging example.
- https://github.com/wavelov3r/LaserAirCam — camera/network integration example.
- USB/IP and VirtualHere references are catalogued in USB_BRIDGE_PLAN.md;
  none is currently included or installed by this project.

Before distributing, verify the shipped inventory, retained notices, and exact
dependency versions. Preserve applicable upstream licenses. Evaluated projects
listed above are references, not claims that their implementations are included.

## License review for this release

Project-authored code is GPL-3.0-or-later (see LICENSE and README).
MeerK40t is MIT-licensed; retain its copyright and permission notice when
redistributing its code. The external K40 Whisperer 0.71 nano_library.py
header grants GPL version 2 or any later version (GPL-2.0-or-later). The
worker imports that library directly in-process, although the desktop
Whisperer network bridge is not implemented and the library is not vendored.
GPL-3.0-or-later was selected for this integrated application to accommodate
that dependency. External dependencies keep their own licenses; this does not
relicense them. When distributing a combined package, supply the applicable
notices and corresponding source as required by those licenses. Merely
consulting a project does not incorporate or relicense its implementation.
