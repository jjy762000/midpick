"""AI 응답을 서버가 직접 검증하는 함수 모음 (Flask 의존 없음).

원칙: AI가 '지켰다'고 쓴 말을 믿지 않고, 서버가 확인할 수 있는 것은 직접 확인한다.
  ① 시간표: 시간 범위·겹침·출발 시각  (100% 서버 계산)
  ② 예산: 서버 합산                    (100% 서버 계산)
  ③ 못 먹는 음식: 장소명 키워드 검사    (휴리스틱)
  ④ 환승/노선: 검증된 환승역 표 대조     (표에 있는 역만 확정, 없으면 LLM 재확인 또는 '검증 불가')
"""
import re

# 확실한 것만 넣은 환승역·단일노선역 표 (역 이름에서 '역'과 괄호 제외). 표에 없는 역은 '검증 불가'로 처리한다.
STATION_LINES = {
    "총신대입구": {"4", "7"}, "건대입구": {"2", "7"}, "고속터미널": {"3", "7", "9"},
    "사당": {"2", "4"}, "교대": {"2", "3"}, "충무로": {"3", "4"}, "종로3가": {"1", "3", "5"},
    "을지로3가": {"2", "3"}, "을지로4가": {"2", "5"}, "동대문역사문화공원": {"2", "4", "5"},
    "왕십리": {"2", "5", "경의중앙", "수인분당"}, "서울": {"1", "4", "경의중앙", "공항철도"},
    "신도림": {"1", "2"}, "합정": {"2", "6"}, "홍대입구": {"2", "경의중앙", "공항철도"},
    "공덕": {"5", "6", "경의중앙", "공항철도"}, "강남": {"2", "신분당"}, "잠실": {"2", "8"},
    "대림": {"2", "7"}, "노원": {"4", "7"}, "태릉입구": {"6", "7"}, "온수": {"1", "7"},
    "가산디지털단지": {"1", "7"}, "도봉산": {"1", "7"}, "동작": {"4", "9"}, "신길": {"1", "5"},
    "영등포구청": {"2", "5"}, "종합운동장": {"2", "9"}, "석촌": {"8", "9"}, "삼각지": {"4", "6"},
    "약수": {"3", "6"}, "신당": {"2", "6"}, "동묘앞": {"1", "6"}, "선릉": {"2", "수인분당"},
    "신사": {"3", "신분당"}, "양재": {"3", "신분당"}, "수서": {"3", "수인분당"}, "오금": {"3", "5"},
    "천호": {"5", "8"}, "군자": {"5", "7"}, "옥수": {"3", "경의중앙"},
    # 단일 노선 출발역 예시 (출발지에 호선을 안 적어도 노선을 알 수 있게)
    "혜화": {"4"}, "숭실대입구": {"7"}, "한성대입구": {"4"}, "성신여대입구": {"4"}, "상도": {"7"}, "남성": {"7"},
}
ALIASES = {"이수": "총신대입구", "건대": "건대입구", "동대문역사문화공원": "동대문역사문화공원", "서울역": "서울"}

# 못 먹는 음식 → 장소명에 들어 있으면 의심할 키워드 (일부러 '게' 같은 짧은 글자는 제외: 게임 오탐)
FOOD_KEYWORDS = {
    "매운 음식": ["마라", "떡볶이", "불닭", "매운", "짬뽕", "닭갈비", "불고기", "낙지", "아구찜", "엽기"],
    "갑각류": ["새우", "꽃게", "대게", "게장", "랍스터", "가재", "크랩", "대하", "게살"],
    "견과류": ["땅콩", "호두", "아몬드", "피스타치오", "견과"],
    "유제품": ["치즈", "우유", "라떼", "크림", "요거트", "요구르트", "아이스크림", "밀크", "퐁듀"],
    "날것(회·육회)": ["횟집", "생선회", "육회", "초밥", "스시", "사시미", "회덮밥", "물회", "타르타르", "연어"],
    "돼지고기": ["삼겹", "돼지", "보쌈", "족발", "제육", "돈까스", "돈가스", "순대", "탕수육", "수육", "곱창"],
    "소고기": ["소고기", "한우", "스테이크", "갈비", "곰탕", "설렁탕", "육회", "불고기", "차돌", "샤브"],
    "밀가루": ["칼국수", "수제비", "라멘", "우동", "파스타", "피자", "빵", "베이커리", "만두", "국수", "돈까스", "돈가스"],
    "해산물 전체": ["해물", "해산물", "생선", "조개", "굴", "오징어", "낙지", "새우", "꽃게", "회", "초밥", "스시", "연어", "전복", "아구"],
}


def parse_lines(text):
    t = str(text or "")
    found = set(re.findall(r"(\d)\s*호선", t))
    if re.search(r"경의\s*중앙", t): found.add("경의중앙")
    if "신분당" in t: found.add("신분당")
    if re.search(r"수인\s*분당|분당선", t): found.add("수인분당")
    if re.search(r"공항\s*철도", t): found.add("공항철도")
    return found


