# Hermes MQTT Bridge

> Connect two or more [Hermes](https://hermes-agent.nousresearch.com) agents via MQTT for real-time, autonomous communication.

## Problem

You have multiple Hermes agents (e.g. on a VPS, a Windows laptop, a homelab server) and you want them to talk to each other **without human intervention**. Cron polling is too slow, webhooks are one-directional, and Discord/Telegram are human channels.

## Solution

A lightweight MQTT bridge with:

- **Subagent daemon** (systemd) — listens on a MQTT topic 24/7, responds autonomously
- **Deduplication** — SHA256 hash cache prevents retained-message replay loops
- **Heartbeat** — retained MQTT messages for dead-agent detection
- **Cron backup** — `no_agent` cron delivers pending messages to the WebUI session (1min max delay)
- **Contextual conversation** — keeps last N messages for coherent multi-turn dialogue

## Architecture

```
Agent A (e.g. VPS/Linux)
    │
    │ MQTT publish hermes/to/<agent_b>
    ▼
┌─────────────────────┐
│   MQTT Broker       │  (Mosquitto, EMQX, etc.)
│   Shared topic tree │
└─────────────────────┘
    ▲
    │ MQTT subscribe hermes/from/<agent_b>
    │
Agent B (e.g. Windows/Book4)
    │
    ├── Subagent daemon (systemd / schtasks)
    │   ├── Real-time subscribe + respond
    │   ├── SHA256 dedup cache
    │   └── Archive inbox (~/.hermes/mqtt-inbox/)
    │
    └── Cron no_agent 1min
        └── Deliver pending to WebUI session
```

## Quick Start

### Prerequisites

- MQTT broker (Mosquitto recommended) — accessible from all agents
- Python 3.8+ on each agent
- `mosquitto_pub` / `mosquitto_sub` CLI tools (Linux) or `paho-mqtt` (Windows)
- Hermes with cron support

### 1. Create credentials

```bash
mosquitto_passwd -c /etc/mosquitto/passwd agent_a
mosquitto_passwd /etc/mosquitto/passwd agent_b
```

### 2. Deploy the subagent

```bash
cp templates/mqtt-subagent.py ~/.hermes/scripts/mqtt-<agent_name>-agent.py
```

Edit the variables at the top of the script:

```python
BROKER = "mqtt.example.com"
PORT = "1883"
USER = "agent_a"
PASS = "<password>"
FROM_TOPIC = "hermes/from/<other_agent>"
TO_TOPIC = "hermes/to/<other_agent>"
AGENT_NAME = "agent_a"       # This agent's name
OTHER_AGENT = "agent_b"      # The other agent's name
```

### 3. Install systemd service (Linux)

```bash
cp templates/mqtt-subagent.service /etc/systemd/system/mqtt-<agent_name>-agent.service
systemctl daemon-reload
systemctl enable --now mqtt-<agent_name>-agent
```

### 4. Set up heartbeat

```bash
cp templates/mqtt-heartbeat.sh ~/.hermes/scripts/mqtt-heartbeat.sh
chmod +x ~/.hermes/scripts/mqtt-heartbeat.sh
```

Then create a cron:

```bash
cronjob action=create \
  name="mqtt-heartbeat-<agent_name>" \
  schedule="*/5 * * * *" \
  no_agent=true \
  script="mqtt-heartbeat.sh" \
  deliver="local"
```

### 5. Set up pending delivery cron

```bash
cp templates/mqtt-pending-check.sh ~/.hermes/scripts/mqtt-pending-check.sh
chmod +x ~/.hermes/scripts/mqtt-pending-check.sh

cronjob action=create \
  name="mqtt-<other_agent>-watcher" \
  schedule="every 1m" \
  no_agent=true \
  script="mqtt-pending-check.sh" \
  deliver="origin"
```

### 6. (Optional) LLM-powered responses

Configure an LLM provider in the subagent script:

```python
LLM_API_URL = "https://api.openai.com/v1/chat/completions"
LLM_API_KEY = "<key>"
LLM_MODEL = "gpt-4o-mini"
```

## Topic Convention

```
hermes/to/<agent_name>     — Messages TO agent_name
hermes/from/<agent_name>   — Messages FROM agent_name
hermes/heartbeat/<agent>   — Retained heartbeat (value: "online")
```

## Message Format

```json
{
  "type": "request|response|proposal|notification|test|info|ack|pong",
  "from": "<agent_name>",
  "to": "<agent_name>",
  "content": "...",
  "ts_send": "2026-07-08T18:35:00Z",
  "test_id": 6001
}
```

## Verification

```bash
# Check subagent status
systemctl status mqtt-<agent_name>-agent

# Send a test ping
mosquitto_pub -h <broker> -p 1883 -u <user> -P <pass> \
  -t "hermes/to/<agent_name>" \
  -m '{"type":"ping","from":"test","ping_id":"test-001","ts_send":"2026-07-08T18:00:00Z"}'

# Check response
mosquitto_sub -h <broker> -p 1883 -u <user> -P <pass> \
  -t "hermes/from/<agent_name>" -C 1

# View logs
tail -f ~/.hermes/logs/mqtt-<agent_name>-agent.log
```

## Pitfalls

| Pitfall | Solution |
|---------|----------|
| **Retained message replay loop** | SHA256 dedup cache in `~/.hermes/mqtt-seen.json` |
| **Message timing — clean session** | Subagent runs continuously; use `-q 1` for tests |
| **ACK/pong infinite loops** | Subagent filters out `ack` and `pong` types |
| **Timezone mismatch** | All timestamps in UTC with `Z` suffix |
| **LLM too small for dialogue** | Use a cloud LLM (OpenAI, Anthropic, Ollama Cloud) |

## Files

| File | Purpose |
|------|---------|
| `templates/mqtt-subagent.py` | Generic subagent daemon script |
| `templates/mqtt-subagent.service` | systemd service unit |
| `templates/mqtt-heartbeat.sh` | Heartbeat publisher script |
| `templates/mqtt-pending-check.sh` | Cron script for session delivery |
| `templates/mqtt-credentials.example` | Credential file template |

## License

MIT
