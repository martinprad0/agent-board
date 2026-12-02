#!/usr/bin/env bash
# Copy the relay and the current board page to the relay host ($RELAY_HOST) (~/board-ro) and restart its user service.
# The push key (~/.config/agent-board/publish-key) goes along as ~/board-ro/push-key.
set -euo pipefail
: "${RELAY_HOST:?set RELAY_HOST to the ssh host that runs the relay}"
cd "$(dirname "$0")"
python3 -m py_compile relay.py publish.py
ssh "$RELAY_HOST" 'mkdir -p ~/board-ro && chmod 700 ~/board-ro'
rsync -a relay.py board-ro.service ../board.html "$RELAY_HOST":board-ro/
rsync -a --chmod=F600 ~/.config/agent-board/publish-key "$RELAY_HOST":board-ro/push-key
ssh "$RELAY_HOST" 'mkdir -p ~/.config/systemd/user && cp ~/board-ro/board-ro.service ~/.config/systemd/user/ &&
  systemctl --user daemon-reload && systemctl --user enable --now board-ro.service &&
  systemctl --user restart board-ro.service && sleep 1 && systemctl --user is-active board-ro.service'
