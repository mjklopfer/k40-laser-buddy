#!/bin/bash
set -Eeuo pipefail
base=/home/mklopfer/k40-controller
exec > >(tee "$base/activation-v04-result.log") 2>&1
curl -fsS http://127.0.0.1:8080/api/v1/jobs | /usr/bin/python3 -c 'import json,sys; jobs=json.load(sys.stdin); assert not any(j["state"] in ("receiving","simulating","starting","running","draining","abort_requested") for j in jobs), "Active job or transfer; retry after idle"'
backup="$base/backups/pre-v04-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$backup"
cp -a "$base/app" "$backup/app"
cp /etc/systemd/system/k40-portal.service "$backup/k40-portal.service"
if test -f /etc/systemd/system/k40-worker.service; then cp /etc/systemd/system/k40-worker.service "$backup/k40-worker.service"; fi
rollback() {
    trap - ERR
    echo 'Activation failed; restoring previous application and services.'
    systemctl stop k40-portal k40-worker || true
    mv "$base/app" "$backup/failed-app"
    cp -a "$backup/app" "$base/app"
    cp "$backup/k40-portal.service" /etc/systemd/system/k40-portal.service
    if test -f "$backup/k40-worker.service"; then
        cp "$backup/k40-worker.service" /etc/systemd/system/k40-worker.service
    else
        systemctl disable k40-worker || true
        rm -f /etc/systemd/system/k40-worker.service
    fi
    systemctl daemon-reload
    systemctl start k40-portal
    echo "Rollback saved at $backup; review log before retry."
    exit 1
}
trap rollback ERR
systemctl stop k40-portal
if systemctl is-active --quiet k40-worker; then systemctl stop k40-worker; fi
cp -a "$base/data" "$backup/data"
cp -a "$base/staging-v04/." "$base/app/"
chown -R mklopfer:mklopfer "$base/app"
install -d -m 0700 -o mklopfer -g mklopfer "$base/worker-data"
install -m 0644 "$base/app/deploy/k40-portal.service" /etc/systemd/system/k40-portal.service
install -m 0644 "$base/app/deploy/k40-worker.service" /etc/systemd/system/k40-worker.service
systemctl daemon-reload
systemctl enable --now k40-worker
systemctl start k40-portal
for i in $(seq 1 25); do
    if curl -fsS http://127.0.0.1:8080/api/v1/connectors > "$backup/connectors.json"; then break; fi
    sleep 1
done
/usr/bin/python3 - "$backup/connectors.json" <<'PY'
import json,sys,urllib.request
s=json.load(open(sys.argv[1]))
assert s['api']['version']=='0.4.0',s
assert s['ruida']['listening'] and s['gcode']['listening'],s
c=json.load(urllib.request.urlopen('http://127.0.0.1:8080/api/v1/controller'))
assert c['worker']['enabled'] and c['worker']['laser_allowed'] is False,c
print('PASS: v0.4 portal, both queue listeners, motion-only worker. Laser/PWM blocked.')
PY
systemctl is-active k40-portal k40-worker k40-camera
echo "Backup: $backup"
echo 'No motion, homing or firing command sent by deployment.'
trap - ERR
