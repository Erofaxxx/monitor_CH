#!/usr/bin/env bash
# install.sh — run as root
set -euo pipefail

INSTALL_DIR="/usr/local/bin/clickhouse-monitor"
CONFIG_DIR="/etc/clickhouse-monitor"
STATE_DIR="/var/lib/clickhouse-monitor"
USER="clickhouse-monitor"

echo "==> Creating system user..."
id "$USER" &>/dev/null || useradd --system --no-create-home --shell /usr/sbin/nologin "$USER"

echo "==> Creating directories..."
mkdir -p "$INSTALL_DIR" "$CONFIG_DIR" "$STATE_DIR"
chown "$USER:$USER" "$STATE_DIR"

echo "==> Copying script..."
cp checker.py "$INSTALL_DIR/checker.py"
chmod 755 "$INSTALL_DIR/checker.py"

echo "==> Creating Python venv..."
python3 -m venv "$INSTALL_DIR/venv"
# no external deps needed — stdlib only

echo "==> Installing config (won't overwrite existing)..."
if [ ! -f "$CONFIG_DIR/config.json" ]; then
    cp config.json "$CONFIG_DIR/config.json"
    chmod 640 "$CONFIG_DIR/config.json"
    chown root:"$USER" "$CONFIG_DIR/config.json"
    echo "    ✏️  Edit $CONFIG_DIR/config.json before starting!"
else
    echo "    Config already exists, skipping."
fi

echo "==> Installing systemd units..."
cp clickhouse-monitor.service /etc/systemd/system/
cp clickhouse-monitor.timer   /etc/systemd/system/

echo "==> Reloading systemd..."
systemctl daemon-reload

echo ""
echo "Done! Next steps:"
echo "  1. Edit  $CONFIG_DIR/config.json"
echo "  2. Test:  systemctl start clickhouse-monitor.service"
echo "  3.        journalctl -u clickhouse-monitor -f"
echo "  4. Enable: systemctl enable --now clickhouse-monitor.timer"
