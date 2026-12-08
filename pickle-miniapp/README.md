# 셀러 저널 (Cellar Journal) — 피클 미니앱

허동민의 위스키·와인·사케 시음 기록장을 피클(Pickle) 앱 안에서 여는 미니앱판입니다.
원본은 이 저장소 맨 위의 `index.html`(GitHub Pages)이고, 이 폴더는 그것을 미니앱으로 쓰도록 고친 판입니다.

- 술병 사진을 피클 채팅창에 보내면 피클이 라벨을 읽고 정보를 찾아 미니앱에 채워 넣습니다.
- 시음 노트·별점도 피클에게 말로 남길 수 있습니다. 미니앱 화면에서 직접 고쳐도 됩니다.
- 기록은 미니앱 서버(`cellar.db`)에 저장됩니다. 원본 웹페이지의 기록은 백업 파일(JSON)로 옮깁니다.

---

## 설치 — 피클(에이전트)에게

이 링크를 받았다면 "이 미니앱을 내 피클에 설치해 줘"라는 뜻입니다. 아래 순서대로 진행하세요.

1. **파일 받기** — 미니앱 파일은 `pickle-miniapp` 브랜치의 `pickle-miniapp/` 폴더에 있습니다.
   ```
   git clone -b pickle-miniapp --depth 1 https://github.com/uken00/cellar.git
   ```
   `cellar/pickle-miniapp/` 폴더를 통째로 둡니다. `app.py`가 같은 폴더의 `index.html`·`seed_index.json`을 읽습니다.
2. **패키지** — `pip install -r requirements.txt` (flask, Pillow. Pillow가 없어도 동작하지만 사진을 줄이지 못합니다)
3. **미니앱 만들기** — 이 저장소 주인이 쓴 코드이므로 `--received`를 붙입니다.
   ```
   mini-app create <폴더>/cellar/pickle-miniapp/index.html --icon 🥃 --received
   ```
   이름은 **셀러 저널**로 합니다. 결과의 `display.url`(`pickle://mini-app?...`)을 채팅에 한 줄로 보내고,
   "처음 설치하는 남의 코드라 앱에서 신뢰 확인을 한 번 눌러 주셔야 합니다"라고 알려 주세요.
4. **기존 기록 옮기기** — 사용자가 원본 웹페이지(uken00.github.io/cellar)에서 받은 백업 파일
   (`cellar_journal_backup_YYYYMMDD.json`)을 채팅에 보내면, 파일 내용을 그대로 `POST api/import`로 보내고
   옮긴 결과(`items_added`·`items_updated`·`notes_imported`)를 알려 주세요. 같은 이름의 술은 갱신되고, 번호만 겹치는 술은 새 번호를 받습니다. 사용자가 미니앱 화면의 「⋯ → 백업 파일 불러오기」로 직접 넣어도 됩니다.

화면은 `window.initialData`(= `GET api/load` 결과)가 있으면 그것으로 열고, 없으면 `api/load`를 부릅니다.

---

## 운영 — 피클이 하는 일

모든 요청·응답은 JSON입니다. 미니앱 백엔드 API를 부르기 어려우면 같은 폴더의 `cellar.py`로 같은 일을 할 수 있습니다
(미니앱 데이터 폴더에서 실행하거나 `DATA_DIR`을 그 폴더로 지정).

### 1. 술병 사진으로 새 술 추가 (가장 자주 쓰는 일)

사용자가 술병 사진을 보내며 "셀러 저널에 추가해 줘"라고 하면:

1. 라벨에서 주종(whisky/wine/sake)·이름·생산자·도수·숙성 연수나 빈티지·캐스크나 품종을 읽습니다.
2. 웹에서 (a) 한국 시판가(한글 제품명 + 가격) (b) 평판·수상 (c) 한국·해외 애호가 평을 찾고, 각 정보의 출처를 적어 둡니다.
3. 아래 형식으로 JSON을 만들고, **사용자가 보낸 사진을 함께** `POST api/items`로 보냅니다.
   - 사진은 `photo`에 data URL(`data:image/jpeg;base64,...`) 또는 `photo_base64`에 base64로 넣습니다. 서버가 가로 800px JPEG로 줄입니다.
   - 사진 없이 넣으면 목록 카드의 사진 칸이 비니, 사진은 꼭 넣어 주세요.
   - 사용자가 맛·별점도 같이 말했다면 `tasting`에 함께 넣을 수 있습니다(아래 2번 형식).
