# Deferred: desktop native Nano USB bridge

Status: planned, not installed or implemented. G-code upload/capture and portal
execution are the active development priority. No VirtualHere trial completed.

Purpose: let USB-capable LightBurn M2/M3 builds and K40 Whisperer use the Pi's
physical Nano as a remotely attached USB device, without changing their output.
Retain GRBL and Ruida paths as alternatives; reliability must be measured.

Desktop app: simple Python/Tkinter window with Pi address, credentials, Start,
Stop/Disconnect, Abort and activity log. No separately installed background
service required initially; networking runs off the GUI thread.

Direct mode behaves like a cable: forward descriptors, control/bulk transfers,
responses and normal homing unchanged. Desktop software controls power, motion
and rotary settings. Do not inject portal calibration or homing suppression.
Portal provides camera, lightweight traffic/session monitoring and Abort.

Reserve exclusive controller ownership before attaching; unavailable or manually
disabled controllers stay detached. Portal job starts are blocked while desktop
owns USB. Disconnects invalidate the session with no automatic motion replay.
Abort stops forwarding, drops pending host traffic, revokes the session and
requests controller stop where supported. Buffered board commands may remain;
USB detachment alone is not proof of physical stopping.

Backend candidates:
- Windows: https://github.com/vadimgrn/usbip-win2 (driver installation/signing and
  application USB driver compatibility need validation).
- Linux: https://github.com/torvalds/linux/tree/master/drivers/usb/usbip (client
  vhci_hcd and server ownership integration).
- macOS: https://github.com/karstx/usbip-macos (entitlement/provisioning hurdle).
- Cross-platform alternative: https://www.virtualhere.com/usb_server_software
  and https://www.virtualhere.com/client_api (separate commercial dependency;
  generic Linux trial allows one device; verify terms at installation).
- Userspace protocol candidate: https://github.com/jabezwinston/usbip-python
  (reference/evaluation only, not validated for this machine).

Needed work: select/pin backend; implement adapter attach/detach/status; secure
session transport; Pi ownership handoff; real Abort semantics; installer and
rollback; logs with no credentials; LightBurn/Whisperer transfer tests on each OS;
Wi-Fi interruption, sleep, reconnect, raster load and abort tests. Raw USB session
recordings are diagnostic evidence, not automatically replayable queued jobs.
