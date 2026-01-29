# scripts

농업교육포털 강의 데이터에서 **키워드 추출** 후 **엔티티 분류**까지 수행하는 스크립트입니다.

## 파이프라인

1. **extract_keywords.py**  
   - 입력: 농업교육포털 강의 CSV (강의명, 교육목표, 교육내용 등)  
   - Gemini API로 **키워드 추출**  
   - 출력: `data/course_keyword_pipeline/course_keywords.json` (및 체크포인트용 partial)

2. **classify_keywords.py**  
   - 입력: `course_keywords.json`  
   - 키워드를 **토픽, 농업기술, 재배방식, 곡물(작물)** 등 엔티티로 분류  
   - 출력: `data/course_keyword_pipeline/`  
     - `course_entities_mapped.json`  
     - `entities_by_type.json`  
     - `entities_crop.csv`, `entities_topic.csv`, `entities_agritech.csv`, `entities_cultivation_mode.csv`

## 실행 예시

```bash
# 1) 키워드 추출 (입력 CSV는 기본값: data/농업교육포털/농업포털_전체강의.csv)
python scripts/extract_keywords.py

# 2) 키워드 → 엔티티 분류 (입력/출력 디렉터리 기본값: data/course_keyword_pipeline)
python scripts/classify_keywords.py
```

환경 변수 `.env`에 `GEMINI_API_KEY`(또는 `GOOGLE_API_KEY`) 설정이 필요합니다.
