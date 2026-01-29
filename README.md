# 아삭이 - 농업 교육 지식그래프 기반 질의응답 및 정보 검색 시스템

**아삭이**는 빅데이터 혁신융합대학사업단의 "온톨로지 및 지식그래프" 과목 수강 및 해커톤을 통해 기획·개발한 **온톨로지 기반의 농업 교육 정보 검색 및 질의응답 서비스**입니다.

RDF/OWL 지식그래프와 GraphRAG(Retrieval-Augmented Generation) 방식을 활용하여, 사용자의 자연어 질문을 SPARQL 쿼리로 변환하고 지식그래프에서 관련 정보를 검색하여 답변을 제공합니다. 또한 사용자 프로필을 기반으로 관련 농업 교육 강의를 검색하고 맞춤형 학습 로드맵을 생성합니다.

## 주요 기능

- **자연어 질의 처리**: 사용자의 자연어 질문을 SPARQL 쿼리로 변환하여 지식그래프에서 정보 검색 및 답변 생성
- **개인 맞춤형 추천**: 사용자 프로필(작물 관심사, 난이도, 재배방식 등) 및 질문 기반 관련 농업 교육 강의 검색
- **커리큘럼 로드맵**: 검색된 강의들을 학습 순서에 맞게 정렬하여 로드맵 제공
- **지식그래프 시각화**: pyvis를 활용한 인터랙티브 그래프 시각화
- **REST API**: FastAPI 기반 백엔드 API 제공

## 기술 스택

- **프론트엔드**: Streamlit
- **백엔드**: FastAPI
- **지식그래프**: RDFLib, RDF/OWL (Turtle 형식)
- **LLM**: Google Gemini API (SPARQL 생성, 응답 생성)
- **시각화**: pyvis

## 프로젝트 구조

```
asak-agriculture-education/
├── app/                    # 메인 애플리케이션
│   ├── app_streamlit.py    # Streamlit UI
│   └── app_fastapi.py      # FastAPI 백엔드
├── core/                   # 핵심 비즈니스 로직
│   ├── load_graph.py       # 지식그래프 로드
│   ├── generate_sparql.py  # SPARQL 쿼리 생성
│   ├── execute_sparql.py   # SPARQL 실행
│   ├── generate_response.py # 응답 생성
│   └── curriculum_recommender.py # 커리큘럼 추천
├── data/                   # 데이터 파일
│   ├── ontology/          # 온톨로지 TTL 파일
│   ├── ontology_json/     # 온톨로지 JSON 파일
│   ├── 농업교육포털/        # 크롤링 및 전처리된 강의 데이터
│   └── course_keyword_pipeline/ # 키워드 추출/분류 결과
├── scripts/                # 데이터 처리 스크립트
│   ├── extract_keywords.py    # 키워드 추출
│   └── classify_keywords.py   # 엔티티 분류
├── crawling/              # 크롤링 코드
├── preprocessing/          # 전처리 노트북
└── visualization/          # 그래프 시각화
```

각 디렉토리별 상세 설명은 해당 디렉토리의 README.md를 참고하세요.

## 설치 및 실행

### 1. 의존성 설치

```bash
pip install -r requirements.txt
```

### 2. 환경 변수 설정

`.env` 파일을 프로젝트 루트에 생성하고 Gemini API 키를 설정합니다:

```bash
cp .env.example .env
# .env 파일을 편집하여 API 키 입력
```

`.env` 파일 내용:
```
GEMINI_API_KEY=your_api_key_here
# 또는
GOOGLE_API_KEY=your_api_key_here
```

### 3. 실행 방법

#### Streamlit UI 실행

```bash
streamlit run app/app_streamlit.py
```

브라우저에서 `http://localhost:8501`로 접속합니다.

#### FastAPI 백엔드 실행

```bash
uvicorn app.app_fastapi:app --reload --port 8000
```

API 문서는 `http://localhost:8000/docs`에서 확인할 수 있습니다.

## 온톨로지 스키마

지식그래프는 다음과 같은 엔티티와 관계로 구성됩니다.

![Schema](assets/schema.png)

### 엔티티 (Classes)

- **Education (ncs:Education)**: 농업 교육 강의 콘텐츠. 강의명, 제공기관, 난이도, 교육방식, URL, 비용, 인정시간, 시작일, 종료일 등의 속성을 가집니다.
- **Crop (ex:Crop)**: 재배 가능한 농작물
- **Topic (ex:Topic)**: 교육 콘텐츠의 주제 분류
- **AgriTech (ex:AgriTech)**: 농업 재배 및 관리 기술
- **CultivationMode (ex:CultivationMode)**: 작물의 재배 환경 및 방식 (시설재배, 노지재배, 수도작, 밭작물 등)
- **NCSCompetency (ncs:NCSCompetency)**: 국가직무능력표준(NCS) 농업 분야 역량 분류 (대분류)
- **NCSUnit (ncs:NCSUnit)**: NCS 역량의 세부 능력단위 (소분류). NCSCompetency의 하위 클래스입니다.

### 관계 (Object Properties)

- **ex:related_to**: Education → (Crop | Topic | AgriTech | CultivationMode) - 교육 콘텐츠가 특정 엔티티와 관련됨
- **ex:requiresCompetency**: Crop → NCSCompetency - 작물 재배에 필요한 NCS 역량
- **ex:hasCultivationMode**: Crop → CultivationMode - 작물이 재배되는 방식
- **rdfs:subClassOf**: NCSUnit → NCSCompetency - NCS 능력단위가 속하는 상위 역량

## 서비스 파이프라인

![Pipeline](assets/pipeline.webp)

1. **그래프 로드**: `data/ontology/` 내 TTL 파일들을 로드하여 RDFLib 그래프 구성
2. **사용자 입력**: 사용자 프로필(작물 관심사, 난이도 등) 및 자연어 질문 입력
3. **SPARQL 생성**: Gemini API를 활용하여 자연어 질문을 SPARQL 쿼리로 변환
4. **SPARQL 실행**: 생성된 쿼리를 지식그래프에 실행하여 관련 엔티티 및 교육 콘텐츠 검색
5. **응답 생성**: 검색 결과를 바탕으로 Gemini API로 자연어 응답 생성
6. **커리큘럼 추천**: 사용자 프로필과 검색된 교육 콘텐츠를 기반으로 맞춤형 학습 로드맵 생성

## 시각화

### 지식그래프 시각화

전체 온톨로지 구조를 네트워크 그래프로 시각화한 결과입니다.

![Graph Visualization](assets/graph_visualized.png)

### 서비스 실행 화면

Streamlit UI의 실제 실행 화면입니다.

![Run Example](assets/run_example.webp)

## 데이터 처리 파이프라인

서비스에 사용되는 데이터는 다음 단계를 거쳐 생성됩니다:

1. **크롤링** (`crawling/`): 농업교육포털에서 강의 정보 수집
2. **전처리** (`preprocessing/`): 크롤링 데이터 정제 및 축산 제외 필터링
3. **키워드 추출** (`scripts/extract_keywords.py`): Gemini API로 강의명·교육목표·교육내용에서 키워드 추출
4. **엔티티 분류** (`scripts/classify_keywords.py`): 추출된 키워드를 Crop, Topic, AgriTech, CultivationMode로 분류
5. **온톨로지 구축**: 분류된 엔티티와 관계를 TTL 형식으로 변환하여 `data/ontology/`에 저장

## Contributors

- 김혜성
- 이수아
- 유도현
- 박성은

## License

Private Project
