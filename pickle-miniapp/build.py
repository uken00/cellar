#!/usr/bin/env python3
"""원본 셀러 저널(../index.html)에서 피클 미니앱판(index.html, seed_index.json)을 만든다.

원본을 고친 뒤에는 이 폴더에서 `python3 build.py`만 다시 실행하면 된다.
바꾸는 것:
  1. 외부 글꼴(Google Fonts) 링크 제거 — 미니앱은 외부 CDN을 불러오지 못한다.
  2. 저장 — 피클 미니앱으로 열리면 app.py(SQLite)에 저장하고, 그 밖에는 원래대로 브라우저에 저장한다.
  3. confirm() 대신 화면 안 확인 창 — 앱 안 웹뷰에서 confirm()이 막힐 수 있다.
  4. Anthropic API 키를 쓰던 AI 모듈을 빼고, 피클에게 일을 맡기는 버튼으로 바꾼다.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "index.html"
OUT_HTML = HERE / "index.html"
OUT_SEEDS = HERE / "seed_index.json"


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise SystemExit(f"[build] '{label}' 위치를 찾지 못했습니다 (발견 {count}회). 원본 구조가 바뀌었는지 확인하세요.")
    return text.replace(old, new)


def cut_between(text: str, start: str, end: str, new: str, label: str, keep_end: bool = False) -> str:
    i = text.find(start)
    j = text.find(end, i + len(start)) if i >= 0 else -1
    if i < 0 or j < 0:
        raise SystemExit(f"[build] '{label}' 구간을 찾지 못했습니다.")
    stop = j if keep_end else j + len(end)
    return text[:i] + new + text[stop:]


# ──────────────────────────────────────────────────────────────
#  새로 넣는 저장 코드
# ──────────────────────────────────────────────────────────────
STORAGE_JS = r"""// ========== STORAGE (피클 미니앱 서버 ↔ 브라우저) ==========
// 피클 미니앱으로 열리면 app.py가 주는 데이터(window.initialData 또는 api/load)를 쓰고 api/save로 저장한다.
// 일반 브라우저(GitHub Pages·파일 열기)에서는 원래처럼 이 기기 브라우저에 저장한다.
const SYNC = { mode:'local', snapNotes:{}, snapItems:{}, rev:0 };

function isCellarPayload(d){ return !!d && typeof d === 'object' && d.schema === 'cellar_journal'; }

function takeSnapshot(){
  SYNC.snapNotes = {};
  Object.keys(state.userData).forEach(k => { SYNC.snapNotes[k] = JSON.stringify(state.userData[k]); });
  SYNC.snapItems = {};
  state.userAdded.forEach(w => { SYNC.snapItems[String(w.id)] = JSON.stringify(w); });
}

function applyServerState(d){
  state.userData = (d.user_data && typeof d.user_data === 'object') ? d.user_data : {};
  state.userAdded = Array.isArray(d.user_added) ? d.user_added : [];
  state.userAdded.forEach(w => { if(!w.category) w.category = 'whisky'; });
  SYNC.rev = d.rev || 0;
  takeSnapshot();
}

async function serverPost(path, body){
  const res = await fetch(path, {
    method:'POST',
    headers:{'Content-Type':'application/json', 'Accept':'application/json'},
    body: JSON.stringify(body)
  });
  const ct = res.headers.get('content-type') || '';
  if(!res.ok || ct.indexOf('json') < 0) throw new Error('HTTP ' + res.status);
  return await res.json();
}

async function tryServerLoad(){
  try{
    const ctrl = (typeof AbortController !== 'undefined') ? new AbortController() : null;
    const timer = ctrl ? setTimeout(()=>ctrl.abort(), 5000) : null;
    const res = await fetch('api/load', {cache:'no-store', headers:{'Accept':'application/json'}, signal: ctrl ? ctrl.signal : undefined});
    if(timer) clearTimeout(timer);
    if(!res.ok) return null;
    const ct = res.headers.get('content-type') || '';
    if(ct.indexOf('json') < 0) return null;
    const d = await res.json();
    return isCellarPayload(d) ? d : null;
  }catch(e){ return null; }
}

