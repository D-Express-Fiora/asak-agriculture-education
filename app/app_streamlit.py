"""
app_streamlit.py - Streamlit UI

농업교육 GraphRAG 오케스트레이터의 웹 인터페이스입니다.

기능:
- 사용자 프로필 입력 폼
- 자연어 질문 입력
- SPARQL 쿼리 표시
- Evidence (그래프 조회 근거) 표시
- Answer (최종 답변) 표시
- pyvis를 이용한 그래프 시각화

실행:
    streamlit run app/app_streamlit.py
"""

import os
import sys
import streamlit as st
from streamlit.components.v1 import html
import json
from typing import Optional, Dict, Any, List
import tempfile
from pathlib import Path

# 프로젝트 루트를 Python 경로에 추가
project_root = Path(__file__).parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

# .env 파일 로드
from dotenv import load_dotenv
load_dotenv(project_root / ".env")

# 로컬 모듈 임포트
from core.load_graph import get_graph, get_graph_statistics
from core.generate_sparql import SPARQLGenerator, UserProfile, SPARQLQueries
from core.execute_sparql import SPARQLExecutor, Phase0Result, Phase1Result
from core.generate_response import ResponseGenerator, Response
from core.curriculum_recommender import CurriculumRecommender, CurriculumResult

# pyvis 임포트
try:
    from pyvis.network import Network
    PYVIS_AVAILABLE = True
except ImportError:
    PYVIS_AVAILABLE = False
    st.warning("pyvis가 설치되지 않았습니다. `pip install pyvis`로 설치해주세요.")


# ============================================================
# 페이지 설정
# ============================================================

st.set_page_config(
    page_title="아삭이 - 농촌교육 추천",
    page_icon="🌾",
    layout="wide",
    initial_sidebar_state="expanded"
)

# 커스텀 CSS - 녹색톤 테마
st.markdown("""
<style>
    .main-header {
        font-size: 2.5rem;
        font-weight: bold;
        color: #2e7d32;
        margin-bottom: 1rem;
    }
    .section-header {
        font-size: 1.2rem;
        font-weight: 600;
        color: #1b5e20;
        margin-top: 1.5rem;
        margin-bottom: 0.8rem;
        padding: 8px 12px;
        background: linear-gradient(90deg, #e8f5e9 0%, transparent 100%);
        border-left: 3px solid #4caf50;
        border-radius: 4px;
    }
    .keyword-box {
        background-color: #f1f8e9;
        padding: 1rem;
        border-radius: 8px;
        border-left: 4px solid #7cb342;
        color: #33691e;
        margin-bottom: 1rem;
    }
    .keyword-tag {
        display: inline-block;
        background-color: #c5e1a5;
        color: #33691e;
        padding: 4px 10px;
        border-radius: 16px;
        margin: 2px 4px;
        font-size: 0.9rem;
        font-weight: 500;
    }
    .keyword-category {
        font-weight: bold;
        color: #558b2f;
        margin-right: 8px;
    }
    .evidence-container {
        background-color: #fafafa;
        padding: 1.2rem;
        border-radius: 8px;
        border: 1px solid #c8e6c9;
        color: #212121;
        font-size: 0.95rem;
        line-height: 1.6;
    }
    .evidence-container h3 {
        color: #2e7d32;
        font-size: 1.1rem;
        margin-top: 1rem;
        margin-bottom: 0.5rem;
    }
    .evidence-container strong {
        color: #1b5e20;
    }
    .answer-box {
        background-color: #e8f5e9;
        padding: 1rem;
        border-radius: 8px;
        border-left: 4px solid #4caf50;
    }
    .sparql-box {
        background-color: #f9fbe7;
        padding: 1rem;
        border-radius: 8px;
        font-family: monospace;
        font-size: 0.85rem;
        overflow-x: auto;
    }
    .education-card {
        background-color: #fafafa;
        padding: 1rem;
        border-radius: 8px;
        margin-bottom: 0.5rem;
        border: 1px solid #c8e6c9;
    }
    .stButton > button {
        background-color: #43a047;
        color: white;
    }
    .stButton > button:hover {
        background-color: #2e7d32;
    }
    /* 사이드바 파이프라인 스타일 - 어두운 녹색 */
    .pipeline-step {
        background: #f1f8e9;
        padding: 8px 10px;
        border-radius: 6px;
        margin-bottom: 4px;
        border-left: 3px solid #66bb6a;
        font-size: 0.85rem;
        color: #1b5e20;
    }
    .pipeline-step b {
        color: #1b5e20;
    }
    .pipeline-step span {
        color: #2e7d32;
        font-size: 0.75rem;
    }
    .pipeline-arrow {
        text-align: center;
        color: #4caf50;
        font-size: 0.9rem;
        margin: 2px 0;
    }
    /* Progress bar 녹색으로 변경 */
    .stProgress > div > div > div > div {
        background-color: #4caf50;
    }
    /* 초록 계열 info 메시지 */
    .green-info {
        background-color: #e8f5e9;
        color: #2e7d32;
        padding: 1rem;
        border-radius: 8px;
        border-left: 4px solid #4caf50;
    }
</style>
""", unsafe_allow_html=True)


