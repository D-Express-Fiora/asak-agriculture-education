# data

프로젝트에서 사용하는 데이터 파일 및 디렉토리입니다.

## 디렉토리 구성

| 디렉토리 | 설명 |
|----------|------|
| **농사로/** | 농사로에서 수집한 작물 정보 (예: `nongsaro_crops.csv`) |
| **농업교육포털/** | 농업교육포털에서 수집·가공한 강의 정보 (전체강의, 정규강좌, 집합교육, 축산제외, 분류매핑 CSV/JSON 등). 크롤링 직후·전처리된 CSV(standard_courses, offline_courses 및 _processed)도 포함. 서비스에서는 `농업포털_축산제외.csv`를 주로 사용 |
| **NCS/** | NCS(국가직무능력표준) 농림어업 분류체계 데이터. 강의 엔티티와 곡물 등 다른 엔티티를 연결하는 위계·매핑에 사용 (예: NCS.xls, NCS.csv) |
| **ontology/** | **핵심 온톨로지** – 서비스에서 실제로 로드하는 TTL 파일들의 최종본 (schema, Education, Entity_*, Education_to_*, Crop_to_*, NCS 등) |
| **ontology_json/** | 각 엔티티 간 관계를 나타내는 TTL의 **이전 단계 JSON** (Education_to_Crop, Education_to_Topic 등). TTL 생성/검증용 |
| **course_keyword_pipeline/** | 농업교육포털 강의명·교육목표·교육내용에서 **키워드 추출 → 토픽, 농업기술, 재배방식, 곡물 등 엔티티로 분류**한 결과 (course_keywords, course_entities_mapped, entities_by_type, entities_*.csv 등) |

## 루트 data/ 직하위 파일

- `lecture_class_crop_similarity_result.csv`: 강의–작물 유사도 등 커리큘럼 추천에 사용하는 CSV (core에서 참조)
