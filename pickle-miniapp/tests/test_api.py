#!/usr/bin/env python3
"""백엔드 API 시험. 실행: python3 tests/test_api.py"""
import base64
import io
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cellar-test-")

from app import app  # noqa: E402

PASS = []


def check(name, cond, detail=""):
    if not cond:
        print(f"FAIL  {name}  {detail}")
        sys.exit(1)
    PASS.append(name)
    print(f"ok    {name}")


def png_data_url(w=1600, h=1200):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (120, 60, 20)).save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


c = app.test_client()

r = c.get("/api/load")
d = r.get_json()
check("load 빈 상태", r.status_code == 200 and d["schema"] == "cellar_journal" and d["user_added"] == [] and d["rev"] == 0)

r = c.get("/api/items")
check("목록에 기본 8병", r.get_json()["count"] == 8)

# 사진과 함께 추가 → 800px로 줄어드는지
item = {"category": "whisky", "name": "Lagavulin 16", "name_ko": "라가불린 16년", "region": "Islay", "abv": 43,
        "tags": "피트, 스모크", "photo": png_data_url(), "tasting": {"rating": 4.3, "nose": "스모크", "context": "2026-12-08, 집"}}
r = c.post("/api/items", json=item)
d = r.get_json()
check("추가 201", r.status_code == 201, r.data[:200])
new_id = d["id"]
check("첫 번호 1000", new_id == 1000)
check("태그 문자열→목록", d["item"]["tags"] == ["피트", "스모크"])
check("평점 0.5 단위", d["tasting"]["rating"] == 4.5)
check("마신 날 추출", d["tasting"]["lastTastedAt"] == "2026-12-08")
full = c.get(f"/api/items/{new_id}?photo=1").get_json()
from PIL import Image  # noqa: E402
img = Image.open(io.BytesIO(base64.b64decode(full["photo"].split(",", 1)[1])))
check("사진 가로 800px JPEG", img.width == 800 and img.format == "JPEG", img.size)

r = c.post("/api/items", json={"name": "lagavulin  16"})
check("중복 409", r.status_code == 409 and r.get_json()["error"]["existing_id"] == 1000)
r = c.post("/api/items", json={"name": "Ardbeg Uigeadail"})
check("기본 항목과도 중복 확인", r.status_code == 409 and r.get_json()["error"]["existing_id"] == 1)
r = c.post("/api/items", json={"name": "Lagavulin 16", "force": True, "category": "whisky"})
check("force 추가", r.status_code == 201 and r.get_json()["id"] == 1001)

r = c.post("/api/items", json={"name": "Chateau Test", "winery": "Test", "vintage": 2018})
check("와인 자동 분류", r.get_json()["item"]["category"] == "wine" and r.get_json()["item"]["volume"] == 750)
r = c.post("/api/items", json={"name": "Dassai 23", "brewery": "Asahi Shuzo"})
check("사케 자동 분류", r.get_json()["item"]["category"] == "sake")
r = c.post("/api/items", json={"name": "X", "category": "beer"})
check("잘못된 category 거절", r.status_code == 400)

# 노트 이어 쓰기
r = c.post(f"/api/notes/{new_id}", json={"nose": "요오드", "palate": "짭짤"})
t = r.get_json()["tasting"]
check("노트 이어 쓰기", t["nose"] == "스모크 / 요오드" and t["palate"] == "짭짤" and t["rating"] == 4.5)
r = c.post(f"/api/notes/{new_id}", json={"nose": "피트", "mode": "replace"})
check("노트 바꿔 쓰기", r.get_json()["tasting"]["nose"] == "피트")
r = c.post("/api/notes/1", json={"rating": 5})
check("기본 항목에도 노트", r.status_code == 200)
r = c.post("/api/notes/9999", json={"rating": 3})
check("없는 항목 노트 404", r.status_code == 404)
r = c.post(f"/api/notes/{new_id}", json={})
check("빈 노트 거절", r.status_code == 400)

# 고치기
r = c.patch(f"/api/items/{new_id}", json={"price_krw": 150000, "note": None})
check("항목 고치기", r.status_code == 200 and r.get_json()["item"]["price_krw"] == 150000)
r = c.patch("/api/items/1", json={"abv": 1})
check("기본 항목 고치기 거절", r.status_code == 400)

