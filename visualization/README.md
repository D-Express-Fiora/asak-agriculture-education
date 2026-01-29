# visualization

온톨로지 TTL 파일을 이용한 **지식그래프 시각화** 코드입니다.

## 구성

- **visualization.py**  
  - `data/ontology/` 내 TTL 파일들을 읽어 **pyvis**로 인터랙티브 네트워크 그래프를 생성합니다.  
  - 출력: `ontology_class_color.html` (클래스별 색상·필터 등 적용)

- **ontology_class_color.html**  
  - 생성된 HTML 시각화 결과. 브라우저에서 직접 열어 그래프를 탐색할 수 있습니다.

- **lib/**  
  - HTML에서 사용하는 프론트엔드 라이브러리 (tom-select, bindings/utils.js 등).  
  - Streamlit/FastAPI 앱에서는 사용하지 않고, 위 HTML 단독 실행 시에만 필요합니다.

## 실행 방법

프로젝트 루트에서:

```bash
cd visualization
python visualization.py
```

`data/ontology/` 경로가 상대 경로(`../data/ontology/`)로 설정되어 있으므로, `visualization/` 디렉터리에서 실행하는 것을 권장합니다.
