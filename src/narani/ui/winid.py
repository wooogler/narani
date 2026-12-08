"""창 id — 띄운 창마다 따로 갖는 탭 목록(§ui/tabstore.py)을 찾는 열쇠.

본 창(앱을 켜면 뜨는 첫 창)은 id가 없다(None). 띄운 창(논문 ⧉·탭 오른쪽 클릭 '새 창으로 열기'·홈
'새 창', 브라우저 모드의 새 탭)은 주소에 `win=new`를 달고 뜨고, 셸이 그 자리에서 새 id를 지어 준다 —
그래서 같은 링크를 두 번 눌러도 두 창이 각자 목록을 갖는다.

**id는 주소에 산다.** 탭 사이를 오가는 것은 한 문서 안의 갈아 끼우기라(§ui/spa.py) 서버 쪽
클라이언트에 붙여 둔 id가 그대로 남지만, 문서를 통째로 다시 불러오면(잠자기 뒤 다시 연결·화면 언어
바꾸기·⌘R) 클라이언트가 새로 생긴다. 이때 서버가 창을 알아볼 길은 요청 주소뿐이다 —
`app.storage.tab`·sessionStorage는 첫 화면을 다 지은 뒤(소켓 연결 때)에야 닿아, 그 사이 뷰어가
본 창 목록에 탭을 열어 버린다. 그래서 띄운 창의 문서 머리에 작은 스크립트를 얹어, NiceGUI가 화면을
옮길 때 부르는 `history.pushState`/`replaceState`가 언제나 `win=<id>`를 주소에 다시 달게 한다.

알려진 한계: 브라우저의 '탭 복제'는 주소를 그대로 베끼므로 두 탭이 한 목록을 같이 쓴다.
"""

from __future__ import annotations

import json
import re
import uuid

PARAM = "win"
NEW = "new"
_ATTR = "_md4_win"
_ID = re.compile(r"[0-9a-f]{8,32}")


def new_window_url(path: str) -> str:
    """새 창으로 띄울 주소 — 받은 셸이 새 창 id를 짓는다."""
    return f"{path}{'&' if '?' in path else '?'}{PARAM}={NEW}"


def resolve(raw: str | None) -> str | None:
    """요청 주소의 win 값 → 이 창의 id. 없으면 본 창(None), 'new'·알아볼 수 없는 값이면 새 id.

    알아볼 수 없는 값도 본 창으로 돌리지 않는다 — 띄운 창이 본 창 목록을 고치게 되면 안 된다.
    """
    if not raw:
        return None
    if raw != NEW and _ID.fullmatch(raw):
        return raw
    return uuid.uuid4().hex[:12]


def head_html(wid: str | None) -> str:
    """띄운 창의 문서 머리에 얹을 스크립트 — 주소에 win=<id>를 붙여 두고, 화면을 옮겨도 떨어지지 않게."""
    if wid is None:
        return ""
    return """
<script>
(function(){
  var W = %s, P = %s;
  window.__md4Win = W;
  function keep(u){
    if (u === undefined || u === null) return u;
    var x; try { x = new URL(String(u), location.href); } catch (e) { return u; }
    if (x.origin !== location.origin) return u;
    x.searchParams.set(P, W);
    return x.pathname + x.search + x.hash;
  }
  ['pushState', 'replaceState'].forEach(function(m){
    var orig = history[m];
    history[m] = function(s, t, u){
      var v = keep(u);
      // NiceGUI는 '이미 그 주소면 쌓지 않는다'를 win 없는 주소로 견주므로 늘 달라 보인다 — 여기서 대신 거른다
      if (m === 'pushState' && v === location.pathname + location.search + location.hash) return;
      return orig.call(history, s, t, v);
    };
  });
  history.replaceState(history.state, '', location.href);   // win=new → 지은 id
})();
</script>
""" % (json.dumps(wid), json.dumps(PARAM))


def attach(client, wid: str | None) -> None:  # noqa: ANN001 — nicegui Client
    """셸이 부른다 — 이 클라이언트(한 문서)가 어느 창인지 적어 둔다. 화면을 갈아 끼워도 남는다."""
    setattr(client, _ATTR, wid)


def current() -> str | None:
    """지금 화면을 짓는 창의 id — 본 창이면 None."""
    from nicegui import context

    return getattr(context.client, _ATTR, None)