# ============================================================
# 세션 상태 초기화
# ============================================================

def init_session_state():
    """세션 상태 초기화"""
    if "initialized" not in st.session_state:
        st.session_state.initialized = False
        st.session_state.graph = None
        st.session_state.sparql_generator = None
        st.session_state.sparql_executor = None
        st.session_state.response_generator = None
        st.session_state.curriculum_recommender = None
        st.session_state.last_response = None
        st.session_state.last_queries = None
        st.session_state.pipeline_summary = None
        st.session_state.graph_data = None
        st.session_state.curriculum_result = None


@st.cache_resource
def load_resources():
    """리소스 로드 (캐싱)"""
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    data_dir = Path(__file__).parent.parent / "data"
    
    graph = get_graph()
    sparql_generator = SPARQLGenerator(api_key=api_key)
    sparql_executor = SPARQLExecutor(graph=graph)
    response_generator = ResponseGenerator(api_key=api_key)
    curriculum_recommender = CurriculumRecommender(
        graph=graph,
        csv_path=str(data_dir / "lecture_class_crop_similarity_result.csv"),
        api_key=api_key
    )
    
    return graph, sparql_generator, sparql_executor, response_generator, curriculum_recommender


# ============================================================
# 그래프 시각화
# ============================================================

def create_pyvis_graph(graph_data: Dict[str, Any], height: str = "500px") -> str:
    """pyvis 그래프 생성"""
    if not PYVIS_AVAILABLE or not graph_data:
        return None
    
    nodes = graph_data.get("nodes", [])
    edges = graph_data.get("edges", [])
    
    if not nodes:
        return None
    
    # pyvis 네트워크 생성
    net = Network(
        height=height,
        width="100%",
        bgcolor="#ffffff",
        font_color="#333333",
        directed=True,
        notebook=False
    )
    
    # 물리 시뮬레이션 설정
    net.set_options("""
    {
        "physics": {
            "enabled": true,
            "solver": "forceAtlas2Based",
            "forceAtlas2Based": {
                "gravitationalConstant": -50,
                "centralGravity": 0.01,
                "springLength": 150,
                "springConstant": 0.08,
                "damping": 0.4
            },
            "stabilization": {
                "enabled": true,
                "iterations": 100
            }
        },
        "nodes": {
            "font": {
                "size": 14,
                "face": "arial"
            }
        },
        "edges": {
            "arrows": {
                "to": {"enabled": true, "scaleFactor": 0.5}
            },
            "font": {
                "size": 10,
                "align": "middle"
            },
            "smooth": {
                "type": "curvedCW",
                "roundness": 0.2
            }
        },
        "interaction": {
            "hover": true,
            "tooltipDelay": 200,
            "navigationButtons": true,
            "keyboard": true
        }
    }
    """)
    
    # 노드 색상 맵
    color_map = {
        "education": "#4CAF50",      # 녹색
        "crop": "#FF9800",           # 주황
        "topic": "#2196F3",          # 파랑
        "agritech": "#9C27B0",       # 보라
        "cultivation_mode": "#795548", # 갈색
        "ncs": "#607D8B",            # 회색
        "unknown": "#9E9E9E"         # 기본 회색
    }
    
    # 노드 크기 맵
    size_map = {
        "education": 30,
        "crop": 25,
        "topic": 22,
        "agritech": 20,
        "cultivation_mode": 20,
        "ncs": 18,
        "unknown": 15
    }
    
    # 노드 추가
    added_nodes = set()
    for node in nodes:
        node_id = node.get("id", "")
        if node_id and node_id not in added_nodes:
            node_type = node.get("type", "unknown")
            label = node.get("label", node_id)
            
            net.add_node(
                node_id,
                label=label[:25] + "..." if len(label) > 25 else label,
                color=color_map.get(node_type, color_map["unknown"]),
                size=size_map.get(node_type, 15),
                title=f"{label}\n({node_type})",
                shape="dot" if node_type != "education" else "box"
            )
            added_nodes.add(node_id)
    
    # 엣지 추가
    for edge in edges:
        source = edge.get("source", "")
        target = edge.get("target", "")
        label = edge.get("label", "")
        
        if source in added_nodes and target in added_nodes:
            net.add_edge(
                source, 
                target, 
                label=label,
                title=label,
                color="#888888"
            )
    
    # HTML 생성
    with tempfile.NamedTemporaryFile(mode="w", suffix=".html", delete=False) as f:
        net.save_graph(f.name)
        with open(f.name, "r", encoding="utf-8") as rf:
            html_content = rf.read()
        os.unlink(f.name)
    
    return html_content


