#!/usr/bin/env bash
# Runs on the Ubuntu server (started by deploy.ps1). Safe to run again after a code change:
# conversations already saved on the server are never overwritten.
set -euo pipefail

UPLOAD="$HOME/carbot-upload"
APP="$HOME/carbot"

echo "== Installing Python =="
sudo timedatectl set-timezone Asia/Jerusalem
sudo apt-get -o DPkg::Lock::Timeout=300 update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=300 install -y -qq python3-venv

echo "== Copying files =="
mkdir -p "$APP/knowledge" "$APP/profiles"
cp "$UPLOAD/bot.py" "$UPLOAD/requirements.txt" "$APP/"
cp "$UPLOAD/buying_guide.md" "$APP/knowledge/"
install -m 600 "$UPLOAD/.env" "$APP/.env"
# Saved conversations: only the first time
if [ -f "$UPLOAD/sessions.json" ] && [ ! -f "$APP/sessions.json" ]; then
  cp "$UPLOAD/sessions.json" "$APP/"
fi
rm -rf "$UPLOAD"

echo "== Installing the bot's libraries =="
[ -x "$APP/venv/bin/pip" ] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install --quiet -r "$APP/requirements.txt"

echo "== Setting the bot to run all the time =="
sudo tee /etc/systemd/system/carbot.service > /dev/null <<EOF
[Unit]
Description=Car finder Telegram bot
Wants=network-online.target
After=network-online.target
StartLimitIntervalSec=0

[Service]
User=$USER
WorkingDirectory=$APP
ExecStart=$APP/venv/bin/python bot.py
Environment=PYTHONUNBUFFERED=1
Restart=always
RestartSec=15

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --quiet carbot
sudo systemctl restart carbot

sleep 12
echo "== Last log lines =="
sudo journalctl -u carbot -n 12 --no-pager -o cat
if [ "$(systemctl is-active carbot)" = "active" ]; then
  echo "OK: the bot is running on the server"
else
  echo "PROBLEM: the bot is not running, see the log lines above"
  exit 1
fi