async function loadLocalData(){
  if(hasLocalStorage()){
    try{
      const raw = localStorage.getItem(STORAGE_KEY);
      if(raw) state.userData = JSON.parse(raw);
      const rawAdded = localStorage.getItem(ADDED_KEY);
      if(rawAdded) state.userAdded = JSON.parse(rawAdded);
      if(Object.keys(state.userData).length === 0){
        const legacy = localStorage.getItem(LEGACY_KEYS[0]);
        if(legacy){ state.userData = JSON.parse(legacy); }
      }
      if(state.userAdded.length === 0){
        const legacyAdded = localStorage.getItem(LEGACY_KEYS[1]);
        if(legacyAdded){
          state.userAdded = JSON.parse(legacyAdded);
          state.userAdded.forEach(w => { if(!w.category) w.category = 'whisky'; });
        }
      }
    }catch(e){ console.warn('load fail', e); }
  }
  if(typeof window.storage !== 'undefined' && window.storage){
    try{
      if(Object.keys(state.userData).length === 0){
        const r = await window.storage.get(STORAGE_KEY);
        if(r && r.value) state.userData = JSON.parse(r.value);
      }
      if(state.userAdded.length === 0){
        const r2 = await window.storage.get(ADDED_KEY);
        if(r2 && r2.value) state.userAdded = JSON.parse(r2.value);
      }
    }catch(e){}
  }
}

async function loadUserData(){
  let d = isCellarPayload(window.initialData) ? window.initialData : null;
  if(!d) d = await tryServerLoad();
  if(d){ SYNC.mode = 'server'; applyServerState(d); return; }
  SYNC.mode = 'local';
  await loadLocalData();
}

async function saveLocalData(){
  const payload = JSON.stringify(state.userData);
  const payloadAdded = JSON.stringify(state.userAdded);
  let ok = false;
  if(hasLocalStorage()){
    try{
      localStorage.setItem(STORAGE_KEY, payload);
      localStorage.setItem(ADDED_KEY, payloadAdded);
      ok = true;
    }catch(e){ console.error('save fail',e); }
  }
  if(typeof window.storage !== 'undefined' && window.storage){
    try{
      await window.storage.set(STORAGE_KEY, payload);
      await window.storage.set(ADDED_KEY, payloadAdded);
      ok = true;
    }catch(e){}
  }
  return ok;
}

// 서버 모드: 마지막으로 받은 상태와 달라진 것만 보낸다. 피클이 그사이 넣은 항목·노트를 덮어쓰지 않기 위해서다.
async function saveUserData(){
  if(SYNC.mode !== 'server') return await saveLocalData();
  const notes = {}, bases = {}, deletedNotes = [];
  Object.keys(state.userData).forEach(k => {
    if(JSON.stringify(state.userData[k]) !== SYNC.snapNotes[k]){
      notes[k] = state.userData[k];
      bases[k] = SYNC.snapNotes[k] ? JSON.parse(SYNC.snapNotes[k]) : {};
    }
  });
  Object.keys(SYNC.snapNotes).forEach(k => { if(!(k in state.userData)) deletedNotes.push(Number(k)); });
  const items = [], ids = new Set();
  state.userAdded.forEach(w => {
    const k = String(w.id); ids.add(k);
    if(JSON.stringify(w) !== SYNC.snapItems[k]){
      items.push(SYNC.snapItems[k] === undefined ? Object.assign({}, w, {_new:true}) : w);
    }
  });
  const deleted = Object.keys(SYNC.snapItems).filter(k => !ids.has(k)).map(Number);
  try{
    const d = await serverPost('api/save', {notes, notes_base:bases, items, deleted_ids:deleted, deleted_note_ids:deletedNotes});
    if(isCellarPayload(d)) applyServerState(d);
    return true;
  }catch(e){
    console.error('server save fail', e);
    return false;
  }
}

async function refreshFromServer(force){
  if(SYNC.mode !== 'server') return false;
  const modal = document.getElementById('modal');
  if(!force && modal && modal.classList.contains('open')) return false;
  const d = await tryServerLoad();
  if(!d) return false;
  if(!force && d.rev === SYNC.rev) return false;
  applyServerState(d);
  renderStats(); renderList();
  return true;
}
document.addEventListener('visibilitychange', ()=>{
  if(document.visibilityState === 'visible') refreshFromServer(false);
});
window.addEventListener('focus', ()=> refreshFromServer(false));
// 앱 안 웹뷰는 화면 전환 이벤트가 안 올 수 있어, 열려 있는 동안 15초마다 바뀜 여부(rev)만 가볍게 확인한다.
setInterval(async ()=>{
  if(SYNC.mode !== 'server' || document.visibilityState === 'hidden') return;
  try{
    const res = await fetch('api/rev', {cache:'no-store', headers:{'Accept':'application/json'}});
    if(!res.ok) return;
    const d = await res.json();
    if(d && d.rev !== SYNC.rev) refreshFromServer(false);
  }catch(e){}
}, 15000);