# ============================================================
# 메인 UI
# ============================================================

def main():
    """메인 함수"""
    init_session_state()
    
    # 헤더
    st.markdown('<div class="main-header">🌾농촌교육을 선두하는 아삭이</div>', unsafe_allow_html=True)
    st.markdown("RDF/OWL 지식그래프 기반 농업 교육 콘텐츠 추천 시스템")
    
    # 리소스 로드
    try:
        with st.spinner("지식그래프 로딩 중..."):
            graph, sparql_generator, sparql_executor, response_generator, curriculum_recommender = load_resources()
            stats = get_graph_statistics(graph)
    except Exception as e:
        st.error(f"초기화 실패: {e}")
        st.info("data/ 디렉터리에 TTL 파일들이 있는지 확인하세요.")
        return
    
    # 사이드바: 그래프 통계 및 프로필 입력
    with st.sidebar:
        st.markdown("### 지식그래프 통계")
        st.metric("총 트리플 수", f"{stats['total_triples']:,}")
        
        col1, col2 = st.columns(2)
        with col1:
            st.metric("교육 콘텐츠", stats['classes'].get('Education', 0))
            st.metric("작물", stats['classes'].get('Crop', 0))
        with col2:
            st.metric("주제", stats['classes'].get('Topic', 0))
            st.metric("농업기술", stats['classes'].get('AgriTech', 0))
        
        st.markdown("---")
        st.markdown("### 사용자 프로필")
        
        user_name = st.text_input("이름", placeholder="홍길동")
        user_age = st.number_input("나이", min_value=0, max_value=100, value=0, step=1)
        user_gender = st.selectbox("성별", ["선택안함", "남성", "여성"])
        
        # 영농 연차
        user_farming_year = st.number_input(
            "영농 연차 (년)",
            min_value=0, max_value=50, value=0, step=1,
            help="농업에 종사한 총 연수"
        )
        
        # 영농 경력 수준
        user_farming_level = st.selectbox(
            "영농 경력 수준 *",
            ["예비농", "신규농", "성장농", "전문농"],
            help="예비농: 0년 / 신규농: 1~3년 / 성장농: 4~9년 / 전문농: 10년 이상"
        )
        
        # 희망 지역 (도 단위)
        user_region = st.selectbox(
            "희망 지역",
            ["선택안함", "서울특별시", "부산광역시", "대구광역시", "인천광역시", 
             "광주광역시", "대전광역시", "울산광역시", "세종특별자치시",
             "경기도", "강원도", "충청북도", "충청남도", 
             "전라북도", "전라남도", "경상북도", "경상남도", "제주특별자치도"]
        )
        
        # 선호 재배방식
        prefer_mode_options = {
            "선택안함": None,
            "🏠 시설재배 (Facility)": "Facility",
            "🌾 노지재배 (OpenField)": "OpenField",
            "🌾 수도작/논 (Paddy)": "Paddy",
            "🥔 밭작물 (Upland)": "Upland"
        }
        user_prefer_mode = st.selectbox(
            "선호 재배방식",
            list(prefer_mode_options.keys()),
            help="시설재배: 하우스/온실 / 노지재배: 야외 / 수도작: 논벼 / 밭작물: 밭농사"
        )
        
        st.markdown("---")
        st.markdown("**파이프라인 흐름**")
        
        # 파이프라인 시각화 - 간결하게
        st.markdown("""
        <div class="pipeline-step"><b>1. 입력</b><br><span>질문 + 프로필</span></div>
        <div class="pipeline-arrow">↓</div>
        <div class="pipeline-step"><b>2. 키워드</b><br><span>LLM 추출</span></div>
        <div class="pipeline-arrow">↓</div>
        <div class="pipeline-step"><b>3. Phase 0</b><br><span>엔티티 해소</span></div>
        <div class="pipeline-arrow">↓</div>
        <div class="pipeline-step"><b>4. Phase 1</b><br><span>교육 조회</span></div>
        <div class="pipeline-arrow">↓</div>
        <div class="pipeline-step"><b>5. 출력</b><br><span>Evidence + Answer</span></div>
        <div class="pipeline-arrow">↓</div>
        <div class="pipeline-step"><b>6. 커리큘럼</b><br><span>맞춤 학습순서</span></div>
        """, unsafe_allow_html=True)
        
        st.markdown("---")
        st.markdown("**사용법**")
        st.caption("""
        1. 프로필 정보 입력
        2. 질문 입력 → 추천 받기
        3. 결과 확인
        """)
    
    # 메인 영역
    col_main, col_graph = st.columns([3, 2])
    
    with col_main:
        # 질문 입력
        st.markdown('<div class="section-header">질문 입력</div>', unsafe_allow_html=True)
        
        question = st.text_area(
            "농업 교육에 대해 물어보세요",
            placeholder="예: 토마토를 스마트팜으로 재배하고 싶어요\n예: 귀농 준비를 위한 창업 교육을 찾고 있어요\n예: 고추 병해충 관리 방법을 알려주세요",
            height=100
        )
        
        search_button = st.button("추천 받기", type="primary", use_container_width=True)
        
        if search_button and question:
            # 프로필 구성
            profile = UserProfile(
                name=user_name if user_name else None,
                age=user_age if user_age > 0 else None,
                gender=user_gender if user_gender != "선택안함" else None,
                region=user_region if user_region != "선택안함" else None,
                farming_year=user_farming_year if user_farming_year > 0 else None,
                farming_level=user_farming_level,
                prefer_mode=prefer_mode_options.get(user_prefer_mode)
            )
            
            # 파이프라인 진행 표시
            progress_container = st.container()
            with progress_container:
                progress_bar = st.progress(0, text="파이프라인 시작...")
                status_text = st.empty()
            
            try:
                import asyncio
                
                # Step 1: 키워드 추출 & SPARQL 생성
                status_text.markdown("**Step 1/5**: 키워드 추출 및 SPARQL 쿼리 생성 중...")
                progress_bar.progress(10, text="키워드 추출 중...")
                
                queries: SPARQLQueries = asyncio.run(
                    sparql_generator.generate_queries(question, profile)
                )
                st.session_state.last_queries = queries
                progress_bar.progress(25, text="SPARQL 쿼리 생성 완료")
                
                # Step 2: Phase 0 실행
                status_text.markdown("**Step 2/5**: Phase 0 - 엔티티 해소 중...")
                progress_bar.progress(35, text="엔티티 해소 중...")
                
                phase0_result: Phase0Result = sparql_executor.execute_phase0(
                    queries.phase0_entity_resolution
                )
                progress_bar.progress(50, text="엔티티 해소 완료")
                
                # Step 3: Phase 1 실행
                status_text.markdown("**Step 3/5**: Phase 1 - 교육 콘텐츠 조회 중...")
                progress_bar.progress(60, text="교육 콘텐츠 조회 중...")
                
                phase1_result: Phase1Result = sparql_executor.execute_phase1(
                    queries.phase1_education_retrieval
                )
                progress_bar.progress(75, text="교육 조회 완료")
                
                # Step 4: 응답 생성
                status_text.markdown("**Step 4/6**: Evidence & Answer 생성 중...")
                progress_bar.progress(70, text="답변 생성 중...")
                
                response: Response = asyncio.run(
                    response_generator.generate_response(
                        question, profile, phase0_result, phase1_result
                    )
                )
                st.session_state.last_response = response
                progress_bar.progress(80, text="답변 생성 완료")
                
                # Step 5: 커리큘럼 추천
                status_text.markdown("**Step 5/6**: 커리큘럼 추천 생성 중...")
                progress_bar.progress(85, text="커리큘럼 생성 중...")
                
                # 키워드에서 작물 추출
                target_crops = []
                if queries.extracted_keywords and queries.extracted_keywords.crop:
                    target_crops = queries.extracted_keywords.crop
                
                # 재배 방식 수집 (프로필 + 키워드)
                cultivation_modes = []
                if profile.prefer_mode:
                    cultivation_modes.append(profile.prefer_mode)
                if queries.extracted_keywords and queries.extracted_keywords.cultivation_mode:
                    cultivation_modes.extend(queries.extracted_keywords.cultivation_mode)
                # 중복 제거
                cultivation_modes = list(set(cultivation_modes)) if cultivation_modes else None
                
                curriculum_result: CurriculumResult = asyncio.run(
                    curriculum_recommender.recommend_curriculum(
                        target_crops=target_crops,
                        user_level=profile.farming_level or "예비농",
                        user_name=profile.name,
                        question=question,
                        top_n=20,
                        cultivation_modes=cultivation_modes
                    )
                )
                st.session_state.curriculum_result = curriculum_result
                progress_bar.progress(90, text="커리큘럼 생성 완료")
                
                # Step 6: 그래프 데이터 수집
                status_text.markdown("**Step 6/6**: 그래프 시각화 데이터 준비 중...")
                progress_bar.progress(95, text="시각화 준비 중...")
                
                education_iris = [edu["iri"] for edu in phase1_result.educations[:10]]
                graph_triples = sparql_executor.get_related_subgraph(education_iris)
                st.session_state.graph_data = _build_graph_data(
                    graph_triples, phase1_result.educations[:10]
                )
                
                # 완료
                progress_bar.progress(100, text="완료!")
                status_text.markdown("**파이프라인 완료!**")
                
                # 파이프라인 요약 표시
                st.session_state.pipeline_summary = {
                    "keywords": queries.extracted_keywords,
                    "phase0_entities": len(sum(phase0_result.resolved_entities.values(), [])),
                    "phase1_educations": len(phase1_result.educations),
                    "graph_nodes": len(st.session_state.graph_data.get("nodes", [])) if st.session_state.graph_data else 0
                }
                
            except Exception as e:
                progress_bar.progress(0, text="오류 발생")
                status_text.markdown(f"**오류**: {str(e)}")
                st.error(f"처리 중 오류 발생: {e}")
                import traceback
                st.code(traceback.format_exc())
        
        # 결과 표시
        if st.session_state.last_queries or st.session_state.last_response:
            queries = st.session_state.last_queries
            
            # 0. 파이프라인 실행 요약
            if hasattr(st.session_state, 'pipeline_summary') and st.session_state.pipeline_summary:
                summary = st.session_state.pipeline_summary
                st.markdown('<div class="section-header">파이프라인 실행 요약</div>', unsafe_allow_html=True)
                
                # 가로 배치 메트릭
                cols = st.columns(4)
                with cols[0]:
                    kw = summary.get("keywords")
                    kw_count = 0
                    if kw:
                        kw_count = len(getattr(kw, 'crop', []) or []) + \
                                   len(getattr(kw, 'topic', []) or []) + \
                                   len(getattr(kw, 'agritech', []) or [])
                    st.metric("추출 키워드", f"{kw_count}개")
                with cols[1]:
                    st.metric("해소 엔티티", f"{summary.get('phase0_entities', 0)}개")
                with cols[2]:
                    st.metric("조회 교육", f"{summary.get('phase1_educations', 0)}개")
                with cols[3]:
                    st.metric("그래프 노드", f"{summary.get('graph_nodes', 0)}개")
                
                # 파이프라인 흐름도 (가로) - 어두운 녹색 계열
                pipeline_flow_html = """
                <div style="display: flex; align-items: center; justify-content: space-between; 
                            background: #f1f8e9; padding: 15px; border-radius: 10px; margin: 10px 0; 
                            font-size: 0.8rem; flex-wrap: wrap; color: #1b5e20;">
                    <div style="text-align: center; flex: 1; min-width: 80px;">
                        <div style="background: #e8f5e9; padding: 8px; border-radius: 8px; border: 2px solid #4caf50; color: #1b5e20;">
                            <b>입력</b><br>질문+프로필
                        </div>
                    </div>
                    <div style="color: #4caf50; padding: 0 5px;">→</div>
                    <div style="text-align: center; flex: 1; min-width: 80px;">
                        <div style="background: #c8e6c9; padding: 8px; border-radius: 8px; border: 2px solid #43a047; color: #1b5e20;">
                            <b>키워드</b><br>LLM 추출
                        </div>
                    </div>
                    <div style="color: #4caf50; padding: 0 5px;">→</div>
                    <div style="text-align: center; flex: 1; min-width: 80px;">
                        <div style="background: #a5d6a7; padding: 8px; border-radius: 8px; border: 2px solid #388e3c; color: #1b5e20;">
                            <b>Phase 0</b><br>엔티티해소
                        </div>
                    </div>
                    <div style="color: #4caf50; padding: 0 5px;">→</div>
                    <div style="text-align: center; flex: 1; min-width: 80px;">
                        <div style="background: #81c784; padding: 8px; border-radius: 8px; border: 2px solid #2e7d32; color: #1b5e20;">
                            <b>Phase 1</b><br>교육조회
                        </div>
                    </div>
                    <div style="color: #4caf50; padding: 0 5px;">→</div>
                    <div style="text-align: center; flex: 1; min-width: 80px;">
                        <div style="background: #66bb6a; padding: 8px; border-radius: 8px; border: 2px solid #1b5e20; color: #1b5e20;">
                            <b>출력</b><br>Evidence+Answer
                        </div>
                    </div>
                </div>
                """
                st.markdown(pipeline_flow_html, unsafe_allow_html=True)
            
            # 1. 키워드 추출 결과 (별도 섹션으로 표시)
            if queries and queries.extracted_keywords:
                st.markdown('<div class="section-header">키워드 추출 결과</div>', unsafe_allow_html=True)
                kw = queries.extracted_keywords
                
                keyword_html = '<div class="keyword-box">'
                
                if kw.crop:
                    keyword_html += '<p><span class="keyword-category">🌱 작물:</span>'
                    keyword_html += ''.join([f'<span class="keyword-tag">{k}</span>' for k in kw.crop])
                    keyword_html += '</p>'
                
                if kw.topic:
                    keyword_html += '<p><span class="keyword-category">📚 주제:</span>'
                    keyword_html += ''.join([f'<span class="keyword-tag">{k}</span>' for k in kw.topic])
                    keyword_html += '</p>'
                
                if kw.agritech:
                    keyword_html += '<p><span class="keyword-category">⚙️ 농업기술:</span>'
                    keyword_html += ''.join([f'<span class="keyword-tag">{k}</span>' for k in kw.agritech])
                    keyword_html += '</p>'
                
                if kw.cultivation_mode:
                    keyword_html += '<p><span class="keyword-category">🏠 재배방식:</span>'
                    keyword_html += ''.join([f'<span class="keyword-tag">{k}</span>' for k in kw.cultivation_mode])
                    keyword_html += '</p>'
                
                if kw.ncs:
                    keyword_html += '<p><span class="keyword-category">📋 NCS역량:</span>'
                    keyword_html += ''.join([f'<span class="keyword-tag">{k}</span>' for k in kw.ncs])
                    keyword_html += '</p>'
                
                # 추출된 키워드가 없는 경우
                if not any([kw.crop, kw.topic, kw.agritech, kw.cultivation_mode, kw.ncs]):
                    keyword_html += '<p>추출된 키워드가 없습니다. 더 구체적인 질문을 입력해보세요.</p>'
                
                keyword_html += '</div>'
                st.markdown(keyword_html, unsafe_allow_html=True)
            
            # 2. SPARQL 쿼리 표시 (접힌 상태)
            with st.expander("SPARQL (phase0_엔티티해소)", expanded=False):
                if queries:
                    for i, q in enumerate(queries.phase0_entity_resolution, 1):
                        st.markdown(f"**쿼리 {i}:**")
                        st.code(q, language="sparql")
            
            with st.expander("SPARQL (phase1_교육콘텐츠조회)", expanded=False):
                if queries:
                    for i, q in enumerate(queries.phase1_education_retrieval, 1):
                        st.markdown(f"**쿼리 {i}:**")
                        st.code(q, language="sparql")
            
            # 3. Evidence (그래프 조회 근거) - 가독성 개선
            st.markdown('<div class="section-header">Evidence (그래프 조회 근거)</div>', unsafe_allow_html=True)
            if st.session_state.last_response:
                with st.expander("조회 근거 보기", expanded=True):
                    st.markdown(st.session_state.last_response.evidence_text)
            
            # 4. Answer (최종 답변)
            st.markdown('<div class="section-header">Answer (최종 답변)</div>', unsafe_allow_html=True)
            if st.session_state.last_response:
                st.markdown(st.session_state.last_response.answer_text)
            
            # 5. 커리큘럼 추천
            st.markdown('<div class="section-header">추천 커리큘럼</div>', unsafe_allow_html=True)
            if hasattr(st.session_state, 'curriculum_result') and st.session_state.curriculum_result:
                curriculum = st.session_state.curriculum_result
                
                # 커리큘럼 점수 요약 (Top-20)
                with st.expander("점수 기반 Top-20 강의 (커리큘럼 후보)", expanded=False):
                    if curriculum.scored_educations:
                        st.caption("아래 20개 강의 중 LLM이 5개를 선별하여 커리큘럼을 구성합니다.")
                        score_data = []
                        for i, se in enumerate(curriculum.scored_educations[:20], 1):
                            score_data.append({
                                "순위": i,
                                "제목": se.education.title[:35] + "..." if len(se.education.title) > 35 else se.education.title,
                                "총점": f"{se.total_score:.2f}",
                                "작물": f"+{se.crop_score:.1f}",
                                "난이도": f"+{se.difficulty_score:.1f}",
                                "NCS": f"+{se.ncs_score:.2f}",
                                "레벨": se.education.difficulty or "-"
                            })
                        st.dataframe(score_data, use_container_width=True, height=300)
                
                # 커리큘럼 텍스트 (LLM이 선별한 5개)
                st.markdown("---")
                st.markdown(curriculum.curriculum_text)
            else:
                st.info("질문을 입력하면 맞춤형 커리큘럼이 추천됩니다.")
    
    # 그래프 시각화
    with col_graph:
        st.markdown('<div class="section-header">지식그래프 시각화</div>', unsafe_allow_html=True)
        
        if hasattr(st.session_state, 'graph_data') and st.session_state.graph_data:
            if PYVIS_AVAILABLE:
                html_content = create_pyvis_graph(st.session_state.graph_data, height="600px")
                if html_content:
                    # iframe으로 표시
                    st.components.v1.html(html_content, height=620, scrolling=True)
                else:
                    st.markdown('<div class="green-info">시각화할 그래프 데이터가 없습니다.</div>', unsafe_allow_html=True)
            else:
                st.warning("pyvis를 설치하면 그래프 시각화를 볼 수 있습니다.")
                st.code("pip install pyvis")
        else:
            st.markdown('<div class="green-info">질문을 입력하면 관련 그래프가 표시됩니다.</div>', unsafe_allow_html=True)
            
            # 범례 표시
            st.markdown("### 노드 색상 범례")
            legend_html = """
            <div style="font-size: 0.9rem; color: #333;">
                <div style="margin: 4px 0;"><span style="display:inline-block; width:12px; height:12px; background:#4CAF50; border-radius:2px; margin-right:8px;"></span>교육 콘텐츠</div>
                <div style="margin: 4px 0;"><span style="display:inline-block; width:12px; height:12px; background:#FF9800; border-radius:2px; margin-right:8px;"></span>작물</div>
                <div style="margin: 4px 0;"><span style="display:inline-block; width:12px; height:12px; background:#2196F3; border-radius:2px; margin-right:8px;"></span>주제</div>
                <div style="margin: 4px 0;"><span style="display:inline-block; width:12px; height:12px; background:#9C27B0; border-radius:2px; margin-right:8px;"></span>농업기술</div>
                <div style="margin: 4px 0;"><span style="display:inline-block; width:12px; height:12px; background:#795548; border-radius:2px; margin-right:8px;"></span>재배방식</div>
            </div>
            """
            st.markdown(legend_html, unsafe_allow_html=True)


