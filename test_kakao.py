"""카카오맵 API 동작 확인용 (MidPick 프로젝트 폴더에서 실행: python test_kakao.py)

.env 에 KAKAO_REST_API_KEY=... 가 있어야 합니다. 키는 출력하지 않습니다.
확인하는 것: ① 장소 이름 -> 좌표(로컬 API)  ② 두 좌표 사이 대중교통 경로(대중교통 경로 조회 API)
"""
import json
import os
import urllib.parse
import urllib.request
import urllib.error

from dotenv import load_dotenv

load_dotenv(encoding="utf-8-sig")
KEY = os.environ.get("KAKAO_REST_API_KEY", "").strip()
if not KEY:
    raise SystemExit(".env 에 KAKAO_REST_API_KEY 가 없어요.")


def get(url, params):
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params),
                                 headers={"Authorization": f"KakaoAK {KEY}"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def geocode(q):
    st, body = get("https://dapi.kakao.com/v2/local/search/keyword.json", {"query": q, "size": 1})
    print(f"[장소검색] {q} -> HTTP {st}")
    if st != 200 or not body.get("documents"):
        print("  실패/결과 없음:", body if st != 200 else "documents 비어 있음")
        return None
    d = body["documents"][0]
    print(f"  {d['place_name']} ({d['address_name']})  x={d['x']} y={d['y']}")
    return d["x"], d["y"]


a = geocode("잠실새내역 2호선")
b = geocode("건대입구역 2호선")
if not (a and b):
    raise SystemExit("좌표를 못 얻어서 중단합니다. 위 오류 메시지를 그대로 보내주세요.")

st, body = get("https://dapi.kakao.com/v2/routing/publictraffic",
               {"start_x": a[0], "start_y": a[1], "end_x": b[0], "end_y": b[1]})
print(f"\n[대중교통 경로] HTTP {st}")
if st != 200:
    print("실패:", body)
    raise SystemExit("위 오류 메시지를 그대로 보내주세요.")

print("status:", body.get("status"), "| 경로 수:", (body.get("properties") or {}).get("total"))
for i, r in enumerate(body.get("routes", [])[:3], 1):
    p = r["properties"]
    print(f"\n경로 {i}: {p.get('type')} · {p.get('totalTime', 0) // 60}분 · 환승 {p.get('transfers')}회 · 요금 {p.get('fare')}")
    for s in r.get("steps", []):
        sp = s["properties"]
        veh = ",".join(v.get("name", "") for v in sp.get("vehicles", []) or [])
        stops = [x.get("name") for x in sp.get("stops", []) or []]
        print(f"  - {sp.get('type'):8} {sp.get('time', 0) // 60:>3}분 {veh} {stops[:1]}→{stops[-1:]}  | {sp.get('guidance')}")

# 응답 구조 확인용 원문 (path 좌표는 길어서 제외)
slim = json.loads(json.dumps(body))
for r in slim.get("routes", []):
    for s in r.get("steps", []):
        s.pop("path", None)
with open("kakao_sample.json", "w", encoding="utf-8") as f:
    json.dump(slim, f, ensure_ascii=False, indent=1)
print("\n원문 저장: kakao_sample.json  (이 파일을 보내주면 돼요. 키는 안 들어 있어요)")