# 화면 저장 — 바뀐 것만 합치기
snap = c.get("/api/load").get_json()
rev0 = snap["rev"]
# 화면이 모르는 사이 피클이 1004를 넣었다고 가정, 화면은 같은 번호로 새 항목을 만든다
c.post("/api/items", json={"name": "Talisker 10"})  # 1004
page_new = {"id": 1004, "name": "Springbank 10", "category": "whisky", "_new": True, "photo": "data:image/jpeg;base64,AAAA"}
r = c.post("/api/save", json={"items": [page_new], "notes": {"1004": {"rating": 4, "nose": "바닐라"}, "1000": {}},
                              "deleted_ids": [], "deleted_note_ids": []})
d = r.get_json()
names = {w["name"]: w["id"] for w in d["user_added"]}
check("번호 겹침 → 새 번호", names.get("Talisker 10") == 1004 and names.get("Springbank 10") == 1005, names)
check("노트도 새 번호로", d["user_data"].get("1005", {}).get("nose") == "바닐라" and "1004" not in d["user_data"])
check("빈 노트로 덮어쓰지 않음", d["user_data"]["1000"].get("nose") == "피트")
check("rev 증가", d["rev"] > rev0)

r = c.post("/api/save", json={"items": [], "notes": {}, "deleted_ids": [1005], "deleted_note_ids": [1005]})
d = r.get_json()
check("화면에서 삭제", all(w["id"] != 1005 for w in d["user_added"]) and "1005" not in d["user_data"])
r = c.post("/api/save", json={"items": [{"id": 1, "name": "Hack"}], "deleted_ids": [1]})
check("기본 항목 보호", c.get("/api/items/1").get_json()["name"] == "Ardbeg Uigeadail")

# 백업 가져오기/내보내기
backup = {"version": 2, "schema": "cellar_journal", "user_data": {"1": {"rating": 3.5}, "2000": {"rating": 4}, "2001": {"nose": "x"}},
          "user_added": [{"id": 2000, "name": "Old Item", "photo": "data:image/jpeg;base64,AAAA"}, {"id": 1, "name": "seed clash"}]}
r = c.post("/api/import", json=backup)
d = r.get_json()
check("백업 가져오기", d["items_added"] == 2 and d["notes_imported"] == 2, d)
check("백업 seed와 같은 이름 아님 → 기본 번호 침범 없음", c.get("/api/items/1").get_json()["name"] == "Ardbeg Uigeadail")
exp = c.get("/api/export").get_json()
check("내보내기 형식", exp["schema"] == "cellar_journal" and any(w["id"] == 2000 for w in exp["user_added"]))
r = c.post("/api/import", json={"foo": 1})
check("잘못된 백업 거절", r.status_code == 400)

r = c.delete("/api/items/2000")
check("피클 삭제", r.status_code == 200 and c.get("/api/items/2000").status_code == 404)
r = c.get("/api/items?q=라가불린")
check("한글 검색", r.get_json()["count"] == 1)
r = c.get("/")
check("화면 제공", r.status_code == 200 and b"Cellar" in r.data)
r = c.post("/api/items", json={"name": "Big", "photo": "not-base64!!"})
check("깨진 사진 거절", r.status_code == 400)

# ── 검토 반영 시험 ──
# 1) 꺾쇠·사진 주입 차단
r = c.post("/api/items", json={"name": "Evil", "region": "<img src=x onerror=alert(1)>", "grapes": "Cabernet", "score": 5})
it = r.get_json()["item"]
check("꺾쇠 무력화", "<" not in it["region"] and "＜img" in it["region"])
check("목록·사전 형식 맞춤", it["grapes"] == ["Cabernet"] and it["score"] == {})
r = c.post("/api/import", json={"user_data": {}, "user_added": [{"id": 5000, "name": "P", "photo": 'data:image/x" onerror="alert(2)'}]})
check("가져오기 사진 주입 거절", r.status_code == 400)
r = c.post("/api/save", json={"items": [{"id": 5001, "name": "Q", "_new": True, "photo": 'data:image/jpeg;base64,AA" onerror=x'}]})
check("화면 저장 사진 주입 거절", r.status_code == 400)
r = c.post(f"/api/notes/{new_id}", json={"oneLiner": "<b>굿</b>"})
check("노트 꺾쇠 무력화", "<" not in r.get_json()["tasting"]["oneLiner"])