def _build_graph_data(
    triples: List[Dict[str, str]], 
    educations: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """트리플에서 그래프 데이터 구성"""
    nodes = {}
    edges = []
    
    # 교육 노드 추가
    for edu in educations:
        iri = edu.get("iri", "")
        title = edu.get("title", "")
        if iri:
            node_id = iri.split("/")[-1]
            nodes[iri] = {
                "id": node_id,
                "label": title[:30] + "..." if len(title) > 30 else title,
                "type": "education"
            }
    
    # 트리플에서 노드/엣지 추가
    for triple in triples:
        subject = triple.get("subject", "")
        predicate = triple.get("predicate", "")
        obj = triple.get("object", "")
        subject_label = triple.get("subject_label", "")
        object_label = triple.get("object_label", "")
        
        def get_node_type(iri: str) -> str:
            if "Education" in iri:
                return "education"
            elif "Crop" in iri:
                return "crop"
            elif "Topic" in iri:
                return "topic"
            elif "AgriTech" in iri:
                return "agritech"
            elif "CultivationMode" in iri or "Facility" in iri or "OpenField" in iri:
                return "cultivation_mode"
            elif "NCS" in iri:
                return "ncs"
            return "crop"  # 기본값
        
        # Subject 노드
        if subject and subject not in nodes:
            s_id = subject.split("/")[-1].split("#")[-1]
            nodes[subject] = {
                "id": s_id,
                "label": subject_label or s_id,
                "type": get_node_type(subject)
            }
        
        # Object 노드
        if obj and obj not in nodes:
            o_id = obj.split("/")[-1].split("#")[-1]
            nodes[obj] = {
                "id": o_id,
                "label": object_label or o_id,
                "type": get_node_type(obj)
            }
        
        # 엣지
        if subject and obj:
            pred_label = predicate.split("/")[-1].split("#")[-1]
            edges.append({
                "source": subject.split("/")[-1].split("#")[-1],
                "target": obj.split("/")[-1].split("#")[-1],
                "label": pred_label
            })
    
    return {
        "nodes": list(nodes.values()),
        "edges": edges
    }


if __name__ == "__main__":
    main()
