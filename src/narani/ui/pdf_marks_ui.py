"""뷰어의 '표시' 알약 — PDF 색 표시(수정본의 파란 글자·형광펜)와 **내 하이라이트**를 함께 세고 옮겨 다닌다.

본문에 색 표시(§narani.pdfmarks)나 하이라이트(`mark.md-anno`, §ui/annotations)가 있으면 도구 막대에
알약 하나가 뜬다: `●●■ 12  ‹ ›` — 동그라미는 PDF 색, 네모는 하이라이트 색.
  - 알약을 누르면 두 구역('PDF 색 표시' · '내 하이라이트')의 색별 개수와 거르기(체크), PDF 표시 숨기기/보이기.
    하이라이트는 거르기가 이동·눈금에만 듣는다(본문에서 지우지 않는다).
  - ‹ › (또는 알약에 초점이 있을 때 ↑↓, 어디서나 Alt+↑/↓)로 두 가지를 문서 순서로 섞어 앞뒤로 옮긴다
    — 읽던 자리(§jump_back)를 쌓는다.
  - 본문 스크롤 상자 오른쪽에 자리를 눈금으로 — PDF 색은 가는 막대, 하이라이트는 테두리 있는 점. 눌러서 그리로.
  - 숨기기와 거른 색은 **논문마다** 기억한다(`pdf_marks.json`, 논문 폴더 — 하이라이트 거르기는 `hl_off`).
    다시 그리지 않고 클래스만 바꾼다.
  - 하이라이트를 더하거나 지우면 주석 스크립트가 다시 칠한 뒤(`applyAll`) 알약을 다시 센다.

개수는 **논리 표시** 단위다: 같은 색의 span이 공백·구두점만 사이에 두고 이어지면 하나로 센다(강조 경계에서
둘로 나뉜 span, 링크 사이로 끊긴 span). 첫 표시 칸(원문, 원문을 끄면 번역)만 센다 — 번역 칸·숨은 짝 칸
(.sbs-ghost)·아래 뷰어 복제(.sbs-clone)는 빼서 같은 표시를 두 번 세지 않는다. 하이라이트는 id로 묶는다
(겹쳐 칠하면 한 하이라이트가 `mark` 여러 조각이 된다). 원문·번역 짝 하이라이트는 첫 칸 것만, 번역 칸에만 있는
하이라이트는 번역 칸 것으로 센다.

툴팁은 달지 않는다(조용하게) — 그림 단추에는 aria-label만.
"""

from __future__ import annotations

import json

from narani.workdir import WorkDir

API = "__md4Pdfc"
STATE_FILE = "pdf_marks.json"


DEFAULT_STATE = {"hidden": False, "off": [], "hl_off": []}


def _clean(raw: object) -> dict:
    """{hidden, off: [PDF 색…], hl_off: [하이라이트 색…]} — 모르는 값은 버린다.

    PDF 색과 하이라이트 색은 이름이 겹친다(yellow·green·blue·purple) — 그래서 따로 적는다.
    `hl_off`가 없는 옛 파일은 그대로 읽힌다(거른 하이라이트 색 없음)."""
    from narani.pdfmarks import HUES
    from narani.ui.annotations import COLORS

    s = raw if isinstance(raw, dict) else {}

    def pick(key: str, allowed: tuple) -> list:
        v = s.get(key)
        return sorted({h for h in v if h in allowed}) if isinstance(v, list) else []

    return {"hidden": bool(s.get("hidden")), "off": pick("off", HUES), "hl_off": pick("hl_off", COLORS)}