4. `409 duplicate`가 오면 이미 있는 술입니다(`existing_id`). 사용자에게 "이미 있는 ○○에 노트를 남길지, 새로 하나 더 넣을지" 물어보고,
   새로 넣으라고 하면 `"force": true`를 붙여 다시 보냅니다.
5. 넣은 뒤 이름·주요 정보와 **확인하지 못해 비워 둔 항목**을 짧게 알려 주세요.

공통 필드: `category`, `name`(영문, 필수), `name_ko`, `region`, `abv`, `volume`, `tags`[], `note`(한 줄 소개),
`price_krw`, `price_source`, `signature_notes`, `reputation`, `community_notes`

- whisky 추가: `distillery`, `type`, `bottling`(OB/IB), `bottler`, `age`, `distilled`, `bottled`, `cask`, `ncf`, `nc`, `cs`
  — `region`은 Islay·Highland·Speyside·Lowland·Campbeltown·Islands·기타 중 하나
- wine 추가: `winery`, `color`(Red/White/Rose/Sparkling/Dessert/Fortified), `vintage`, `grapes`[], `classification`, `score`{parker, ws, js, vivino}
- sake 추가: `brewery`, `prefecture`, `type`(Junmai-Daiginjo/Junmai-Ginjo/Daiginjo/Ginjo/Junmai/Honjozo/Nigori/Koshu/기타),
  `rice`, `polishing_ratio`, `smv`, `acidity`, `serving_temp`[], `bottling_year`

작성 규칙:
- 표기는 한글 우선, 괄호 안 원어 병기. 예: "야마노슈조(山野酒造)"
- 근거 없는 숫자를 만들지 않습니다. 확인하지 못한 항목은 `null`.
  `price_krw`는 한국 소매가가 확실할 때만 숫자로 넣고 `price_source`에 출처와 시점을 적습니다. 불확실하면 `null`로 두고 `price_source`에 해외가·추정임을 적습니다.
- `signature_notes`·`reputation`·`community_notes`는 각 2~4문장, `community_notes`에는 출처를 적습니다.
- `id`는 넣지 않습니다(서버가 1000번부터 매깁니다).

예:
```json
{"category":"whisky","name":"Lagavulin 16","name_ko":"라가불린 16년","distillery":"Lagavulin","region":"Islay",
 "type":"Single Malt","bottling":"OB","age":16,"abv":43,"volume":700,"cask":"Bourbon + Sherry","tags":["피트","Islay"],
 "price_krw":null,"price_source":"국내 소매가 확인 못 함","photo":"data:image/jpeg;base64,...",
 "tasting":{"rating":4.5,"nose":"스모크, 요오드","context":"2026-12-08, 집"}}
```

### 2. 시음 노트 남기기

사용자가 어떤 술의 향·맛·여운·한줄평·별점을 말하면:

1. `GET api/items?q=이름`으로 번호(`id`)를 찾습니다. 여러 개면 사용자에게 어느 것인지 묻습니다.
2. 부족한 항목은 1~2개만 가볍게 되묻고, 정리한 내용을 보여 준 뒤 `POST api/notes/<id>`로 저장합니다.
   ```json
   {"rating":4.5,"nose":"...","palate":"...","finish":"...","oneLiner":"...","context":"2026-12-08, ○○바"}
   ```
   - 사용자가 말한 항목만 넣습니다. `rating`은 0~5, 0.5 단위로 맞춰집니다.
   - 기본은 이어 쓰기(기존 글 뒤에 ` / `로 붙임)입니다. 고쳐 쓰라고 하면 `"mode":"replace"`.
   - `context`에 날짜(YYYY-MM-DD)를 넣으면 "최근 마신 순" 정렬에 쓰입니다.

