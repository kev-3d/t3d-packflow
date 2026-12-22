"""Daily, weekly and monthly Slack digests of the shipment checklist.

- Daily (weekdays): packages packed the previous working day (Monday covers Friday to Sunday), and every
  package packed and still waiting for the courier, overdue ones first.
- Weekly (Mondays): packed and picked up Monday-Sunday of last week, compared with the week before.
- Monthly (1st): the same for last calendar month.

All are sent at the configured hour (default 08:00) in the configured time zone, through the Slack outbox
(so failures are retried). ``digest_runs`` records each one sent, so a restart or a second worker never
sends it twice; if the app was down at that hour, it is sent when it comes back the same day.
Timestamps are stored in UTC ISO text, so a local period is turned into UTC bounds and compared as text.
"""
from __future__ import annotations

import logging
import os
import threading
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import slack_notify, slack_outbox
from .database import connect, now_iso

logger = logging.getLogger(__name__)

KINDS = ("daily", "weekly", "monthly")
SCHEDULE_KEY = "digest_schedule"
DEFAULT_HOUR = 8
LOOP_SECONDS = 60
LIST_LIMIT = 15  # rows listed per section; the rest is summarised as "+N more"
TITLES = {"daily": "📊 Daily summary", "weekly": "📅 Weekly summary", "monthly": "🗓️ Monthly summary"}
SLOT_LABELS = {"morning": "AM", "afternoon": "PM"}

_loop_started = threading.Event()


@dataclass(frozen=True)
class Period:
    kind: str
    start: date  # first local day included
    end: date  # first local day not included

    @property
    def label(self) -> str:
        last = self.end - timedelta(days=1)
        if self.kind == "monthly":
            return self.start.strftime("%B %Y")
        if self.start == last:
            return last.strftime("%a %d %b %Y")
        return f"{self.start.strftime('%a %d %b')} – {last.strftime('%a %d %b %Y')}"

    def previous(self) -> Period:
        if self.kind == "monthly":
            start = (self.start - timedelta(days=1)).replace(day=1)
            return Period(self.kind, start, self.start)
        return Period(self.kind, self.start - (self.end - self.start), self.start)


# ---------- settings ----------

def _zone(name: str) -> tzinfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return datetime.now().astimezone().tzinfo or timezone.utc


def _default_timezone() -> str:
    return os.getenv("PACKFLOW_TIMEZONE", "").strip() or "UTC"


def schedule_settings() -> dict[str, Any]:
    stored = slack_outbox._stored(SCHEDULE_KEY)
    hour = stored.get("hour", DEFAULT_HOUR)
    return {"timezone": str(stored.get("timezone") or _default_timezone()),
            "hour": hour if isinstance(hour, int) and 0 <= hour <= 23 else DEFAULT_HOUR}


def save_schedule_settings(timezone_name: str | None = None, hour: int | None = None) -> dict[str, Any]:
    current = schedule_settings()
    if timezone_name is not None:
        try:
            ZoneInfo(timezone_name.strip())
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError(f"Unknown time zone: {timezone_name} (use a name like America/New_York).") from error
        current["timezone"] = timezone_name.strip()
    if hour is not None:
        if not 0 <= hour <= 23:
            raise ValueError("The hour must be between 0 and 23.")
        current["hour"] = hour
    slack_outbox._store(SCHEDULE_KEY, current)
    return schedule_settings()


# ---------- periods ----------

def period_for(kind: str, today: date) -> Period:
    """The period a digest sent on ``today`` (local date) reports on."""
    if kind == "daily":
        back = 3 if today.weekday() == 0 else 1  # Monday reports Friday to Sunday
        return Period(kind, today - timedelta(days=back), today)
    if kind == "weekly":
        monday = today - timedelta(days=today.weekday())
        return Period(kind, monday - timedelta(days=7), monday)
    if kind == "monthly":
        first = today.replace(day=1)
        return Period(kind, (first - timedelta(days=1)).replace(day=1), first)
    raise ValueError(f"Unknown digest: {kind}")


def is_due(kind: str, now_local: datetime, hour: int) -> bool:
    if now_local.hour < hour:
        return False
    if kind == "daily":
        return now_local.weekday() < 5
    if kind == "weekly":
        return now_local.weekday() == 0
    return now_local.day == 1


def _utc_bound(day: date, zone: tzinfo) -> str:
    return datetime.combine(day, time(), zone).astimezone(timezone.utc).isoformat(timespec="seconds")


