#!/usr/bin/env python3
"""셀러 저널(Cellar Journal) — 피클 미니앱 백엔드.

- 화면(index.html)은 그대로 두고, 저장만 이 서버(SQLite)가 맡는다.
- 피클(에이전트)은 api/items·api/notes로 술과 시음 노트를 넣고, 화면은 api/load·api/save로 읽고 쓴다.
- 데이터 파일: DATA_DIR(기본: 현재 작업 폴더)의 cellar.db
- 요청마다 프로세스가 새로 뜰 수 있으므로 전역 메모리에 상태를 두지 않는다.

직접 실행: python app.py  → http://127.0.0.1:5000
"""
from __future__ import annotations

import base64
import binascii
import io
import json
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import Flask, g, jsonify, request, send_from_directory

try:  # 사진 줄이기용. 없어도 동작한다.
    from PIL import Image, ImageOps
except Exception:  # pragma: no cover
    Image = None
    ImageOps = None

APP_VERSION = "1.0.0"
HERE = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR") or Path.cwd()).resolve()
DB_NAME = "cellar.db"
KST = timezone(timedelta(hours=9))

SEEDS: list[dict] = json.loads((HERE / "seed_index.json").read_text(encoding="utf-8"))
SEED_IDS = {int(s["id"]) for s in SEEDS}

NOTE_TEXT_FIELDS = ("nose", "palate", "finish", "oneLiner", "context")
PHOTO_MAX_W = 800            # 화면이 직접 받는 사진과 같은 크기
PHOTO_QUALITY = 78
RAW_PHOTO_LIMIT = 1_500_000  # Pillow가 없을 때 그대로 받아 줄 최대 크기(바이트)
FIRST_USER_ID = 1000

app = Flask(__name__, root_path=str(HERE), static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 40 * 1024 * 1024
app.json.ensure_ascii = False
app.json.sort_keys = False


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "invalid_request", **extra):
        super().__init__(message)
        self.message, self.status, self.code, self.extra = message, status, code, extra


@app.errorhandler(ApiError)
def handle_api_error(err: ApiError):
    body = {"error": {"code": err.code, "message": err.message, **err.extra}}
    return jsonify(body), err.status


@app.errorhandler(413)
def handle_too_large(_err):
    return jsonify(error={"code": "too_large", "message": "요청이 너무 큽니다. 사진을 줄여서 보내 주세요."}), 413


@app.errorhandler(404)
def handle_not_found(_err):
    return jsonify(error={"code": "not_found", "message": "없는 주소입니다."}), 404


# ──────────────────────────────────────────────────────────────
#  저장소
# ──────────────────────────────────────────────────────────────
def data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR") or DATA_DIR).resolve()


