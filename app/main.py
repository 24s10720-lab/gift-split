"""FastAPI backend for the Gift-Split (생일 선물 자동 N빵 모금) web app."""

from __future__ import annotations

import math
import secrets
import string
import urllib.request
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.db import get_connection, init_db, is_postgres, rows_to_dicts

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="선물 N빵 (Gift-Split)", version="1.0.0")


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "db": "supabase" if is_postgres() else "sqlite"}


# ---------- Pydantic Schemas ----------


class FriendCreate(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    birth_month: int = Field(ge=1, le=12)
    birth_day: int = Field(ge=1, le=31)
    contact: str = ""
    memo: str = ""


class PoolCreate(BaseModel):
    recipient_name: str = Field(min_length=1, max_length=40)
    recipient_friend_id: int | None = None
    gift_title: str = Field(min_length=1, max_length=80)
    target_amount: int = Field(gt=0)
    target_participants: int = Field(default=0, ge=0)
    round_unit: int = Field(default=100, ge=1)
    deadline: str = Field(min_length=8, max_length=20)
    organizer_name: str = Field(default="총무", min_length=1, max_length=40)
    toss_link: str = ""
    kakaopay_link: str = ""
    bank_account: str = ""
    webhook_url: str = ""
    include_organizer: bool = True


class PoolUpdate(BaseModel):
    gift_title: str | None = None
    target_amount: int | None = Field(default=None, gt=0)
    target_participants: int | None = Field(default=None, ge=0)
    round_unit: int | None = Field(default=None, ge=1)
    deadline: str | None = None
    toss_link: str | None = None
    kakaopay_link: str | None = None
    bank_account: str | None = None
    webhook_url: str | None = None
    status: Literal["open", "closed", "completed"] | None = None


class JoinPoolRequest(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    friend_id: int | None = None
    note: str = ""


class PaymentStatusUpdate(BaseModel):
    payment_status: Literal["pending", "self_reported", "confirmed"]
    paid_amount: int | None = Field(default=None, ge=0)


class ReminderSendRequest(BaseModel):
    custom_message: str | None = None


# ---------- Helpers ----------


def _days_until_birthday(month: int, day: int, today: date | None = None) -> int:
    today = today or date.today()
    for year in (today.year, today.year + 1):
        try:
            target = date(year, month, day)
        except ValueError:
            # Handle Feb 29 on non-leap years by using Feb 28
            target = date(year, month, 28)
        if target >= today:
            return (target - today).days
    return 365


def _generate_slug(prefix: str = "gift") -> str:
    alphabet = string.ascii_lowercase + string.digits
    suffix = "".join(secrets.choice(alphabet) for _ in range(6))
    return f"{prefix}-{suffix}"


def _calc_split(target_amount: int, count: int, round_unit: int) -> int:
    if count <= 0:
        return target_amount
    raw = target_amount / count
    unit = max(1, round_unit)
    return int(math.ceil(raw / unit) * unit)


def _enrich_pool(pool_row: dict[str, Any], participants: list[dict[str, Any]]) -> dict[str, Any]:
    count = len(participants)
    target_p = pool_row.get("target_participants") or 0
    divisor = target_p if target_p > 0 else count
    per_person = _calc_split(pool_row["target_amount"], divisor, pool_row["round_unit"])
    confirmed_total = sum(
        p["paid_amount"] if p["paid_amount"] > 0 else per_person
        for p in participants
        if p["payment_status"] == "confirmed"
    )
    reported_total = sum(
        p["paid_amount"] if p["paid_amount"] > 0 else per_person
        for p in participants
        if p["payment_status"] in ("confirmed", "self_reported")
    )
    unpaid = [p for p in participants if p["payment_status"] == "pending"]
    try:
        dl = datetime.strptime(pool_row["deadline"], "%Y-%m-%d").date()
        days_left = (dl - date.today()).days
    except ValueError:
        days_left = 0

    return {
        **pool_row,
        "target_participants": target_p,
        "is_fixed_split": target_p > 0,
        "participant_count": count,
        "per_person_amount": per_person,
        "confirmed_total": confirmed_total,
        "reported_total": reported_total,
        "unpaid_count": len(unpaid),
        "days_left": days_left,
        "participants": participants,
    }


def _build_reminder_text(pool: dict[str, Any], base_url: str = "") -> str:
    unpaid_names = [p["name"] for p in pool["participants"] if p["payment_status"] == "pending"]
    join_url = f"{base_url.rstrip('/')}/pool/{pool['slug']}" if base_url else f"/pool/{pool['slug']}"
    per_amt = f"{pool['per_person_amount']:,}원"
    d_str = (
        f"D-{pool['days_left']}"
        if pool["days_left"] > 0
        else ("D-DAY (오늘 마감)" if pool["days_left"] == 0 else f"마감 {abs(pool['days_left'])}일 경과")
    )
    count_str = (
        f"{pool['participant_count']}/{pool['target_participants']}명"
        if pool.get("target_participants", 0) > 0
        else f"{pool['participant_count']}명"
    )
    lines = [
        f"🎁 [{pool['recipient_name']} 생일 선물 모금 안내] ({d_str})",
        f"• 선물: {pool['gift_title']} (목표 {pool['target_amount']:,}원)",
        f"• 참여 현황: {count_str} → 1인당 {per_amt}",
    ]
    if unpaid_names:
        mentions = " ".join(f"@{name}" for name in unpaid_names)
        lines.append(f"• 아직 입금 전인 분: {mentions}")
    else:
        lines.append("• 현재 모든 참여자가 입금 완료했습니다! 🎉")

    if pool["bank_account"]:
        lines.append(f"• 계좌: {pool['bank_account']}")
    lines.append(f"• 참여/입금체크 링크: {join_url}")
    return "\n".join(lines)


# ---------- Friends API ----------


@app.get("/api/friends")
def list_friends() -> dict[str, Any]:
    with get_connection() as conn:
        rows = rows_to_dicts(conn.execute("SELECT * FROM friends ORDER BY birth_month, birth_day").fetchall())
    today = date.today()
    for r in rows:
        r["days_until"] = _days_until_birthday(r["birth_month"], r["birth_day"], today)
    rows.sort(key=lambda x: x["days_until"])
    return {"friends": rows}


@app.post("/api/friends")
def create_friend(payload: FriendCreate) -> dict[str, Any]:
    with get_connection() as conn:
        inserted = conn.execute(
            "INSERT INTO friends (name, birth_month, birth_day, contact, memo) VALUES (?, ?, ?, ?, ?) RETURNING id",
            (payload.name.strip(), payload.birth_month, payload.birth_day, payload.contact.strip(), payload.memo.strip()),
        ).fetchone()
        new_id = inserted["id"] if isinstance(inserted, dict) else inserted[0]
        conn.commit()
        row = dict(conn.execute("SELECT * FROM friends WHERE id = ?", (new_id,)).fetchone())
    row["days_until"] = _days_until_birthday(row["birth_month"], row["birth_day"])
    return row


@app.delete("/api/friends/{friend_id}")
def delete_friend(friend_id: int) -> dict[str, bool]:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM friends WHERE id = ?", (friend_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="친구를 찾을 수 없습니다.")
    return {"ok": True}


# ---------- Pools API ----------


@app.get("/api/pools")
def list_pools() -> dict[str, Any]:
    with get_connection() as conn:
        pools = rows_to_dicts(conn.execute("SELECT * FROM pools ORDER BY id DESC").fetchall())
        result = []
        for p in pools:
            parts = rows_to_dicts(
                conn.execute("SELECT * FROM participants WHERE pool_id = ? ORDER BY id ASC", (p["id"],)).fetchall()
            )
            result.append(_enrich_pool(p, parts))
    return {"pools": result}


@app.get("/api/pools/{slug}")
def get_pool(slug: str, request: Request) -> dict[str, Any]:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM pools WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="모금 방을 찾을 수 없습니다.")
        parts = rows_to_dicts(
            conn.execute("SELECT * FROM participants WHERE pool_id = ? ORDER BY id ASC", (row["id"],)).fetchall()
        )
    enriched = _enrich_pool(dict(row), parts)
    base_url = str(request.base_url).rstrip("/")
    enriched["reminder_text"] = _build_reminder_text(enriched, base_url=base_url)
    return enriched


@app.post("/api/pools")
def create_pool(payload: PoolCreate) -> dict[str, Any]:
    slug = _generate_slug()
    with get_connection() as conn:
        inserted = conn.execute(
            """
            INSERT INTO pools (
                slug, recipient_name, recipient_friend_id, gift_title,
                target_amount, target_participants, round_unit, deadline, organizer_name,
                toss_link, kakaopay_link, bank_account, webhook_url
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            RETURNING id
            """,
            (
                slug,
                payload.recipient_name.strip(),
                payload.recipient_friend_id,
                payload.gift_title.strip(),
                payload.target_amount,
                payload.target_participants,
                payload.round_unit,
                payload.deadline.strip(),
                payload.organizer_name.strip(),
                payload.toss_link.strip(),
                payload.kakaopay_link.strip(),
                payload.bank_account.strip(),
                payload.webhook_url.strip(),
            ),
        ).fetchone()
        pool_id = inserted["id"] if isinstance(inserted, dict) else inserted[0]
        if payload.include_organizer:
            conn.execute(
                "INSERT INTO participants (pool_id, name, payment_status, paid_amount) VALUES (?, ?, 'pending', 0)",
                (pool_id, payload.organizer_name.strip()),
            )
        conn.commit()
        row = dict(conn.execute("SELECT * FROM pools WHERE id = ?", (pool_id,)).fetchone())
        parts = rows_to_dicts(
            conn.execute("SELECT * FROM participants WHERE pool_id = ? ORDER BY id ASC", (pool_id,)).fetchall()
        )
    return _enrich_pool(row, parts)


@app.patch("/api/pools/{slug}")
def update_pool(slug: str, payload: PoolUpdate) -> dict[str, Any]:
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="수정할 항목이 없습니다.")
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM pools WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="모금 방을 찾을 수 없습니다.")
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(f"UPDATE pools SET {set_clause} WHERE id = ?", (*updates.values(), row["id"]))
        conn.commit()
        updated = dict(conn.execute("SELECT * FROM pools WHERE id = ?", (row["id"],)).fetchone())
        parts = rows_to_dicts(
            conn.execute("SELECT * FROM participants WHERE pool_id = ? ORDER BY id ASC", (row["id"],)).fetchall()
        )
    return _enrich_pool(updated, parts)