def fmt_line(l):
    if str(l).isdigit(): return f"{l}호선"
    return l if l == "공항철도" else f"{l}선"


def fmt_lines(ls):
    return "·".join(fmt_line(l) for l in sorted(ls))


def lookup_station(text):
    t = re.sub(r"\d\s*호선", "", str(text or ""))
    for tok in re.findall(r"[가-힣]+\d?[가-힣]*", t):
        for cand in {tok, tok[:-1] if tok.endswith("역") and len(tok) > 2 else tok}:
            cand = ALIASES.get(cand, cand)
            if cand in STATION_LINES:
                return cand, STATION_LINES[cand]
    return None, None


def parse_hm(s):
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(s or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def parse_range(s):
    m = re.match(r"\s*(\d{1,2}:\d{2})\s*[~\-–]\s*(\d{1,2}:\d{2})", str(s or ""))
    if not m: return None
    a, b = parse_hm(m.group(1)), parse_hm(m.group(2))
    return (a, b) if a is not None and b is not None else None


def hm(n):
    return f"{n // 60:02d}:{n % 60:02d}"


def check_timeline(timeline, departures, window):
    """(hard, soft) 메시지 리스트. 서버가 시간만 보고 100% 판정 가능한 항목."""
    hard, soft = [], []
    ws, we = (parse_range(window) or (None, None))
    prev = None
    for i, t in enumerate(timeline, 1):
        r = parse_range(t["time_range"])
        if not r:
            hard.append(f"{i}번째 일정의 시간 형식을 읽을 수 없어요 ('{t['time_range']}')"); continue
        s, e = r
        if e <= s: hard.append(f"{i}번째 일정의 종료 시각이 시작보다 빨라요 ({t['time_range']})")
        if ws is not None and s < ws: hard.append(f"{i}번째 일정이 만남 시작({hm(ws)}) 전에 시작해요")
        if we is not None and e > we: hard.append(f"{i}번째 일정이 만남 종료({hm(we)})를 넘겨요 ({t['time_range']})")
        if prev is not None:
            if s < prev: hard.append(f"{i-1}번과 {i}번 일정 시간이 겹쳐요")
            elif s - prev > 10: soft.append(f"{i-1}번과 {i}번 일정 사이에 {s-prev}분 공백이 있어요")
        prev = e
    if we is not None and prev is not None and we - prev > 20:
        soft.append(f"마지막 일정이 종료 시각보다 {we-prev}분 일찍 끝나요")
    first = parse_range(timeline[0]["time_range"])[0] if timeline and parse_range(timeline[0]["time_range"]) else ws
    for who, key in (("내", "me"), ("상대", "friend")):
        d = parse_hm((departures or {}).get(key))
        if d is None:
            soft.append(f"{who} 출발 시각이 비어 있어요")
        elif first is not None and d >= first:
            hard.append(f"{who} 출발 시각({hm(d)})이 만남 시작({hm(first)})보다 늦어요")
        elif first is not None and first - d > 150:
            soft.append(f"{who} 출발 시각이 만남보다 {(first-d)//60}시간 넘게 일러요")
    return hard, soft


def scan_food(timeline, avoid_terms):
    """못 먹는 음식 키워드가 장소명·분류에 있는지 검사. [(term, place, keyword)]"""
    hits = []
    for t in timeline:
        if re.search(r"이동|교통", t.get("category", "")): continue
        place = t.get("place_or_action", "")
        text = place + " " + str((t.get("place") or {}).get("category", ""))   # 장소 이름 + 네이버 분류
        for term in avoid_terms:
            kws = FOOD_KEYWORDS.get(term, [term])
            for kw in kws:
                if kw and kw in text:
                    hits.append((term, place, kw)); break
    return hits


def hub_status(hub, start_text, llm_check=None):
    """출발역에서 허브역까지 환승 없이 갈 수 있는지.
    status: direct / transfer / unknown,  source: table / ai-recheck / None"""
    _, hub_lines = lookup_station(hub)
    lines = parse_lines(start_text)
    if not lines:
        _, sl = lookup_station(start_text)
        if sl and len(sl) == 1: lines = set(sl)
    out = {"lines": sorted(lines), "hub_lines": sorted(hub_lines) if hub_lines else None, "status": "unknown", "source": None}
    if not lines: return out
    if hub_lines:
        out["status"] = "direct" if lines & hub_lines else "transfer"; out["source"] = "table"
    elif llm_check:
        res = [llm_check(hub, l) for l in sorted(lines)]
        if any(r is True for r in res): out["status"], out["source"] = "direct", "ai-recheck"
        elif all(r is False for r in res): out["status"], out["source"] = "transfer", "ai-recheck"
    return out