# ---------- data ----------

_SELECT = """SELECT s.id, s.po, s.client, s.destination, s.forwarder, s.pickup_date, s.pickup_slot,
                    s.packed_at, s.picked_up_at, o.order_number
               FROM shipments s LEFT JOIN orders o ON o.id = s.order_id"""


def _rows(db: Any, where: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    return [dict(row) for row in db.execute(f"{_SELECT} WHERE {where} ORDER BY s.id", params).fetchall()]


def _between(db: Any, column: str, period: Period, zone: tzinfo) -> list[dict[str, Any]]:
    return _rows(db, f"s.{column} >= ? AND s.{column} < ?",
                 (_utc_bound(period.start, zone), _utc_bound(period.end, zone)))


def _parse(value: str | None) -> datetime | None:
    try:
        moment = datetime.fromisoformat(value) if value else None
    except ValueError:
        return None
    return moment.replace(tzinfo=timezone.utc) if moment and moment.tzinfo is None else moment


def _average_hours(rows: list[dict[str, Any]]) -> float | None:
    spans = []
    for row in rows:
        packed, picked = _parse(row.get("packed_at")), _parse(row.get("picked_up_at"))
        if packed and picked and picked >= packed:
            spans.append((picked - packed).total_seconds() / 3600)
    return round(sum(spans) / len(spans), 1) if spans else None


def collect(period: Period, zone: tzinfo, today: date) -> dict[str, Any]:
    """Numbers and lists for one digest; ``today`` (local) decides which pending packages are overdue."""
    with connect() as db:
        packed = _between(db, "packed_at", period, zone)
        picked = _between(db, "picked_up_at", period, zone)
        pending = _rows(db, "s.pack_status = 'packed'")
        to_pack = db.execute("SELECT COUNT(*) AS n FROM shipments WHERE pack_status = 'to_pack'").fetchone()["n"]
        previous = None
        if period.kind != "daily":
            before = period.previous()
            previous = {"packed": len(_between(db, "packed_at", before, zone)),
                        "picked_up": len(_between(db, "picked_up_at", before, zone))}
    today_text = today.isoformat()
    for row in pending:
        row["overdue"] = bool(row["pickup_date"] and row["pickup_date"] < today_text)
    # Overdue first, then by pickup day (no day assigned last).
    pending.sort(key=lambda row: (not row["overdue"], row["pickup_date"] or "9999", row["id"]))
    return {
        "kind": period.kind,
        "period": {"start": period.start.isoformat(), "end": period.end.isoformat(), "label": period.label},
        "packed": packed,
        "picked_up": picked,
        "pending": pending,
        "overdue": sum(row["overdue"] for row in pending),
        "unscheduled": sum(not row["pickup_date"] for row in pending),
        "to_pack": int(to_pack),
        "previous": previous,
        "average_hours_to_pickup": _average_hours(picked),
        "by_carrier": Counter((row["forwarder"] or "—") for row in picked).most_common(),
        "top_clients": Counter((row["client"] or "—") for row in packed).most_common(5),
    }


# ---------- message ----------

def _name(row: dict[str, Any]) -> str:
    return row.get("po") or row.get("order_number") or f"#{row['id']}"


def _line(row: dict[str, Any]) -> str:
    destination = f" → {row['destination']}" if row.get("destination") else ""
    return f"• *{_name(row)}* — {row.get('client') or '—'}{destination}"


def _pending_line(row: dict[str, Any]) -> str:
    if row["pickup_date"]:
        slot = SLOT_LABELS.get(row.get("pickup_slot") or "", "")
        when = f"{date.fromisoformat(row['pickup_date']).strftime('%a %d %b')}{' ' + slot if slot else ''}"
    else:
        when = "no pickup day"
    flag = "⚠️ overdue · " if row["overdue"] else ""
    return f"{_line(row)} · {flag}{when}"


def _listing(title: str, lines: list[str]) -> dict[str, Any]:
    shown = lines[:LIST_LIMIT]
    more = len(lines) - len(shown)
    body = "\n".join(shown) + (f"\n_+{more} more_" if more else "")
    return {"type": "section", "text": {"type": "mrkdwn", "text": f"*{title}*\n{body}"[:2900]}}


def _delta(now: int, before: int) -> str:
    if before == now:
        return " (same as before)"
    return f" ({'+' if now > before else ''}{now - before} vs previous)"


def build_message(data: dict[str, Any]) -> dict[str, Any]:
    kind = data["kind"]
    title = f"{TITLES[kind]} — {data['period']['label']}"
    previous = data["previous"]
    packed, picked, pending = len(data["packed"]), len(data["picked_up"]), len(data["pending"])
    waiting = f"{pending}" + (f" ({data['overdue']} overdue)" if data["overdue"] else "")
    fields = [
        f"*Processed (packed)*\n{packed}{_delta(packed, previous['packed']) if previous else ''}",
        f"*Picked up by courier*\n{picked}{_delta(picked, previous['picked_up']) if previous else ''}",
        f"*Waiting for pickup now*\n{waiting}",
        f"*Still to pack*\n{data['to_pack']}",
    ]
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": title[:150], "emoji": True}},
        {"type": "section", "fields": [{"type": "mrkdwn", "text": text} for text in fields]},
    ]
    if kind == "daily":
        if data["packed"]:
            blocks.append(_listing("Processed", [_line(row) for row in data["packed"]]))
    else:
        details = []
        if data["average_hours_to_pickup"] is not None:
            details.append(f"Average time from packed to pickup: *{data['average_hours_to_pickup']} h*")
        if data["by_carrier"]:
            details.append("By courier: " + ", ".join(f"{name} *{count}*" for name, count in data["by_carrier"]))
        if data["top_clients"]:
            details.append("Top clients (packed): " + ", ".join(f"{name} *{count}*" for name, count in data["top_clients"]))
        if details:
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(details)[:2900]}})
    if data["pending"]:
        blocks.append(_listing("Waiting for pickup", [_pending_line(row) for row in data["pending"]]))
    elif kind == "daily":
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "Nothing waiting for the courier. 🎉"}]})
    people = slack_outbox.mentions_for(f"digest_{kind}")
    if people:
        blocks.insert(1, slack_notify.mention_block(people))
    text = f"{title}: {packed} packed, {picked} picked up, {pending} waiting for pickup"
    return slack_notify.decorate({"text": text, "blocks": blocks},
                                 url=slack_notify.app_link(page="checklist"), label="Open Checklist")


