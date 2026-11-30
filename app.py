import os
import re
import json
import time
import sqlite3
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime
from flask import Flask, render_template, request, jsonify
from dotenv import load_dotenv


import sys, types

def _embed(name, src):
    """subway.py / verify.py 가 없어도 돌아가도록 코드를 app.py 안에 내장"""
    m = types.ModuleType(name)
    m.__file__ = __file__
    sys.modules[name] = m
    exec(compile(src, name + ".py", "exec"), m.__dict__)
    return m

verify = _embed('verify', '"""AI 응답을 서버가 직접 검증하는 함수 모음 (Flask 의존 없음).\n\n원칙: AI가 \'지켰다\'고 쓴 말을 믿지 않고, 서버가 확인할 수 있는 것은 직접 확인한다.\n  ① 시간표: 시간 범위·겹침·출발 시각  (100% 서버 계산)\n  ② 예산: 서버 합산                    (100% 서버 계산)\n  ③ 못 먹는 음식: 장소명 키워드 검사    (휴리스틱)\n  ④ 환승/노선: 검증된 환승역 표 대조     (표에 있는 역만 확정, 없으면 LLM 재확인 또는 \'검증 불가\')\n"""\nimport re\n\n# 확실한 것만 넣은 환승역·단일노선역 표 (역 이름에서 \'역\'과 괄호 제외). 표에 없는 역은 \'검증 불가\'로 처리한다.\nSTATION_LINES = {\n    "총신대입구": {"4", "7"}, "건대입구": {"2", "7"}, "고속터미널": {"3", "7", "9"},\n    "사당": {"2", "4"}, "교대": {"2", "3"}, "충무로": {"3", "4"}, "종로3가": {"1", "3", "5"},\n    "을지로3가": {"2", "3"}, "을지로4가": {"2", "5"}, "동대문역사문화공원": {"2", "4", "5"},\n    "왕십리": {"2", "5", "경의중앙", "수인분당"}, "서울": {"1", "4", "경의중앙", "공항철도"},\n    "신도림": {"1", "2"}, "합정": {"2", "6"}, "홍대입구": {"2", "경의중앙", "공항철도"},\n    "공덕": {"5", "6", "경의중앙", "공항철도"}, "강남": {"2", "신분당"}, "잠실": {"2", "8"},\n    "대림": {"2", "7"}, "노원": {"4", "7"}, "태릉입구": {"6", "7"}, "온수": {"1", "7"},\n    "가산디지털단지": {"1", "7"}, "도봉산": {"1", "7"}, "동작": {"4", "9"}, "신길": {"1", "5"},\n    "영등포구청": {"2", "5"}, "종합운동장": {"2", "9"}, "석촌": {"8", "9"}, "삼각지": {"4", "6"},\n    "약수": {"3", "6"}, "신당": {"2", "6"}, "동묘앞": {"1", "6"}, "선릉": {"2", "수인분당"},\n    "신사": {"3", "신분당"}, "양재": {"3", "신분당"}, "수서": {"3", "수인분당"}, "오금": {"3", "5"},\n    "천호": {"5", "8"}, "군자": {"5", "7"}, "옥수": {"3", "경의중앙"},\n    # 단일 노선 출발역 예시 (출발지에 호선을 안 적어도 노선을 알 수 있게)\n    "혜화": {"4"}, "숭실대입구": {"7"}, "한성대입구": {"4"}, "성신여대입구": {"4"}, "상도": {"7"}, "남성": {"7"},\n}\nALIASES = {"이수": "총신대입구", "건대": "건대입구", "동대문역사문화공원": "동대문역사문화공원", "서울역": "서울"}\n\n# 못 먹는 음식 → 장소명에 들어 있으면 의심할 키워드 (일부러 \'게\' 같은 짧은 글자는 제외: 게임 오탐)\nFOOD_KEYWORDS = {\n    "매운 음식": ["마라", "떡볶이", "불닭", "매운", "짬뽕", "닭갈비", "불고기", "낙지", "아구찜", "엽기"],\n    "갑각류": ["새우", "꽃게", "대게", "게장", "랍스터", "가재", "크랩", "대하", "게살"],\n    "견과류": ["땅콩", "호두", "아몬드", "피스타치오", "견과"],\n    "유제품": ["치즈", "우유", "라떼", "크림", "요거트", "요구르트", "아이스크림", "밀크", "퐁듀"],\n    "날것(회·육회)": ["횟집", "생선회", "육회", "초밥", "스시", "사시미", "회덮밥", "물회", "타르타르", "연어"],\n    "돼지고기": ["삼겹", "돼지", "보쌈", "족발", "제육", "돈까스", "돈가스", "순대", "탕수육", "수육", "곱창"],\n    "소고기": ["소고기", "한우", "스테이크", "갈비", "곰탕", "설렁탕", "육회", "불고기", "차돌", "샤브"],\n    "밀가루": ["칼국수", "수제비", "라멘", "우동", "파스타", "피자", "빵", "베이커리", "만두", "국수", "돈까스", "돈가스"],\n    "해산물 전체": ["해물", "해산물", "생선", "조개", "굴", "오징어", "낙지", "새우", "꽃게", "회", "초밥", "스시", "연어", "전복", "아구"],\n}\n\n\ndef parse_lines(text):\n    t = str(text or "")\n    found = set(re.findall(r"(\\d)\\s*호선", t))\n    if re.search(r"경의\\s*중앙", t): found.add("경의중앙")\n    if "신분당" in t: found.add("신분당")\n    if re.search(r"수인\\s*분당|분당선", t): found.add("수인분당")\n    if re.search(r"공항\\s*철도", t): found.add("공항철도")\n    return found\n\n\ndef fmt_line(l):\n    if str(l).isdigit(): return f"{l}호선"\n    return l if l == "공항철도" else f"{l}선"\n\n\ndef fmt_lines(ls):\n    return "·".join(fmt_line(l) for l in sorted(ls))\n\n\ndef lookup_station(text):\n    t = re.sub(r"\\d\\s*호선", "", str(text or ""))\n    for tok in re.findall(r"[가-힣]+\\d?[가-힣]*", t):\n        for cand in {tok, tok[:-1] if tok.endswith("역") and len(tok) > 2 else tok}:\n            cand = ALIASES.get(cand, cand)\n            if cand in STATION_LINES:\n                return cand, STATION_LINES[cand]\n    return None, None\n\n\ndef parse_hm(s):\n    m = re.fullmatch(r"\\s*(\\d{1,2}):(\\d{2})\\s*", str(s or ""))\n    return int(m.group(1)) * 60 + int(m.group(2)) if m else None\n\n\ndef parse_range(s):\n    m = re.match(r"\\s*(\\d{1,2}:\\d{2})\\s*[~\\-–]\\s*(\\d{1,2}:\\d{2})", str(s or ""))\n    if not m: return None\n    a, b = parse_hm(m.group(1)), parse_hm(m.group(2))\n    return (a, b) if a is not None and b is not None else None\n\n\ndef hm(n):\n    return f"{n // 60:02d}:{n % 60:02d}"\n\n\ndef check_timeline(timeline, departures, window):\n    """(hard, soft) 메시지 리스트. 서버가 시간만 보고 100% 판정 가능한 항목."""\n    hard, soft = [], []\n    ws, we = (parse_range(window) or (None, None))\n    prev = None\n    for i, t in enumerate(timeline, 1):\n        r = parse_range(t["time_range"])\n        if not r:\n            hard.append(f"{i}번째 일정의 시간 형식을 읽을 수 없어요 (\'{t[\'time_range\']}\')"); continue\n        s, e = r\n        if e <= s: hard.append(f"{i}번째 일정의 종료 시각이 시작보다 빨라요 ({t[\'time_range\']})")\n        if ws is not None and s < ws: hard.append(f"{i}번째 일정이 만남 시작({hm(ws)}) 전에 시작해요")\n        if we is not None and e > we: hard.append(f"{i}번째 일정이 만남 종료({hm(we)})를 넘겨요 ({t[\'time_range\']})")\n        if prev is not None:\n            if s < prev: hard.append(f"{i-1}번과 {i}번 일정 시간이 겹쳐요")\n            elif s - prev > 10: soft.append(f"{i-1}번과 {i}번 일정 사이에 {s-prev}분 공백이 있어요")\n        prev = e\n    if we is not None and prev is not None and we - prev > 20:\n        soft.append(f"마지막 일정이 종료 시각보다 {we-prev}분 일찍 끝나요")\n    first = parse_range(timeline[0]["time_range"])[0] if timeline and parse_range(timeline[0]["time_range"]) else ws\n    for who, key in (("내", "me"), ("상대", "friend")):\n        d = parse_hm((departures or {}).get(key))\n        if d is None:\n            soft.append(f"{who} 출발 시각이 비어 있어요")\n        elif first is not None and d >= first:\n            hard.append(f"{who} 출발 시각({hm(d)})이 만남 시작({hm(first)})보다 늦어요")\n        elif first is not None and first - d > 150:\n            soft.append(f"{who} 출발 시각이 만남보다 {(first-d)//60}시간 넘게 일러요")\n    return hard, soft\n\n\ndef scan_food(timeline, avoid_terms):\n    """못 먹는 음식 키워드가 장소명·분류에 있는지 검사. [(term, place, keyword)]"""\n    hits = []\n    for t in timeline:\n        if re.search(r"이동|교통", t.get("category", "")): continue\n        place = t.get("place_or_action", "")\n        text = place + " " + str((t.get("place") or {}).get("category", ""))   # 장소 이름 + 네이버 분류\n        for term in avoid_terms:\n            kws = FOOD_KEYWORDS.get(term, [term])\n            for kw in kws:\n                if kw and kw in text:\n                    hits.append((term, place, kw)); break\n    return hits\n\n\ndef hub_status(hub, start_text, llm_check=None):\n    """출발역에서 허브역까지 환승 없이 갈 수 있는지.\n    status: direct / transfer / unknown,  source: table / ai-recheck / None"""\n    _, hub_lines = lookup_station(hub)\n    lines = parse_lines(start_text)\n    if not lines:\n        _, sl = lookup_station(start_text)\n        if sl and len(sl) == 1: lines = set(sl)\n    out = {"lines": sorted(lines), "hub_lines": sorted(hub_lines) if hub_lines else None, "status": "unknown", "source": None}\n    if not lines: return out\n    if hub_lines:\n        out["status"] = "direct" if lines & hub_lines else "transfer"; out["source"] = "table"\n    elif llm_check:\n        res = [llm_check(hub, l) for l in sorted(lines)]\n        if any(r is True for r in res): out["status"], out["source"] = "direct", "ai-recheck"\n        elif all(r is False for r in res): out["status"], out["source"] = "transfer", "ai-recheck"\n    return out')
subway = _embed('subway', '"""서울 지하철 노선도 + 최단 경로 계산 모듈 (Flask·외부 API 의존 없음).\n\n원칙: 이동 시간과 환승은 AI가 말하게 두지 않고 서버가 노선도로 직접 계산한다.\n  - 역 이름은 \'역\'을 뺀 형태로 쓴다 (예: 건대입구). 같은 이름이 여러 노선에 있으면 환승역이다.\n  - 정거장당 소요 시간은 노선별 평균값이고, 환승은 5분으로 친다. 급행·배차·실시간 운행은 반영하지 않는다.\n    -> 결과는 \'예상 시간\'이다. 화면에도 그렇게 표시해야 한다.\n  - 서울 안에 있는 역만 넣었다 (서울 전용 서비스).\n"""\nimport heapq\nimport re\n\nTRANSFER_MIN = 5    # 같은 역에서 다른 노선으로 갈아타는 데 드는 시간(분)\nWAIT_MIN = 3        # 첫 열차를 기다리는 시간(분)\nPER_STOP = {"1호선": 2.2, "2호선": 2.2, "3호선": 2.2, "4호선": 2.2, "5호선": 2.2, "6호선": 2.2,\n            "7호선": 2.2, "8호선": 2.2, "9호선": 2.2, "신분당선": 2.5, "수인분당선": 2.8,\n            "경의중앙선": 3.0, "공항철도": 3.0}\n# 역 사이 거리가 유난히 길어서 평균값으로는 부족한 구간(분)\nEDGE_MIN = {frozenset(("홍대입구", "공덕")): 6.0, frozenset(("공덕", "서울")): 4.0,\n            frozenset(("김포공항", "마곡나루")): 4.0, frozenset(("디지털미디어시티", "홍대입구")): 5.0}\n\n# 노선별 역 순서. 여러 줄이면 지선이다 (같은 역 이름이 겹치는 곳에서 이어진다).\nLINES = {\n    "1호선": [\n        "도봉산 도봉 방학 창동 녹천 월계 광운대 석계 신이문 외대앞 회기 청량리 제기동 신설동 동묘앞 동대문 "\n        "종로5가 종로3가 종각 시청 서울 남영 용산 노량진 대방 신길 영등포 신도림 구로 가산디지털단지 독산 금천구청",\n    ],\n    "2호선": [\n        "시청 을지로입구 을지로3가 을지로4가 동대문역사문화공원 신당 상왕십리 왕십리 한양대 뚝섬 성수 건대입구 "\n        "구의 강변 잠실나루 잠실 잠실새내 종합운동장 삼성 선릉 역삼 강남 교대 서초 방배 사당 낙성대 서울대입구 "\n        "봉천 신림 신대방 구로디지털단지 대림 신도림 문래 영등포구청 당산 합정 홍대입구 신촌 이대 아현 충정로 시청",\n        "성수 용답 신답 용두 신설동",\n        "신도림 도림천 양천구청 신정네거리 까치산",\n    ],\n    "3호선": [\n        "구파발 연신내 불광 녹번 홍제 무악재 독립문 경복궁 안국 종로3가 을지로3가 충무로 동대입구 약수 금호 옥수 "\n        "압구정 신사 잠원 고속터미널 교대 남부터미널 양재 매봉 도곡 대치 학여울 대청 일원 수서 가락시장 경찰병원 오금",\n    ],\n    "4호선": [\n        "당고개 상계 노원 창동 쌍문 수유 미아 미아사거리 길음 성신여대입구 한성대입구 혜화 동대문 동대문역사문화공원 "\n        "충무로 명동 회현 서울 숙대입구 삼각지 신용산 이촌 동작 총신대입구 사당 남태령",\n    ],\n    "5호선": [\n        "방화 개화산 김포공항 송정 마곡 발산 우장산 화곡 까치산 신정 목동 오목교 양평 영등포구청 영등포시장 신길 "\n        "여의도 여의나루 마포 공덕 애오개 충정로 서대문 광화문 종로3가 을지로4가 동대문역사문화공원 청구 신금호 "\n        "행당 왕십리 마장 답십리 장한평 군자 아차산 광나루 천호 강동 길동 굽은다리 명일 고덕 상일동",\n        "강동 둔촌동 올림픽공원 방이 오금 개롱 거여 마천",\n    ],\n    "6호선": [\n        "응암 새절 증산 디지털미디어시티 월드컵경기장 마포구청 망원 합정 상수 광흥창 대흥 공덕 효창공원앞 삼각지 "\n        "녹사평 이태원 한강진 버티고개 약수 청구 신당 동묘앞 창신 보문 안암 고려대 월곡 상월곡 돌곶이 석계 "\n        "태릉입구 화랑대 봉화산",\n        "응암 역촌 불광 독바위 연신내 구산 응암",\n    ],\n    "7호선": [\n        "장암 도봉산 수락산 마들 노원 중계 하계 공릉 태릉입구 먹골 중화 상봉 면목 사가정 용마산 중곡 군자 어린이대공원 "\n        "건대입구 뚝섬유원지 청담 강남구청 학동 논현 반포 고속터미널 내방 총신대입구 남성 숭실대입구 상도 장승배기 "\n        "신대방삼거리 보라매 신풍 대림 남구로 가산디지털단지",\n    ],\n    "8호선": [\n        "천호 강동구청 몽촌토성 잠실 석촌 송파 가락시장 문정 장지 복정",\n    ],\n    "9호선": [\n        "개화 김포공항 공항시장 신방화 마곡나루 양천향교 가양 증미 등촌 염창 신목동 선유도 당산 국회의사당 여의도 샛강 "\n        "노량진 노들 흑석 동작 구반포 신반포 고속터미널 사평 신논현 언주 선정릉 삼성중앙 봉은사 종합운동장 삼전 "\n        "석촌고분 석촌 송파나루 한성백제 올림픽공원 둔촌오륜 중앙보훈병원",\n    ],\n    "신분당선": ["신사 논현 신논현 강남 양재 양재시민의숲 청계산입구"],\n    "수인분당선": ["왕십리 서울숲 압구정로데오 강남구청 선정릉 선릉 한티 도곡 구룡 개포동 대모산입구 수서 복정"],\n    "경의중앙선": ["홍대입구 공덕 효창공원앞 용산 이촌 서빙고 한남 옥수 응봉 왕십리 청량리 회기 중랑 상봉"],\n    "공항철도": ["서울 공덕 홍대입구 디지털미디어시티 마곡나루 김포공항"],\n}\n\n# 사람들이 만남 장소로 많이 쓰는 번화 상권 역 (제 판단으로 정한 목록 - 거점 후보 순위에 작은 가산점만 준다)\nCOMMERCIAL = set("""강남 역삼 선릉 삼성 잠실 건대입구 성수 왕십리 홍대입구 합정 신촌 이대 연신내 종로3가 을지로3가 혜화\n동대문역사문화공원 명동 충무로 서울 용산 이태원 한강진 사당 신림 서울대입구 노원 수유 미아사거리 천호 여의도\n영등포구청 신도림 가산디지털단지 압구정 신사 고속터미널 교대 총신대입구 불광 공덕 마포 상봉 구로디지털단지\n대림 당산 노량진 신당 어린이대공원 안국 광화문 시청 종각 논현 강남구청 뚝섬 한양대 망원 상수 이촌 서울숲""".split())\n\nALIASES = {"건대": "건대입구", "홍대": "홍대입구", "이수": "총신대입구", "고터": "고속터미널", "서울역": "서울",\n           "서울대": "서울대입구", "동대문역사": "동대문역사문화공원", "동역사": "동대문역사문화공원",\n           "숙대": "숙대입구", "성대": "성균관대", "디엠씨": "디지털미디어시티", "dmc": "디지털미디어시티",\n           "DMC": "디지털미디어시티", "가산": "가산디지털단지", "구디": "구로디지털단지"}\n\n\ndef _build():\n    edges = {}          # (역, 노선) -> [(이웃 노드, 분)]\n    stations = {}       # 역 -> {노선}\n    for line, chains in LINES.items():\n        per = PER_STOP[line]\n        for chain in chains:\n            names = chain.split()\n            for n in names:\n                stations.setdefault(n, set()).add(line)\n            for a, b in zip(names, names[1:]):\n                if a == b:\n                    continue\n                cost = EDGE_MIN.get(frozenset((a, b)), per)\n                edges.setdefault((a, line), []).append(((b, line), cost))\n                edges.setdefault((b, line), []).append(((a, line), cost))\n    for name, ls in stations.items():  # 같은 역의 서로 다른 노선 = 환승\n        for l1 in ls:\n            for l2 in ls:\n                if l1 != l2:\n                    edges.setdefault((name, l1), []).append(((name, l2), TRANSFER_MIN))\n    return edges, stations\n\n\nEDGES, STATIONS = _build()\n# 긴 이름부터 찾아야 \'서울숲\'이 \'서울\'로 잘못 읽히지 않는다\n_NAMES_BY_LEN = sorted(STATIONS, key=len, reverse=True)\n\n\ndef resolve_station(text):\n    """입력 글에서 서울 지하철역 이름을 찾는다. 없으면 None."""\n    t = re.sub(r"\\s+", "", str(text or ""))\n    for alias, real in sorted(ALIASES.items(), key=lambda kv: len(kv[0]), reverse=True):\n        if alias in t and real in STATIONS:\n            # 별칭이 더 긴 실제 역 이름의 일부일 수 있어 실제 이름 검사를 먼저 한다\n            if not any(n in t and len(n) >= len(alias) for n in _NAMES_BY_LEN):\n                return real\n    for n in _NAMES_BY_LEN:\n        if n in t:\n            return n\n    return None\n\n\ndef dijkstra(start):\n    """start 역에서 모든 노드까지의 최소 시간. -> (dist, prev)"""\n    dist, prev = {}, {}\n    heap = []\n    for line in STATIONS[start]:\n        node = (start, line)\n        dist[node] = 0.0\n        heapq.heappush(heap, (0.0, node))\n    done = set()\n    while heap:\n        d, node = heapq.heappop(heap)\n        if node in done:\n            continue\n        done.add(node)\n        for nxt, cost in EDGES.get(node, []):\n            nd = d + cost\n            if nd < dist.get(nxt, 1e18):\n                dist[nxt] = nd\n                prev[nxt] = node\n                heapq.heappush(heap, (nd, nxt))\n    return dist, prev\n\n\ndef _transfers(prev, node):\n    n = 0\n    while node in prev:\n        p = prev[node]\n        if p[1] != node[1]:\n            n += 1\n        node = p\n    return n\n\n\ndef times_from(start):\n    """start 에서 각 역까지 {역: (예상 분, 환승 횟수)}. 첫 열차 대기 시간 포함."""\n    dist, prev = dijkstra(start)\n    best = {}\n    for (name, line), d in dist.items():\n        if name not in best or d < best[name][0]:\n            best[name] = (d, (name, line))\n    return {name: (int(round(d + WAIT_MIN)), _transfers(prev, node)) for name, (d, node) in best.items()}\n\n\ndef route(start, end):\n    """start -> end 최단 경로. {\'minutes\',\'transfers\',\'legs\':[{line,frm,to,stops,minutes}]} 없으면 None."""\n    if start == end or start not in STATIONS or end not in STATIONS:\n        return None\n    dist, prev = dijkstra(start)\n    cands = [(dist[(end, l)], (end, l)) for l in STATIONS[end] if (end, l) in dist]\n    if not cands:\n        return None\n    total, node = min(cands)\n    path = [node]\n    while node in prev:\n        node = prev[node]\n        path.append(node)\n    path.reverse()\n\n    legs, cur = [], None\n    for a, b in zip(path, path[1:]):\n        if a[1] != b[1]:   # 환승\n            cur = None\n            continue\n        cost = EDGE_MIN.get(frozenset((a[0], b[0])), PER_STOP[a[1]])\n        if cur is None or cur["line"] != a[1]:\n            cur = {"line": a[1], "frm": a[0], "to": b[0], "stops": 0, "minutes": 0.0}\n            legs.append(cur)\n        cur["to"] = b[0]\n        cur["stops"] += 1\n        cur["minutes"] += cost\n    for leg in legs:\n        leg["minutes"] = int(round(leg["minutes"]))\n    transfers = max(0, len(legs) - 1)\n    return {"minutes": int(round(total + WAIT_MIN)), "transfers": transfers, "legs": legs}\n\n\ndef route_text(r):\n    """화면에 보여줄 경로 설명 목록."""\n    out = [f"{l[\'line\']} {l[\'frm\']}역 → {l[\'to\']}역 ({l[\'stops\']}정거장 · 약 {l[\'minutes\']}분)" for l in r["legs"]]\n    out.append(f"합계 약 {r[\'minutes\']}분 · 환승 {r[\'transfers\']}회 (노선도 기준 예상, 급행·배차는 반영 안 됨)")\n    return out\n\n\ndef shortlist(a, b, n=10):\n    """두 출발역 사이에서 공평하고 가까운 거점 후보 n개. 번화 상권이면 작은 가산점.\n    -> [{\'name\',\'a_min\',\'a_tr\',\'b_min\',\'b_tr\',\'score\',\'commercial\'}]"""\n    ta, tb = times_from(a), times_from(b)\n    rows = []\n    for name in STATIONS:\n        if name in (a, b) or name not in ta or name not in tb:\n            continue\n        (am, atr), (bm, btr) = ta[name], tb[name]\n        score = max(am, bm) + 0.5 * abs(am - bm)\n        com = name in COMMERCIAL\n        if com:\n            score -= 4\n        rows.append({"name": name, "a_min": am, "a_tr": atr, "b_min": bm, "b_tr": btr,\n                     "score": round(score, 1), "commercial": com})\n    rows.sort(key=lambda r: r["score"])\n    return rows[:n]')

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"), encoding="utf-8-sig")

