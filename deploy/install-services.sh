#!/bin/bash
set -euo pipefail
test "$(id -u)" = 0
base=/home/mklopfer/k40-controller
install -d -o mklopfer -g mklopfer -m 700 "$base/data"
install -o root -g root -m 644 "$base/app/deploy/k40-portal.service" /etc/systemd/system/k40-portal.service
install -o root -g root -m 644 "$base/app/deploy/k40-camera.service" /etc/systemd/system/k40-camera.service
systemctl daemon-reload
systemctl enable --now k40-portal.service k40-camera.service
systemctl --no-pager --full status k40-portal.service k40-camera.service