def load_state(wd: WorkDir) -> dict:
    """논문 폴더의 `pdf_marks.json` — 없거나 깨졌으면 기본값(보임, 거른 색 없음)."""
    try:
        raw = json.loads((wd.root / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return dict(DEFAULT_STATE, off=[], hl_off=[])
    return _clean(raw)


def save_state(wd: WorkDir, state: object) -> dict:
    """클라이언트가 보낸 상태를 정리해 적는다. 기본값이면 파일을 지운다(폴더에 군것을 남기지 않게)."""
    clean = _clean(state)
    path = wd.root / STATE_FILE
    if not clean["hidden"] and not clean["off"] and not clean["hl_off"]:
        path.unlink(missing_ok=True)
    else:
        path.write_text(json.dumps(clean, ensure_ascii=False) + "\n", encoding="utf-8")
    return clean


def pill_html() -> str:
    """도구 막대 자리 — JS가 개수를 채운다(표시가 없으면 숨는다). 읽기 모드 본문이면 늘 그려 둔다:
    하이라이트는 서버를 거치지 않고(fetch) 더해지므로, 첫 하이라이트가 생길 때 알약이 나타날 자리가 있어야 한다."""
    return '<span id="md4-pdfc-pill" class="md4-pdfc" hidden></span>'


def init_js(paper_key: str | None, state: dict | None = None) -> str:
    """논문 화면이 바뀔 때 — 그 논문의 숨기기·거르기 상태로."""
    return (f"window.{API}&&window.{API}.setPaper({json.dumps(paper_key)},"
            f"{json.dumps(state or DEFAULT_STATE)});")


def refresh_js(delay_ms: int = 0) -> str:
    """본문(그리드)이나 도구 막대를 다시 그린 뒤 — 표시를 다시 세고 알약·눈금을 맞춘다.
    (하이라이트를 다시 칠할 때는 주석 스크립트가 `refresh()`를 바로 부른다.)"""
    return f"setTimeout(function(){{window.{API}&&window.{API}.refresh();}},{int(delay_ms)});"


CSS = """
.md4-pdfc { display: inline-flex; align-items: center; gap: 0; border: 1px solid rgba(0,0,0,.14);
  border-radius: 999px; font-size: 12.5px; line-height: 1; height: 28px; overflow: hidden; background: transparent; }
.md4-pdfc[hidden] { display: none; }
.md4-pdfc button { border: 0; background: none; color: inherit; font: inherit; cursor: pointer; height: 100%;
  display: inline-flex; align-items: center; gap: 6px; padding: 0 9px; }
.md4-pdfc button:hover { background: rgba(0,0,0,.06); }
.md4-pdfc button:focus-visible { outline: 2px solid #2383e2; outline-offset: -2px; }
.md4-pdfc .pc-dots { display: inline-flex; gap: 2px; align-items: center; }
.md4-pdfc .pc-dots + .pc-dots { margin-left: 2px; }
.md4-pdfc .pc-dot, #md4-pdfc-menu .pc-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex: none; }
/* 하이라이트 색 — 동그라미(PDF 색)와 구별되게 모서리 둥근 네모 + 옅은 테두리(옅은 형광 색이 바탕에 묻히지 않게) */
.md4-pdfc .pc-sq, #md4-pdfc-menu .pc-sq { width: 8px; height: 8px; border-radius: 2px; display: inline-block; flex: none;
  box-shadow: inset 0 0 0 1px rgba(0,0,0,.22); }
.md4-pdfc .pc-n { font-variant-numeric: tabular-nums; color: #6b6862; }
.md4-pdfc .pc-nav { padding: 0 6px; font-size: 14px; border-left: 1px solid rgba(0,0,0,.1); color: #57534e; }
.md4-pdfc.off .pc-pdf { opacity: .35; }
.md4-pdfc.none .pc-dots { opacity: .3; }
#md4-pdfc-menu { position: fixed; z-index: 9100; display: none; min-width: 220px; padding: 6px;
  border-radius: 10px; background: #fff; color: #222; border: 1px solid rgba(0,0,0,.12);
  box-shadow: 0 8px 24px rgba(0,0,0,.18); font-size: 13px; }
#md4-pdfc-menu.open { display: block; }
#md4-pdfc-menu .pm-h { padding: 6px 8px 3px; font-size: 11.5px; font-weight: 600; color: #8a8780; letter-spacing: .02em; }
#md4-pdfc-menu label { display: flex; align-items: center; gap: 8px; padding: 5px 8px; border-radius: 6px; cursor: pointer; }
#md4-pdfc-menu label:hover { background: rgba(0,0,0,.05); }
#md4-pdfc-menu .pc-dot, #md4-pdfc-menu .pc-sq { width: 9px; height: 9px; }
#md4-pdfc-menu .pm-n { margin-left: auto; color: #6b6862; font-variant-numeric: tabular-nums; }
#md4-pdfc-menu .pm-k { color: #8a8780; font-size: 12px; }
#md4-pdfc-menu hr { border: 0; border-top: 1px solid rgba(0,0,0,.08); margin: 4px 2px; }
#md4-pdfc-menu .pm-toggle { width: 100%; text-align: left; border: 0; background: none; font: inherit; color: inherit;
  padding: 6px 8px; border-radius: 6px; cursor: pointer; }
#md4-pdfc-menu .pm-toggle:hover { background: rgba(0,0,0,.05); }
/* 스크롤 막대 옆 눈금 — 본문 스크롤 상자 오른쪽 끝에 겹쳐 둔다. PDF 색은 막대, 하이라이트는 점 */
#md4-pdfc-ticks { position: fixed; z-index: 30; width: 7px; pointer-events: none; display: none; }
#md4-pdfc-ticks.on { display: block; }
#md4-pdfc-ticks i { position: absolute; left: 0; width: 7px; height: 3px; border-radius: 2px; opacity: .75;
  pointer-events: auto; cursor: pointer; }
#md4-pdfc-ticks i:hover { opacity: 1; height: 5px; }
#md4-pdfc-ticks i.t-hl { left: 1px; width: 5px; height: 5px; border-radius: 50%; opacity: 1;
  box-shadow: 0 0 0 1px rgba(0,0,0,.32); }
#md4-pdfc-ticks i.t-hl:hover { width: 7px; height: 7px; left: 0; }
mark.md-anno.pdfc-cur { outline: 2px solid rgba(35,131,226,.55); outline-offset: 1px; border-radius: 2px; }
@media (prefers-color-scheme: dark) {
  .md4-pdfc { border-color: rgba(255,255,255,.18); }
  .md4-pdfc button:hover { background: rgba(255,255,255,.08); }
  .md4-pdfc .pc-n, .md4-pdfc .pc-nav { color: #b6b2ab; }
  .md4-pdfc .pc-nav { border-left-color: rgba(255,255,255,.12); }
  .md4-pdfc .pc-sq, #md4-pdfc-menu .pc-sq { box-shadow: none; }
  #md4-pdfc-ticks i.t-hl { box-shadow: 0 0 0 1px rgba(0,0,0,.6); }
  #md4-pdfc-menu { background: #2a2a2a; color: #eee; border-color: rgba(255,255,255,.14); }
  #md4-pdfc-menu label:hover, #md4-pdfc-menu .pm-toggle:hover { background: rgba(255,255,255,.08); }
  #md4-pdfc-menu .pm-n, #md4-pdfc-menu .pm-k, #md4-pdfc-menu .pm-h { color: #a9a69f; }
  #md4-pdfc-menu hr { border-top-color: rgba(255,255,255,.1); }
}
"""

HTML = '<div id="md4-pdfc-menu" role="menu"></div><div id="md4-pdfc-ticks" aria-hidden="true"></div>'


def _js() -> str:
    from narani import pdfmarks
    from narani.ui.annotations import COLORS

    swatch = {h: [pdfmarks.swatch(h), pdfmarks.swatch(h, dark=True)] for h in pdfmarks.HUES}
    return r"""
(function(){
  if (window.__md4Pdfc) return;
  var SW = %s, HUES = %s, HL = %s;
  // 하이라이트 칠 색은 주석 스크립트(§app._ANNO_HTML)가 window.__mdAnnoSwatch로 내놓는다
  var HLSW = {yellow:'#ffe08a', green:'#b5e7b8', blue:'#a9d8f5', pink:'#f9bcd4', purple:'#d8c6f5'};
  var md4T = window.md4T || function(s){ return s; };
  function hueName(h){
    return {blue: md4T('파랑'), red: md4T('빨강'), green: md4T('녹색'), yellow: md4T('노랑'), purple: md4T('보라'),
            orange: md4T('주황'), gray: md4T('회색'), pink: md4T('분홍')}[h] || h;
  }
  function kindName(k){ return {text: md4T('글자색'), hl: md4T('형광펜'), bg: md4T('배경')}[k] || k; }
  // groups: 문서 순서로 섞인 표시 — {t:'pdf', hue, kind, els} | {t:'hl', id, hue, els}
  var paper = null, st = {hidden: false, off: [], hl_off: []}, groups = [], cur = -1, ro = null, box = null;
  // anchored: 지난 이동의 착지에서 손대지 않았다 — 다음 ‹ ›는 화면 위치가 아니라 지금 번호에서 센다
  // (긴 smooth 스크롤이 끝나기 전에 또 눌러도 엉뚱한 곳으로 가지 않게)
  var anchored = false;
  var dark = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  function sw(h){ return (SW[h] || SW.gray)[dark && dark.matches ? 1 : 0]; }
  function hsw(c){ var m = window.__mdAnnoSwatch || HLSW; return m[c] || m.yellow; }
  function color(g){ return g.t === 'hl' ? hsw(g.hue) : sw(g.hue); }
  function menu(){ return document.getElementById('md4-pdfc-menu'); }
  function ticks(){ return document.getElementById('md4-pdfc-ticks'); }
  function pill(){ return document.getElementById('md4-pdfc-pill'); }
  function hueOf(el){ var m = /\bpdfc-([a-z]+)\b/.exec(el.className || ''); return m ? m[1] : 'gray'; }
  function applyClasses(){   // PDF 색만 — 하이라이트 거르기는 이동·눈금에만 듣는다
    var b = document.body;
    b.classList.toggle('pdfc-off', !!st.hidden);
    HUES.forEach(function(h){ b.classList.toggle('pdfc-hide-' + h, st.off.indexOf(h) >= 0); });
  }
  function save(){ if (typeof emitEvent === 'function') emitEvent('md4-pdfc-state', {token: paper, state: st}); }
  // 셀 수 있는 칸: 첫 표시 칸(원문, 원문이 꺼져 있으면 번역). 숨은 짝 칸·아래 뷰어 복제는 뺀다
  function scroller(){
    var all = document.querySelectorAll('.sbs-grid:not(.sbs-clone), .vpane');
    for (var i = 0; i < all.length; i++){ var r = all[i].getBoundingClientRect(); if (r.width > 40 && r.height > 40) return all[i]; }
    return null;
  }
  function blockOf(n){ return n.closest ? n.closest('p,li,td,th,blockquote,h1,h2,h3,h4,h5,h6,dd,dt') : null; }
  function itemColor(id, el){
    var L = window.__mdAnno;
    if (Array.isArray(L)) for (var i = 0; i < L.length; i++) if (L[i] && L[i].id === id && L[i].color) return L[i].color;
    return el.getAttribute('data-c') || 'yellow';
  }
  function collectHl(side){
    // 하이라이트 — id로 묶는다(겹치면 한 하이라이트가 mark 여러 조각; data-ids에 덮인 id가 다 적혀 있다).
    // 원문·번역 짝은 첫 칸 것만. 다른 칸에만 있는 하이라이트(번역 칸에서 만든 것)는 그 칸 것으로 센다.
    var other = side === 'en' ? 'ko' : 'en', by = {}, out = [];
    [side, other].forEach(function(sd, pass){
      var ms = box.querySelectorAll('.sbs-cell[data-side=' + sd + ']:not(.sbs-ghost) mark.md-anno'
        + (pass ? '' : ', .vpane-in mark.md-anno'));
      var fresh = {};
      for (var i = 0; i < ms.length; i++){
        var ids = (ms[i].getAttribute('data-ids') || '').split(' ');
        for (var j = 0; j < ids.length; j++){
          var id = ids[j]; if (!id || (by[id] && !fresh[id])) continue;
          if (!by[id]){ by[id] = {t: 'hl', id: id, hue: itemColor(id, ms[i]), els: []}; fresh[id] = 1; out.push(by[id]); }
          by[id].els.push(ms[i]);
        }
      }
    });
    return out;
  }
  function collect(){
    box = scroller();
    groups = [];
    if (!box) return;
    var side = box.querySelector('.sbs-cell[data-side=en]:not(.sbs-ghost)') ? 'en' : 'ko';
    var els = box.querySelectorAll('.sbs-cell[data-side=' + side + ']:not(.sbs-ghost) .pdfc, .vpane-in .pdfc');
    var prev = null, g = null;
    for (var i = 0; i < els.length; i++){
      var el = els[i], h = hueOf(el), k = el.getAttribute('data-k');
      var join = false;
      if (g && prev && g.hue === h && g.kind === k && blockOf(prev) === blockOf(el)){
        var r = document.createRange();
        try { r.setStartAfter(prev); r.setEndBefore(el); join = /^[\s.,;:!?()\[\]'"“”‘’\-–—*]*$/.test(r.toString()); } catch(e) {}
      }
      if (join) g.els.push(el);
      else { g = {t: 'pdf', hue: h, kind: k, els: [el]}; groups.push(g); }
      prev = el;
    }
    groups = groups.concat(collectHl(side));
    groups.sort(function(a, b){
      if (a.els[0] === b.els[0]) return 0;
      return a.els[0].compareDocumentPosition(b.els[0]) & 4 ? -1 : 1;   // 4 = FOLLOWING
    });
  }
  function shown(g){
    return g.t === 'hl' ? st.hl_off.indexOf(g.hue) < 0 : (!st.hidden && st.off.indexOf(g.hue) < 0);
  }
  function visible(){ return groups.filter(shown); }
  function keyOf(g){ return g ? (g.t === 'hl' ? 'h:' + g.id : g.els[0]) : null; }
  function counts(t){
    var c = {};
    groups.forEach(function(g){
      if (g.t !== t) return;
      var key = t === 'hl' ? g.hue : g.hue + '/' + g.kind; c[key] = (c[key] || 0) + 1;
    });
    return c;
  }
  function huesOf(t){
    var out = [];
    groups.forEach(function(g){ if (g.t === t && out.indexOf(g.hue) < 0) out.push(g.hue); });
    return t === 'hl' ? HL.filter(function(c){ return out.indexOf(c) >= 0; }) : out;
  }
  function drawPill(){
    var p = pill(); if (!p) return;
    if (!groups.length){ p.hidden = true; return; }
    p.hidden = false;
    var ph = huesOf('pdf'), hh = huesOf('hl');
    var n = visible().length, pos = cur >= 0 && cur < n ? (cur + 1) + '/' : '';
    p.classList.toggle('off', !!st.hidden);
    p.classList.toggle('none', n === 0);   // 다 걸렀다 — 0, 점을 흐리게
    p.innerHTML = '<button type="button" class="pc-lbl" aria-haspopup="menu" aria-label="' + md4T('색 표시 목록') + '">'
      + (ph.length ? '<span class="pc-dots pc-pdf">' + ph.map(function(h){
          return '<i class="pc-dot" style="background:' + sw(h) + '"></i>'; }).join('') + '</span>' : '')
      + (hh.length ? '<span class="pc-dots pc-hl">' + hh.map(function(c){
          return '<i class="pc-sq" style="background:' + hsw(c) + '"></i>'; }).join('') + '</span>' : '')
      + '<span class="pc-n">' + pos + n + '</span></button>'
      + '<button type="button" class="pc-nav pc-prev" aria-label="' + md4T('이전 색 표시') + '">&#8249;</button>'
      + '<button type="button" class="pc-nav pc-next" aria-label="' + md4T('다음 색 표시') + '">&#8250;</button>';
  }
  function drawTicks(){
    var tk = ticks(); if (!tk) return;
    var vs = visible();
    if (!box || !vs.length || !box.isConnected){ tk.classList.remove('on'); return; }
    var r = box.getBoundingClientRect(), H = box.scrollHeight || 1, base = r.top - box.scrollTop;
    tk.style.left = (r.right - 9) + 'px'; tk.style.top = r.top + 'px'; tk.style.height = r.height + 'px';
    var html = '';
    vs.forEach(function(g, i){
      var hl = g.t === 'hl', y = g.els[0].getBoundingClientRect().top - base;
      html += '<i data-i="' + i + '"' + (hl ? ' class="t-hl"' : '') + ' style="top:'
        + Math.max(0, Math.min(r.height - (hl ? 5 : 3), y / H * r.height)).toFixed(1)
        + 'px;background:' + color(g) + '"></i>';
    });
    tk.innerHTML = html;
    tk.classList.add('on');
  }
  function refresh(){
    // 다시 세도 지금 가리키던 표시(하이라이트는 id, PDF는 같은 span)가 남아 있으면 그 번호를 이어 간다
    var was = keyOf(visible()[cur]), keep = anchored;
    collect();
    cur = -1; anchored = false;
    if (was){
      var vs = visible();
      for (var i = 0; i < vs.length; i++) if (keyOf(vs[i]) === was){ cur = i; anchored = keep; break; }
    }
    drawPill(); drawTicks();
    if (box && window.ResizeObserver){
      if (ro) ro.disconnect();
      ro = new ResizeObserver(function(){ drawTicks(); });
      ro.observe(box);
    }
  }
  function stale(){
    if (!groups.length || box !== scroller()) return true;
    for (var i = 0; i < groups.length; i++) if (!groups[i].els[0].isConnected) return true;
    return false;
  }
  var flashT = 0;
  function flash(g){
    // 지난 깜빡임의 끄기 예약은 물린다 — 겹친 하이라이트는 mark 조각을 나눠 가져, 남은 예약이 새 표시를 끈다
    clearTimeout(flashT);
    document.querySelectorAll('.pdfc-cur').forEach(function(e){ e.classList.remove('pdfc-cur'); });
    g.els.forEach(function(e){ e.classList.add('pdfc-cur'); });
    flashT = setTimeout(function(){ g.els.forEach(function(e){ e.classList.remove('pdfc-cur'); }); }, 1600);
  }
  function goTo(i){
    var vs = visible(); if (!vs.length) return;
    cur = (i + vs.length) %% vs.length;
    anchored = true;
    var g = vs[cur], J = window.__mdJumpBack;
    if (J) J.go(g.els[0], 'center', 'smooth'); else g.els[0].scrollIntoView({block: 'center', behavior: 'smooth'});
    flash(g); drawPill();
  }
  function step(dir){
    if (stale()) refresh();
    if (!box) return;
    // 숨긴 PDF 표시만 있는 논문 — 예전처럼 ‹ ›가 다시 보이게 한다 (하이라이트가 있으면 그것들 사이로만 옮긴다)
    if (!visible().length && st.hidden && groups.some(function(g){ return g.t === 'pdf' && st.off.indexOf(g.hue) < 0; })){
      st.hidden = false; applyClasses(); save(); drawPill(); drawTicks();
    }
    var vs = visible(); if (!vs.length) return;
    if (anchored && cur >= 0 && cur < vs.length){ goTo(cur + dir); return; }
    var mid = box.getBoundingClientRect().top + box.clientHeight / 2, i;
    if (dir > 0){
      for (i = 0; i < vs.length; i++) if (vs[i].els[0].getBoundingClientRect().top > mid + 4) break;
      if (cur >= 0 && Math.abs(vs[cur].els[0].getBoundingClientRect().top - mid) < 40) i = cur + 1;
    } else {
      for (i = vs.length - 1; i >= 0; i--) if (vs[i].els[0].getBoundingClientRect().top < mid - 4) break;
      if (cur >= 0 && Math.abs(vs[cur].els[0].getBoundingClientRect().top - mid) < 40) i = cur - 1;
    }
    goTo(i);
  }
  function openMenu(){
    var m = menu(), p = pill(); if (!m || !p) return;
    var c = counts('pdf'), h = counts('hl'), html = '';
    var pk = Object.keys(c).sort(function(a, b){ return c[b] - c[a]; });
    if (pk.length){
      html += '<div class="pm-h">' + md4T('PDF 색 표시') + '</div>';
      pk.forEach(function(key){
        var hu = key.split('/')[0], k = key.split('/')[1];
        html += '<label role="menuitemcheckbox"><input type="checkbox" data-h="' + hu + '"' + (st.off.indexOf(hu) < 0 ? ' checked' : '')
          + '><i class="pc-dot" style="background:' + sw(hu) + '"></i>'
          + '<span>' + hueName(hu) + ' <span class="pm-k">· ' + kindName(k) + '</span></span>'
          + '<span class="pm-n">' + c[key] + '</span></label>';
      });
      html += '<button type="button" class="pm-toggle" role="menuitem">'
        + (st.hidden ? md4T('색 표시 보이기') : md4T('색 표시 숨기기')) + '</button>';
    }
    var hk = HL.filter(function(x){ return h[x]; });
    if (hk.length){
      if (pk.length) html += '<hr>';
      html += '<div class="pm-h">' + md4T('내 하이라이트') + '</div>';
      hk.forEach(function(x){
        html += '<label role="menuitemcheckbox"><input type="checkbox" data-hc="' + x + '"' + (st.hl_off.indexOf(x) < 0 ? ' checked' : '')
          + '><i class="pc-sq" style="background:' + hsw(x) + '"></i>'
          + '<span>' + hueName(x) + '</span><span class="pm-n">' + h[x] + '</span></label>';
      });
    }
    m.innerHTML = html;
    var r = p.getBoundingClientRect();
    m.style.left = Math.max(8, Math.min(r.left, innerWidth - 240)) + 'px'; m.style.top = (r.bottom + 6) + 'px';
    m.classList.add('open');
  }
  function closeMenu(){ var m = menu(); if (m) m.classList.remove('open'); }
  document.addEventListener('click', function(ev){
    var t = ev.target, m = menu();
    if (t.closest && t.closest('#md4-pdfc-pill')){
      if (t.closest('.pc-prev')) step(-1);
      else if (t.closest('.pc-next')) step(1);
      else if (m && m.classList.contains('open')) closeMenu();
      else { if (stale()) refresh(); openMenu(); }
      return;
    }
    if (t.closest && t.closest('#md4-pdfc-menu')){
      if (t.closest('.pm-toggle')){ st.hidden = !st.hidden; cur = -1; anchored = false; applyClasses(); save(); drawPill(); drawTicks(); closeMenu(); }
      return;
    }
    var tk = t.closest && t.closest('#md4-pdfc-ticks i');
    if (tk){ goTo(+tk.getAttribute('data-i')); return; }
    closeMenu();
  });
  document.addEventListener('change', function(ev){
    var el = ev.target;
    if (!(el && el.getAttribute && el.closest && el.closest('#md4-pdfc-menu'))) return;
    var h = el.getAttribute('data-h'), c = el.getAttribute('data-hc');
    if (h){ st.off = st.off.filter(function(x){ return x !== h; }); if (!el.checked) st.off.push(h); }
    else if (c){ st.hl_off = st.hl_off.filter(function(x){ return x !== c; }); if (!el.checked) st.hl_off.push(c); }
    else return;
    cur = -1; anchored = false; applyClasses(); save(); drawPill(); drawTicks();
  });
  function editable(t){ return t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || '')); }
  document.addEventListener('keydown', function(ev){
    if (!groups.length || editable(ev.target) || ev.metaKey || ev.ctrlKey) return;
    if (ev.key !== 'ArrowDown' && ev.key !== 'ArrowUp'){
      if (ev.key === 'Escape') closeMenu();
      if (/^(PageUp|PageDown|Home|End| )$/.test(ev.key)) anchored = false;
      return;
    }
    var onPill = ev.target && ev.target.closest && ev.target.closest('#md4-pdfc-pill');
    if (!onPill && !ev.altKey){ anchored = false; return; }   // 맨 ↑↓는 본문 스크롤 — 알약에 초점이 있을 때만 뺏는다
    ev.preventDefault(); closeMenu();
    step(ev.key === 'ArrowDown' ? 1 : -1);
  }, true);
  window.addEventListener('resize', function(){ drawTicks(); });
  // 사용자가 직접 움직이면 다음 이동은 다시 화면 위치에서 센다
  ['wheel', 'touchmove', 'mousedown'].forEach(function(ev){
    document.addEventListener(ev, function(e){
      if (!(e.target && e.target.closest && e.target.closest('#md4-pdfc-pill, #md4-pdfc-menu, #md4-pdfc-ticks'))) anchored = false;
    }, {passive: true, capture: true});
  });
  if (dark && dark.addEventListener) dark.addEventListener('change', function(){ drawPill(); drawTicks(); });
  window.__md4Pdfc = {
    setPaper: function(tok, s){
      paper = tok;
      st = {hidden: !!(s && s.hidden), off: (s && s.off) || [], hl_off: (s && s.hl_off) || []};
      groups = []; cur = -1; anchored = false; applyClasses(); closeMenu();
      var tk = ticks(); if (tk) tk.classList.remove('on');
    },
    refresh: refresh, next: function(){ step(1); }, prev: function(){ step(-1); },
    count: function(){ return visible().length; }, total: function(){ return groups.length; },
    state: function(){ return st; },
    list: function(){ return visible().map(function(g){ return g.t === 'hl' ? 'hl:' + g.id + ':' + g.hue : 'pdf:' + g.hue; }); }
  };
})();
""" % (json.dumps(swatch), json.dumps(list(pdfmarks.HUES)), json.dumps(list(COLORS)))


def install() -> None:
    """셸 페이지가 한 번 부른다 — 차림표·눈금 자리와 스크립트."""
    from narani.ui import spa

    spa.add_css(CSS)
    spa.add_body_html(HTML)
    spa.add_body_html(f"<script>{_js()}</script>")
