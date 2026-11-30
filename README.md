# MidPick

두 사람의 출발지·시간·예산·취향을 입력하면 서울 지하철 기준 중간 만남 거점과 식사·카페·액티비티 코스를 추천하는 Flask 웹앱입니다.

- AI: Google Gemini API (거점 선택, 코스·장소 추천, 이유 설명)
- 이동 경로·시간·요금, 장소 확인: 카카오맵 API
- 카카오 지도에서 확인된 장소만 화면에 표시

## 실행

```
pip install -r requirements.txt
python app.py
```

프로젝트 폴더에 `.env` 파일을 만들고 아래 두 줄을 넣습니다. (`.env`는 GitHub에 올리지 않습니다)

```
GEMINI_API_KEY=발급받은_키
KAKAO_REST_API_KEY=발급받은_키
```

배포 시에는 배포 사이트의 환경변수 화면에 같은 두 값을 등록하고, 시작 명령은 `gunicorn app:app` 입니다.