# 2) 동시에 추가해도 덮어쓰지 않음
import threading  # noqa: E402
results = []
def add(n):
    with app.test_client() as cc:
        results.append(cc.post("/api/items", json={"name": f"Race {n}"}).get_json()["id"])
ths = [threading.Thread(target=add, args=(n,)) for n in range(8)]
[t.start() for t in ths]; [t.join() for t in ths]
check("동시 추가 번호 겹침 없음", len(set(results)) == 8, results)
check("동시 추가 모두 남음", c.get("/api/items?q=race").get_json()["count"] == 8)

# 3) 가져오기: 같은 이름은 갱신, 번호만 겹치면 새 번호 + 노트 따라감
before = {w["name"]: w["id"] for w in c.get("/api/items").get_json()["items"]}
bk = {"user_data": {"1000": {"rating": 2}, "1001": {"oneLiner": "옛 노트"}, "7777": {"rating": 1}},
      "user_added": [{"id": 1000, "name": "Brand New Bottle"}, {"id": 1001, "name": "Lagavulin 16", "price_krw": 1}]}
d = c.post("/api/import", json=bk).get_json()
after = {w["name"]: w for w in c.get("/api/items").get_json()["items"]}
check("겹친 번호 → 새 번호", after["Brand New Bottle"]["id"] not in before.values() and after["Brand New Bottle"]["tasting"].get("rating") == 2)
check("기존 1000 보존", c.get("/api/items/1000").get_json()["name"] == "Lagavulin 16")
check("같은 이름은 갱신", d["items_updated"] == 1 and c.get("/api/items/1000").get_json()["price_krw"] == 1)
check("백업에 없는 술 노트 건너뜀", c.get("/api/items/7777").status_code == 404 and d["notes_imported"] == 2)

# 4) 지운 번호 재사용 안 함 + 지운 항목 되살리지 않음
nid = c.post("/api/items", json={"name": "Temp"}).get_json()["id"]
c.delete(f"/api/items/{nid}")
nid2 = c.post("/api/items", json={"name": "Temp2"}).get_json()["id"]
check("지운 번호 재사용 안 함", nid2 > nid)
c.post("/api/save", json={"items": [{"id": nid, "name": "Temp"}]})
check("지운 항목 되살리지 않음", c.get(f"/api/items/{nid}").status_code == 404)

# 5) 같은 술 노트: 화면이 바꾼 칸만 반영
c.post(f"/api/notes/{nid2}", json={"nose": "A", "palate": "B", "mode": "replace"})
c.post(f"/api/notes/{nid2}", json={"finish": "피클이 추가"})
r = c.post("/api/save", json={"notes": {str(nid2): {"nose": "A", "palate": "화면 수정"}}, "notes_base": {str(nid2): {"nose": "A", "palate": "B"}}})
t = r.get_json()["user_data"][str(nid2)]
check("칸 단위 합치기", t["palate"] == "화면 수정" and t["finish"] == "피클이 추가", t)

# 6) 사진 지우기
pid = c.post("/api/items", json={"name": "Photo Bottle", "photo": png_data_url(100, 100)}).get_json()["id"]
r = c.patch(f"/api/items/{pid}", json={"photo": None})
check("PATCH photo null → 사진 삭제", r.get_json()["item"]["has_photo"] is False)
check("api/rev", c.get("/api/rev").get_json()["rev"] > 0)

# CLI
import subprocess  # noqa: E402
with tempfile.TemporaryDirectory() as tmp:
    j = Path(tmp) / "i.json"
    j.write_text(json.dumps({"name": "CLI Malt", "category": "whisky"}), encoding="utf-8")
    out = subprocess.run([sys.executable, str(HERE / "cellar.py"), "add", str(j)], capture_output=True, text=True,
                         env={**os.environ})
    check("CLI 추가", out.returncode == 0 and '"ok": true' in out.stdout, out.stdout + out.stderr)

print(f"\n{len(PASS)}개 시험 통과")