// 사진이 없는 항목용 자리 표시
const NO_PHOTO = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 100"><rect width="80" height="100" fill="#221c14"/><text x="40" y="58" font-size="28" text-anchor="middle">🥃</text></svg>');

// 앱 안 웹뷰에서는 기본 확인 창이 막힐 수 있어 화면 안 확인 창을 쓴다.
function uiConfirm(msg){
  return new Promise(resolve => {
    const wrap = document.createElement('div');
    wrap.className = 'ui-confirm';
    wrap.innerHTML = '<div class="ui-confirm-box"><p></p><div class="ui-confirm-row">'
      + '<button type="button" class="btn" data-v="0">취소</button>'
      + '<button type="button" class="btn btn-primary" data-v="1">확인</button></div></div>';
    wrap.querySelector('p').textContent = msg;
    wrap.addEventListener('click', e => {
      const b = e.target.closest('button[data-v]');
      if(!b) return;
      wrap.remove();
      resolve(b.dataset.v === '1');
    });
    document.body.appendChild(wrap);
  });
}
"""

PICKLE_JS = r"""// ==================== 피클 미니앱 연동 ====================
// 사진 분석·소믈리에 대화는 피클이 맡는다. 버튼을 누르면 피클 채팅에 요청 문구가 들어간다(prompt: 링크).
const PICKLE_PROMPTS = [
  {icon:'📷', title:'사진으로 새 술 추가', text:'셀러 저널 미니앱에 새 술을 추가해 줘. 이어서 보내는 술병 사진의 라벨을 읽고 정보를 찾아 채워 넣어 줘.'},
  {icon:'📝', title:'시음 노트 남기기', text:'셀러 저널 미니앱에 시음 노트를 남길게. 어떤 술인지부터 물어봐 줘.'},
  {icon:'🥂', title:'오늘 마실 술 추천', text:'셀러 저널 미니앱 컬렉션에서 오늘 마실 술을 추천해 줘.'},
  {icon:'🔍', title:'내 취향 분석', text:'셀러 저널 미니앱의 별점과 시음 노트로 내 술 취향을 분석해 줘.'},
];

function promptLinkHtml(p, cls){
  return '<a class="' + cls + '" href="prompt:' + escapeHtml(p.text) + '" data-prompt="' + escapeHtml(p.text) + '">'
    + '<span class="pk-ico">' + p.icon + '</span><span class="pk-t">' + escapeHtml(p.title) + '</span></a>';
}

async function copyText(t){
  try{ await navigator.clipboard.writeText(t); return true; }catch(e){}
  try{
    const ta = document.createElement('textarea');
    ta.value = t; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  }catch(e){ return false; }
}

