# core

실 구동(Streamlit / FastAPI)에서 사용하는 핵심 비즈니스 로직 모듈입니다.

## 모듈 구성

| 모듈 | 설명 |
|------|------|
| **load_graph.py** | RDF/TTL 온톨로지 파일을 로드하여 지식그래프를 구성합니다. `data/ontology/` 내 TTL 파일을 읽어 RDFLib 그래프로 반환합니다. |
| **generate_sparql.py** | 사용자 프로필·질문을 바탕으로 Gemini API를 이용해 SPARQL 쿼리(엔티티 해석·교육 검색 등)를 생성합니다. |
| **execute_sparql.py** | 생성된 SPARQL을 지식그래프에 실행하고, Phase0(엔티티 해석)·Phase1(교육 검색) 결과를 반환합니다. |
| **generate_response.py** | SPARQL 실행 결과와 Evidence를 바탕으로 최종 답변(자연어)을 생성합니다. |
| **curriculum_recommender.py** | 지식그래프·NCS 매핑·강의–작물 유사도 CSV를 활용해 사용자 맞춤 커리큘럼(교육 추천)을 생성합니다. |

## 사용처

- **app/** (`app_streamlit.py`, `app_fastapi.py`)에서 위 모듈들을 import하여 사용합니다.
- 데이터 경로는 프로젝트 루트 기준 `data/ontology/`, `data/lecture_class_crop_similarity_result.csv` 등을 참조합니다.