def db() -> sqlite3.Connection:
    if "db" not in g:
        d = data_dir()
        d.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(d / DB_NAME, timeout=10, isolation_level=None)  # 트랜잭션은 write_tx()로 직접 연다
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, data TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, data TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS meta  (k TEXT PRIMARY KEY, v TEXT NOT NULL);
            """
        )
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    conn = g.pop("db", None)
    if conn is not None:
        if conn.in_transaction:
            conn.rollback()
        conn.close()


def write_tx() -> sqlite3.Connection:
    """쓰기 요청은 처음부터 잠그고 시작한다(번호 매기기와 저장이 겹쳐 덮어쓰는 일을 막기 위해)."""
    conn = db()
    conn.execute("BEGIN IMMEDIATE")
    return conn


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def today() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d")


def get_meta(conn, key: str, default: str = "") -> str:
    row = conn.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
    return row["v"] if row else default


def bump(conn) -> None:
    rev = int(get_meta(conn, "rev", "0") or 0) + 1
    conn.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('rev',?)", (str(rev),))
    conn.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('updated_at',?)", (now_iso(),))


def load_items(conn) -> list[dict]:
    return [json.loads(r["data"]) for r in conn.execute("SELECT data FROM items ORDER BY id")]


def load_item(conn, item_id: int) -> dict | None:
    row = conn.execute("SELECT data FROM items WHERE id=?", (item_id,)).fetchone()
    return json.loads(row["data"]) if row else None


def load_notes(conn) -> dict[str, dict]:
    return {str(r["id"]): json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM notes ORDER BY id")}


def load_note(conn, item_id: int) -> dict:
    row = conn.execute("SELECT data FROM notes WHERE id=?", (item_id,)).fetchone()
    return json.loads(row["data"]) if row else {}


def put_item(conn, item: dict) -> None:
    note_id_reserve(conn, int(item["id"]))
    conn.execute("INSERT OR REPLACE INTO items(id,data,updated_at) VALUES(?,?,?)",
                 (int(item["id"]), json.dumps(item, ensure_ascii=False), now_iso()))


def put_note(conn, item_id: int, note: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO notes(id,data,updated_at) VALUES(?,?,?)",
                 (int(item_id), json.dumps(note, ensure_ascii=False), now_iso()))


def drop_item(conn, item_id: int) -> None:
    conn.execute("DELETE FROM items WHERE id=?", (item_id,))
    conn.execute("DELETE FROM notes WHERE id=?", (item_id,))


def item_exists(conn, item_id: int) -> bool:
    if item_id in SEED_IDS:
        return True
    return conn.execute("SELECT 1 FROM items WHERE id=?", (item_id,)).fetchone() is not None


def next_free_id(conn) -> int:
    """지운 번호는 다시 쓰지 않는다(열려 있던 화면이 옛 번호로 노트를 저장해 다른 술에 붙는 일을 막기 위해)."""
    used = SEED_IDS | {r["id"] for r in conn.execute("SELECT id FROM items")}
    new_id = max([FIRST_USER_ID, int(get_meta(conn, "next_id", "0") or 0)] + [i + 1 for i in used if i >= FIRST_USER_ID])
    while new_id in used:
        new_id += 1
    conn.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('next_id',?)", (str(new_id + 1),))
    return new_id


def note_id_reserve(conn, item_id: int) -> None:
    """가져오기 등으로 직접 번호가 정해진 항목이 생기면 다음 번호를 그 뒤로 민다."""
    cur = int(get_meta(conn, "next_id", "0") or 0)
    if item_id + 1 > cur:
        conn.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('next_id',?)", (str(item_id + 1),))


def all_catalog(conn) -> list[dict]:
    """기본 항목 + 추가 항목 (기본 항목에는 사진 정보가 없다)."""
    return [dict(s) for s in SEEDS] + load_items(conn)


def norm_name(name) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip().lower()


def find_by_name(conn, name: str) -> dict | None:
    key = norm_name(name)
    if not key:
        return None
    for it in all_catalog(conn):
        if norm_name(it.get("name")) == key:
            return it
    return None


def snapshot(conn) -> dict:
    return {
        "schema": "cellar_journal",
        "version": 2,
        "app_version": APP_VERSION,
        "rev": int(get_meta(conn, "rev", "0") or 0),
        "updated_at": get_meta(conn, "updated_at", ""),
        "user_data": load_notes(conn),
        "user_added": load_items(conn),
    }


def to_int(value, label: str = "id") -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ApiError(f"{label} 값이 숫자가 아닙니다: {value!r}")


def body_json() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("JSON 객체를 보내 주세요.")
    return data


# ──────────────────────────────────────────────────────────────
#  항목 다듬기 (화면의 '추가' 버튼과 같은 규칙)
# ──────────────────────────────────────────────────────────────
def detect_category(data: dict) -> str:
    cat = data.get("category")
    if cat in ("whisky", "wine", "sake"):
        return cat
    if cat:
        raise ApiError("category는 whisky·wine·sake 중 하나여야 합니다.")
    if data.get("grapes") or data.get("vintage") or data.get("color") or data.get("winery"):
        return "wine"
    if (data.get("rice") or data.get("polishing_ratio") or data.get("smv") is not None
            or data.get("brewery") or data.get("prefecture")):
        return "sake"
    return "whisky"


PHOTO_RE = re.compile(r"^data:image/(png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=]+$")
LIST_FIELDS = ("tags", "grapes", "serving_temp")


def clean_text(value):
    """화면이 innerHTML로 그리는 값이라 꺾쇠를 전각으로 바꾼다(웹 검색 결과에 섞인 스크립트가 실행되지 않게)."""
    if isinstance(value, str):
        return value.replace("<", "＜").replace(">", "＞")
    if isinstance(value, list):
        return [clean_text(v) for v in value]
    if isinstance(value, dict):
        return {clean_text(str(k)): clean_text(v) for k, v in value.items()}
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return clean_text(str(value))


def clean_item(item: dict) -> dict:
    photo = item.pop("photo", None)
    item = {str(k): clean_text(v) for k, v in item.items()}
    if photo not in (None, ""):
        if not (isinstance(photo, str) and PHOTO_RE.match(photo)):
            raise ApiError("photo 형식이 올바르지 않습니다(data:image/jpeg;base64,... 이어야 합니다).")
        item["photo"] = photo
    for f in LIST_FIELDS:
        v = item.get(f)
        if f == "tags" or f in item:
            if isinstance(v, str):
                v = [t.strip() for t in re.split(r"[,#]", v) if t.strip()]
            item[f] = v if isinstance(v, list) else ([] if v is None else [v])
    if "score" in item and not isinstance(item["score"], dict):
        item["score"] = {}
    return item


def apply_defaults(item: dict) -> dict:
    item = clean_item(item)
    item["category"] = detect_category(item)
    if item["category"] == "whisky":
        item["region"] = item.get("region") or "기타"
        item["type"] = item.get("type") or "Single Malt"
        item["bottling"] = item.get("bottling") or "OB"
        item["volume"] = item.get("volume") or 700
    elif item["category"] == "wine":
        item["volume"] = item.get("volume") or 750
        item["color"] = item.get("color") or "기타"
    else:
        item["volume"] = item.get("volume") or 720
        item["type"] = item.get("type") or "기타"
    return item


def process_photo(value) -> str:
    """data URL 또는 base64 문자열을 받아, 가로 800px JPEG data URL로 돌려준다."""
    if not isinstance(value, str) or not value.strip():
        raise ApiError("photo는 data URL(data:image/...;base64,...) 또는 base64 문자열이어야 합니다.")
    value = value.strip()
    m = re.match(r"^data:(image/[a-zA-Z0-9.+-]+);base64,(.*)$", value, re.S)
    mime, b64 = (m.group(1), m.group(2)) if m else ("image/jpeg", value)
    try:
        raw = base64.b64decode(re.sub(r"\s+", "", b64), validate=True)
    except (binascii.Error, ValueError):
        raise ApiError("사진 base64를 읽지 못했습니다.")
    if not raw:
        raise ApiError("사진이 비어 있습니다.")
    if Image is not None:
        try:
            img = Image.open(io.BytesIO(raw))
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "L"):
                bg = Image.new("RGB", img.size, (21, 16, 11))
                img = img.convert("RGBA")
                bg.paste(img, mask=img.split()[-1])
                img = bg
            elif img.mode == "L":
                img = img.convert("RGB")
            if img.width > PHOTO_MAX_W:
                h = round(img.height * PHOTO_MAX_W / img.width)
                img = img.resize((PHOTO_MAX_W, h), Image.LANCZOS)
            out = io.BytesIO()
            img.save(out, "JPEG", quality=PHOTO_QUALITY, optimize=True)
            return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")
        except ApiError:
            raise
        except Exception:
            raise ApiError("사진 파일을 열지 못했습니다. JPEG·PNG·WEBP로 보내 주세요.")
    if len(raw) > RAW_PHOTO_LIMIT:
        raise ApiError("사진이 너무 큽니다. 가로 800px JPEG로 줄여서 보내 주세요.", 413, "too_large")
    return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")


def take_photo(data: dict) -> str | None:
    """요청 본문에서 사진을 꺼낸다(photo 또는 photo_base64)."""
    value = data.pop("photo_base64", None)
    if value is None:
        value = data.pop("photo", None)
    else:
        data.pop("photo", None)
    if value is None or value == "":
        return None
    return process_photo(value)


def clean_page_photo(value):
    """화면이 보낸 사진은 이미 줄여져 있으므로 형식만 확인한다."""
    if value in (None, ""):
        return None
    if isinstance(value, str) and PHOTO_RE.match(value):
        return value
    raise ApiError("photo 형식이 올바르지 않습니다.")


def without_photo(item: dict) -> dict:
    out = {k: v for k, v in item.items() if k != "photo"}
    out["has_photo"] = bool(item.get("photo"))
    return out


# ──────────────────────────────────────────────────────────────
#  시음 노트 다듬기 (화면의 '저장' 버튼과 같은 규칙)
# ──────────────────────────────────────────────────────────────
def merge_note(current: dict, incoming: dict, mode: str = "append") -> dict:
    note = dict(current)
    changed = False
    for f in NOTE_TEXT_FIELDS:
        if f not in incoming or incoming[f] is None:
            continue
        val = clean_text(str(incoming[f])).strip()
        if not val:
            continue
        if mode == "append" and note.get(f) and val not in str(note[f]):
            note[f] = f"{note[f]} / {val}"
        else:
            note[f] = val
        changed = True
    if incoming.get("rating") not in (None, ""):
        try:
            r = float(incoming["rating"])
        except (TypeError, ValueError):
            raise ApiError("rating은 0~5 사이 숫자여야 합니다.")
        if not 0 <= r <= 5:
            raise ApiError("rating은 0~5 사이 숫자여야 합니다.")
        note["rating"] = round(r * 2) / 2
        changed = True
    if not changed:
        raise ApiError("저장할 노트 내용이 없습니다. rating·nose·palate·finish·oneLiner·context 중 하나 이상을 보내 주세요.")
    note["updatedAt"] = today()
    date = incoming.get("date")
    m = re.search(r"\d{4}-\d{2}-\d{2}", str(date or note.get("context") or ""))
    if m:
        note["lastTastedAt"] = m.group(0)
    return note


# ──────────────────────────────────────────────────────────────
#  화면용 API
# ──────────────────────────────────────────────────────────────
@app.get("/")
def index():
    resp = send_from_directory(HERE, "index.html")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/health")
@app.get("/api/health")
def health():
    return jsonify(ok=True, app="cellar-journal", version=APP_VERSION)


@app.get("/api/load")
def api_load():
    """화면이 처음 열릴 때 쓰는 전체 데이터(window.initialData와 같은 모양)."""
    return jsonify(snapshot(db()))


@app.post("/api/save")
def api_save():
    """화면에서 바뀐 것만 받아 합친다. 피클이 그사이 넣은 항목·노트는 그대로 둔다."""
    data = body_json()
    conn = write_tx()
    remap: dict[int, int] = {}

    for raw in data.get("items") or []:
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        is_new = bool(item.pop("_new", False))
        item.pop("has_photo", None)
        item_id = to_int(item.get("id"))
        if not str(item.get("name") or "").strip():
            raise ApiError("name이 없는 항목은 저장할 수 없습니다.")
        photo = clean_page_photo(item.get("photo"))
        if photo:
            item["photo"] = photo
        else:
            item.pop("photo", None)
        if item_id in SEED_IDS and not is_new:
            continue  # 기본 항목은 앱 안에 박혀 있어 고칠 수 없다
        existing = load_item(conn, item_id)
        if not is_new and existing is None:
            continue  # 그사이 피클이 지운 항목 — 되살리지 않는다
        if is_new and (item_id in SEED_IDS or existing is not None):
            if existing is not None and norm_name(existing.get("name")) == norm_name(item.get("name")):
                pass  # 같은 술 → 그 자리에 덮어쓴다
            else:
                new_id = next_free_id(conn)
                remap[item_id] = new_id
                item["id"] = item_id = new_id
        item["id"] = item_id
        put_item(conn, apply_defaults(item))

    for raw_id in data.get("deleted_ids") or []:
        item_id = to_int(raw_id)
        if item_id not in SEED_IDS:
            drop_item(conn, item_id)

    for raw_id in data.get("deleted_note_ids") or []:
        conn.execute("DELETE FROM notes WHERE id=?", (to_int(raw_id),))

    notes = data.get("notes") or {}
    bases = data.get("notes_base") or {}
    if not isinstance(notes, dict) or not isinstance(bases, dict):
        raise ApiError("notes는 {id: 노트} 모양이어야 합니다.")
    for key, note in notes.items():
        item_id = remap.get(to_int(key), to_int(key))
        if not isinstance(note, dict) or not note:
            continue  # 빈 노트는 무시(피클이 넣은 노트를 빈 값으로 덮지 않기 위해)
        if not item_exists(conn, item_id):
            continue
        base = bases.get(str(key)) if isinstance(bases.get(str(key)), dict) else {}
        current = load_note(conn, item_id)
        merged = dict(current)
        # 화면에서 실제로 바꾼 칸만 반영한다(같은 술에 피클이 그사이 남긴 다른 칸은 그대로 둔다)
        for f in set(note) | set(base):
            if note.get(f) != base.get(f):
                if f in note:
                    merged[f] = clean_text(note[f])
                else:
                    merged.pop(f, None)
        if merged:
            put_note(conn, item_id, merged)

    bump(conn)
    conn.commit()
    return jsonify(snapshot(conn))


@app.get("/api/rev")
def api_rev():
    """화면이 가볍게 바뀜 여부만 확인할 때 쓴다."""
    conn = db()
    return jsonify(rev=int(get_meta(conn, "rev", "0") or 0))


# ──────────────────────────────────────────────────────────────
#  피클(에이전트)용 API
# ──────────────────────────────────────────────────────────────
@app.get("/api/items")
def api_items():
    """사진을 뺀 목록. ?q=검색어 &category=whisky|wine|sake"""
    conn = db()
    q = norm_name(request.args.get("q"))
    cat = request.args.get("category")
    notes = load_notes(conn)
    out = []
    for it in all_catalog(conn):
        if cat and (it.get("category") or "whisky") != cat:
            continue
        if q:
            hay = " ".join(str(it.get(k) or "") for k in (
                "name", "name_ko", "distillery", "winery", "brewery", "bottler", "region", "prefecture", "type", "cask", "note"))
            hay += " " + " ".join(str(t) for t in (it.get("tags") or []))
            if q not in norm_name(hay):
                continue
        row = without_photo(it)
        if it["id"] in SEED_IDS:
            row["has_photo"] = True  # 기본 항목 사진은 화면 파일 안에 있다
        row["is_seed"] = it["id"] in SEED_IDS
        row["tasting"] = notes.get(str(it["id"]), {})
        out.append(row)
    return jsonify(count=len(out), items=out)


@app.get("/api/items/<int:item_id>")
def api_item_get(item_id: int):
    conn = db()
    item = next((dict(s) for s in SEEDS if s["id"] == item_id), None) or load_item(conn, item_id)
    if item is None:
        raise ApiError(f"#{item_id} 항목이 없습니다.", 404, "not_found")
    row = item if request.args.get("photo") == "1" else without_photo(item)
    if item_id in SEED_IDS:
        row["has_photo"] = True
    row["is_seed"] = item_id in SEED_IDS
    row["tasting"] = load_note(conn, item_id)
    return jsonify(row)


@app.post("/api/items")
def api_item_add():
    """새 술 추가. 본문 = 항목 JSON (+ photo 또는 photo_base64, 선택: tasting{...}, force)."""
    data = body_json()
    conn = write_tx()
    force = bool(data.pop("force", False)) or request.args.get("force") == "1"
    tasting = data.pop("tasting", None)
    data.pop("id", None)
    data.pop("has_photo", None)
    data.pop("is_seed", None)
    name = str(data.get("name") or "").strip()
    if not name:
        raise ApiError('"name"(영문 이름)은 꼭 있어야 합니다.')
    dup = find_by_name(conn, name)
    if dup and not force:
        raise ApiError(f"'{dup.get('name_ko') or dup.get('name')}'(#{dup['id']})이 이미 있습니다. "
                       "같은 술을 하나 더 넣으려면 force:true로 다시 보내 주세요.",
                       409, "duplicate", existing_id=dup["id"])
    photo = take_photo(data)
    item = apply_defaults(data)
    item["id"] = next_free_id(conn)
    if photo:
        item["photo"] = photo
    put_item(conn, item)
    note = None
    if isinstance(tasting, dict) and tasting:
        note = merge_note({}, tasting, "replace")
        put_note(conn, item["id"], note)
    bump(conn)
    conn.commit()
    return jsonify(ok=True, id=item["id"], item=without_photo(item), tasting=note or {}), 201


@app.route("/api/items/<int:item_id>", methods=["PATCH", "POST"])
def api_item_update(item_id: int):
    """추가 항목 고치기. 보낸 필드만 바뀐다(값을 null로 보내면 그 필드를 지운다)."""
    data = body_json()
    conn = write_tx()
    if item_id in SEED_IDS:
        raise ApiError("기본 8병은 앱 파일 안에 있어 고칠 수 없습니다. 시음 노트는 api/notes로 남길 수 있습니다.", 400, "seed_readonly")
    item = load_item(conn, item_id)
    if item is None:
        raise ApiError(f"#{item_id} 항목이 없습니다.", 404, "not_found")
    for k in ("id", "has_photo", "is_seed", "tasting", "force"):
        data.pop(k, None)
    clear_photo = "photo" in data and data["photo"] is None and "photo_base64" not in data
    photo = take_photo(data) if ("photo" in data or "photo_base64" in data) else None
    if clear_photo:
        item.pop("photo", None)
    for k, v in data.items():
        if v is None:
            item.pop(k, None)
        else:
            item[k] = v
    if photo:
        item["photo"] = photo
    if not str(item.get("name") or "").strip():
        raise ApiError('"name"은 비울 수 없습니다.')
    item = apply_defaults(item)
    put_item(conn, item)
    bump(conn)
    conn.commit()
    return jsonify(ok=True, item=without_photo(item))


@app.delete("/api/items/<int:item_id>")
def api_item_delete(item_id: int):
    conn = write_tx()
    if item_id in SEED_IDS:
        raise ApiError("기본 8병은 지울 수 없습니다.", 400, "seed_readonly")
    item = load_item(conn, item_id)
    if item is None:
        raise ApiError(f"#{item_id} 항목이 없습니다.", 404, "not_found")
    drop_item(conn, item_id)
    bump(conn)
    conn.commit()
    return jsonify(ok=True, deleted=item_id, name=item.get("name_ko") or item.get("name"))


@app.post("/api/notes/<int:item_id>")
def api_note(item_id: int):
    """시음 노트 남기기. mode=append(기본, 기존 글 뒤에 ' / '로 붙임) | replace."""
    data = body_json()
    conn = write_tx()
    if not item_exists(conn, item_id):
        raise ApiError(f"#{item_id} 항목이 없습니다. api/items?q=이름 으로 번호를 먼저 찾으세요.", 404, "not_found")
    mode = data.pop("mode", "append")
    if mode not in ("append", "replace"):
        raise ApiError("mode는 append 또는 replace입니다.")
    note = merge_note(load_note(conn, item_id), data, mode)
    put_note(conn, item_id, note)
    bump(conn)
    conn.commit()
    return jsonify(ok=True, id=item_id, tasting=note)


@app.post("/api/import")
def api_import():
    """기존 셀러 저널 백업 파일(cellar_journal_backup_*.json)을 받아 합친다.
    같은 이름의 술은 그 자리를 갱신하고, 번호만 겹치는 다른 술은 새 번호를 받아 노트도 따라간다."""
    data = body_json()
    user_data = data.get("user_data")
    user_added = data.get("user_added") or []
    if not isinstance(user_data, dict) or not isinstance(user_added, list):
        raise ApiError("셀러 저널 백업 파일 형식이 아닙니다(user_data·user_added가 필요합니다).")
    conn = write_tx()
    remap: dict[int, int] = {}
    added = updated = 0
    for raw in user_added:
        if not isinstance(raw, dict) or not str(raw.get("name") or "").strip():
            continue
        item = dict(raw)
        old_id = to_int(item.get("id"))
        photo = item.get("photo")
        if photo and not (isinstance(photo, str) and PHOTO_RE.match(photo)):
            item["photo"] = process_photo(photo)
        same = find_by_name(conn, item["name"])
        if same is not None and same["id"] in SEED_IDS:
            remap[old_id] = same["id"]  # 기본 항목과 같은 술 → 노트만 그쪽으로
            continue
        if same is not None:
            new_id = same["id"]
            updated += 1
        elif old_id in SEED_IDS or item_exists(conn, old_id):
            new_id = next_free_id(conn)
            added += 1
        else:
            new_id = old_id
            added += 1
        remap[old_id] = new_id
        item["id"] = new_id
        put_item(conn, apply_defaults(item))
    noted = 0
    for key, note in user_data.items():
        old_id = to_int(key)
        if old_id in remap:
            item_id = remap[old_id]
        elif old_id in SEED_IDS:
            item_id = old_id
        else:
            continue  # 백업에 없는 술의 노트는 엉뚱한 술에 붙지 않게 건너뛴다
        if isinstance(note, dict) and note:
            put_note(conn, item_id, {str(k): clean_text(v) for k, v in note.items()})
            noted += 1
    bump(conn)
    conn.commit()
    return jsonify(ok=True, items_added=added, items_updated=updated, notes_imported=noted,
                   rev=int(get_meta(conn, "rev", "0") or 0))


@app.get("/api/export")
def api_export():
    """화면의 '백업 다운로드'와 같은 형식."""
    snap = snapshot(db())
    return jsonify({
        "version": 2,
        "schema": "cellar_journal",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "user_data": snap["user_data"],
        "user_added": snap["user_added"],
    })


if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "5000")))