(function injectPickle(){
  const css = document.createElement('style');
  css.textContent = `
  .ui-confirm{position:fixed;inset:0;z-index:2000;background:rgba(0,0,0,0.6);display:flex;align-items:center;justify-content:center;padding:24px;}
  .ui-confirm-box{background:var(--bg-elev,#1e1812);border:1px solid var(--line,#3a2f24);border-radius:12px;padding:18px;max-width:340px;width:100%;color:var(--text,#f5eddc);font-size:14px;line-height:1.6;}
  .ui-confirm-box p{margin:0;white-space:pre-line;}
  .ui-confirm-row{display:flex;gap:8px;justify-content:flex-end;margin-top:14px;}
  .pk-fab{position:fixed;right:16px;bottom:20px;z-index:900;width:54px;height:54px;border-radius:50%;border:1px solid var(--cat-accent,#c9a36c);background:var(--bg-elev,#1e1812);color:var(--text,#f5eddc);font-size:24px;box-shadow:0 4px 14px rgba(0,0,0,0.45);cursor:pointer;}
  .pk-sheet{position:fixed;inset:0;z-index:950;display:none;align-items:flex-end;background:rgba(0,0,0,0.55);}
  .pk-sheet.open{display:flex;}
  .pk-sheet-inner{width:100%;background:var(--bg-elev,#1e1812);border-top:1px solid var(--line,#3a2f24);border-radius:14px 14px 0 0;padding:16px 16px calc(16px + env(safe-area-inset-bottom));}
  .pk-sheet-title{font-size:15px;color:var(--text,#f5eddc);margin-bottom:4px;}
  .pk-sheet-desc{font-size:12.5px;color:var(--text-dim,#b8a88f);line-height:1.5;margin-bottom:12px;}
  .pk-link{display:flex;align-items:center;gap:10px;padding:13px 12px;margin-bottom:8px;border:1px solid var(--line,#3a2f24);border-radius:10px;color:var(--text,#f5eddc);text-decoration:none;font-size:14px;}
  .pk-link .pk-ico{font-size:18px;}
  .pk-close{width:100%;margin-top:4px;background:none;border:1px solid var(--line,#3a2f24);color:var(--text-dim,#b8a88f);border-radius:10px;padding:11px;font-size:13px;cursor:pointer;}
  .pk-add-note{margin:10px 0 4px;padding:11px 12px;border:1px dashed var(--cat-accent,#c9a36c);border-radius:8px;font-size:12.5px;line-height:1.55;color:var(--text,#f5eddc);}
  .pk-add-note .pk-link{margin:8px 0 0;padding:10px 12px;}
  .storage-status.pk-click{cursor:pointer;}`;
  document.head.appendChild(css);

  // 새 항목 추가 패널: 피클에게 맡기는 방법 안내
  const photoInput = document.getElementById('add-photo');
  if(photoInput){
    const box = document.createElement('div');
    box.className = 'pk-add-note';
    box.innerHTML = '피클 채팅창에 술병 사진을 보내며 「셀러 저널에 추가해 줘」라고 하시면 피클이 라벨을 읽고 내용을 채워 넣습니다. 아래 JSON 붙여넣기는 직접 넣으실 때만 쓰시면 됩니다.'
      + promptLinkHtml(PICKLE_PROMPTS[0], 'pk-link');
    photoInput.insertAdjacentElement('afterend', box);
  }

  // 오른쪽 아래 버튼 → 피클에게 맡길 일 목록
  document.body.insertAdjacentHTML('beforeend',
    '<button class="pk-fab" id="pk-fab" title="피클에게 맡기기">🥂</button>'
    + '<div class="pk-sheet" id="pk-sheet"><div class="pk-sheet-inner">'
    + '<div class="pk-sheet-title">피클에게 맡기기</div>'
    + '<div class="pk-sheet-desc">누르면 피클 채팅에 요청이 들어갑니다. 피클 밖에서 열었을 때는 문구가 복사되니 피클 채팅창에 붙여넣으세요.</div>'
    + PICKLE_PROMPTS.map(p => promptLinkHtml(p, 'pk-link')).join('')
    + '<button class="pk-close" id="pk-close">닫기</button>'
    + '</div></div>');
  const sheet = document.getElementById('pk-sheet');
  document.getElementById('pk-fab').onclick = ()=> sheet.classList.add('open');
  document.getElementById('pk-close').onclick = ()=> sheet.classList.remove('open');
  sheet.addEventListener('click', e => { if(e.target === sheet) sheet.classList.remove('open'); });

  // prompt: 링크 — 피클 안에서는 피클이 받아 처리한다. 피클 밖(서버 모드가 아님)에서는 문구를 복사한다.
  document.addEventListener('click', async e => {
    const a = e.target.closest('a[data-prompt]');
    if(!a) return;
    if(SYNC.mode !== 'server'){
      e.preventDefault();
      const ok = await copyText(a.dataset.prompt);
      showToast(ok ? '문구를 복사했습니다 — 피클 채팅창에 붙여넣으세요' : '피클 앱 안에서 열어 주세요');
    }
    sheet.classList.remove('open');
  });

  // 저장 상태 줄을 누르면 서버에서 다시 불러온다(피클이 방금 넣은 내용 확인용).
  const st = document.getElementById('storage-status');
  if(st){
    st.addEventListener('click', async ()=>{
      if(SYNC.mode !== 'server') return;
      const ok = await refreshFromServer(true);
      showToast(ok ? '최신 내용을 불러왔습니다' : '불러오기 실패');
    });
  }
})();
// ==================== /피클 미니앱 연동 ====================
"""


def build() -> None:
    html = SRC.read_text(encoding="utf-8")

    # 1. 외부 글꼴
    html = re.sub(r'\s*<link rel="preconnect" href="https://fonts\.(googleapis|gstatic)\.com"[^>]*>', "", html)
    html = re.sub(r'\s*<link href="https://fonts\.googleapis\.com/css2[^"]*" rel="stylesheet">', "", html)
    if "fonts.googleapis.com" in html or "fonts.gstatic.com" in html:
        raise SystemExit("[build] 외부 글꼴 링크가 남아 있습니다.")

    html = replace_once(html, "<title>Cellar Journal v3.1 — 허동민의 시음 기록</title>",
                        "<title>Cellar Journal — 허동민의 시음 기록</title>", "title")

    # 2. 저장 함수 교체 (loadUserData ~ saveUserData)
    html = cut_between(html, "async function loadUserData(){", "function getAllItems()",
                       STORAGE_JS + "\n", "저장 함수", keep_end=True)

    # 저장 상태 표시
    html = replace_once(
        html,
        "function renderStorageStatus(){\n  const status = getStorageStatus();\n  const el = document.getElementById('storage-status');\n",
        "function renderStorageStatus(){\n  const status = getStorageStatus();\n  const el = document.getElementById('storage-status');\n"
        "  if(SYNC.mode === 'server'){ el.classList.add('pk-click'); el.innerHTML = '<span class=\"ok\">●</span> 저장됨 — 피클 미니앱 · 눌러서 새로고침'; return; }\n",
        "저장 상태 표시",
    )

    # 사진 없는 항목 자리 표시
    html = replace_once(html, '<div class="card-photo"><img src="${w.photo}"', '<div class="card-photo"><img src="${w.photo||NO_PHOTO}"', "카드 사진")
    html = replace_once(html, '<div class="modal-hero"><img src="${w.photo}"', '<div class="modal-hero"><img src="${w.photo||NO_PHOTO}"', "상세 사진")

    # 3. confirm() → uiConfirm()
    html = replace_once(html, "if(!confirm('이 항목을 삭제하시겠습니까? (시음 노트도 함께 삭제됩니다)')) return;",
                        "if(!(await uiConfirm('이 항목을 삭제하시겠습니까? (시음 노트도 함께 삭제됩니다)'))) return;",
                        "삭제 확인")
    html = replace_once(html, "document.getElementById('import-file').onchange = (e)=>{",
                        "document.getElementById('import-file').onchange = async (e)=>{", "가져오기 핸들러")
    html = replace_once(html, "if(confirm('백업 파일을 불러오시겠습니까? 같은 ID의 노트는 덮어쓰여집니다.')){",
                        "const file = e.target.files[0];\n    if(await uiConfirm('백업 파일을 불러오시겠습니까? 같은 ID의 노트는 덮어쓰여집니다.')){",
                        "가져오기 확인")
    html = replace_once(html, "      importData(e.target.files[0]);\n", "      importData(file);\n", "가져오기 파일")
    html = replace_once(html, "if(!confirm(`'${existingItem.name}'은(는) 이미 등록되어 있습니다. 그래도 추가하시겠습니까?`)){",
                        "if(!(await uiConfirm(`'${existingItem.name}'은(는) 이미 등록되어 있습니다. 그래도 추가하시겠습니까?`))){",
                        "중복 확인")

    # 4. AI 모듈 → 피클 연동
    html = cut_between(html, "// ==================== v4.0 AI MODULE", "// ==================== /v4.0 AI MODULE ====================",
                       PICKLE_JS, "AI 모듈")
    for leftover in (r"api\.anthropic\.com", r"(?<![A-Za-z])confirm\(", r"(?<![A-Za-z])prompt\('"):
        if re.search(leftover, html):
            raise SystemExit(f"[build] '{leftover}'가 남아 있습니다.")

    # 문구
    html = replace_once(html, "데이터는 본 기기 브라우저에 저장됩니다. 기기 변경 전 반드시 백업을 다운로드하세요.",
                        "피클 미니앱으로 열면 피클에, 일반 브라우저로 열면 그 기기 브라우저에 저장됩니다. 옮기기 전에는 백업을 받아 두세요.",
                        "백업 안내")
    html = replace_once(html, "데이터 저장은 본 기기에만 보관됩니다. · v4.1 AI", "Cellar Journal · 피클 미니앱판", "바닥글")

    OUT_HTML.write_text(html, encoding="utf-8")

    # seed_index.json — 앱에 박혀 있는 기본 8병의 정보(사진 제외). 백엔드가 중복 확인·노트 대상 확인에 쓴다.
    m = re.search(r"const SEED_WHISKIES = (\[.*?\]);\n", html, re.S)
    if not m:
        raise SystemExit("[build] SEED_WHISKIES를 찾지 못했습니다.")
    seeds = json.loads(m.group(1))
    for s in seeds:
        s.pop("photo", None)
    OUT_SEEDS.write_text(json.dumps(seeds, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"[build] index.html {len(html):,}자, 기본 항목 {len(seeds)}개")


if __name__ == "__main__":
    build()