app = Flask(__name__)
API_KEY = (os.environ.get("GEMINI_API_KEY") or "").strip().strip('"').strip("'")
KAKAO_KEY = (os.environ.get("KAKAO_REST_API_KEY") or "").strip().strip('"').strip("'")
DB_PATH = os.path.join(BASE_DIR, "midpick.db")

# 선호 모델 순서. 이 이름들이 계정에서 안 되면 아래 get_models()가 ListModels로 실제 사용 가능한 flash 모델을 자동으로 찾아 씁니다.
PREFERRED_MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-lite-latest"]   # 무료 하루 500회 모델만. (일반 flash 는 하루 20회라 제외)
_model_cache = {"list": None}
_no_think = set()

TOTAL_BUDGET_SEC = 90    # 한 번의 요청에서 AI를 기다리는 최대 시간 (gunicorn --timeout 120 과 짝)
RETRY_ONLY_BEFORE = 60   # 이 시간(초) 안에 1차가 끝났을 때만 '수정 요청'을 한 번 더 보낸다
HOME_BUFFER_MIN = 10     # 집(출발지)에서 역까지 가고 개찰구를 지나는 여유 시간(분)
HUB_CANDIDATES = 10      # 서버가 뽑아서 AI에게 보여줄 거점 후보 수


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS itineraries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            my_start TEXT NOT NULL,
            friend_start TEXT NOT NULL,
            time_window TEXT NOT NULL,
            budget INTEGER NOT NULL,
            constraints TEXT,
            result_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()


