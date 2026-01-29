from rdflib import Graph, Literal, URIRef, RDF, RDFS
from pyvis.network import Network
import os

# ---------------------------------------------------------
# 1. 파일 로드 (이전과 동일)
# ---------------------------------------------------------
g = Graph()
files = [
    "../data/ontology/Crop_to_CultivationMode.ttl", "../data/ontology/Crop_to_NCS.ttl", "../data/ontology/Cultivation_to_NCS.ttl",
    "../data/ontology/Education_to_Crop.ttl", "../data/ontology/Education_to_AgriTech.ttl", "../data/ontology/Education_to_CultivationMode.ttl", "../data/ontology/Education_to_Topic.ttl",
    "../data/ontology/Education.ttl", "../data/ontology/Entity_AgriTech.ttl", "../data/ontology/Entity_Crop.ttl",
    "../data/ontology/Entity_CultivationMode.ttl", "../data/ontology/Entity_Topic.ttl", "../data/ontology/NCS.ttl"
]
print("📂 온톨로지 파일 로딩 및 분석 중...")
for file in files:
    try:
        g.parse(file, format="turtle")
    except Exception as e:
        print(f"  ⚠️ {file} 로드 패스: {e}")

# ---------------------------------------------------------
# 2. [핵심] 클래스별 색상 정의 (여기서 색깔을 지정하세요!)
# ---------------------------------------------------------
# 딕셔너리 키: 클래스 이름(URI의 뒷부분), 값: (그룹명, 색상코드)
COLOR_MAP = {
    "Crop": ("Crop", "#2ECC71"),            # 작물류: 에메랄드색
    "Education": ("Education", "#3498DB"),  # 교육류: 파란색
    "Competency": ("NCS", "#9B59B6"),       # NCS/역량류: 보라색
    "NCS": ("NCS", "#9B59B6"),              # (혹시 몰라 추가)
    "CultivationMode": ("Mode", "#E67E22"), # 재배방식: 주황색
    "AgriTech": ("Tech", "#95A5A6"),        # 기술/토픽: 회색
    "Topic": ("Topic", "#95A5A6"),
}

DEFAULT_COLOR = ("Other", "#FF6F61") # 정의되지 않은 나머지: 붉은색

# ---------------------------------------------------------
# 3. 색상 결정 로직 (지능형)
# ---------------------------------------------------------
def get_node_style(node_uri):
    node_str = str(node_uri)
    
    # 전략 1: 이 노드가 'rdf:type'으로 가리키는 부모 클래스가 있는지 확인
    # (예: 가을배추 -> rdf:type -> Crop)
    types = list(g.objects(node_uri, RDF.type))
    
    for t in types:
        # 부모 클래스의 이름(예: Crop)만 떼어냄
        type_name = str(t).split("/")[-1].split("#")[-1]
        if type_name in COLOR_MAP:
            return COLOR_MAP[type_name]

    # 전략 2: 노드 자체가 클래스 정의인 경우 (URI 끝이 Crop 등으로 끝남)
    # (예: http://.../Crop)
    suffix = node_str.split("/")[-1].split("#")[-1]
    if suffix in COLOR_MAP:
        return COLOR_MAP[suffix]

    # 전략 3: 그래도 모르면 URI에 포함된 단어로 추측 (Fallback)
    if "ncs" in node_str.lower(): return COLOR_MAP["Competency"]
    if "crop" in node_str.lower(): return COLOR_MAP["Crop"]
    
    return DEFAULT_COLOR

# ---------------------------------------------------------
# 4. 그래프 생성
# ---------------------------------------------------------
net = Network(height="900px", width="100%", bgcolor="#222222", font_color="white", filter_menu=True)
net.force_atlas_2based() # 물리 엔진

nodes_info = {}
all_nodes = set(g.subjects()).union(set(o for o in g.objects() if isinstance(o, URIRef)))

# 노드 생성
for node in all_nodes:
    group_name, color_code = get_node_style(node)
    
    # 라벨링
    label = str(node).split("/")[-1].split("#")[-1]
    for _, _, l in g.triples((node, None, None)):
        if "label" in str(_).lower() and isinstance(l, Literal):
            label = str(l)
            break
            
    # 노드 크기: 클래스(설계도)는 크게, 인스턴스(데이터)는 작게
    size = 25 if node in COLOR_MAP else 15 
    
    net.add_node(str(node), label=label, title=str(node), color=color_code, group=group_name, size=size)

# 엣지 생성
for s, p, o in g:
    if isinstance(o, URIRef):
        p_label = str(p).split("/")[-1].split("#")[-1]
        net.add_edge(str(s), str(o), title=p_label, color="#555555")

# 저장 및 실행
output_file = "ontology_class_color.html"
net.show_buttons(filter_=['physics'])
net.write_html(output_file)

import webbrowser
webbrowser.open(output_file)
print(f"🚀 시각화 완료! 색상이 적용된 '{output_file}'이 열립니다.")