# ---------- sending ----------

def _local_now(now: datetime | None = None) -> tuple[datetime, tzinfo, int]:
    settings = schedule_settings()
    zone = _zone(settings["timezone"])
    return (now or datetime.now(timezone.utc)).astimezone(zone), zone, settings["hour"]


def preview(kind: str, day: date | None = None) -> dict[str, Any]:
    """What the digest sent on ``day`` (default today) would say, without sending it."""
    now_local, zone, _ = _local_now()
    today = day or now_local.date()
    data = collect(period_for(kind, today), zone, today)
    return {"data": data, "message": build_message(data)}


def send_now(kind: str) -> str:
    """Admin button: send today's digest now (even if switched off); not recorded in digest_runs."""
    return slack_outbox.enqueue(f"digest_{kind}", preview(kind)["message"], wait=True, force=True)


def send_due(now: datetime | None = None) -> list[str]:
    """Send every digest whose time has come and that was not sent yet for its period."""
    if slack_notify.configured_mode() is None:
        return []
    now_local, zone, hour = _local_now(now)
    enabled = slack_outbox.event_settings()
    sent = []
    for kind in KINDS:
        if not enabled.get(f"digest_{kind}", True) or not is_due(kind, now_local, hour):
            continue
        period = period_for(kind, now_local.date())
        message = build_message(collect(period, zone, now_local.date()))
        with connect() as db:
            claimed = db.execute(
                "INSERT INTO digest_runs (kind, period_start, created_at) VALUES (?, ?, ?) "
                "ON CONFLICT (kind, period_start) DO NOTHING", (kind, period.start.isoformat(), now_iso())).rowcount
        if not claimed:
            continue
        status = slack_outbox.enqueue(f"digest_{kind}", message, wait=True)
        with connect() as db:
            db.execute("UPDATE digest_runs SET outbox_status = ? WHERE kind = ? AND period_start = ?",
                       (status, kind, period.start.isoformat()))
        sent.append(kind)
    return sent


def _loop() -> None:
    while True:
        try:
            send_due()
        except Exception:  # the loop must survive a database hiccup
            logger.exception("Slack digest loop failed")
        threading.Event().wait(LOOP_SECONDS)


def start_loop() -> None:
    """Started once at app start-up (lifespan); checks every minute whether a digest is due."""
    if _loop_started.is_set():
        return
    _loop_started.set()
    threading.Thread(target=_loop, name="slack-digests", daemon=True).start()
