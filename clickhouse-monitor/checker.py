#!/usr/bin/env python3
"""ClickHouse health monitor with Telegram notifications."""

import os
import ssl
import json
import logging
import urllib.request
import urllib.error
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

# ── Config ────────────────────────────────────────────────────────────────────

CONFIG_PATH = Path(os.environ.get("MONITOR_CONFIG", "/etc/clickhouse-monitor/config.json"))
STATE_PATH  = Path(os.environ.get("MONITOR_STATE",  "/var/lib/clickhouse-monitor/state.json"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("ch-monitor")


def load_config() -> dict:
    with CONFIG_PATH.open() as f:
        return json.load(f)


# ── State ─────────────────────────────────────────────────────────────────────

def load_state() -> dict:
    try:
        with STATE_PATH.open() as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state: dict):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with STATE_PATH.open("w") as f:
        json.dump(state, f, indent=2, default=str)


# ── ClickHouse query via HTTP interface ───────────────────────────────────────

def run_query(cfg: dict, sql: str) -> tuple[bool, str]:
    """Returns (ok, message)."""
    ch      = cfg["clickhouse"]
    host    = ch["host"]
    port    = ch.get("port", 8123)
    user    = ch.get("user", "default")
    password = ch.get("password", "")
    timeout = ch.get("timeout_sec", 10)
    use_ssl = ch.get("ssl", port == 8443)
    ssl_verify = ch.get("ssl_verify", True)

    scheme = "https" if use_ssl else "http"
    url = f"{scheme}://{host}:{port}/"

    ctx = None
    if use_ssl:
        ctx = ssl.create_default_context()
        if not ssl_verify:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE

    req = urllib.request.Request(
        url,
        data=sql.encode(),
        headers={
            "X-ClickHouse-User": user,
            "X-ClickHouse-Key":  password,
            "Content-Type":      "text/plain",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            body = resp.read().decode().strip()
            return True, body
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode().strip()}"
    except Exception as e:
        return False, str(e)


# ── Telegram ──────────────────────────────────────────────────────────────────

def send_telegram(cfg: dict, text: str):
    token   = cfg["telegram"]["bot_token"]
    chat_id = cfg["telegram"]["chat_id"]
    url     = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({
        "chat_id":    chat_id,
        "text":       text,
        "parse_mode": "HTML",
    }).encode()
    req = urllib.request.Request(url, data=payload,
                                  headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            log.info("Telegram notification sent.")
    except Exception as e:
        log.error("Failed to send Telegram message: %s", e)


# ── Daily report ──────────────────────────────────────────────────────────────

def maybe_send_daily_report(cfg: dict, state: dict):
    """Send 'all good' report once per day if ClickHouse is up."""
    if state.get("down", False):
        return  # skip while down

    now = datetime.now(timezone.utc)
    last_str = state.get("last_daily_report")

    if last_str:
        last = datetime.fromisoformat(last_str)
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        if (now - last).total_seconds() < 86400:
            return  # not 24 h yet

    host = cfg["clickhouse"]["host"]
    now_str = now.strftime("%Y-%m-%d %H:%M UTC")
    text = (
        f"✅ <b>ClickHouse — ежедневный отчёт</b>\n"
        f"Host: <code>{host}</code>\n"
        f"Время: {now_str}\n\n"
        f"Все проверки пройдены, сервер работает нормально."
    )
    send_telegram(cfg, text)
    state["last_daily_report"] = now.isoformat()
    log.info("Daily report sent.")


# ── Core check logic ──────────────────────────────────────────────────────────

def check_once(cfg: dict, state: dict) -> dict:
    checks = cfg.get("checks", [{"name": "ping", "sql": "SELECT 1"}])
    host   = cfg["clickhouse"]["host"]
    now    = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    failed = []

    for check in checks:
        name = check["name"]
        sql  = check["sql"]
        ok, msg = run_query(cfg, sql)
        log.info("Check %-20s → %s  %s", name, "OK" if ok else "FAIL", msg[:120])
        if not ok:
            failed.append((name, msg))

    was_down = state.get("down", False)

    if failed:
        details = "\n".join(f"  • <b>{n}</b>: {m}" for n, m in failed)
        if not was_down:
            text = (
                f"🔴 <b>ClickHouse DOWN</b>\n"
                f"Host: <code>{host}</code>\n"
                f"Время: {now}\n\n"
                f"Упавшие проверки:\n{details}"
            )
            send_telegram(cfg, text)
        state["down"]       = True
        state["down_since"] = state.get("down_since", now)
    else:
        if was_down:
            down_since = state.get("down_since", "неизвестно")
            text = (
                f"🟢 <b>ClickHouse RECOVERED</b>\n"
                f"Host: <code>{host}</code>\n"
                f"Упал: {down_since}\n"
                f"Восстановлен: {now}"
            )
            send_telegram(cfg, text)
        state["down"]       = False
        state["down_since"] = None

    state["last_check"] = now
    return state


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    cfg   = load_config()
    state = load_state()
    state = check_once(cfg, state)
    maybe_send_daily_report(cfg, state)
    save_state(state)


if __name__ == "__main__":
    main()
