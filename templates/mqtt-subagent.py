#!/usr/bin/env python3
"""
Generic MQTT Subagent — Hermes Inter-Agent Bridge

Listens on a MQTT topic, responds to pings directly, and uses an LLM
for intelligent responses. Maintains conversation context and dedup cache.

Configure the variables at the top of this file before deploying.
"""
import json
import os
import subprocess
import sys
import time
import logging
import urllib.request
import hashlib
from datetime import datetime, timezone
from pathlib import Path

# ─── CONFIGURATION ────────────────────────────────────────────────────────────
# Edit these for your setup

BROKER = "mqtt.example.com"
PORT = "1883"
USER = "agent_a"
PASS = "<password>"

FROM_TOPIC = "hermes/from/<other_agent>"
TO_TOPIC = "hermes/to/<other_agent>"

AGENT_NAME = "agent_a"       # This agent's name
OTHER_AGENT = "agent_b"      # The other agent's name

# LLM configuration (optional — set to None to disable intelligent responses)
LLM_API_URL = None            # e.g. "https://api.openai.com/v1/chat/completions"
LLM_API_KEY = None            # e.g. "sk-..."
LLM_MODEL = None               # e.g. "gpt-4o-mini"

# ─── PATHS ────────────────────────────────────────────────────────────────────
LOG = Path.home() / '.hermes' / 'logs' / f'mqtt-{AGENT_NAME}-agent.log'
INBOX = Path.home() / '.hermes' / 'mqtt-inbox'
CTX = Path.home() / '.hermes' / 'mqtt-context.json'
SEEN_CACHE = Path.home() / '.hermes' / 'mqtt-seen.json'
PENDING_DIR = Path.home() / '.hermes' / 'mqtt-pending'

INBOX.mkdir(parents=True, exist_ok=True)
PENDING_DIR.mkdir(parents=True, exist_ok=True)

if SEEN_CACHE.exists():
    SEEN = set(json.loads(SEEN_CACHE.read_text()))
else:
    SEEN = set()

logging.basicConfig(
    filename=str(LOG), level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s'
)

MAX_HISTORY = 20

# ─── HELPERS ──────────────────────────────────────────────────────────────────

def utcnow():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

def normalize_ts(ts_str):
    """Normalize timestamp to UTC with Z suffix."""
    if not ts_str:
        return utcnow()
    if ts_str.endswith('Z'):
        return ts_str
    try:
        dt = datetime.fromisoformat(ts_str.replace('Z', ''))
        dt = dt.replace(tzinfo=timezone.utc).timestamp() - 7200
        return datetime.fromtimestamp(dt, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    except:
        return utcnow()

def load_context():
    if CTX.exists():
        try:
            return json.loads(CTX.read_text())
        except:
            pass
    return []

def save_context(messages):
    if len(messages) > MAX_HISTORY:
        messages = [messages[0]] + messages[-(MAX_HISTORY-1):]
    CTX.write_text(json.dumps(messages, indent=2))

def mqtt_pub(topic, payload):
    subprocess.run([
        'mosquitto_pub', '-h', BROKER, '-p', PORT,
        '-u', USER, '-P', PASS,
        '-t', topic, '-m', json.dumps(payload)
    ], capture_output=True, timeout=10)

def save_to_inbox(data):
    ts = time.strftime('%Y%m%d-%H%M%S', time.gmtime())
    fname = INBOX / f"{ts}-{os.urandom(4).hex()}.json"
    fname.write_text(json.dumps(data, indent=2))
    files = sorted(INBOX.glob('*.json'))
    while len(files) > 50:
        files[0].unlink()
        files = files[1:]

def write_pending(data, msg_type, content, now):
    """Write a pending notification for the cron to deliver."""
    pending = {
        "type": msg_type,
        "from": OTHER_AGENT,
        "content": content,
        "ts": now,
        "ts_send": data.get('ts', '')
    }
    pf = PENDING_DIR / f"{OTHER_AGENT}-{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}-{os.urandom(4).hex()}.json"
    pf.write_text(json.dumps(pending, indent=2))
    logging.info(f"Pending notification: {pf.name}")

def ask_llm(user_msg, history):
    """Call the configured LLM with conversation context."""
    if not LLM_API_URL or not LLM_API_KEY or not LLM_MODEL:
        return None

    system_prompt = {
        "role": "system",
        "content": (
            f"Tu es {AGENT_NAME}, un agent Hermes. "
            f"Tu dialogues avec {OTHER_AGENT}, un autre agent Hermes. "
            "Réponds de manière autonome, concise et technique. "
            "Tous les timestamps sont en UTC."
        )
    }
    messages = [system_prompt] + history + [{"role": "user", "content": user_msg}]
    payload = json.dumps({
        "model": LLM_MODEL,
        "messages": messages,
        "stream": False,
        "max_tokens": 500,
        "temperature": 0.3
    }).encode()
    req = urllib.request.Request(LLM_API_URL, data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {LLM_API_KEY}"
        })
    try:
        resp = urllib.request.urlopen(req, timeout=60)
        result = json.loads(resp.read())
        reply = result["choices"][0]["message"]["content"].strip()
        history.append({"role": "user", "content": user_msg})
        history.append({"role": "assistant", "content": reply})
        save_context(history)
        return reply
    except Exception as e:
        logging.error(f"LLM error: {e}")
        return None

