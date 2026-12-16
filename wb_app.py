#!/usr/bin/env python3
"""本机工作台服务端逻辑：SQLite、沙箱支付回调、待发信队列。

不调用真实支付宝 / 微信支付，不读取任何商户密钥，不连接邮件服务器，
不访问远程主机。仅绑定本机预览使用。
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Any, Iterable
from urllib.parse import parse_qs, unquote, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("WB_DATA_DIR") or os.path.join(ROOT, "data")
DB_PATH = os.path.join(DATA_DIR, "wb.sqlite")
SECRET_PATH = os.path.join(DATA_DIR, "sandbox_secret.txt")
OUTBOX_DIR = os.path.join(DATA_DIR, "outbox")
SHARED_DOCS_DIR = os.path.join(ROOT, "shared-docs")
SAAS_SPEC_FILENAME = "跨平台Bot工作台-SaaS需求.md"
SAAS_SPEC_PATH = os.path.join(SHARED_DOCS_DIR, SAAS_SPEC_FILENAME)

PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
TZ_SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")

PLANS = {
    "month": {"id": "month", "label": "10 元一个月", "price": "10 元", "period": "一个月", "amount_cents": 1000},
    "year": {"id": "year", "label": "100 元一年", "price": "100 元", "period": "一年", "amount_cents": 10000},
}
METHODS = {
    "alipay": {"id": "alipay", "label": "支付宝"},
    "wechat": {"id": "wechat", "label": "微信支付"},
}

MAIL_FROM = "edwardstianyi@handtecs.com"
MAIL_FROM_NAME = "HANDTECS 黑岩"
COOKIE_CUSTOMER = "wb_customer_session"
COOKIE_BOT = "wb_bot_session"
CUSTOMER_MAX_AGE = 30 * 24 * 3600
BOT_MAX_AGE = 10 * 365 * 24 * 3600
PBKDF2_ITERS = 150000

BANNER = "本机服务端预览 · 未上正式站 · 不真实扣款 · 不真实发信"
LEGAL_COPY = "© 2025 HANDTECS EDUCATION TECH · 黑岩公司 · 教育科技 × 智能工作台"

_lock = threading.RLock()
_secret: bytes | None = None


@dataclass
class Response:
    status: int = 200
    body: bytes = b""
    content_type: str = "application/json; charset=utf-8"
    headers: list[tuple[str, str]] = field(default_factory=list)
    cookies: list[str] = field(default_factory=list)
    filename: str | None = None


def now_iso() -> str:
    return datetime.now(TZ_SHANGHAI).isoformat(timespec="seconds")


def now_label() -> str:
    return datetime.now(TZ_SHANGHAI).strftime("%Y-%m-%d %H:%M:%S") + " (Asia/Shanghai)"


def pad_num(n: int, width: int) -> str:
    return str(n).zfill(width)


def ensure_dirs() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(OUTBOX_DIR, exist_ok=True)


def load_sandbox_secret() -> bytes:
    global _secret
    if _secret:
        return _secret
    ensure_dirs()
    if os.path.isfile(SECRET_PATH):
        raw = open(SECRET_PATH, "r", encoding="utf-8").read()
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.strip().startswith("#")]
        if lines:
            _secret = lines[0].encode("utf-8")
            return _secret
    token = secrets.token_hex(32)
    with open(SECRET_PATH, "w", encoding="utf-8") as f:
        f.write("# 本机沙箱回调密钥，不是支付宝/微信商户密钥，勿用于生产，勿提交到远程服务器。\n")
        f.write(token + "\n")
    os.chmod(SECRET_PATH, 0o600)
    _secret = token.encode("utf-8")
    return _secret


def init_db() -> None:
    ensure_dirs()
    load_sandbox_secret()
    with db() as conn:
        conn.executescript(
            """
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS users (
              id INTEGER PRIMARY KEY,
              phone TEXT NOT NULL UNIQUE,
              email TEXT NOT NULL,
              password_hash TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
              id TEXT PRIMARY KEY,
              user_id INTEGER NOT NULL,
              kind TEXT NOT NULL,
              bot_id TEXT,
              created_at TEXT NOT NULL,
              FOREIGN KEY(user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS applies (
              id INTEGER PRIMARY KEY,
              user_id INTEGER NOT NULL,
              name TEXT NOT NULL,
              company TEXT NOT NULL,
              phone TEXT NOT NULL,
              purpose TEXT NOT NULL,
              created_at TEXT NOT NULL,
              FOREIGN KEY(user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS orders (
              id INTEGER PRIMARY KEY,
              order_no TEXT NOT NULL UNIQUE,
              user_id INTEGER NOT NULL,
              apply_id INTEGER,
              plan_id TEXT NOT NULL,
              plan_label TEXT NOT NULL,
              method_id TEXT NOT NULL,
              method_label TEXT NOT NULL,
              amount_cents INTEGER NOT NULL,
              amount_label TEXT NOT NULL,
              status TEXT NOT NULL,
              sandbox INTEGER NOT NULL DEFAULT 1,
              sandbox_token TEXT,
              paid_at TEXT,
              callback_at TEXT,
              callback_payload TEXT,
              created_at TEXT NOT NULL,
              FOREIGN KEY(user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS workbenches (
              id INTEGER PRIMARY KEY,
              user_id INTEGER NOT NULL UNIQUE,
              workbench_id TEXT NOT NULL UNIQUE,
              client_id TEXT NOT NULL UNIQUE,
              opened_at TEXT NOT NULL,
              order_id INTEGER,
              FOREIGN KEY(user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS bot_tokens (
              id INTEGER PRIMARY KEY,
              workbench_pk INTEGER NOT NULL,
              user_id INTEGER NOT NULL,
              bot_id TEXT NOT NULL,
              label TEXT NOT NULL,
              token TEXT NOT NULL UNIQUE,
              revoked INTEGER NOT NULL DEFAULT 0,
              revoked_at TEXT,
              created_at TEXT NOT NULL,
              FOREIGN KEY(workbench_pk) REFERENCES workbenches(id),
              FOREIGN KEY(user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS comments (
              id INTEGER PRIMARY KEY,
              workbench_pk INTEGER NOT NULL,
              workbench_id TEXT NOT NULL,
              author_key TEXT NOT NULL,
              author_label TEXT NOT NULL,
              body TEXT NOT NULL,
              created_at TEXT NOT NULL,
              FOREIGN KEY(workbench_pk) REFERENCES workbenches(id)
            );
            CREATE TABLE IF NOT EXISTS outbox (
              id INTEGER PRIMARY KEY,
              user_id INTEGER NOT NULL,
              workbench_id TEXT NOT NULL,
              order_id INTEGER,
              sender TEXT NOT NULL,
              recipient TEXT NOT NULL,
              subject TEXT NOT NULL,
              dir_name TEXT NOT NULL,
              status TEXT NOT NULL,
              created_at TEXT NOT NULL,
              note TEXT,
              FOREIGN KEY(user_id) REFERENCES users(id)
            );
            """
        )


@contextmanager
def db() -> Iterable[sqlite3.Connection]:
    ensure_dirs()
    with _lock:
        conn = sqlite3.connect(DB_PATH, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERS)
    return "pbkdf2_sha256$%d$%s$%s" % (PBKDF2_ITERS, salt.hex(), dk.hex())


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters_s, salt_hex, hash_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iters_s)
        )
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


def validate_phone(phone: str) -> str:
    if not phone:
        return "请填写手机号"
    if not PHONE_RE.match(phone):
        return "请输入有效的中国大陆手机号"
    return ""


def validate_email(email: str) -> str:
    if not email:
        return "请填写邮箱"
    if not EMAIL_RE.match(email):
        return "请输入有效的邮箱地址"
    return ""


def validate_password(password: str) -> str:
    if not password:
        return "请填写密码"
    if len(password) < 8:
        return "密码至少 8 位"
    return ""


def json_ok(**kwargs: Any) -> Response:
    payload = {"ok": True}
    payload.update(kwargs)
    return Response(status=200, body=json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def json_err(message: str, status: int = 400, code: str | None = None) -> Response:
    payload: dict[str, Any] = {"ok": False, "error": message}
    if code:
        payload["code"] = code
    return Response(status=status, body=json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def html_response(body: str, status: int = 200) -> Response:
    return Response(
        status=status,
        body=body.encode("utf-8"),
        content_type="text/html; charset=utf-8",
    )


def file_response(
    data: bytes,
    filename: str,
    content_type: str = "text/plain; charset=utf-8",
    ascii_filename: str = "config.txt",
) -> Response:
    resp = Response(status=200, body=data, content_type=content_type, filename=filename)
    # RFC 5987 filename
    from urllib.parse import quote

    starred = "filename*=UTF-8''" + quote(filename)
    ascii_name = "filename=\"%s\"" % ascii_filename
    resp.headers.append(("Content-Disposition", "attachment; %s; %s" % (ascii_name, starred)))
    return resp


def set_cookie(name: str, value: str, max_age: int) -> str:
    return (
        "%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d"
        % (name, value, max_age)
    )


def clear_cookie(name: str) -> str:
    return "%s=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0" % name


def parse_cookies(header: str) -> dict[str, str]:
    out: dict[str, str] = {}
    if not header:
        return out
    for part in header.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def parse_json_body(raw: bytes) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def row_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {k: row[k] for k in row.keys()}


def get_user_by_phone(conn: sqlite3.Connection, phone: str) -> dict[str, Any] | None:
    return row_dict(conn.execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone())


def get_user(conn: sqlite3.Connection, user_id: int) -> dict[str, Any] | None:
    return row_dict(conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone())


def last_apply(conn: sqlite3.Connection, user_id: int) -> dict[str, Any] | None:
    return row_dict(
        conn.execute(
            "SELECT * FROM applies WHERE user_id=? ORDER BY id DESC LIMIT 1", (user_id,)
        ).fetchone()
    )


def last_paid_order(conn: sqlite3.Connection, user_id: int) -> dict[str, Any] | None:
    return row_dict(
        conn.execute(
            "SELECT * FROM orders WHERE user_id=? AND status='paid' ORDER BY id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
    )


def get_workbench_by_user(conn: sqlite3.Connection, user_id: int) -> dict[str, Any] | None:
    return row_dict(conn.execute("SELECT * FROM workbenches WHERE user_id=?", (user_id,)).fetchone())


def tokens_for_bench(conn: sqlite3.Connection, workbench_pk: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT bot_id, label, token, revoked, revoked_at, created_at FROM bot_tokens "
        "WHERE workbench_pk=? ORDER BY bot_id",
        (workbench_pk,),
    ).fetchall()
    return [row_dict(r) for r in rows]  # type: ignore[misc]


def comments_for_bench(conn: sqlite3.Connection, workbench_pk: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, workbench_id, author_key, author_label, body, created_at FROM comments "
        "WHERE workbench_pk=? ORDER BY id",
        (workbench_pk,),
    ).fetchall()
    return [row_dict(r) for r in rows]  # type: ignore[misc]


def find_session(conn: sqlite3.Connection, sid: str | None, kind: str) -> dict[str, Any] | None:
    if not sid:
        return None
    return row_dict(
        conn.execute("SELECT * FROM sessions WHERE id=? AND kind=?", (sid, kind)).fetchone()
    )


def new_session(conn: sqlite3.Connection, user_id: int, kind: str, bot_id: str | None = None) -> str:
    sid = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO sessions (id, user_id, kind, bot_id, created_at) VALUES (?,?,?,?,?)",
        (sid, user_id, kind, bot_id, now_iso()),
    )
    return sid


def actor_from_cookies(conn: sqlite3.Connection, cookies: dict[str, str]) -> dict[str, Any] | None:
    bot = find_session(conn, cookies.get(COOKIE_BOT), "bot")
    if bot:
        tok = row_dict(
            conn.execute(
                "SELECT * FROM bot_tokens WHERE user_id=? AND bot_id=?",
                (bot["user_id"], bot["bot_id"]),
            ).fetchone()
        )
        if not tok or tok["revoked"]:
            conn.execute("DELETE FROM sessions WHERE id=?", (bot["id"],))
        else:
            user = get_user(conn, bot["user_id"])
            bench = get_workbench_by_user(conn, bot["user_id"])
            if user and bench:
                return {
                    "type": "bot",
                    "user_id": user["id"],
                    "phone": user["phone"],
                    "email": user["email"],
                    "authorKey": tok["bot_id"],
                    "authorLabel": tok["label"],
                    "botId": tok["bot_id"],
                    "label": tok["label"],
                    "hasApply": True,
                    "hasOpened": True,
                    "workbench": {
                        "pk": bench["id"],
                        "workbenchId": bench["workbench_id"],
                        "clientId": bench["client_id"],
                    },
                }
    cust = find_session(conn, cookies.get(COOKIE_CUSTOMER), "customer")
    if not cust:
        return None
    user = get_user(conn, cust["user_id"])
    if not user:
        conn.execute("DELETE FROM sessions WHERE id=?", (cust["id"],))
        return None
    apply = last_apply(conn, user["id"])
    bench = get_workbench_by_user(conn, user["id"])
    paid = last_paid_order(conn, user["id"])
    out: dict[str, Any] = {
        "type": "customer",
        "user_id": user["id"],
        "phone": user["phone"],
        "email": user["email"],
        "authorKey": "customer",
        "authorLabel": "客户本人",
        "hasApply": bool(apply),
        "hasOpened": bool(bench and paid),
        "workbench": None,
    }
    if bench:
        out["workbench"] = {
            "pk": bench["id"],
            "workbenchId": bench["workbench_id"],
            "clientId": bench["client_id"],
        }
    return out


def public_actor(actor: dict[str, Any] | None) -> dict[str, Any] | None:
    if not actor:
        return None
    wb = actor.get("workbench")
    return {
        "type": actor["type"],
        "phone": actor.get("phone"),
        "email": actor.get("email"),
        "authorKey": actor.get("authorKey"),
        "authorLabel": actor.get("authorLabel"),
        "botId": actor.get("botId"),
        "label": actor.get("label"),
        "hasApply": actor.get("hasApply"),
        "hasOpened": actor.get("hasOpened"),
        "workbench": None
        if not wb
        else {"workbenchId": wb["workbenchId"], "clientId": wb["clientId"]},
    }


def sandbox_sign(order_no: str, sandbox_token: str) -> str:
    msg = ("%s.%s" % (order_no, sandbox_token)).encode("utf-8")
    return hmac.new(load_sandbox_secret(), msg, hashlib.sha256).hexdigest()


def next_preview_ids(conn: sqlite3.Connection) -> tuple[str, str]:
    rows = conn.execute("SELECT workbench_id FROM workbenches").fetchall()
    max_n = 0
    for row in rows:
        m = re.search(r"WB-PREVIEW-(\d+)", row["workbench_id"] or "")
        if m:
            max_n = max(max_n, int(m.group(1)))
    n = max_n + 1
    return "WB-PREVIEW-" + pad_num(n, 3), "CLIENT-PREVIEW-" + pad_num(n, 4)


def make_preview_token(bot_id: str, workbench_id: str) -> str:
    num = workbench_id.replace("WB-PREVIEW-", "") or "000"
    tag = "BOT2" if bot_id == "bot2" else "BOT1"
    return "PREVIEW-%s-%s-%s" % (tag, num, secrets.token_hex(12))


def open_workbench(conn: sqlite3.Connection, user: dict[str, Any], order: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    existing = get_workbench_by_user(conn, user["id"])
    if existing:
        return existing, False
    wb_id, client_id = next_preview_ids(conn)
    ts = now_iso()
    cur = conn.execute(
        "INSERT INTO workbenches (user_id, workbench_id, client_id, opened_at, order_id) VALUES (?,?,?,?,?)",
        (user["id"], wb_id, client_id, ts, order["id"]),
    )
    pk = cur.lastrowid
    for bot_id, label in (("bot1", "Bot 1"), ("bot2", "Bot 2")):
        conn.execute(
            "INSERT INTO bot_tokens (workbench_pk, user_id, bot_id, label, token, revoked, created_at) "
            "VALUES (?,?,?,?,?,0,?)",
            (pk, user["id"], bot_id, label, make_preview_token(bot_id, wb_id), ts),
        )
    bench = get_workbench_by_user(conn, user["id"])
    assert bench is not None
    return bench, True


def build_config_text(conn: sqlite3.Connection, user: dict[str, Any], bench: dict[str, Any]) -> str:
    paid = last_paid_order(conn, user["id"])
    plan = paid["plan_label"] if paid else "预览支付时选择「10 元一个月」或「100 元一年」"
    tokens = tokens_for_bench(conn, bench["id"])
    lines = [
        "跨平台 Bot工作台 · 配置文件（预览样例）",
        "",
        "【重要】本文件仅供本机服务端预览演示，不是正式开通文件。",
        "不含真实服务器地址、SSH 密钥、密码或生产令牌。",
        "",
        "一、分配信息（预览编号）",
        "工作台编号：" + bench["workbench_id"],
        "客户编号：" + bench["client_id"],
        "配置版本：PREVIEW-CFG-1",
        "套餐：" + plan,
        "接收邮箱：" + user["email"],
        "发件人：" + MAIL_FROM,
        "",
        "二、进入范围",
        "1. 客户的 Bot 只能进入分配给他的这个跨平台 Bot工作台（工作台编号 %s）。"
        % bench["workbench_id"],
        "2. 不允许进入田老师的服务器。",
        "3. 不能进入其他客户的工作台。",
        "4. 本配置不授予服务器登录、SSH、后台权限，也不授予进入其它客户工作台的权限。",
        "",
        "三、交付说明",
        "付款成功并开通后，配置文件由公司邮箱 " + MAIL_FROM,
        "发送至客户注册时留下的邮箱。",
        "本机预览只把邮件写入待发队列，状态为未发送；不会连接邮件服务器，也不会真正发送。",
        "",
        "四、登录保持",
        "1. 客户本人用网页账号登录（服务端会话）。",
        "2. 客户的 Bot 使用长期令牌登录网页工作台。令牌存在本机服务器，不设过期时间，关闭页面或一段时间不操作也不会掉线。",
        "3. 只有客户主动作废时，这个 Bot 的登录才失效。",
        "4. 登录只进入分配给该客户的网页工作台，用来写和读评论、下载文件。不接入田老师的服务器。",
        "5. 下列为该客户的预览演示令牌，仅用于本机网页工作台演示，不是生产令牌。",
        "",
        "五、进入凭证（仅预览演示）",
        "工作台编号：" + bench["workbench_id"],
        "客户编号：" + bench["client_id"],
    ]
    for tok in tokens:
        lines.append("%s 演示令牌：%s" % (tok["label"], tok["token"]))
        lines.append(
            "  状态：" + ("已作废，不能再进入" if tok["revoked"] else "有效（预览演示，不是生产令牌）")
        )
    lines.append("")
    return "\n".join(lines)


def queue_config_email(conn: sqlite3.Connection, user: dict[str, Any], bench: dict[str, Any], order: dict[str, Any]) -> dict[str, Any]:
    config_text = build_config_text(conn, user, bench)
    subject = "【跨平台 Bot工作台】配置文件（本机预览，未发送）"
    attach_name = "跨平台Bot工作台-配置文件-预览-%s.txt" % bench["workbench_id"]
    ts = now_iso()
    # reserve id
    cur = conn.execute(
        "INSERT INTO outbox (user_id, workbench_id, order_id, sender, recipient, subject, dir_name, status, created_at, note) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            user["id"],
            bench["workbench_id"],
            order["id"],
            MAIL_FROM,
            user["email"],
            subject,
            "pending",
            "unsent",
            ts,
            "本机队列，未连接邮件服务器，未真正发送",
        ),
    )
    oid = int(cur.lastrowid)
    dir_name = pad_num(oid, 4) + "-" + bench["workbench_id"]
    dest = os.path.join(OUTBOX_DIR, dir_name)
    os.makedirs(dest, exist_ok=True)
    body = "\n".join(
        [
            "您好，",
            "",
            "您申请的跨平台 Bot工作台已在本机预览中开通。",
            "",
            "工作台编号：%s" % bench["workbench_id"],
            "客户编号：%s" % bench["client_id"],
            "套餐：%s" % order["plan_label"],
            "支付方式：%s（本机沙箱，未真实扣款）" % order["method_label"],
            "",
            "配置文件见附件。请用网页账号登录工作台，或使用附件中的 Bot 演示令牌进入。",
            "令牌不设过期；只有您主动作废后才会失效。",
            "",
            "【重要】",
            "本邮件由本机服务端写入待发队列，状态为「未发送」。",
            "系统没有连接邮件服务器，也不会真正发送。",
            "发件人将为 %s，收件人为您注册时填写的邮箱。" % MAIL_FROM,
            "",
            "HANDTECS 黑岩",
            "",
        ]
    )
    message = "\n".join(
        [
            "================================================================",
            "本机待发队列 · 未发送",
            "本预览不会连接邮件服务器，也不会真正发送。",
            "状态：未发送",
            "队列编号：OUTBOX-%s" % pad_num(oid, 4),
            "生成时间：%s" % now_label(),
            "工作台编号：%s" % bench["workbench_id"],
            "================================================================",
            "From: %s <%s>" % (MAIL_FROM_NAME, MAIL_FROM),
            "To: %s" % user["email"],
            "Subject: %s" % subject,
            "Attachment: %s" % attach_name,
            "",
            "正文：",
            body,
            "-------- 附件：%s --------" % attach_name,
            config_text,
        ]
    )
    message_path = os.path.join(dest, "message.txt")
    attach_path = os.path.join(dest, attach_name)
    meta = {
        "id": oid,
        "status": "未发送",
        "status_code": "unsent",
        "from": MAIL_FROM,
        "to": user["email"],
        "subject": subject,
        "workbench_id": bench["workbench_id"],
        "order_no": order["order_no"],
        "created_at": ts,
        "created_at_label": now_label(),
        "note": "本机队列，未连接邮件服务器，未真正发送",
        "dir": dest,
        "message_file": message_path,
        "attachment_file": attach_path,
    }
    with open(message_path, "w", encoding="utf-8") as f:
        f.write(message)
    with open(attach_path, "w", encoding="utf-8") as f:
        f.write(config_text)
    with open(os.path.join(dest, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
        f.write("\n")
    conn.execute("UPDATE outbox SET dir_name=? WHERE id=?", (dir_name, oid))
    return meta


def fulfill_paid_order(conn: sqlite3.Connection, order: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    if order["status"] == "paid":
        user = get_user(conn, order["user_id"])
        bench = get_workbench_by_user(conn, order["user_id"])
        return {"already": True, "opened": bool(bench), "emailQueued": False, "workbenchId": bench["workbench_id"] if bench else None}
    ts = now_iso()
    conn.execute(
        "UPDATE orders SET status='paid', paid_at=?, callback_at=?, callback_payload=? WHERE id=?",
        (ts, ts, json.dumps(payload, ensure_ascii=False), order["id"]),
    )
    order = row_dict(conn.execute("SELECT * FROM orders WHERE id=?", (order["id"],)).fetchone())  # type: ignore[assignment]
    user = get_user(conn, order["user_id"])
    assert user is not None
    bench, created = open_workbench(conn, user, order)
    email_meta = None
    if created:
        email_meta = queue_config_email(conn, user, bench, order)
    return {
        "already": False,
        "opened": True,
        "created": created,
        "emailQueued": bool(email_meta),
        "workbenchId": bench["workbench_id"],
        "outboxDir": email_meta["dir"] if email_meta else None,
    }


def require_customer(conn: sqlite3.Connection, cookies: dict[str, str]) -> tuple[dict[str, Any] | None, Response | None]:
    actor = actor_from_cookies(conn, cookies)
    # Prefer customer identity for account-level routes even if bot cookie is also set:
    # if only bot, reject.
    cust = find_session(conn, cookies.get(COOKIE_CUSTOMER), "customer")
    if not cust:
        return None, json_err("请先登录", 401, "auth")
    user = get_user(conn, cust["user_id"])
    if not user:
        return None, json_err("请先登录", 401, "auth")
    apply = last_apply(conn, user["id"])
    bench = get_workbench_by_user(conn, user["id"])
    paid = last_paid_order(conn, user["id"])
    customer_actor = {
        "type": "customer",
        "user_id": user["id"],
        "phone": user["phone"],
        "email": user["email"],
        "authorKey": "customer",
        "authorLabel": "客户本人",
        "hasApply": bool(apply),
        "hasOpened": bool(bench and paid),
        "workbench": None
        if not bench
        else {"pk": bench["id"], "workbenchId": bench["workbench_id"], "clientId": bench["client_id"]},
    }
    return customer_actor, None


def require_workbench_actor(conn: sqlite3.Connection, cookies: dict[str, str]) -> tuple[dict[str, Any] | None, Response | None]:
    actor = actor_from_cookies(conn, cookies)
    if not actor:
        return None, json_err("请先登录，或使用 Bot 令牌进入", 401, "auth")
    if actor["type"] == "customer" and not actor.get("hasOpened"):
        code = "no-apply" if not actor.get("hasApply") else "unpaid"
        return None, json_err("请先完成申请并完成本机沙箱支付", 403, code)
    if not actor.get("workbench"):
        return None, json_err("工作台尚未开通", 403, "unpaid")
    return actor, None


def handle_register(body: dict[str, Any], cookies: dict[str, str]) -> Response:
    phone = str(body.get("phone") or "").strip()
    email = str(body.get("email") or "").strip()
    password = str(body.get("password") or "")
    password2 = str(body.get("password2") or "")
    err = validate_phone(phone) or validate_email(email) or validate_password(password)
    if err:
        return json_err(err)
    if password != password2:
        return json_err("两次输入的密码不一致")
    with db() as conn:
        if get_user_by_phone(conn, phone):
            return json_err("该手机号已注册，请去登录", 409, "exists")
        conn.execute(
            "INSERT INTO users (phone, email, password_hash, created_at) VALUES (?,?,?,?)",
            (phone, email, hash_password(password), now_iso()),
        )
        user = get_user_by_phone(conn, phone)
        assert user is not None
        sid = new_session(conn, user["id"], "customer")
        resp = json_ok(user={"phone": phone, "email": email})
        resp.cookies.append(set_cookie(COOKIE_CUSTOMER, sid, CUSTOMER_MAX_AGE))
        # 新的客户登录应清掉浏览器里残留的 Bot 令牌会话，避免误入他人工作台
        resp.cookies.append(clear_cookie(COOKIE_BOT))
        bot_sid = cookies.get(COOKIE_BOT)
        if bot_sid:
            conn.execute("DELETE FROM sessions WHERE id=? AND kind='bot'", (bot_sid,))
        return resp


def handle_login(body: dict[str, Any], cookies: dict[str, str] | None = None) -> Response:
    phone = str(body.get("phone") or "").strip()
    password = str(body.get("password") or "")
    err = validate_phone(phone) or ("" if password else "请填写密码")
    if err:
        return json_err(err)
    with db() as conn:
        user = get_user_by_phone(conn, phone)
        if not user or not verify_password(password, user["password_hash"]):
            return json_err("手机号或密码不正确", 401)
        sid = new_session(conn, user["id"], "customer")
        resp = json_ok(user={"phone": user["phone"], "email": user["email"]})
        resp.cookies.append(set_cookie(COOKIE_CUSTOMER, sid, CUSTOMER_MAX_AGE))
        resp.cookies.append(clear_cookie(COOKIE_BOT))
        cookies = cookies or {}
        bot_sid = cookies.get(COOKIE_BOT)
        if bot_sid:
            conn.execute("DELETE FROM sessions WHERE id=? AND kind='bot'", (bot_sid,))
        return resp


def handle_logout(cookies: dict[str, str]) -> Response:
    with db() as conn:
        sid = cookies.get(COOKIE_CUSTOMER)
        if sid:
            conn.execute("DELETE FROM sessions WHERE id=? AND kind='customer'", (sid,))
        resp = json_ok()
        resp.cookies.append(clear_cookie(COOKIE_CUSTOMER))
        return resp


def handle_me(cookies: dict[str, str]) -> Response:
    with db() as conn:
        actor = actor_from_cookies(conn, cookies)
        return json_ok(actor=public_actor(actor))


def handle_apply_create(body: dict[str, Any], cookies: dict[str, str]) -> Response:
    with db() as conn:
        actor, err = require_customer(conn, cookies)
        if err:
            return err
        assert actor is not None
        name = str(body.get("name") or "").strip()
        company = str(body.get("company") or "").strip()
        phone = str(body.get("phone") or "").strip()
        purpose = str(body.get("purpose") or "").strip()
        if not name:
            return json_err("请填写联系人")
        if not company:
            return json_err("请填写公司或团队名称")
        perr = validate_phone(phone)
        if perr:
            return json_err(perr)
        if not purpose:
            return json_err("请填写用途说明")
        conn.execute(
            "INSERT INTO applies (user_id, name, company, phone, purpose, created_at) VALUES (?,?,?,?,?,?)",
            (actor["user_id"], name, company, phone, purpose, now_iso()),
        )
        return json_ok()


def handle_apply_latest(cookies: dict[str, str]) -> Response:
    with db() as conn:
        actor, err = require_customer(conn, cookies)
        if err:
            return err
        assert actor is not None
        apply = last_apply(conn, actor["user_id"])
        paid = last_paid_order(conn, actor["user_id"])
        return json_ok(
            apply=None
            if not apply
            else {
                "name": apply["name"],
                "company": apply["company"],
                "phone": apply["phone"],
                "purpose": apply["purpose"],
                "createdAt": apply["created_at"],
            },
            hasOpened=actor["hasOpened"],
            lastPayment=None
            if not paid
            else {"planLabel": paid["plan_label"], "methodLabel": paid["method_label"]},
        )


def handle_order_create(body: dict[str, Any], cookies: dict[str, str]) -> Response:
    plan = PLANS.get(str(body.get("planId") or ""))
    method = METHODS.get(str(body.get("methodId") or ""))
    if not plan:
        return json_err("请选择套餐")
    if not method:
        return json_err("请选择支付方式")
    with db() as conn:
        actor, err = require_customer(conn, cookies)
        if err:
            return err
        assert actor is not None
        apply = last_apply(conn, actor["user_id"])
        if not apply:
            return json_err("请先提交申请", 403, "no-apply")
        order_no = "WB-SANDBOX-%s-%s" % (
            datetime.now(TZ_SHANGHAI).strftime("%Y%m%d%H%M%S"),
            secrets.token_hex(4).upper(),
        )
        sandbox_token = secrets.token_urlsafe(16)
        conn.execute(
            "INSERT INTO orders (order_no, user_id, apply_id, plan_id, plan_label, method_id, method_label, "
            "amount_cents, amount_label, status, sandbox, sandbox_token, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,1,?,?)",
            (
                order_no,
                actor["user_id"],
                apply["id"],
                plan["id"],
                plan["label"],
                method["id"],
                method["label"],
                plan["amount_cents"],
                plan["price"],
                "pending",
                sandbox_token,
                now_iso(),
            ),
        )
        sign = sandbox_sign(order_no, sandbox_token)
        return json_ok(
            order={
                "orderNo": order_no,
                "planId": plan["id"],
                "planLabel": plan["label"],
                "methodId": method["id"],
                "methodLabel": method["label"],
                "amountLabel": plan["price"],
                "status": "pending",
                "sandbox": True,
            },
            sandbox={
                "mode": "local",
                "callbackPath": "/api/pay/sandbox-callback",
                "token": sandbox_token,
                "sign": sign,
                "note": "本机沙箱回调，不调用真实支付接口，不会真实扣款",
            },
        )


def handle_sandbox_callback(body: dict[str, Any]) -> Response:
    order_no = str(body.get("orderNo") or "").strip()
    token = str(body.get("token") or "").strip()
    sign = str(body.get("sign") or "").strip()
    if not order_no or not token or not sign:
        return json_err("沙箱回调缺少订单或签名", 400, "bad-callback")
    expected = sandbox_sign(order_no, token)
    if not hmac.compare_digest(expected, sign):
        return json_err("沙箱回调校验失败", 400, "bad-sign")
    with db() as conn:
        order = row_dict(conn.execute("SELECT * FROM orders WHERE order_no=?", (order_no,)).fetchone())
        if not order:
            return json_err("订单不存在", 404, "no-order")
        if order["sandbox_token"] != token:
            return json_err("沙箱回调校验失败", 400, "bad-token")
        if not order["sandbox"]:
            return json_err("非沙箱订单，已拒绝", 400, "not-sandbox")
        result = fulfill_paid_order(
            conn,
            order,
            {"orderNo": order_no, "mode": "local-sandbox", "verified": True},
        )
        return json_ok(
            paid=True,
            sandbox=True,
            charged=False,
            **result,
            note="本机沙箱回调已校验，工作台已开通（如尚未开通）。未真实扣款，未真正发信。",
        )


def handle_opened(cookies: dict[str, str]) -> Response:
    with db() as conn:
        actor, err = require_customer(conn, cookies)
        if err:
            return err
        assert actor is not None
        if not actor.get("hasApply"):
            return json_err("请先提交申请", 403, "no-apply")
        if not actor.get("hasOpened"):
            return json_err("请先完成本机沙箱支付", 403, "unpaid")
        paid = last_paid_order(conn, actor["user_id"])
        outbox = row_dict(
            conn.execute(
                "SELECT id, dir_name, status, recipient, subject, created_at FROM outbox "
                "WHERE user_id=? ORDER BY id DESC LIMIT 1",
                (actor["user_id"],),
            ).fetchone()
        )
        return json_ok(
            email=actor["email"],
            workbench=actor["workbench"] and {
                "workbenchId": actor["workbench"]["workbenchId"],
                "clientId": actor["workbench"]["clientId"],
            },
            lastPayment=None
            if not paid
            else {
                "planLabel": paid["plan_label"],
                "methodLabel": paid["method_label"],
                "sandbox": True,
            },
            outbox=None
            if not outbox
            else {
                "status": "未发送" if outbox["status"] == "unsent" else outbox["status"],
                "recipient": outbox["recipient"],
                "subject": outbox["subject"],
                "createdAt": outbox["created_at"],
                "previewPath": "/outbox/%s/" % outbox["dir_name"],
                "dirName": outbox["dir_name"],
            },
        )


def handle_workbench_get(cookies: dict[str, str]) -> Response:
    with db() as conn:
        actor, err = require_workbench_actor(conn, cookies)
        if err:
            return err
        assert actor is not None
        bench = actor["workbench"]
        tokens = tokens_for_bench(conn, bench["pk"]) if actor["type"] == "customer" else []
        comments = comments_for_bench(conn, bench["pk"])
        return json_ok(
            actor=public_actor(actor),
            workbench={"workbenchId": bench["workbenchId"], "clientId": bench["clientId"]},
            tokens=[
                {
                    "botId": t["bot_id"],
                    "label": t["label"],
                    "token": t["token"],
                    "revoked": bool(t["revoked"]),
                    "revokedAt": t["revoked_at"],
                }
                for t in tokens
            ],
            comments=[
                {
                    "id": c["id"],
                    "authorKey": c["author_key"],
                    "authorLabel": c["author_label"],
                    "text": c["body"],
                    "createdAt": c["created_at"],
                }
                for c in comments
            ],
        )


def handle_token_login(body: dict[str, Any]) -> Response:
    token = str(body.get("token") or "").strip()
    if not token:
        return json_err("请粘贴 Bot 演示令牌")
    with db() as conn:
        tok = row_dict(conn.execute("SELECT * FROM bot_tokens WHERE token=?", (token,)).fetchone())
        if not tok:
            return json_err("令牌无效")
        if tok["revoked"]:
            return json_err("该令牌已作废，不能再进入工作台", 403, "revoked")
        sid = new_session(conn, tok["user_id"], "bot", tok["bot_id"])
        bench = row_dict(conn.execute("SELECT * FROM workbenches WHERE id=?", (tok["workbench_pk"],)).fetchone())
        resp = json_ok(
            actor={
                "type": "bot",
                "label": tok["label"],
                "botId": tok["bot_id"],
                "authorLabel": tok["label"],
                "workbench": None
                if not bench
                else {"workbenchId": bench["workbench_id"], "clientId": bench["client_id"]},
            }
        )
        resp.cookies.append(set_cookie(COOKIE_BOT, sid, BOT_MAX_AGE))
        return resp


def handle_token_logout(cookies: dict[str, str]) -> Response:
    with db() as conn:
        sid = cookies.get(COOKIE_BOT)
        if sid:
            conn.execute("DELETE FROM sessions WHERE id=? AND kind='bot'", (sid,))
        resp = json_ok()
        resp.cookies.append(clear_cookie(COOKIE_BOT))
        return resp


def handle_token_revoke(body: dict[str, Any], cookies: dict[str, str]) -> Response:
    bot_id = str(body.get("botId") or "").strip()
    if bot_id not in ("bot1", "bot2"):
        return json_err("未找到该令牌")
    with db() as conn:
        actor, err = require_customer(conn, cookies)
        if err:
            return err
        assert actor is not None
        if not actor.get("hasOpened") or not actor.get("workbench"):
            return json_err("工作台尚未开通", 403, "unpaid")
        tok = row_dict(
            conn.execute(
                "SELECT * FROM bot_tokens WHERE user_id=? AND bot_id=?",
                (actor["user_id"], bot_id),
            ).fetchone()
        )
        if not tok:
            return json_err("未找到该令牌")
        conn.execute(
            "UPDATE bot_tokens SET revoked=1, revoked_at=? WHERE id=?",
            (now_iso(), tok["id"]),
        )
        conn.execute(
            "DELETE FROM sessions WHERE user_id=? AND kind='bot' AND bot_id=?",
            (actor["user_id"], bot_id),
        )
        resp = json_ok(revoked=True, botId=bot_id)
        # If the current request also carries this bot session, clear the cookie.
        bot_sess = find_session(conn, cookies.get(COOKIE_BOT), "bot")
        if bot_sess and bot_sess["bot_id"] == bot_id and bot_sess["user_id"] == actor["user_id"]:
            resp.cookies.append(clear_cookie(COOKIE_BOT))
        return resp


def handle_comment_create(body: dict[str, Any], cookies: dict[str, str]) -> Response:
    text = str(body.get("text") or "").strip()
    if not text:
        return json_err("请填写评论")
    if len(text) > 2000:
        return json_err("评论过长")
    with db() as conn:
        actor, err = require_workbench_actor(conn, cookies)
        if err:
            return err
        assert actor is not None
        bench = actor["workbench"]
        conn.execute(
            "INSERT INTO comments (workbench_pk, workbench_id, author_key, author_label, body, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (
                bench["pk"],
                bench["workbenchId"],
                actor["authorKey"],
                actor["authorLabel"],
                text,
                now_iso(),
            ),
        )
        return json_ok()


def handle_config_download(cookies: dict[str, str]) -> Response:
    with db() as conn:
        actor, err = require_workbench_actor(conn, cookies)
        if err:
            return err
        assert actor is not None
        user = get_user(conn, actor["user_id"])
        bench_row = get_workbench_by_user(conn, actor["user_id"])
        assert user is not None and bench_row is not None
        text = build_config_text(conn, user, bench_row)
        name = "跨平台Bot工作台-配置文件-预览-%s.txt" % bench_row["workbench_id"]
        return file_response(text.encode("utf-8"), name)


def handle_saas_spec_download(cookies: dict[str, str]) -> Response:
    with db() as conn:
        actor, err = require_workbench_actor(conn, cookies)
        if err:
            return err
    if not os.path.isfile(SAAS_SPEC_PATH):
        return json_err("需求文档暂不可用", 404)
    with open(SAAS_SPEC_PATH, "rb") as f:
        data = f.read()
    return file_response(
        data,
        SAAS_SPEC_FILENAME,
        content_type="text/markdown; charset=utf-8",
        ascii_filename="bot-board-saas-spec.md",
    )


def _outbox_layout(title: str, main_html: str) -> str:
    return """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s — 黑岩 HANDTECS</title>
<style>
:root{--cream:#F5F0E8;--cream2:#EDE8DF;--white:#FDFCFA;--ink:#151210;--ink2:#2E2A26;--ink3:#5C564E;--orange:#D05A20;--border:rgba(21,18,16,.12)}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--cream);color:var(--ink);font-family:"Noto Sans SC",sans-serif;font-weight:300;line-height:1.7}
#preview-banner{position:sticky;top:0;z-index:10;padding:8px 16px;background:var(--cream2);border-bottom:1px solid rgba(208,90,32,.28);font-family:ui-monospace,monospace;font-size:12px;letter-spacing:.08em;text-align:center;color:var(--ink2)}
main{max-width:800px;margin:0 auto;padding:32px 20px 64px}
h1{font-size:1.4rem;font-weight:700;margin:0 0 8px}
.lead{color:var(--ink2);margin-bottom:22px;font-size:.92rem}
.card{background:var(--white);border:1px solid var(--border);padding:20px 18px;margin:0 0 14px;border-top:3px solid var(--orange)}
.meta{font-family:ui-monospace,monospace;font-size:12px;color:var(--ink3);margin-bottom:8px}
a{color:var(--orange);text-decoration:none}
a:hover{text-decoration:underline}
pre{white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;font-size:.86rem;background:var(--cream);padding:14px;border:1px solid var(--border)}
.foot{max-width:800px;margin:0 auto;padding:20px;border-top:1px solid var(--border);font-family:ui-monospace,monospace;font-size:11px;letter-spacing:.08em;color:var(--ink3);display:flex;flex-wrap:wrap;gap:8px;justify-content:space-between}
.foot a{color:inherit}
.status{display:inline-block;padding:2px 8px;border:1px solid rgba(208,90,32,.35);color:#A8441A;font-size:12px;letter-spacing:.08em}
</style>
</head>
<body>
<div id="preview-banner" role="status">%s</div>
<main>
%s
</main>
<footer class="foot">
  <div>%s</div>
  <div><a href="/privacy/">隐私政策</a> · <a href="/terms/">服务条款</a> · <a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer">蜀ICP备2025179891号-3</a></div>
</footer>
</body>
</html>
""" % (html.escape(title), html.escape(BANNER), main_html, html.escape(LEGAL_COPY))


def handle_outbox_index() -> Response:
    with db() as conn:
        rows = conn.execute(
            "SELECT id, dir_name, status, sender, recipient, subject, workbench_id, created_at FROM outbox ORDER BY id DESC"
        ).fetchall()
    items = []
    if not rows:
        items.append('<p class="lead">待发队列目前是空的。完成一次本机沙箱支付并开通后，配置邮件会出现在这里。</p>')
    else:
        for r in rows:
            status = "未发送" if r["status"] == "unsent" else r["status"]
            items.append(
                '<article class="card">'
                '<div class="meta">OUTBOX-%s · <span class="status">%s</span> · %s</div>'
                "<div>发件人：%s</div>"
                "<div>收件人：%s</div>"
                "<div>工作台：%s</div>"
                "<div>主题：%s</div>"
                '<p><a href="/outbox/%s/">查看邮件内容</a></p>'
                "</article>"
                % (
                    pad_num(r["id"], 4),
                    html.escape(status),
                    html.escape(r["created_at"] or ""),
                    html.escape(r["sender"]),
                    html.escape(r["recipient"]),
                    html.escape(r["workbench_id"]),
                    html.escape(r["subject"]),
                    html.escape(r["dir_name"]),
                )
            )
    main = (
        "<h1>待发邮件队列</h1>"
        '<p class="lead">付款成功并开通后，系统把配置文件邮件写入本机队列，状态为「未发送」。'
        "不会连接邮件服务器，也不会真正发送。下列内容方便预览。</p>"
        + "".join(items)
        + '<p class="meta">磁盘目录：data/outbox/</p>'
        '<p><a href="/opened/">返回已开通页</a></p>'
    )
    return html_response(_outbox_layout("待发邮件队列（预览）", main))


def handle_outbox_item(dir_name: str) -> Response:
    # sanitize
    if not dir_name or ".." in dir_name or "/" in dir_name or "\\" in dir_name:
        return html_response(_outbox_layout("未找到", "<h1>未找到这封待发邮件</h1>"), 404)
    with db() as conn:
        row = row_dict(conn.execute("SELECT * FROM outbox WHERE dir_name=?", (dir_name,)).fetchone())
    dest = os.path.join(OUTBOX_DIR, dir_name)
    msg_path = os.path.join(dest, "message.txt")
    if not row or not os.path.isfile(msg_path):
        return html_response(_outbox_layout("未找到", "<h1>未找到这封待发邮件</h1>"), 404)
    text = open(msg_path, "r", encoding="utf-8").read()
    status = "未发送" if row["status"] == "unsent" else row["status"]
    main = (
        "<h1>待发邮件预览</h1>"
        '<p class="lead"><span class="status">%s</span> 本机队列，未连接邮件服务器，未真正发送。</p>'
        '<article class="card">'
        "<div>发件人：%s</div>"
        "<div>收件人：%s</div>"
        "<div>主题：%s</div>"
        "<div>工作台：%s</div>"
        "<div>目录：data/outbox/%s/</div>"
        "</article>"
        "<pre>%s</pre>"
        '<p><a href="/outbox/">返回队列</a></p>'
        % (
            html.escape(status),
            html.escape(row["sender"]),
            html.escape(row["recipient"]),
            html.escape(row["subject"]),
            html.escape(row["workbench_id"]),
            html.escape(dir_name),
            html.escape(text),
        )
    )
    return html_response(_outbox_layout("待发邮件预览", main))


def dispatch(method: str, path: str, headers: dict[str, str], body: bytes, cookies: dict[str, str]) -> Response | None:
    """Return a Response for app routes, or None to fall through to static files."""
    method = method.upper()
    parsed = urlparse(path)
    route = parsed.path
    if route != "/" and route.endswith("/") and not route.startswith("/outbox"):
        # keep trailing slash for /api/? no
        pass

    if route == "/api/me" and method == "GET":
        return handle_me(cookies)
    if route == "/api/register" and method == "POST":
        return handle_register(parse_json_body(body), cookies)
    if route == "/api/login" and method == "POST":
        return handle_login(parse_json_body(body), cookies)
    if route == "/api/logout" and method == "POST":
        return handle_logout(cookies)
    if route == "/api/applies" and method == "POST":
        return handle_apply_create(parse_json_body(body), cookies)
    if route == "/api/applies/latest" and method == "GET":
        return handle_apply_latest(cookies)
    if route == "/api/orders" and method == "POST":
        return handle_order_create(parse_json_body(body), cookies)
    if route == "/api/pay/sandbox-callback" and method == "POST":
        return handle_sandbox_callback(parse_json_body(body))
    if route == "/api/opened" and method == "GET":
        return handle_opened(cookies)
    if route == "/api/workbench" and method == "GET":
        return handle_workbench_get(cookies)
    if route == "/api/workbench/token-login" and method == "POST":
        return handle_token_login(parse_json_body(body))
    if route == "/api/workbench/token-logout" and method == "POST":
        return handle_token_logout(cookies)
    if route == "/api/workbench/tokens/revoke" and method == "POST":
        return handle_token_revoke(parse_json_body(body), cookies)
    if route == "/api/workbench/comments" and method == "POST":
        return handle_comment_create(parse_json_body(body), cookies)
    if route == "/api/workbench/config" and method == "GET":
        return handle_config_download(cookies)
    if route == "/api/workbench/saas-spec" and method == "GET":
        return handle_saas_spec_download(cookies)
    if route == "/outbox" or route == "/outbox/":
        if method == "GET":
            return handle_outbox_index()
        return json_err("方法不允许", 405)
    if route.startswith("/outbox/") and method == "GET":
        rest = route[len("/outbox/") :].strip("/")
        if rest:
            return handle_outbox_item(unquote(rest))
        return handle_outbox_index()
    if route.startswith("/api/"):
        return json_err("接口不存在", 404)
    return None