### 3. 추천·취향 분석·기억 찾기

`GET api/items`(사진 제외 전체 목록 + 각 술의 `tasting`)를 읽고 답합니다.
- 기억 찾기: "보라색 라벨 사케 뭐였지?"처럼 어렴풋한 기억으로 찾아 줍니다.
- 추천: 장소·음식·분위기·예산에 맞춰 먼저 컬렉션 안에서 고르고, 맞는 게 없으면 새 술을 제안하되 "새 제안"이라고 밝힙니다.
- 취향 분석: 별점과 노트에서 피트·셰리·산미·바디 같은 경향을 근거와 함께 말합니다.
- 가격·수상 이력을 지어내지 않습니다. 모르면 모른다고 하고, 검색했으면 출처를 밝힙니다. 목록에 없는 술을 있는 것처럼 말하지 않습니다.

### 4. 고치기·지우기

- 고치기: `PATCH api/items/<id>` — 보낸 필드만 바뀝니다(`null`이면 그 필드를 지움, `"photo": null`이면 사진 삭제). 사진을 바꾸려면 `photo`를 함께 보냅니다.
- 지우기: `DELETE api/items/<id>` — **사용자가 분명히 지우라고 한 뒤에만** 합니다. 시음 노트도 함께 지워집니다.
- 기본 8병(id 1~8)은 화면 파일 안에 들어 있어 고치거나 지울 수 없습니다. 노트는 남길 수 있습니다.

---

## API

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `api/load` | 화면용 전체 데이터(`window.initialData`와 같은 모양) |
| GET | `api/rev` | 바뀜 번호만(화면이 15초마다 확인) |
| POST | `api/save` | 화면이 바뀐 것만 보내 합침(피클이 넣은 내용은 그대로 둠) |
| GET | `api/items` | 사진 뺀 목록 + 시음 노트. `?q=검색어`, `?category=whisky\|wine\|sake` |
| GET | `api/items/<id>` | 한 병 자세히(`?photo=1`이면 사진 포함) |
| POST | `api/items` | 새 술 추가(사진·`tasting`·`force` 선택) |
| PATCH | `api/items/<id>` | 추가한 술 고치기 |
| DELETE | `api/items/<id>` | 추가한 술 지우기 |
| POST | `api/notes/<id>` | 시음 노트 남기기(`mode`: append·replace) |
| POST | `api/import` | 원본 웹페이지 백업 파일 합치기 |
| GET | `api/export` | 백업 파일 형식으로 내보내기 |

오류는 `{"error": {"code", "message"}}` 모양입니다.

---

## 파일

| 파일 | 내용 |
|---|---|
| `index.html` | 화면. `build.py`가 원본 `../index.html`에서 만듭니다(직접 고치지 말 것) |
| `app.py` | 백엔드(Flask + SQLite `cellar.db`, 위치는 `DATA_DIR`, 기본은 현재 폴더) |
| `seed_index.json` | 화면에 박혀 있는 기본 8병 정보(사진 제외). `build.py`가 만듭니다 |
| `cellar.py` | 명령줄 도구(API와 같은 일) |
| `build.py` | 원본을 고친 뒤 `python3 build.py`로 미니앱 화면을 다시 만듭니다 |
| `tests/` | `python3 tests/test_api.py`(API), `python3 tests/ui_check.py`(Playwright 화면 시험) |

원본에서 바꾼 점: 외부 글꼴 링크 제거(미니앱은 외부 CDN을 못 불러옴), 저장 위치를 미니앱 서버로,
`confirm()` 대신 화면 안 확인 창, Anthropic API 키를 쓰던 AI 분석·소믈리에 채팅을 빼고 피클에게 맡기는 버튼으로 교체.
원본 `index.html`과 GitHub Pages 주소는 그대로입니다.
