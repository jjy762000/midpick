import os
import urllib.request
import urllib.error
import json
from dotenv import load_dotenv

load_dotenv()
api_key = os.environ.get("GEMINI_API_KEY")

url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent?key={api_key}"
data = json.dumps({
    "contents": [{"parts": [{"text": "안녕? 한 단어로만 대답해줘."}]}],
    "generationConfig": {
        "thinkingConfig": {"thinkingBudget": 0}
    }
}).encode("utf-8")

req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})

print("⏳ 테스트 중...")
try:
    with urllib.request.urlopen(req, timeout=30) as res:
        result = json.loads(res.read().decode("utf-8"))
        print("✅ 성공:", result["candidates"][0]["content"]["parts"][0]["text"])
except urllib.error.HTTPError as e:
    print(f"❌ HTTP 에러 ({e.code}):", e.read().decode("utf-8"))
except Exception as e:
    print("❌ 연결/타임아웃 오류:", e)