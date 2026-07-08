#!/bin/bash
# MQTT Heartbeat — publish retained "online" status
# Configure: BROKER, USER, PASS, TOPIC

BROKER="mqtt.example.com"
PORT="1883"
USER="agent_a"
PASS="<password>"
TOPIC="hermes/heartbeat/agent_a"

mosquitto_pub -h "$BROKER" -p "$PORT" -t "$TOPIC" \
  -m "online" -u "$USER" -P "$PASS" -r
