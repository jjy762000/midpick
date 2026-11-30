"""네이버 지역 검색 API로 '실제로 존재하는 장소' 후보를 모으는 모듈 (Flask 의존 없음).

원칙: 장소 이름은 AI가 지어내지 않는다. 서버가 네이버에서 가져온 후보 목록 안에서만 AI가 고른다.
네이버 지역 검색은 한 번에 최대 5건만 주므로, 질문을 여러 개 만들어 합친다.
"""
import os
import re
import json
import math
import time
import html
import urllib.parse
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor

import verify


class PlacesError(RuntimeError):
    """장소 검색 단계 실패 (네이버 오류, 후보 부족 등)"""


NAVER_URL = "https://openapi.naver.com/v1/search/local.json"
_cache = {}            # (검색어) -> (저장 시각, 결과)  같은 검색어를 반복 호출하지 않기 위한 메모리 캐시
CACHE_TTL = 6 * 3600


def has_keys():
    return bool(os.environ.get("NAVER_CLIENT_ID") and os.environ.get("NAVER_CLIENT_SECRET"))


def _strip(s):
    return html.unescape(re.sub(r"<[^>]+>", "", str(s or ""))).strip()


def _coord(v):
    """네이버 mapx/mapy(경도·위도 x 10,000,000 정수 문자열)를 도(degree)로. 형식이 다르면 None."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if abs(f) > 1e6:
        f = f / 1e7
    return f


def search_local(query, display=5, timeout=8):
    """네이버 지역 검색 1회. 리뷰 많은 순(comment)으로 최대 5건."""
    now = time.time()
    hit = _cache.get(query)
    if hit and now - hit[0] < CACHE_TTL:
        return hit[1]
    params = urllib.parse.urlencode({"query": query, "display": display, "start": 1, "sort": "comment"})
    req = urllib.request.Request(f"{NAVER_URL}?{params}", headers={
        "X-Naver-Client-Id": os.environ.get("NAVER_CLIENT_ID", ""),
        "X-Naver-Client-Secret": os.environ.get("NAVER_CLIENT_SECRET", ""),
    })
    with urllib.request.urlopen(req, timeout=timeout) as res:
        raw = json.loads(res.read().decode("utf-8"))
    items = []
    for it in raw.get("items", []):
        name = _strip(it.get("title"))
        if not name:
            continue
        items.append({
            "name": name,
            "category": _strip(it.get("category")),
            "address": _strip(it.get("roadAddress")) or _strip(it.get("address")),
            "link": _strip(it.get("link")),
            "lon": _coord(it.get("mapx")),
            "lat": _coord(it.get("mapy")),
        })
    _cache[query] = (now, items)
    return items


def station_name(hub):
    """'총신대입구(이수)역' -> '총신대입구역'  (괄호 제거, '역' 한 번만)"""
    n = re.sub(r"\(.*?\)", "", str(hub or "")).strip()
    n = n[:-1] if n.endswith("역") and len(n) > 2 else n
    return f"{n}역"


def build_queries(hub, ctx):
    """(검색어, 풀 이름) 목록. 풀: 식사 / 카페 / 놀거리"""
    st = station_name(hub)
    q = []
    cuisines = ctx.get("cuisines") or []
    if cuisines:
        for c in cuisines[:3]:
            q.append((f"{st} {c} 맛집", "식사"))
    else:
        q.append((f"{st} 맛집", "식사"))
    q.append((f"{st} 식당", "식사"))

    moods = ctx.get("moods") or []
    q.append((f"{st} 카페", "카페"))
    if moods:
        q.append((f"{st} {moods[0]} 카페", "카페"))
    if ctx.get("purpose") == "스터디·작업":
        q.append((f"{st} 스터디카페", "카페"))

    setting = ctx.get("setting") or ""
    if setting == "야외 포함":
        q += [(f"{st} 공원", "놀거리"), (f"{st} 산책", "놀거리")]
    elif setting == "실내 위주":
        q += [(f"{st} 보드게임카페", "놀거리"), (f"{st} 전시", "놀거리"), (f"{st} 방탈출", "놀거리")]
    else:
        q += [(f"{st} 놀거리", "놀거리"), (f"{st} 보드게임카페", "놀거리")]
    return q


def _is_avoided(c, avoid_terms):
    """못 먹는 음식 키워드가 이름·분류에 있으면 후보에서 미리 뺀다 (휴리스틱)."""
    text = f"{c['name']} {c['category']}"
    for term in avoid_terms:
        for kw in verify.FOOD_KEYWORDS.get(term, [term]):
            if kw and kw in text:
                return True
    return False


def collect_candidates(hub, ctx, avoid_terms=()):
    """허브역 주변 후보를 모아 [{id,name,category,address,link,lon,lat,pool}] 로 돌려준다."""
    queries = build_queries(hub, ctx)

    def run(item):
        qs, pool = item
        try:
            return pool, search_local(qs)
        except Exception as e:  # 한 검색이 실패해도 나머지는 계속
            print(f"[NAVER] '{qs}' 실패: {e}", flush=True)
            return pool, None

    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(run, queries))

    if all(r is None for _, r in results):
        raise PlacesError("네이버 장소 검색에 모두 실패했습니다.")

    seen, out = set(), []
    for pool, items in results:
        for it in items or []:
            key = (it["name"], it["address"])
            if key in seen:
                continue
            seen.add(key)
            if pool != "놀거리" and _is_avoided(it, avoid_terms):
                continue
            out.append({**it, "pool": pool})
    for i, c in enumerate(out, 1):
        c["id"] = f"p{i}"
    return out


def naver_map_url(place):
    q = f"{place['name']} {place.get('address', '')}".strip()
    return "https://map.naver.com/p/search/" + urllib.parse.quote(q)


def walk_minutes(a, b):
    """두 장소 사이 도보 시간(분)의 대략값. 직선거리 x 1.3 을 분당 67m로 나눔.
    좌표가 없거나 서울 범위 밖이면 None (잘못된 좌표로 틀린 판정을 하지 않기 위해)."""
    def ok(p):
        lon, lat = p.get("lon"), p.get("lat")
        return lon is not None and lat is not None and 126.7 <= lon <= 127.3 and 37.4 <= lat <= 37.75
    if not (ok(a) and ok(b)):
        return None
    r = 6371000.0
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dp = p2 - p1
    dl = math.radians(b["lon"] - a["lon"])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    meters = 2 * r * math.asin(math.sqrt(h)) * 1.3
    return int(round(meters / 67))