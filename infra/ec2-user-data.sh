#!/bin/bash
# First-boot setup for the AgentGate backend on Ubuntu 24.04.
# Paste into "User data" when launching the instance, after editing the two values below.
# NOT YET RUN ON A REAL INSTANCE: read it through before first use.
set -euo pipefail

REPO_URL="https://github.com/YOUR_USER/agentgate.git"   # your repository
GATE_API_KEY="PASTE_THE_SAME_KEY_YOU_SET_ON_VERCEL"

apt-get update -y
apt-get install -y python3-venv python3-pip git

useradd --system --create-home --shell /usr/sbin/nologin gate
sudo -u gate git clone --depth 1 "$REPO_URL" /home/gate/agentgate
sudo -u gate python3 -m venv /home/gate/venv
sudo -u gate /home/gate/venv/bin/pip install --no-cache-dir -r /home/gate/agentgate/backend/requirements.txt

cat > /home/gate/agentgate/backend/.env <<ENV
GATE_API_KEY=${GATE_API_KEY}
GATE_IDLE_SHUTDOWN_MINUTES=20
GATE_SHUTDOWN_COMMAND=sudo /sbin/shutdown -h now
ENV
chown gate:gate /home/gate/agentgate/backend/.env
chmod 600 /home/gate/agentgate/backend/.env

# The service user may do exactly one privileged thing: power the machine off.
echo 'gate ALL=(root) NOPASSWD: /sbin/shutdown -h now' > /etc/sudoers.d/gate-shutdown
chmod 440 /etc/sudoers.d/gate-shutdown

cat > /etc/systemd/system/agentgate.service <<'UNIT'
[Unit]
Description=AgentGate API
After=network-online.target
Wants=network-online.target

[Service]
User=gate
WorkingDirectory=/home/gate/agentgate/backend
ExecStart=/home/gate/venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
Restart=on-failure
PrivateTmp=true
MemoryMax=1500M

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now agentgate