@app.delete("/api/pools/{slug}")
def delete_pool(slug: str) -> dict[str, bool]:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM pools WHERE slug = ?", (slug,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="모금 방을 찾을 수 없습니다.")
    return {"ok": True}


# ---------- Participants & Split API ----------


@app.post("/api/pools/{slug}/join")
def join_pool(slug: str, payload: JoinPoolRequest, request: Request) -> dict[str, Any]:
    name = payload.name.strip()
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM pools WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="모금 방을 찾을 수 없습니다.")
        if row["status"] != "open":
            raise HTTPException(status_code=400, detail="이미 마감된 모금 방입니다.")
        if name == row["recipient_name"]:
            raise HTTPException(status_code=400, detail="생일 당사자는 선물 방에 참여할 수 없습니다.")
        target_p = row["target_participants"] or 0
        if target_p > 0:
            cnt_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM participants WHERE pool_id = ?", (row["id"],)
            ).fetchone()
            cur_cnt = cnt_row["cnt"] if isinstance(cnt_row, dict) else cnt_row[0]
            if cur_cnt >= target_p:
                raise HTTPException(status_code=400, detail=f"목표 인원({target_p}명)이 모두 찼습니다.")
        existing = conn.execute(
            "SELECT id FROM participants WHERE pool_id = ? AND name = ?", (row["id"], name)
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="이미 같은 이름으로 참여 중입니다.")
        conn.execute(
            "INSERT INTO participants (pool_id, name, friend_id, note) VALUES (?, ?, ?, ?)",
            (row["id"], name, payload.friend_id, payload.note.strip()),
        )
        conn.commit()
    return get_pool(slug, request)


