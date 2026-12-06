#!/bin/bash
# Startup script of the hub VM (runs as root on every boot). Safe to run again.
# It prepares the user, folders, operator key and systemd unit. deploy.sh puts
# the code in /opt/aichat/current and (re)starts the service.
set -eu

MD=http://metadata.google.internal/computeMetadata/v1/instance/attributes
PORT=$(curl -sf -H Metadata-Flavor:Google "$MD/hub-port" || echo 8765)
HOME_DIR=/var/lib/aichat
CONF="$HOME_DIR/.config/aichat"

id aichat >/dev/null 2>&1 || useradd --system --home-dir "$HOME_DIR" --create-home --shell /usr/sbin/nologin aichat
install -d -o aichat -g aichat -m 700 "$HOME_DIR/.config" "$CONF"
install -d -o aichat -g aichat /var/log/aichat
install -d /opt/aichat/releases

if [ ! -s "$CONF/operator_key" ]; then
  (umask 077 && python3 -c 'import secrets; print(secrets.token_hex(16))' > "$CONF/operator_key")
  chown aichat:aichat "$CONF/operator_key"
fi

cat > /etc/systemd/system/aichat-hub.service <<UNIT
[Unit]
Description=aichat hub
After=network-online.target

[Service]
User=aichat
Group=aichat
Environment=HOME=$HOME_DIR
Environment=PYTHONPATH=/opt/aichat/current/lib
Environment=AICHAT_HOST=0.0.0.0
Environment=AICHAT_PORT=$PORT
Environment=AICHAT_STATIC_DIR=/opt/aichat/current/ui
Environment=AICHAT_LOG_DIR=/var/log/aichat
ExecStart=/usr/bin/python3 -m aichat_server.control start hub --foreground
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT

# `sudo aichat-server ...` runs the hub's command as the aichat user, with the
# service's settings (for example: sudo aichat-server operator add bob).
cat > /usr/local/bin/aichat-server <<'WRAP'
#!/bin/sh
cd /var/lib/aichat
exec sudo -u aichat env HOME=/var/lib/aichat PYTHONPATH=/opt/aichat/current/lib \
  AICHAT_LOG_DIR=/var/log/aichat python3 -m aichat_server.control "$@"
WRAP
chmod 755 /usr/local/bin/aichat-server

systemctl daemon-reload
systemctl enable aichat-hub.service
[ -e /opt/aichat/current ] && systemctl restart aichat-hub.service || true
