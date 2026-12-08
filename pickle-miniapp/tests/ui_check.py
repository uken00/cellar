#!/usr/bin/env python3
"""화면 시험(Playwright, 휴대폰 크기). 실행: python3 tests/ui_check.py
서버 모드(api/load), initialData 주입 모드, 정적 파일 모드를 차례로 확인한다."""
import base64
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent.parent
SHOTS = Path(os.environ.get("SHOT_DIR") or tempfile.mkdtemp(prefix="cellar-shots-"))
SHOTS.mkdir(parents=True, exist_ok=True)
PASS = []


def check(name, cond, detail=""):
    if not cond:
        print(f"FAIL  {name}  {detail}")
        sys.exit(1)
    PASS.append(name)
    print(f"ok    {name}")


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def api(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def jpeg_bytes(color=(150, 90, 30)):
    from PIL import Image
    buf = io.BytesIO(); Image.new("RGB", (1200, 1600), color).save(buf, "JPEG"); return buf.getvalue()


port = free_port()
base = f"http://127.0.0.1:{port}"
data_dir = tempfile.mkdtemp(prefix="cellar-ui-")
proc = subprocess.Popen([sys.executable, str(HERE / "app.py")], env={**os.environ, "DATA_DIR": data_dir, "PORT": str(port)},
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(50):
        try:
            urllib.request.urlopen(base + "/health"); break
        except Exception:
            time.sleep(0.1)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        external = []
        page.on("request", lambda r: (not r.url.startswith(base) and not r.url.startswith("data:")) and external.append(r.url))

        # ── 1. 서버 모드 ──
        page.goto(base + "/")
        page.wait_for_selector(".card")
        check("서버 모드 표시", "피클 미니앱" in page.inner_text("#storage-status"))
        check("기본 8병 보임", page.locator(".card").count() == 8)
        check("외부 요청 없음", not external, external)
        page.screenshot(path=str(SHOTS / "1_list.png"))

        # 피클이 API로 넣은 술 → 새로고침으로 보임
        photo = "data:image/jpeg;base64," + base64.b64encode(jpeg_bytes()).decode()
        st, d = api(base, "POST", "/api/items", {"category": "whisky", "name": "Lagavulin 16", "name_ko": "라가불린 16년",
                                                  "distillery": "Lagavulin", "region": "Islay", "abv": 43, "age": 16,
                                                  "tags": ["피트"], "photo": photo,
                                                  "tasting": {"rating": 4.5, "nose": "스모크", "context": "2026-12-08, 집"}})
        check("API 추가", st == 201)
        page.click("#storage-status")
        page.wait_for_function("document.querySelectorAll('.card').length === 9")
        check("피클 추가분 화면 반영", page.locator('.card[data-id="1000"]').count() == 1)

        # 화면에서 노트 고치기 → 서버 저장
        page.click('.card[data-id="1000"]')
        page.wait_for_selector("#modal.open")
        page.fill("#note-palate", "짭짤한 해풍")
        page.click("#modal-save")
        page.wait_for_timeout(600)
        st, d = api(base, "GET", "/api/items/1000")
        check("화면 노트 저장 → 서버", d["tasting"].get("palate") == "짭짤한 해풍" and d["tasting"].get("nose") == "스모크", d["tasting"])

        # 화면이 열려 있는 사이 피클이 다른 술 노트를 남김 → 화면 저장이 덮어쓰지 않아야 함
        api(base, "POST", "/api/notes/1", {"rating": 5, "oneLiner": "피클이 남김"})
        page.click('.card[data-id="2"]')
        page.wait_for_selector("#modal.open")
        page.fill("#note-nose", "꿀")
        page.click("#modal-save")
        page.wait_for_timeout(600)
        st, d1 = api(base, "GET", "/api/items/1")
        check("다른 술 노트 보존", d1["tasting"].get("oneLiner") == "피클이 남김", d1["tasting"])
        st, d2 = api(base, "GET", "/api/items/2")
        check("화면 노트 저장(기본 항목)", d2["tasting"].get("nose") == "꿀")

        # 화면에서 직접 추가(JSON + 사진) — 중복 확인 창
        page.click("#menu-btn")
        page.wait_for_selector(".pk-add-note")
        check("피클 안내 문구", "피클 채팅창에 술병 사진" in page.inner_text(".pk-add-note"))
        img_path = Path(data_dir) / "bottle.jpg"; img_path.write_bytes(jpeg_bytes((40, 80, 120)))
        page.set_input_files("#add-photo", str(img_path))
        page.wait_for_function("document.querySelector('.add-photo-label').classList.contains('has-photo')")
        page.fill("#add-json", json.dumps({"category": "whisky", "name": "Lagavulin 16", "region": "Islay"}))
        page.click("#add-submit")
        page.wait_for_selector(".ui-confirm")
        check("중복 확인 창(화면 안)", "이미 등록" in page.inner_text(".ui-confirm"))
        page.click('.ui-confirm button[data-v="0"]')
        page.fill("#add-json", json.dumps({"category": "sake", "name": "Dassai 23", "name_ko": "닷사이 23", "brewery": "Asahi"}))
        page.click("#add-submit")
        page.wait_for_timeout(800)
        st, d = api(base, "GET", "/api/items?q=dassai")
        check("화면 추가 → 서버", d["count"] == 1 and d["items"][0]["has_photo"], d)
        sake_id = d["items"][0]["id"]
        check("사케 탭 전환", page.locator(".tab.active").get_attribute("data-cat") == "sake")

        # 삭제 → 화면 안 확인 창
        page.click(f'.card[data-id="{sake_id}"]')
        page.wait_for_selector("#modal-delete")
        page.click("#modal-delete")
        page.wait_for_selector(".ui-confirm")
        page.click('.ui-confirm button[data-v="1"]')
        page.wait_for_timeout(600)
        st, d = api(base, "GET", f"/api/items/{sake_id}")
        check("화면 삭제 → 서버", st == 404)

        # 피클 버튼
        page.click(".tab[data-cat='whisky']")
        page.click("#pk-fab")
        page.wait_for_selector("#pk-sheet.open")
        hrefs = page.eval_on_selector_all("#pk-sheet a.pk-link", "els => els.map(e => e.getAttribute('href'))")
        check("피클 요청 링크 4개", len(hrefs) == 4 and all(h.startswith("prompt:셀러 저널") for h in hrefs), hrefs)
        page.screenshot(path=str(SHOTS / "2_pickle_sheet.png"))
        page.click("#pk-close")

        # 백업 파일 불러오기(화면) — uiConfirm
        backup = {"version": 2, "schema": "cellar_journal", "user_data": {"3000": {"rating": 3}},
                  "user_added": [{"id": 3000, "category": "wine", "name": "Imported Wine", "photo": photo}]}
        bpath = Path(data_dir) / "backup.json"; bpath.write_text(json.dumps(backup), encoding="utf-8")
        page.click("#menu-btn")
        page.set_input_files("#import-file", str(bpath))
        page.wait_for_selector(".ui-confirm")
        page.click('.ui-confirm button[data-v="1"]')
        page.wait_for_timeout(800)
        st, d = api(base, "GET", "/api/items/3000")
        check("화면 백업 불러오기 → 서버", st == 200 and d["tasting"].get("rating") == 3, d)
        check("화면 오류 없음(서버 모드)", not errors, errors)

        # ── 2. initialData 주입 모드 (피클이 데이터를 넣어 여는 경우) ──
        st, snap = api(base, "GET", "/api/load")
        page2 = ctx.new_page()
        errs2 = []
        page2.on("pageerror", lambda e: errs2.append(str(e)))
        page2.add_init_script("window.initialData = " + json.dumps(snap) + ";")
        page2.goto(base + "/")
        page2.wait_for_selector(".card")
        check("initialData 모드", "피클 미니앱" in page2.inner_text("#storage-status") and page2.locator('.card[data-id="1000"]').count() == 1)
        check("화면 오류 없음(주입 모드)", not errs2, errs2)
        page2.close()

        # ── 3. 정적 파일 모드 (피클 밖) ──
        page3 = ctx.new_page()
        errs3 = []
        page3.on("pageerror", lambda e: errs3.append(str(e)))
        page3.goto((HERE / "index.html").as_uri())
        page3.wait_for_selector(".card")
        check("정적 모드 = 브라우저 저장", "본 기기 브라우저" in page3.inner_text("#storage-status"))
        ctx.grant_permissions(["clipboard-read", "clipboard-write"])
        page3.click("#pk-fab")
        page3.click("#pk-sheet a.pk-link >> nth=2")
        page3.wait_for_timeout(300)
        check("피클 밖에서는 문구 복사", "복사" in page3.inner_text("#toast"))
        check("화면 오류 없음(정적 모드)", not errs3, errs3)
        page3.close()
        browser.close()
finally:
    proc.terminate()

print(f"\n{len(PASS)}개 화면 시험 통과 · 화면 캡처: {SHOTS}")