@app.patch("/api/pools/{slug}/participants/{participant_id}")
def update_participant_payment(
    slug: str, participant_id: int, payload: PaymentStatusUpdate, request: Request
) -> dict[str, Any]:
    with get_connection() as conn:
        pool_row = conn.execute("SELECT * FROM pools WHERE slug = ?", (slug,)).fetchone()
        if not pool_row:
            raise HTTPException(status_code=404, detail="모금 방을 찾을 수 없습니다.")
        parts = rows_to_dicts(
            conn.execute("SELECT * FROM participants WHERE pool_id = ?", (pool_row["id"],)).fetchall()
        )
        target_p = pool_row["target_participants"] or 0
        divisor = target_p if target_p > 0 else len(parts)
        per_person = _calc_split(pool_row["target_amount"], divisor, pool_row["round_unit"])
        paid_amt = (
            payload.paid_amount
            if payload.paid_amount is not None
            else (0 if payload.payment_status == "pending" else per_person)
        )
        cur = conn.execute(
            "UPDATE participants SET payment_status = ?, paid_amount = ? WHERE id = ? AND pool_id = ?",
            (payload.payment_status, paid_amt, participant_id, pool_row["id"]),
        )
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="참여자를 찾을 수 없습니다.")
    return get_pool(slug, request)


@app.delete("/api/pools/{slug}/participants/{participant_id}")
def remove_participant(slug: str, participant_id: int, request: Request) -> dict[str, Any]:
    with get_connection() as conn:
        pool_row = conn.execute("SELECT * FROM pools WHERE slug = ?", (slug,)).fetchone()
        if not pool_row:
            raise HTTPException(status_code=404, detail="모금 방을 찾을 수 없습니다.")
        cur = conn.execute(
            "DELETE FROM participants WHERE id = ? AND pool_id = ?",
            (participant_id, pool_row["id"]),
        )
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="참여자를 찾을 수 없습니다.")
    return get_pool(slug, request)


# ---------- Reminder Webhook ----------


@app.post("/api/pools/{slug}/remind")
def send_reminder_webhook(slug: str, payload: ReminderSendRequest, request: Request) -> dict[str, Any]:
    pool = get_pool(slug, request)
    text = (payload.custom_message or "").strip() or pool["reminder_text"]
    webhook_url = pool.get("webhook_url", "").strip()
    if not webhook_url:
        return {"sent_webhook": False, "message": text, "detail": "웹훅 URL이 없어 복사용 문구만 생성했습니다."}

    # Support Discord / Slack style JSON payloads
    body = json.dumps({"content": text, "text": text}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "GiftSplitBot/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            status_code = resp.getcode()
        return {"sent_webhook": True, "status_code": status_code, "message": text}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"웹훅 전송 실패: {exc}") from exc


# ---------- Frontend Routes ----------


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


@app.get("/", response_class=HTMLResponse)
def serve_home() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/pool/{slug}", response_class=HTMLResponse)
def serve_pool_page(slug: str) -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")