init_db()


def to_int(val, default=0):
    try:
        return max(0, int(float(val)))
    except (TypeError, ValueError):
        return default


def clean_list(val):
    if not isinstance(val, list):
        return []
    return [str(v).strip() for v in val if str(v).strip()]


def get_models():
    """내 API 키로 실제 generateContent 가능한 flash 모델을 조회 (한 번만). 실패하면 PREFERRED_MODELS."""
    if _model_cache["list"]:
        return _model_cache["list"]
    models = list(PREFERRED_MODELS)
    try:
        req = urllib.request.Request(
            "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
            headers={"x-goog-api-key": API_KEY})
        with urllib.request.urlopen(req, timeout=10) as res:
            data = json.loads(res.read().decode("utf-8"))
        avail = [m["name"].split("/")[-1] for m in data.get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
        ok = [m for m in avail if "flash-lite" in m and not any(x in m for x in ("image", "tts", "live", "audio", "thinking", "embedding")) and not m.startswith(("gemini-2", "gemini-1"))]
        pref = [m for m in PREFERRED_MODELS if m in avail]
        # 선호 모델 먼저, 그다음 나머지 flash 모델(안정 버전 우선: preview/exp 는 뒤로)
        rest = sorted((m for m in ok if m not in pref), key=lambda m: ("preview" in m or "exp" in m, m))
        models = (pref + rest)[:4] or models
        print("[AI] 사용 모델:", models, flush=True)
    except Exception as ex:
        print("[AI] 모델 목록 조회 실패, 기본 목록 사용:", ex, flush=True)
    _model_cache["list"] = models
    return models


_no_search = set()
_cooldown = {}   # 429 난 모델 -> 다시 써도 되는 시각
_search_cool = {}  # 검색 기능이 429 난 모델 -> 다시 검색을 써도 되는 시각


def parse_grounding(gm):
    """Gemini 검색 그라운딩 메타데이터에서 서버가 쓸 것만 추림: 실제 검색어, 검색 근거가 붙은 문장."""
    gm = gm if isinstance(gm, dict) else {}
    queries = [str(q) for q in (gm.get("webSearchQueries") or [])]
    supported = []
    for sp in gm.get("groundingSupports") or []:
        seg = sp.get("segment") if isinstance(sp, dict) else None
        if isinstance(seg, dict) and sp.get("groundingChunkIndices"):
            supported.append(str(seg.get("text", "")))
    return {"searched": bool(gm), "queries": queries, "supported": supported}


def _squash(s):
    return re.sub(r"[\s\-·.,()]", "", str(s or "")).lower()


_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"


def _naver_place_title(pid, timeout=4):
    """네이버 모바일 장소 페이지의 제목(og:title). 못 가져오면 예외."""
    import html as _html
    req = urllib.request.Request(f"https://m.place.naver.com/place/{pid}/home",
                                 headers={"User-Agent": _UA, "Accept-Language": "ko-KR,ko;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        page = res.read(400000).decode("utf-8", "ignore")
    m = (re.search(r'property=["\']og:title["\'][^>]*content=["\']([^"\']*)', page)
         or re.search(r'content=["\']([^"\']*)["\'][^>]*property=["\']og:title["\']', page)
         or re.search(r"<title>([^<]*)</title>", page))
    return _html.unescape(m.group(1)).strip() if m else ""


def name_matches_title(name, title):
    """가게 이름의 핵심 단어들이 장소 페이지 제목에 들어 있는지 (가장 긴 단어는 반드시)"""
    t = _squash(title)
    toks = sorted({_squash(x) for x in str(name).split() if len(_squash(x)) >= 2}, key=len, reverse=True)
    if not toks or not t:
        return False
    return toks[0] in t and sum(x in t for x in toks) >= max(1, (len(toks) + 1) // 2)


def verify_place_ids(timeline):
    """AI가 준 네이버 플레이스 ID 를 실제 장소 페이지 제목과 대조. 맞으면 id_ok, 아니면 ID 를 버려 검색 링크로 대체.
    VERIFY_NAVER_ID=0 이면 끄고(ID 를 못 믿으니 전부 버림), 네트워크가 막혀 있어도 안전하게 ID 만 버린다."""
    from concurrent.futures import ThreadPoolExecutor
    items = [t for t in timeline if t.get("naver_place_id")]
    if not items:
        return
    if os.environ.get("VERIFY_NAVER_ID", "1") == "0":
        for t in items:
            t["naver_place_id"] = ""
        return

    def check(t):
        try:
            title = _naver_place_title(t["naver_place_id"])
            return name_matches_title(t["place_or_action"], title), title
        except Exception as e:
            return None, str(e)[:80]

    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(check, items))
    for t, (ok, info) in zip(items, results):
        print(f"[ID] {t['place_or_action']} -> {t['naver_place_id']}: " + ("일치" if ok else f"불일치/확인불가 ({info})"), flush=True)
        if ok:
            t["id_ok"] = True
        else:
            t["naver_place_id"] = ""


def mark_grounding(timeline, g):
    """각 장소에 verified 를 붙이고, 검색에서 확인 안 된 장소에 대한 문제 문장 목록을 돌려준다.
    verified: ok(검색어·검색 근거에 이름이 나옴) / unverified(검색은 했는데 이름이 안 나옴) /
              nosearch(검색 없이 만든 결과) / None(판단 불가)
    ※ 이름이 검색에 나왔다는 뜻이지 '영업 중'을 보증하진 않는다."""
    for t in timeline:
        t["verified"] = "ok" if t.get("id_ok") else None      # 네이버 장소 페이지로 이미 확인된 곳은 확인 완료
    if not isinstance(g, dict):
        return []
    if not g.get("searched"):
        for t in timeline:
            if not t.get("id_ok"):
                t["verified"] = "nosearch"
        return []
    hay = _squash(" ".join(g.get("queries", []) + g.get("supported", [])))
    if not hay:
        return []
    marks = []
    for t in timeline:
        toks = [_squash(x) for x in str(t.get("place_or_action", "")).split() if len(_squash(x)) >= 2]
        marks.append(bool(t.get("id_ok")) or (bool(toks) and all(x in hay for x in toks)))
    if not any(marks):          # 하나도 못 맞추면 메타데이터가 이름 대조에 쓸모없는 것으로 보고 판단 보류
        return []
    problems = []
    for t, ok in zip(timeline, marks):
        t["verified"] = "ok" if ok else "unverified"
        if not ok:
            problems.append(f"'{t['place_or_action']}'은(는) 구글 검색에서 확인되지 않았어요. 검색으로 그 역 근처에 실제 있는 것이 확인된 곳만 쓰세요.")
    return problems


def call_gemini(prompt_text, deadline=None, search=False):
    """Gemini 호출. search=True 면 구글 검색 연결을 먼저 시도하고, 검색 한도(429)/미지원(400)이면 같은 모델에서 검색 없이 재시도."""
    def body(mode):
        gc = {"temperature": 0.2, "maxOutputTokens": 8192}
        d = {"contents": [{"parts": [{"text": prompt_text}]}]}
        if mode == "search":
            d["tools"] = [{"google_search": {}}]
        else:
            gc["responseMimeType"] = "application/json"
            if mode == "json":
                gc["thinkingConfig"] = {"thinkingBudget": 0}
        d["generationConfig"] = gc
        return json.dumps(d).encode("utf-8")

    last_err = "알 수 없는 오류"
    order = list(get_models())
    now = time.time()
    order = [m for m in order if _cooldown.get(m, 0) <= now] or order   # 방금 429 난 모델은 잠깐 건너뜀
    for model in order:
        modes = []
        if search and _search_cool.get(model, 0) <= now and model not in _no_search:
            modes.append("search")
        modes.append("plain" if model in _no_think else "json")
        if modes[-1] == "json":
            modes.append("plain")           # thinking 옵션이 문제일 때를 대비한 마지막 시도
        for mode in modes:
            if deadline and time.time() > deadline:
                raise RuntimeError(last_err)
            req = urllib.request.Request(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                data=body(mode),
                headers={"Content-Type": "application/json", "x-goog-api-key": API_KEY},
            )
            print(f"[AI] {model} 호출 ({mode})...", flush=True)
            try:
                with urllib.request.urlopen(req, timeout=25) as res:
                    raw = json.loads(res.read().decode("utf-8"))
                parts = raw["candidates"][0]["content"]["parts"]
                gmeta = raw["candidates"][0].get("groundingMetadata") if mode == "search" else None
                text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
                st, en = text.find("{"), text.rfind("}")
                if st == -1 or en == -1:
                    raise ValueError("JSON 파싱 실패")
                out = json.loads(text[st:en + 1])
                if search and isinstance(out, dict):      # 검색을 요청한 호출: 실제로 검색이 됐는지 근거를 남김
                    out["_grounding"] = parse_grounding(gmeta) if mode == "search" else {"searched": False}
                print(f"[AI] {model} 성공!" + (" (검색 근거 있음)" if mode == "search" and gmeta else ""), flush=True)
                lst = _model_cache["list"]          # 성공한 모델을 맨 앞으로
                if model in lst:
                    lst.remove(model)
                    lst.insert(0, model)
                return out
            except urllib.error.HTTPError as he:
                msg = ""
                try:
                    msg = he.read().decode("utf-8")[:300]
                except Exception:
                    pass
                print(f"[AI] {model} ({mode}) 실패: HTTP {he.code} {msg[:120].replace(chr(10), ' ')}", flush=True)
                if he.code == 404:
                    if model in _model_cache["list"]:
                        _model_cache["list"].remove(model)
                    last_err = f"모델 {model} 사용 불가(404)"
                    break
                if he.code in (400, 403) and "API key" in msg:
                    raise RuntimeError("GEMINI_API_KEY가 올바르지 않습니다. .env 를 확인하세요.")
                if mode == "search":            # 검색 한도/미지원 → 이 모델은 한동안 검색 없이, 바로 같은 모델로 재시도
                    if he.code == 429:
                        _search_cool[model] = time.time() + 300
                    else:
                        _no_search.add(model)
                    continue
                if he.code == 429:
                    _cooldown[model] = time.time() + 60
                    last_err = "무료 API 호출 한도(429)에 걸렸습니다. 1분만 기다렸다 눌러주세요."
                    break
                if he.code == 400 and mode == "json":
                    _no_think.add(model)        # thinkingConfig 거부 → 옵션 없이 재시도
                    continue
                last_err = f"구글 서버 오류 (HTTP {he.code}, 모델 {model})"
                break
            except Exception as ex:
                print(f"[AI] {model} 실패: {ex}", flush=True)
                last_err = str(ex)
                break
    raise RuntimeError(last_err)


def find_station(text, deadline=None):
    """역 이름이 없는 입력(예: '서촌 통인시장')은 Gemini에게 가장 가까운 역을 고르게 한다."""
    st = subway.resolve_station(text)
    if st:
        return st
    names = sorted(subway.STATIONS)
    prompt = f"""서울의 장소/동네 이름 "{text}"에서 도보로 가장 가까운 지하철역을 아래 목록에서 하나만 고르세요.
서울 안의 장소가 아니거나 모르겠으면 station 을 빈 문자열로 두세요.
반드시 순수 JSON 객체만 출력: {{"station": "목록에 있는 역 이름 그대로"}}

[역 목록]
{', '.join(names)}
"""
    try:
        raw = call_gemini(prompt, deadline)
    except Exception as e:
        print("[WARN] 역 찾기 AI 실패:", e, flush=True)
        return None
    cand = str(raw.get("station", "")).strip()
    if cand in subway.STATIONS:
        return cand
    return subway.resolve_station(cand.replace("역", ""))


def parse_ai_transit(tr):
    """코스 응답 안의 transit(구간별 경로)을 검증·정리. 비정상이면 None (노선도 계산값으로 대체)."""
    try:
        out = {}
        for key in ("me", "friend"):
            r = (tr or {}).get(key) or {}
            legs = []
            for lg in (r.get("legs") or [])[:6]:
                if not isinstance(lg, dict):
                    continue
                mode = str(lg.get("mode", "")).strip().lower()
                if mode not in ("walk", "bus", "subway"):
                    continue
                legs.append({"mode": mode, "label": str(lg.get("label", "")).strip() or {"walk": "도보", "bus": "버스", "subway": "지하철"}[mode],
                             "from": str(lg.get("from", "")).strip(), "to": str(lg.get("to", "")).strip(),
                             "minutes": max(1, to_int(lg.get("minutes"), 1))})
            for l in legs:   # '홍대입구역 → 홍대입구역' 같은 같은 지점 표기는 한쪽만
                if l["from"] and l["from"] == l["to"]:
                    l["to"] = ""
            total = sum(l["minutes"] for l in legs)
            if not legs or not (3 <= total <= 150):
                return None
            out[key] = {"legs": legs, "minutes": total, "transfers": to_int(r.get("transfers"))}
        return out
    except Exception as e:
        print("[WARN] AI 경로 파싱 실패, 노선도 계산 사용:", e, flush=True)
        return None


def subway_legs(r):
    """노선도 계산 결과를 화면용 legs 로 변환 (AI 경로가 없을 때 대체)"""
    return [{"mode": "subway", "label": l["line"], "from": f"{l['frm']}역", "to": f"{l['to']}역", "minutes": l["minutes"]}
            for l in r["legs"]]


# ================================================================ 카카오맵 대중교통 길찾기 (실제 경로 데이터)
# 원칙: 이동 시간·노선·요금은 AI가 쓰지 않고 카카오맵 API가 알려준 값을 그대로 쓴다. (AI는 거점·코스 추천만)
# 실패하면(키 없음, 쿼터 초과, 결과 없음) None 을 돌려주고, 호출하는 쪽이 기존 방식으로 대신한다.
_KAKAO_MODE = {"WALKING": "walk", "BUS": "bus", "SUBWAY": "subway"}
_geo_cache = {}


def _kakao_get(url, params, timeout=6):
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params),
                                 headers={"Authorization": f"KakaoAK {KAKAO_KEY}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def kakao_geocode(text, subway_only=False):
    """장소·역 이름 -> (경도, 위도). 못 찾으면 None. 서울 중심 20km 안에서만 찾는다."""
    text = str(text or "").strip()
    if not KAKAO_KEY or not text:
        return None
    key = (text, subway_only)
    if key in _geo_cache:
        return _geo_cache[key]
    params = {"query": text, "size": 1, "x": "126.978", "y": "37.566", "radius": 20000}
    if subway_only:
        params["category_group_code"] = "SW8"      # 지하철역만
    xy = None
    try:
        docs = _kakao_get("https://dapi.kakao.com/v2/local/search/keyword.json", params).get("documents") or []
        if docs:
            xy = (docs[0]["x"], docs[0]["y"])
    except Exception as e:
        print("[WARN] 카카오 장소검색 실패:", text, e, flush=True)
    _geo_cache[key] = xy
    return xy


def _station_name(n):
    n = str(n or "").strip()
    return n if (not n or n.endswith("역")) else n + "역"


def kakao_transit(a_xy, b_xy, a_name, b_name):
    """두 좌표 사이 대중교통 경로 중 가장 빠른 것.
    -> {'legs':[{mode,label,from,to,minutes}], 'minutes', 'transfers', 'fare'} 또는 None"""
    if not (KAKAO_KEY and a_xy and b_xy):
        return None
    try:
        data = _kakao_get("https://dapi.kakao.com/v2/routing/publictraffic",
                          {"start_x": a_xy[0], "start_y": a_xy[1], "end_x": b_xy[0], "end_y": b_xy[1]})
        if data.get("status") != "OK" or not data.get("routes"):
            return None
        best = min(data["routes"], key=lambda r: (r.get("properties") or {}).get("totalTime", 10 ** 9))
        p = best.get("properties") or {}
        legs = []
        for st in best.get("steps") or []:
            sp = st.get("properties") or {}
            mode = _KAKAO_MODE.get(sp.get("type"))
            if not mode:
                continue
            secs = to_int(sp.get("time"))
            if mode == "walk" and secs < 30 and len(best.get("steps") or []) > 1:
                continue                      # 환승 통로 같은 몇 초짜리 도보는 생략
            stops = [str(x.get("name", "")).strip() for x in (sp.get("stops") or []) if isinstance(x, dict)]
            veh = [str(v.get("name", "")).strip() for v in (sp.get("vehicles") or []) if isinstance(v, dict)]
            if mode == "walk":
                label, frm, to = "도보", "", ""
            elif mode == "subway":
                label = veh[0] if veh else "지하철"
                frm = _station_name(stops[0]) if stops else ""
                to = _station_name(stops[-1]) if stops else ""
            else:
                name = veh[0] if veh else ""
                label = (name + "번" if name[-1:].isdigit() else name) if name else "버스"
                frm, to = (stops[0] if stops else ""), (stops[-1] if stops else "")
            legs.append({"mode": mode, "label": label, "from": frm, "to": to, "minutes": max(1, round(secs / 60))})
        if not legs:
            return None
        for i, l in enumerate(legs):          # 도보 구간의 출발·도착은 앞뒤 구간에서 채운다
            if l["mode"] != "walk":
                continue
            l["from"] = legs[i - 1]["to"] if i > 0 else a_name
            l["to"] = legs[i + 1]["from"] if i + 1 < len(legs) else b_name
        minutes = max(1, round(to_int(p.get("totalTime")) / 60))
        if not (1 <= minutes <= 150):
            return None
        fare = to_int((p.get("fare") or {}).get("value"), 0)
        return {"legs": legs, "minutes": minutes, "transfers": to_int(p.get("transfers")), "fare": fare or None}
    except Exception as e:
        print("[WARN] 카카오 길찾기 실패, 기존 방식으로 대체:", e, flush=True)
        return None


_FOOD_CAT_RE = re.compile(r"식사|음식|저녁|점심|식당|국물|디너|런치|카페|디저트|커피|티룸|베이커리")


def kakao_title_ok(name, title):
    """AI 가 준 가게 이름과 카카오 장소 이름이 같은 가게인지.
    짧은 이름(2글자 이하)은 완전히 같을 때만 (녁 ≠ 녁녁식당, OU ≠ OU-ENKorea),
    그 외에는 핵심 단어가 들어 있고 이름 길이가 너무 다르지 않을 때만 인정한다."""
    sq, st = _squash(name), _squash(title)
    if not sq or not st:
        return False
    if sq == st:
        return True
    if len(sq) < 3 or len(st) < 3:
        return False
    if not name_matches_title(name, title):
        return False
    return min(len(sq), len(st)) / max(len(sq), len(st)) >= 0.5


def verify_places_kakao(timeline, hub_xy):
    """AI가 제안한 장소가 실제 있는지 카카오 장소검색으로 확인. (거점 주변 10km 안에서 이름이 맞는 곳)
    맞으면 verified=ok + 카카오 장소 링크(kakao_url) + 정확한 주소로 교체.
    ※ '지도에 등록된 곳'이라는 뜻이지 '지금 영업 중'을 보증하진 않는다.
    AI가 준 네이버 플레이스 ID 는 믿을 수 없어 항상 버린다(카카오 확인이 안 되면 카카오맵 이름 검색 링크로 대체).
    못 찾으면 검색을 최대 3가지 방식으로 시도하고, 그래도 없으면 후보 이름을 로그에 남긴다."""
    from concurrent.futures import ThreadPoolExecutor
    for t in timeline:
        t["naver_place_id"] = ""
    if not (KAKAO_KEY and hub_xy):
        return False
    stats = {"ok": 0}

    def check(t):
        name = str(t.get("place_or_action", "")).strip()
        if not name:
            return None, []
        want_food = bool(_FOOD_CAT_RE.search(str(t.get("category", ""))))
        gu = (re.search(r"[가-힣]{1,5}구(?![가-힣])", str(t.get("address", ""))) or [None])[0]
        base = {"size": 15, "x": hub_xy[0], "y": hub_xy[1], "radius": 10000}
        tries = [dict(base, query=name)]
        if want_food:   # 같은 이름의 다른 업종(공간대여 등)에 밀리지 않게 음식점/카페만 따로 한 번 더
            tries.append(dict(base, query=name, category_group_code="FD6"))
            tries.append(dict(base, query=name, category_group_code="CE7"))
        if gu:
            tries.append(dict(base, query=f"{gu} {name}"))
        sq = _squash(name)
        seen, titles, errors = set(), [], 0
        for params in tries:
            try:
                docs = _kakao_get("https://dapi.kakao.com/v2/local/search/keyword.json", params).get("documents") or []
                stats["ok"] += 1
            except Exception as e:
                errors += 1
                print("[WARN] 카카오 장소 확인 실패:", name, e, flush=True)
                continue
            good = []
            for d in docs:
                if d.get("id") in seen:
                    continue
                seen.add(d.get("id"))
                titles.append(d.get("place_name", ""))
                if want_food and d.get("category_group_code") not in ("FD6", "CE7"):
                    continue    # 식사·카페 일정인데 음식점/카페가 아닌 곳은 같은 이름이어도 다른 곳
                if kakao_title_ok(name, d.get("place_name", "")):
                    good.append(d)
            if good:
                # 이름이 정확히 같은 곳을 먼저, 그다음 거점에서 가까운 곳
                return min(good, key=lambda d: (_squash(d.get("place_name", "")) != sq, to_int(d.get("distance"), 10 ** 9))), titles
        if errors == len(tries):
            titles = ["(카카오 호출 전부 실패)"]
        return None, titles

    with ThreadPoolExecutor(max_workers=3) as ex:
        found = list(ex.map(check, timeline))
    for t, (d, titles) in zip(timeline, found):
        if d:
            print(f"[PLACE] {t.get('place_or_action')}: 확인 ({d.get('place_name')} / {d.get('category_name', '')})", flush=True)
        else:
            print(f"[PLACE] {t.get('place_or_action')}: 카카오 지도에서 못 찾음 / 검색된 후보: {', '.join(titles[:8]) or '없음'}", flush=True)
        if not d:
            continue
        t["id_ok"] = True
        url = str(d.get("place_url", "")).replace("http://", "https://", 1)
        if url.startswith("https://place.map.kakao.com/"):
            t["kakao_url"] = url
        addr = (d.get("road_address_name") or d.get("address_name") or "").strip()
        if addr:
            t["address"] = addr[:100]
    return stats["ok"] > 0     # 카카오 호출이 하나라도 성공했는가 (전부 실패면 '못 찾음'을 믿을 수 없다)


def _is_venue(t):
    """지도에서 찾을 수 있는 '장소' 일정인지 (이동·도보 같은 일정 제외)"""
    return bool(str(t.get("place_or_action", "")).strip()) and not re.search(r"이동|교통|지하철|버스|도보|환승|출발|도착", str(t.get("category", "")))


def unverified_names(timeline):
    return [t["place_or_action"] for t in timeline if _is_venue(t) and not t.get("kakao_url")]


def ensure_kakao_places(timeline, hub_xy):
    """AI 재요청 후에도 카카오 지도에 안 뜨는 장소는, 거점 근처(1~2km)에서 카카오에 실제 등록된 같은 종류의 가게로 서버가 교체한다.
    -> 화면에 나가는 장소는 항상 카카오 지도에서 확인된 곳. (교체할 곳을 못 찾으면 그대로 두고 '영업 확인 필요'로 남는다)"""
    if not (KAKAO_KEY and hub_xy):
        return
    used = {_squash(t.get("place_or_action")) for t in timeline}
    for idx, t in enumerate(timeline):
        if not _is_venue(t) or t.get("kakao_url"):
            continue
        c = str(t.get("category", ""))
        if re.search(r"카페|디저트|커피|티룸|베이커리", c):
            queries, kind = [("카페", "CE7")], "카페"
        elif _FOOD_CAT_RE.search(c):
            queries, kind = [("맛집", "FD6")], "식당"
        else:
            queries, kind = [("전시", "CT1"), ("공원", "AT4"), ("서점", None), ("보드게임카페", None)], "장소"
        pick = None
        for radius in (1000, 2000):
            for q, code in queries:
                try:
                    params = {"query": q, "size": 15, "x": hub_xy[0], "y": hub_xy[1], "radius": radius, "sort": "distance"}
                    if code:
                        params["category_group_code"] = code
                    docs = _kakao_get("https://dapi.kakao.com/v2/local/search/keyword.json", params).get("documents") or []
                except Exception as e:
                    print("[WARN] 카카오 대체 장소 검색 실패:", q, e, flush=True)
                    continue
                for d in docs:
                    url = str(d.get("place_url", "")).replace("http://", "https://", 1)
                    if url.startswith("https://place.map.kakao.com/") and _squash(d.get("place_name")) not in used:
                        pick = (d, url)
                        break
                if pick:
                    break
            if pick:
                break
        if not pick:
            print(f"[PLACE] {t.get('place_or_action')}: 대체할 카카오 장소도 못 찾음", flush=True)
            continue
        d, url = pick
        old = t.get("place_or_action")
        used.add(_squash(d.get("place_name")))
        t["place_or_action"] = d.get("place_name", "")[:60]
        t["kakao_url"] = url
        t["id_ok"] = True
        t["verified"] = "ok"
        t["substituted"] = True
        addr = (d.get("road_address_name") or d.get("address_name") or "").strip()
        t["address"] = addr[:100]
        t["reasoning"] = f"AI가 추천한 '{old}'은(는) 카카오 지도에서 확인되지 않아, 거점 가까이에 카카오 지도에 등록된 {kind}로 바꿨어요."
        if idx + 1 < len(timeline) and isinstance(timeline[idx + 1].get("move"), dict):
            timeline[idx + 1]["move"]["from"] = t["place_or_action"]    # '○○에서 도보 N분' 문구의 이름도 새 가게로
        print(f"[PLACE] {old} -> 카카오 지도 등록 장소로 교체: {t['place_or_action']}", flush=True)


def drop_unverified(timeline):
    """교체도 못 한 장소(카카오 지도에서 확인 안 되는 곳)는 일정에서 뺀다. 애매한 장소를 화면에 내보내지 않기 위해서.
    남는 일정이 하나도 없게 되면 그대로 둔다. 빠진 자리의 '어디서 오는지' 이름은 바로 앞 장소로 바로잡는다."""
    keep = [t for t in timeline if not (_is_venue(t) and not t.get("kakao_url"))]
    if not keep or len(keep) == len(timeline):
        return timeline
    for t in timeline:
        if t not in keep:
            print(f"[PLACE] {t.get('place_or_action')}: 카카오 지도에서 확인 못 해 일정에서 뺌", flush=True)
    for i in range(1, len(keep)):
        if isinstance(keep[i].get("move"), dict):
            keep[i]["move"]["from"] = keep[i - 1].get("place_or_action", keep[i]["move"].get("from", ""))
    return keep


# ================================================================ 1단계: 거점 (서버가 계산, AI는 후보 중 선택)

def hub_pretty(name):
    return f"{name}역"


def build_hub_prompt(cond_lines, rows):
    table = "\n".join(
        f"- {hub_pretty(r['name'])} | 나 약 {r['a_min']}분(환승 {r['a_tr']}회) | 상대 약 {r['b_min']}분(환승 {r['b_tr']}회)"
        f" | {'번화 상권' if r['commercial'] else '일반'}"
        for r in rows)
    schema = {
        "hub_station": "후보 목록에 있는 역 이름 그대로 (예: 건대입구역)",
        "hub_reasoning": "고른 이유 2문장 이내. 두 사람의 이동 시간이 비슷한지, 상권·분위기가 목적에 맞는지로 설명하되 '분' 단위 숫자는 절대 쓰지 마세요 (실제 이동 시간은 화면의 경로 카드가 따로 보여줍니다).",
    }
    return f"""당신은 서울에서 만나는 두 사람의 만남 거점을 고르는 'MidPick' AI 플래너입니다.
반드시 순수 JSON 객체만 출력하세요.

[입력 조건]
{chr(10).join(cond_lines)}

[서버가 지하철 노선도로 계산한 거점 후보 — 반드시 이 목록 안에서만 하나 고르세요]
(표의 시간은 서버가 계산한 예상 이동 시간입니다. 숫자를 바꾸거나 새로 만들지 마세요.)
{table}

[규칙]
1. 두 사람의 이동 시간이 비슷하고 짧으며 환승이 적은 역을 우선하세요.
2. 시간 차이가 몇 분 안 나면 만남 목적·분위기·선호 음식에 어울리는 상권을 우선하세요.
3. 표에 없는 정보(노선, 소요 시간)는 말하지 마세요.

[출력 JSON 형식]
{json.dumps(schema, ensure_ascii=False, indent=2)}
"""


def pick_hub(raw, rows):
    text = str(raw.get("hub_station", ""))
    names = {r["name"] for r in rows}
    found = subway.resolve_station(text)
    return found if found in names else None


def clock(minutes):
    minutes = max(0, int(minutes))
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def departure_time(start_min, travel_min):
    """만남 시작 - (이동 시간 + 집→역 여유), 5분 단위로 내림"""
    d = start_min - travel_min - HOME_BUFFER_MIN
    return clock((d // 5) * 5)


# ================================================================ 2단계: 코스 (AI가 장소를 제안, 서버가 검증)

def build_course_prompt(cond_lines, budget, hub, window, problems=None):
    schema = {
        "timeline": [
            {"time_range": "HH:MM ~ HH:MM", "category": "식사 | 카페 | 액티비티 중 하나",
             "place_name": "거점 도보권에 실제로 존재하는 매장·장소의 정확한 상호명",
             "address": "그 지점의 도로명주소(예: 서울 용산구 한강대로 405). 검색으로 확인한 것만, 모르면 빈 문자열",
             "naver_place_id": "구글 검색 결과에서 그 가게의 네이버 플레이스 주소(map.naver.com/p/entry/place/숫자, m.place.naver.com/…/숫자, naver.me 아님)를 실제로 본 경우에만 그 숫자 ID. 못 봤거나 확실하지 않으면 반드시 빈 문자열",
             "estimated_cost": 0, "reasoning": "이 장소를 고른 이유 (조건 반영)",
             "move": {"mode": "walk | bus | subway 중 하나", "minutes": 5,
                      "from": "바로 앞 장소 이름 (첫 일정이면 거점 역 이름)", "label": "도보 또는 버스 번호/호선(예: 7011번, 2호선)"}}
        ],
        "transit": {
            "me": {"legs": [{"mode": "walk | bus | subway 중 하나", "label": "도보 / 405번 / 4호선", "from": "출발지 또는 정류장·역", "to": "정류장·역", "minutes": 5}], "transfers": 0},
            "friend": {"legs": [{"mode": "subway", "label": "2호선", "from": "역", "to": "역", "minutes": 10}], "transfers": 0},
        },
        "constraint_checks": [{"constraint": "조건명", "satisfied": True, "note": "확인 내용"}],
        "tips": ["방문 팁"],
    }
    prompt = f"""당신은 서울에서 만나는 두 사람의 만남 코스를 짜는 'MidPick' AI 플래너입니다.
반드시 순수 JSON 객체만 출력하세요(설명·마크다운 코드블록 없이 {{ 로 시작해 }} 로 끝).

[입력 조건]
{chr(10).join(cond_lines)}

[이미 정해진 만남 거점]
{hub_pretty(hub)} (출발 이동은 서버가 계산했으니 신경 쓰지 마세요)

[필수 규칙]
1. 만나는 시간({window}) 정각에 첫 일정을 시작하고 종료 시각 정각에 마지막 일정을 끝내세요. 각 항목의 시작 시각은 바로 앞 항목의 종료 시각과 같게 빈틈없이 이어 붙이세요. 시간이 겹치거나 만남 시간 밖의 시각을 쓰면 안 됩니다. 이동 항목은 넣지 말고 장소 일정만 쓰세요.
2. place_name 에는 {hub_pretty(hub)} 도보 10분 안쪽에 '지금 실제로 영업 중'인 매장·장소의 정확한 상호명만 적으세요. 구글 검색으로 해당 지점이 그 역 근처에 실제 있는지 반드시 확인하고, 확인되지 않은 곳은 절대 쓰지 마세요. 특히 영화관·백화점·체인점 지점은 그 역 근처에 실제로 있을 때만 쓰고, 없으면 다른 활동(공원, 산책로, 전시, 서점, 보드게임카페 등 확인된 곳)으로 대체하세요. 지점명은 '스타벅스 당산역점'처럼 검색으로 확인한 이름 그대로 쓰고, '인근 카페' 같은 일반 명사는 쓰지 마세요. 같은 이름의 지점이 여러 곳일 수 있으므로 address 에 그 지점의 도로명주소를 검색 결과 그대로 적으세요(지어내지 말고, 확인 못 하면 빈 문자열). 상호는 약칭·영문 줄임말(예: DDP)을 쓰지 말고 카카오맵에 등록된 정식 상호 그대로 쓰세요. 건물 안에 시설이 여러 개인 대형 복합시설(안내데스크·고객센터 등이 따로 검색되는 곳)은 피하고, 하나의 독립된 매장·장소를 고르세요. naver_place_id 는 검색 결과에 실제로 나온 네이버 플레이스 주소 안의 숫자를 그대로 옮길 때만 쓰고, 기억이나 추측으로 만든 숫자는 절대 쓰지 마세요(틀린 ID 는 엉뚱한 가게가 열립니다). 확실하지 않으면 빈 문자열이 정답입니다.
3. 못 먹는 음식/알레르기 조건에 맞지 않는 곳은 고르지 마세요. 가게 이름이나 대표 메뉴에 그 재료가 들어가는 곳은 피하세요.
4. estimated_cost 는 2인 합산 정수(원)로 적고, 전체 합계가 {budget}원을 넘지 않게 하세요.
5. 연속한 장소끼리는 가급적 걸어서 15분 이내여야 합니다. 더 멀면 버스·지하철로 이동하세요.
6. (필수) 모든 일정에 move 를 빠짐없이 넣으세요. move 에는 '바로 앞 장소(첫 일정은 거점 역 출구)에서 그 장소까지 오는 이동'의 수단과 소요 분(정수)을 적으세요. 이동 시간은 time_range 안에 포함되므로 시간이 비는 구간을 만들지 마세요.
7. transit 에는 두 사람이 각자 입력한 실제 출발지(건물·시장 등)에서 {hub_pretty(hub)}까지 가는 평소 낮 시간대 경로를 구간(legs)별로 적으세요. 지하철·버스·도보 중 가장 편한 방법을 고르고, 버스 번호가 확실하지 않으면 label 을 "버스"로만 쓰세요. 지어낸 노선 번호 금지. 구간은 2~6개, 마지막 구간의 to 는 {hub_pretty(hub)}. minutes 는 정수, transfers 는 환승 횟수.

[출력 JSON 형식]
{json.dumps(schema, ensure_ascii=False, indent=2)}
"""
    if problems:
        prompt += "\n[직전 결과에서 서버가 찾은 문제 — 아래를 모두 고쳐서 처음부터 다시 만드세요]\n"
        prompt += "\n".join(f"- {p}" for p in problems) + "\n"
    return prompt


def norm_move(mv):
    if not isinstance(mv, dict):
        return None
    mode = str(mv.get("mode", "")).strip().lower()
    minutes = to_int(mv.get("minutes"))
    if mode not in ("walk", "bus", "subway") or not (1 <= minutes <= 90):
        return None
    label = str(mv.get("label", "")).strip()
    return {"mode": mode, "minutes": minutes, "from": str(mv.get("from", "")).strip(),
            "label": label if mode != "walk" and label else {"walk": "도보", "bus": "버스", "subway": "지하철"}[mode]}


def norm_place_id(v):
    """네이버 플레이스 ID: 숫자 6~12자리만 인정, 아니면 빈 문자열"""
    m = re.search(r"\d{6,12}", str(v or ""))
    return m.group(0) if m else ""


def normalize_course(raw):
    """AI 응답을 화면 모양으로 정리. -> (timeline, problems)"""
    raw_tl = raw.get("timeline")
    if not isinstance(raw_tl, list) or not raw_tl:
        return None, ["timeline 이 비어 있어요."]
    problems, timeline, seen = [], [], set()
    for item in raw_tl:
        if not isinstance(item, dict):
            continue
        name = str(item.get("place_name", item.get("place_or_action", ""))).strip()
        if not name:
            problems.append("장소 이름이 비어 있는 일정이 있어요.")
            continue
        if name in seen:
            problems.append(f"'{name}'을(를) 두 번 썼어요. 서로 다른 장소를 고르세요.")
        seen.add(name)
        if norm_move(item.get("move")) is None:
            problems.append(f"'{name}' 일정에 move(바로 앞 장소에서 오는 이동 수단과 소요 분)가 없어요. 모든 일정에 반드시 넣으세요.")
        timeline.append({
            "time_range": str(item.get("time_range", "")),
            "category": str(item.get("category", "기타")),
            "place_or_action": name,
            "address": str(item.get("address", "")).strip()[:100],
            "naver_place_id": norm_place_id(item.get("naver_place_id")),
            "estimated_cost": to_int(item.get("estimated_cost")),
            "reasoning": str(item.get("reasoning", "")),
            "move": norm_move(item.get("move")),
        })
    if not timeline:
        return None, problems or ["유효한 일정이 없어요."]
    return timeline, problems


def evaluate(timeline, departures, window, avoid, budget, name_problems):
    hard, soft = verify.check_timeline(timeline, departures, window)
    food = verify.scan_food(timeline, avoid)
    total = sum(t["estimated_cost"] for t in timeline)
    problems = list(name_problems) + list(hard)
    for term, place, kw in food:
        problems.append(f"'{place}'은(는) 못 먹는 음식({term}) 관련 단어('{kw}')가 들어 있어요. 다른 곳으로 바꾸세요.")
    if total > budget:
        problems.append(f"총 지출 {total}원이 예산 {budget}원을 넘어요. 예산 안으로 줄이세요.")
    return {"problems": problems, "name_problems": list(name_problems), "hard": hard, "soft": soft,
            "food": food, "total": total}


# ================================================================ 화면용 조건 확인 목록

def build_checks(ev, ctx):
    checks = []
    budget, avoid = ctx["budget"], ctx["avoid"]

    checks.append({
        "constraint": "예산 범위 확인", "satisfied": ev["total"] <= budget, "source": "server",
        "note": f"총 예상 지출 {ev['total']:,}원 / 예산 {budget:,}원",
    })

    h = ctx["hub_row"]
    checks.append({
        "constraint": "거점 선정", "satisfied": True, "source": "server",
        "note": (f"서버가 지하철 노선도로 두 사람의 이동 시간을 계산해 공평한 후보 {ctx['hub_count']}곳을 뽑았고, "
                 f"AI가 그중 {hub_pretty(ctx['hub'])}을 골랐어요. (나 약 {h['a_min']}분 · 상대 약 {h['b_min']}분)"
                 + (" AI가 후보 밖을 말해 서버가 1순위로 바로잡았어요." if ctx["hub_fixed"] else "")),
    })

    for who, start, r in (("나", ctx["my_station"], ctx["route_me"]), ("상대", ctx["friend_station"], ctx["route_fr"])):
        checks.append({
            "constraint": f"{who} 이동: {start}역 → {hub_pretty(ctx['hub'])}", "satisfied": True, "source": "server",
            "note": f"약 {r['minutes']}분 · 환승 {r['transfers']}회 (예상 시간이라 실제와 몇 분 차이 날 수 있어요)",
        })

    checks.append({
        "constraint": "출발 시각", "satisfied": True, "source": "server",
        "note": f"서버가 이동 시간 + 집에서 역까지 여유 {HOME_BUFFER_MIN}분을 더해 역산했어요.",
    })

    if ev["hard"]:
        for msg in ev["hard"][:3]:
            checks.append({"constraint": "시간표 검증", "satisfied": False, "source": "server", "note": msg})
    else:
        note = "시간 범위·겹침을 서버가 계산했고 문제가 없어요."
        if ev["soft"]:
            note += " 참고: " + " / ".join(ev["soft"][:2])
        checks.append({"constraint": "시간표 검증", "satisfied": True, "source": "server", "note": note})

    for msg in ev["name_problems"][:3]:
        checks.append({"constraint": "장소 이름 검증", "satisfied": False, "source": "server", "note": msg})

    for term in avoid:
        hits = [x for x in ev["food"] if x[0] == term]
        if hits:
            _, place, kw = hits[0]
            checks.append({"constraint": f"못 먹는 음식: {term}", "satisfied": False, "source": "server",
                           "note": f"'{place}'에 '{kw}'가 들어 있어요. 직접 확인해 주세요."})
        else:
            checks.append({"constraint": f"못 먹는 음식: {term}", "satisfied": True, "source": "server",
                           "note": "장소 이름의 키워드 검사를 통과했어요. (메뉴까지 확인하는 건 아니에요)"})

    checks.append({
        "constraint": "가게 실존 여부", "satisfied": None, "source": "missing",
        "note": "가게 이름은 AI가 제안한 것이라 서버가 확인하지 못해요. 시간표의 '지도 보기'로 확인하세요.",
    })

    if ctx["retried"]:
        checks.append({"constraint": "서버 검증 후 재요청", "satisfied": True, "source": "server",
                       "note": "첫 결과에서 문제를 발견해 AI에게 고치도록 한 번 다시 요청했어요."})

    for c in ctx["ai_checks"]:
        if isinstance(c, dict) and c.get("constraint"):
            checks.append({
                "constraint": str(c.get("constraint")),
                "satisfied": bool(c.get("satisfied", True)),
                "source": "ai",
                "note": str(c.get("note", "")),
            })
    return checks


# ================================================================ 라우트

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/generate", methods=["POST"])
def generate_itinerary():
    started = time.time()
    deadline = started + TOTAL_BUDGET_SEC

    data = request.get_json(silent=True) or {}
    my_start = str(data.get("my_start", "")).strip()
    friend_start = str(data.get("friend_start", "")).strip()
    time_window = str(data.get("time_window", "")).strip()
    date_str = str(data.get("date", "")).strip()
    constraints = str(data.get("constraints", "")).strip()

    try:
        budget = int(str(data.get("budget", "")).strip())
    except ValueError:
        return jsonify({"error": "예산은 숫자로 입력해주세요."}), 400

    if not all([my_start, friend_start, time_window]) or budget <= 0:
        return jsonify({"error": "출발지, 시간, 예산을 모두 입력해주세요."}), 400
    if not API_KEY:
        return jsonify({"error": ".env 파일에 GEMINI_API_KEY가 없습니다."}), 500

    window = verify.parse_range(time_window)
    if not window:
        return jsonify({"error": "만나는 시간 형식을 읽을 수 없어요. 예: 14:00 ~ 18:00"}), 400

    # 서울 지하철역 찾기 (못 찾으면 서울 밖이거나 역 이름이 없는 입력)
    my_station = find_station(my_start, deadline)
    friend_station = find_station(friend_start, deadline)
    for label, text, st in (("내 출발지", my_start, my_station), ("상대 출발지", friend_start, friend_station)):
        if st is None:
            return jsonify({"error": f"{label} '{text}'에서 서울 지하철역을 찾지 못했어요. "
                                     f"MidPick은 서울 안에서만 쓸 수 있어요. 가까운 지하철역 이름을 넣어주세요 (예: 경복궁역, 성수역)."}), 400
    if my_station == friend_station:
        return jsonify({"error": "두 사람의 출발역이 같아요. 서로 다른 역을 입력해주세요."}), 400

    purpose = str(data.get("purpose", "")).strip()
    walk = str(data.get("walk", "")).strip()
    cuisines = clean_list(data.get("cuisines"))
    avoid = clean_list(data.get("avoid"))
    setting = str(data.get("setting", "")).strip()
    intensity = str(data.get("intensity", "")).strip()
    moods = clean_list(data.get("moods"))

    cond_lines = [
        f"- 내 출발지: {my_start} ({my_station}역)",
        f"- 상대 출발지: {friend_start} ({friend_station}역)",
        f"- 날짜: {date_str or '미지정'}",
        f"- 만나는 시간: {time_window}",
        f"- 총 예산 (2인 합산): {budget}원",
    ]
    if purpose:
        cond_lines.append(f"- 만남 목적: {purpose}")
    if walk:
        cond_lines.append(f"- 도보 이동: {walk}")
    if cuisines:
        cond_lines.append(f"- 선호 음식: {', '.join(cuisines)}")
    if avoid:
        cond_lines.append(f"- 못 먹는 음식/알레르기(절대 제외): {', '.join(avoid)}")
    if setting:
        cond_lines.append(f"- 활동 장소: {setting}")
    if intensity:
        cond_lines.append(f"- 활동 강도: {intensity}")
    if moods:
        cond_lines.append(f"- 분위기: {', '.join(moods)}")
    if constraints:
        cond_lines.append(f"- 추가 요구사항: {constraints}")

    # ---- 1단계: 서버가 노선도로 거점 후보를 뽑고, AI가 그중 하나를 고른다
    rows = subway.shortlist(my_station, friend_station, HUB_CANDIDATES)
    if not rows:
        return jsonify({"error": "두 출발역 사이를 이어주는 지하철 경로를 찾지 못했어요."}), 500
    try:
        hub_raw = call_gemini(build_hub_prompt(cond_lines, rows), deadline)
    except Exception as e:
        return jsonify({"error": str(e)}), 503

    hub = pick_hub(hub_raw, rows)
    hub_fixed = hub is None
    if hub_fixed:  # 후보 밖의 역을 말하면 서버가 1순위로 바로잡는다
        hub = rows[0]["name"]
    hub_row = next(r for r in rows if r["name"] == hub)

    base_me = subway.route(my_station, hub)
    base_fr = subway.route(friend_station, hub)

    # 카카오맵으로 실제 대중교통 경로 조회 (출발지 이름 -> 좌표 -> 경로). 실패하면 아래에서 기존 방식으로 대체
    kk = {"me": None, "friend": None}
    hub_xy = None
    if KAKAO_KEY:
        hub_xy = kakao_geocode(hub_pretty(hub), subway_only=True)
        for key, text, st in (("me", my_start, my_station), ("friend", friend_start, friend_station)):
            start_xy = kakao_geocode(text) or kakao_geocode(_station_name(st), subway_only=True)
            kk[key] = kakao_transit(start_xy, hub_xy, text, hub_pretty(hub))

    def apply_transit(raw_course):
        """사람마다 카카오 실제 경로 > AI 경로 > 지하철 노선도 계산 순으로 사용. -> dict"""
        ai = parse_ai_transit(raw_course.get("transit")) if isinstance(raw_course, dict) else None
        routes, legs, transit, src = {}, {}, {}, {}
        for key, base in (("me", base_me), ("friend", base_fr)):
            if kk[key]:
                k = kk[key]
                routes[key] = dict(base, minutes=k["minutes"], transfers=k["transfers"], fare=k["fare"])
                legs[key], src[key] = k["legs"], "kakao"
            elif ai:
                routes[key] = dict(base, minutes=ai[key]["minutes"], transfers=ai[key]["transfers"], fare=None)
                legs[key], src[key] = ai[key]["legs"], "ai"
            else:
                routes[key] = dict(base, fare=None)
                legs[key], src[key] = subway_legs(base), "subway"
            transit[key] = [f"{l['label']} {l['from']} → {l['to']} ({l['minutes']}분)" for l in legs[key]]
        return {"route_me": routes["me"], "route_fr": routes["friend"], "legs": legs, "transit": transit,
                "legs_ai": "ai" in src.values(), "src": src,
                "departures": {"me": departure_time(window[0], routes["me"]["minutes"]),
                               "friend": departure_time(window[0], routes["friend"]["minutes"])}}

    # ---- 2단계: 코스 생성 + 서버 검증 (문제가 있으면 한 번만 고치게 한다)
    verify_ok_flag = {"ok": False}     # 마지막 카카오 확인에서 호출이 하나라도 성공했는지

    def make_and_check(problems_for_ai=None):
        raw = call_gemini(build_course_prompt(cond_lines, budget, hub, time_window, problems_for_ai), deadline, search=True)
        tl, name_p = normalize_course(raw)
        if tl is None:
            return raw, None, {"problems": name_p}
        kakao_worked = verify_places_kakao(tl, hub_xy)
        verify_ok_flag["ok"] = bool(kakao_worked)
        name_p = list(name_p) + mark_grounding(tl, raw.get("_grounding"))
        if kakao_worked:   # 카카오 지도에서 안 뜬 장소는 문제로 보고 AI 에게 다른 곳으로 바꾸게 한다
            name_p += [f"'{n}'은(는) 카카오맵 검색에 나오지 않았어요. 카카오맵에 실제 등록되어 있고 정식 상호가 확실한 다른 가게로 바꾸세요." for n in unverified_names(tl)]
        return raw, tl, evaluate(tl, apply_transit(raw)["departures"], time_window, avoid, budget, name_p)

    try:
        raw, timeline, ev = make_and_check()
    except Exception as e:
        return jsonify({"error": str(e)}), 503

    retried = False
    if ev["problems"] and time.time() - started < RETRY_ONLY_BEFORE:
        try:
            raw2, tl2, ev2 = make_and_check(ev["problems"])
            if tl2 is not None and (timeline is None or len(ev2["problems"]) < len(ev["problems"])):
                raw, timeline, ev = raw2, tl2, ev2
                retried = True
        except Exception as e:
            print("[WARN] 재요청 실패, 1차 결과 사용:", e, flush=True)

    if timeline is None:
        return jsonify({"error": "AI가 올바른 시간표를 만들지 못했습니다. 다시 눌러주세요."}), 500
    if unverified_names(timeline):
        ensure_kakao_places(timeline, hub_xy)
        if unverified_names(timeline):
            timeline = drop_unverified(timeline)
        ev["total"] = sum(t["estimated_cost"] for t in timeline)
    # 마지막 관문: 카카오 지도에서 확인된 장소만 내보낸다. 하나라도 미확인이 남으면(카카오 호출 실패 등) 결과를 내지 않고 다시 시도하게 한다
    if not timeline or unverified_names(timeline):
        print("[PLACE] 카카오 확인을 끝내지 못해 결과를 내보내지 않음 (키/네트워크/쿼터 확인)", flush=True)
        return jsonify({"error": "카카오 지도에서 장소를 확인하지 못했어요. 잠시 후 다시 눌러주세요."}), 503

    T = apply_transit(raw)
    t_src = T["src"]
    route_me, route_fr, legs, transit, legs_ai, departures = (T["route_me"], T["route_fr"], T["legs"], T["transit"], T["legs_ai"], T["departures"])
    ai_checks = raw.get("constraint_checks") if isinstance(raw.get("constraint_checks"), list) else []
    ctx = {
        "budget": budget, "avoid": avoid, "hub": hub, "hub_row": hub_row, "hub_count": len(rows),
        "hub_fixed": hub_fixed, "my_station": my_station, "friend_station": friend_station,
        "route_me": route_me, "route_fr": route_fr, "retried": retried, "ai_checks": ai_checks,
    }
    checks = build_checks(ev, ctx)

    hub_reasoning = str(hub_raw.get("hub_reasoning", ""))
    if re.search(r"\d\s*분", hub_reasoning):   # AI가 분 숫자를 쓰면 카드 숫자와 어긋나므로 실제 값으로 대체
        hub_reasoning = f"{hub_pretty(hub)}은 나 약 {route_me['minutes']}분, 상대 약 {route_fr['minutes']}분이면 도착할 수 있는 거점이에요."

    result = {
        "hub_station": hub_pretty(hub),
        "hub_reasoning": hub_reasoning,
        "departures": departures,
        "transit_routes": transit,
        "transit_legs": legs,
        "transit_ai": legs_ai,
        "transit_src": t_src,
        "transit_totals": {"me": {"minutes": route_me["minutes"], "transfers": route_me["transfers"], "fare": route_me.get("fare")},
                           "friend": {"minutes": route_fr["minutes"], "transfers": route_fr["transfers"], "fare": route_fr.get("fare")}},
        "timeline": timeline,
        "constraint_checks": checks,
        "tips": [str(t) for t in raw.get("tips", [])[:3]] if isinstance(raw.get("tips"), list) else [],
        "total_estimated_cost": ev["total"],
        "budget": budget,
        "over_budget": ev["total"] > budget,
        "_cached": False,
        "_sample": False,
        "_retried": retried,
    }

    try:
        conn = get_db()
        conn.execute(
            "INSERT INTO itineraries (my_start, friend_start, time_window, budget, constraints, result_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (my_start, friend_start, time_window, budget, constraints, json.dumps(result, ensure_ascii=False), datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        print("[WARN] DB 저장 실패:", e, flush=True)

    return jsonify(result)


@app.route("/api/history", methods=["GET"])
def get_history():
    conn = get_db()
    rows = conn.execute(
        "SELECT id, my_start, friend_start, time_window, budget, result_json, created_at FROM itineraries ORDER BY id DESC LIMIT 10"
    ).fetchall()
    conn.close()

    history = []
    for r in rows:
        try:
            res = json.loads(r["result_json"])
            if any(_is_venue(t) and not t.get("kakao_url") for t in res.get("timeline", [])):
                continue    # 카카오 확인이 안 된 장소가 섞인 예전 결과는 숨긴다
            history.append({
                "id": r["id"],
                "my_start": r["my_start"],
                "friend_start": r["friend_start"],
                "time_window": r["time_window"],
                "budget": r["budget"],
                "result": res,
                "created_at": r["created_at"],
            })
        except Exception:
            continue
    return jsonify(history)


@app.route("/api/history/<int:item_id>", methods=["DELETE"])
def delete_history(item_id):
    conn = get_db()
    conn.execute("DELETE FROM itineraries WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(debug=True)