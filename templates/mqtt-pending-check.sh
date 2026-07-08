#!/bin/bash
# MQTT Pending Check — deliver pending messages to the Hermes session
# Used as a no_agent cron script (every 1m)

PENDING_DIR="$HOME/.hermes/mqtt-pending"

if [ ! -d "$PENDING_DIR" ]; then
    exit 0
fi

shopt -s nullglob
files=("$PENDING_DIR"/*.json)

if [ ${#files[@]} -eq 0 ]; then
    exit 0
fi

for f in "${files[@]}"; do
    echo "--- MESSAGE FROM REMOTE AGENT ---"
    cat "$f"
    echo ""
    rm -f "$f"
done
