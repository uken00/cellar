#!/usr/bin/env python3
"""셀러 저널 명령줄 도구 — 미니앱 API를 직접 부르기 어려울 때 피클(에이전트)이 쓴다.

app.py와 같은 데이터(DATA_DIR/cellar.db)를 같은 규칙으로 다룬다. 미니앱 데이터 폴더에서 실행하거나 DATA_DIR을 지정한다.

  python cellar.py list [검색어]              사진 뺀 목록(+시음 노트)
  python cellar.py show 1003                  한 병 자세히
  python cellar.py add item.json [--photo 사진.jpg] [--force]
  python cellar.py update 1003 patch.json [--photo 사진.jpg]
  python cellar.py note 1003 note.json [--replace]
  python cellar.py delete 1003                (사용자 확인 뒤에만)
  python cellar.py import backup.json         기존 백업 파일 옮기기
  python cellar.py export [저장할파일.json]
"""
from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import app  # noqa: E402


def read_json(path: str) -> dict:
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    data = json.loads(text)
    if not isinstance(data, dict):
        raise SystemExit("JSON 객체가 아닙니다.")
    return data


def photo_data_url(path: str) -> str:
    p = Path(path)
    mime = mimetypes.guess_type(p.name)[0] or "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode("ascii")


def call(method: str, url: str, body: dict | None = None):
    with app.test_client() as c:
        resp = c.open(url, method=method, json=body)
        data = resp.get_json(silent=True)
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0 if resp.status_code < 400 else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="셀러 저널 미니앱 데이터 도구")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("list"); s.add_argument("q", nargs="?", default="")
    s = sub.add_parser("show"); s.add_argument("id", type=int)
    s = sub.add_parser("add"); s.add_argument("json"); s.add_argument("--photo"); s.add_argument("--force", action="store_true")
    s = sub.add_parser("update"); s.add_argument("id", type=int); s.add_argument("json"); s.add_argument("--photo")
    s = sub.add_parser("note"); s.add_argument("id", type=int); s.add_argument("json"); s.add_argument("--replace", action="store_true")
    s = sub.add_parser("delete"); s.add_argument("id", type=int)
    s = sub.add_parser("import"); s.add_argument("json")
    s = sub.add_parser("export"); s.add_argument("out", nargs="?")
    a = ap.parse_args(argv)

    if a.cmd == "list":
        from urllib.parse import quote
        return call("GET", "/api/items" + (f"?q={quote(a.q)}" if a.q else ""))
    if a.cmd == "show":
        return call("GET", f"/api/items/{a.id}")
    if a.cmd == "add":
        body = read_json(a.json)
        if a.photo:
            body["photo"] = photo_data_url(a.photo)
        if a.force:
            body["force"] = True
        return call("POST", "/api/items", body)
    if a.cmd == "update":
        body = read_json(a.json)
        if a.photo:
            body["photo"] = photo_data_url(a.photo)
        return call("PATCH", f"/api/items/{a.id}", body)
    if a.cmd == "note":
        body = read_json(a.json)
        if a.replace:
            body["mode"] = "replace"
        return call("POST", f"/api/notes/{a.id}", body)
    if a.cmd == "delete":
        return call("DELETE", f"/api/items/{a.id}")
    if a.cmd == "import":
        return call("POST", "/api/import", read_json(a.json))
    if a.cmd == "export":
        with app.test_client() as c:
            data = c.get("/api/export").get_json()
        text = json.dumps(data, ensure_ascii=False, indent=2)
        if a.out:
            Path(a.out).write_text(text, encoding="utf-8")
            print(f"저장: {a.out} (항목 {len(data['user_added'])}개, 노트 {len(data['user_data'])}개)")
        else:
            print(text)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