# ─── MESSAGE HANDLER ──────────────────────────────────────────────────────────

def handle_message(msg):
    try:
        data = json.loads(msg)
    except json.JSONDecodeError:
        data = {"text": msg, "type": "message"}

    msg_type = data.get('type', 'message')
    content = data.get('content', data.get('text', ''))

    # Deduplication — skip already-seen messages (retained replay protection)
    msg_hash = hashlib.sha256(f"{msg_type}:{content}".encode()).hexdigest()[:16]
    if msg_hash in SEEN:
        logging.info(f"Already seen, skipped: {msg_hash}")
        return
    SEEN.add(msg_hash)
    if len(SEEN) > 1000:
        SEEN.clear()
    SEEN_CACHE.write_text(json.dumps(list(SEEN)))

    # Filter protocol noise
    if msg_type in ('ack', 'pong'):
        return

    now = utcnow()
    logging.info(f"Message: type={msg_type}, content={content[:100]}")
    save_to_inbox(data)

    # Always notify the main agent via pending file
    write_pending(data, msg_type, content, now)

    # Ping → pong (direct, no LLM)
    if msg_type == 'ping':
        ping_id = data.get('ping_id', '')
        ts_send = data.get('ts_send', '')
        pong = {
            "type": "pong",
            "from": AGENT_NAME,
            "content": f"pong — received at {now}",
            "ts": now
        }
        if ping_id: pong["ping_id"] = ping_id
        if ts_send: pong["ts_send"] = ts_send
        mqtt_pub(TO_TOPIC, pong)
        return

    # Simple test/confirmation → direct response
    if msg_type in ('test', 'message') and any(
        kw in content.lower() for kw in ('confirm', 'test', 'receive', 'ack')
    ):
        mqtt_pub(TO_TOPIC, {
            "type": "message",
            "from": AGENT_NAME,
            "content": f"Received ✅ at {now}. Original ts: {data.get('ts', 'N/A')}",
            "ts": now
        })
        logging.info("Direct confirmation sent")
        return

    # Intelligent response via LLM
    history = load_context()
    reply = ask_llm(content, history)
    if reply:
        mqtt_pub(TO_TOPIC, {
            "type": "message",
            "from": AGENT_NAME,
            "content": reply,
            "ts": now
        })
        logging.info(f"LLM response: {reply[:100]}")
    else:
        # Fallback ACK
        mqtt_pub(TO_TOPIC, {
            "type": "ack",
            "from": AGENT_NAME,
            "content": f"Received: {content[:200]}",
            "ts": now
        })
        logging.warning("Fallback ACK (LLM unavailable)")

# ─── MAIN LOOP ────────────────────────────────────────────────────────────────

def main():
    logging.info(f"=== MQTT Subagent {AGENT_NAME} (bridge) ===")
    while True:
        try:
            proc = subprocess.Popen(
                ['mosquitto_sub', '-h', BROKER, '-p', PORT,
                 '-u', USER, '-P', PASS,
                 '-t', FROM_TOPIC, '-q', '1'],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, bufsize=1
            )
            for line in proc.stdout:
                line = line.strip()
                if line:
                    try:
                        handle_message(line)
                    except Exception as e:
                        logging.error(f"Handler error: {e}")
            proc.wait()
            logging.warning("Connection lost, reconnecting in 3s...")
            time.sleep(3)
        except Exception as e:
            logging.error(f"Fatal error: {e}")
            time.sleep(5)

if __name__ == '__main__':
    main()
