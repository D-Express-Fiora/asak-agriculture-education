"""
app_fastapi.py - FastAPI 백엔드

농업교육 GraphRAG 오케스트레이터의 REST API 서버입니다.

엔드포인트:
- POST /api/recommend: 교육 추천 (입력 폼 + 질문)
- GET /api/entities: 엔티티 목록 조회
- GET /api/graph: 서브그래프 데이터 (시각화용)
- GET /api/health: 헬스 체크

실행:
    uvicorn app.app_fastapi:app --reload --port 8000
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from typing import Optional, List, Dict, Any
from pathlib import Path

# .env 파일 로드
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
import json

# 로컬 모듈
from core.load_graph import get_graph, get_graph_statistics, NCS, EX
from core.generate_sparql import SPARQLGenerator, UserProfile, SPARQLQueries
from core.execute_sparql import SPARQLExecutor, Phase0Result, Phase1Result
from core.generate_response import ResponseGenerator, Evidence, Response
from core.curriculum_recommender import CurriculumRecommender, CurriculumResult

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


# ============================================================
# Pydantic 모델
# ============================================================

class UserProfileRequest(BaseModel):
    """사용자 프로필 요청"""
    name: Optional[str] = Field(None, description="사용자 이름")
    age: Optional[int] = Field(None, description="나이")
    gender: Optional[str] = Field(None, description="성별")
    region: Optional[str] = Field(None, description="희망지역 (도 단위)")
    farming_year: Optional[int] = Field(None, description="영농 연차")
    farming_level: Optional[str] = Field(None, description="영농 경력 수준 (예비농, 신규농, 성장농, 전문농)")
    prefer_mode: Optional[str] = Field(None, description="선호 재배방식 (Facility, OpenField, Paddy, Upland)")


class RecommendRequest(BaseModel):
    """교육 추천 요청"""
    user_profile: UserProfileRequest = Field(default_factory=UserProfileRequest)
    question: str = Field(..., description="자연어 질문")


class SPARQLQueryResponse(BaseModel):
    """SPARQL 쿼리 응답"""
    phase0_entity_resolution: List[str]
    phase1_education_retrieval: List[str]
    extracted_keywords: Dict[str, Any]


class EducationItem(BaseModel):
    """교육 콘텐츠 항목"""
    title: str
    url: str
    provider: Optional[str] = None
    difficulty: Optional[str] = None
    eduMethod: Optional[str] = None
    cost: Optional[str] = None
    recogHours: Optional[str] = None
    related_entities: List[str] = Field(default_factory=list)


class CurriculumItem(BaseModel):
    """커리큘럼 항목"""
    order: int
    title: str
    difficulty: Optional[str] = None
    edu_method: Optional[str] = None
    url: str
    total_score: float
    crop_score: float
    difficulty_score: float
    ncs_score: float
    score_details: str


class CurriculumResponse(BaseModel):
    """커리큘럼 응답"""
    curriculum_text: str
    scored_educations: List[CurriculumItem]
    target_crops: List[str]
    user_level: str


class RecommendResponse(BaseModel):
    """교육 추천 응답"""
    sparql_queries: SPARQLQueryResponse
    evidence: str
    answer: str
    recommended_educations: List[EducationItem]
    curriculum: Optional[CurriculumResponse] = None
    graph_data: Optional[Dict[str, Any]] = None


class EntityItem(BaseModel):
    """엔티티 항목"""
    iri: str
    label: str
    type: str


class EntitiesResponse(BaseModel):
    """엔티티 목록 응답"""
    crops: List[EntityItem]
    topics: List[EntityItem]
    agritech: List[EntityItem]
    cultivation_modes: List[EntityItem]


class GraphNode(BaseModel):
    """그래프 노드"""
    id: str
    label: str
    type: str  # education, crop, topic, agritech, cultivation_mode


class GraphEdge(BaseModel):
    """그래프 엣지"""
    source: str
    target: str
    label: str


class GraphDataResponse(BaseModel):
    """그래프 데이터 응답"""
    nodes: List[GraphNode]
    edges: List[GraphEdge]


class HealthResponse(BaseModel):
    """헬스 체크 응답"""
    status: str
    graph_loaded: bool
    triple_count: int
    classes: Dict[str, int]


# ============================================================
# 전역 인스턴스
# ============================================================

sparql_generator: Optional[SPARQLGenerator] = None
sparql_executor: Optional[SPARQLExecutor] = None
response_generator: Optional[ResponseGenerator] = None
curriculum_recommender: Optional[CurriculumRecommender] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """애플리케이션 라이프사이클"""
    global sparql_generator, sparql_executor, response_generator, curriculum_recommender
    
    logger.info("서버 시작 - 그래프 로드 중...")
    
    try:
        # 그래프 로드
        graph = get_graph()
        stats = get_graph_statistics(graph)
        logger.info(f"그래프 로드 완료: {stats['total_triples']} 트리플")
        
        # 컴포넌트 초기화
        api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        data_dir = Path(__file__).parent.parent / "data"
        
        sparql_generator = SPARQLGenerator(api_key=api_key)
        sparql_executor = SPARQLExecutor(graph=graph)
        response_generator = ResponseGenerator(api_key=api_key)
        curriculum_recommender = CurriculumRecommender(
            graph=graph,
            csv_path=str(data_dir / "lecture_class_crop_similarity_result.csv"),
            api_key=api_key
        )
        
        logger.info("모든 컴포넌트 초기화 완료 (커리큘럼 추천기 포함)")
        
    except Exception as e:
        logger.error(f"초기화 실패: {e}")
        raise
    
    yield
    
    logger.info("서버 종료")


# FastAPI 앱 생성
app = FastAPI(
    title="농업교육 GraphRAG API",
    description="RDF/OWL 기반 농업 교육 콘텐츠 추천 API",
    version="1.0.0",
    lifespan=lifespan
)

# CORS 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 프로덕션에서는 제한 필요
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================
# API 엔드포인트
# ============================================================

@app.get("/api/health", response_model=HealthResponse)
async def health_check():
    """헬스 체크"""
    try:
        graph = get_graph()
        stats = get_graph_statistics(graph)
        return HealthResponse(
            status="healthy",
            graph_loaded=True,
            triple_count=stats["total_triples"],
            classes=stats["classes"]
        )
    except Exception as e:
        logger.error(f"헬스 체크 실패: {e}")
        return HealthResponse(
            status="unhealthy",
            graph_loaded=False,
            triple_count=0,
            classes={}
        )


@app.get("/api/entities", response_model=EntitiesResponse)
async def get_entities():
    """엔티티 목록 조회"""
    if not sparql_executor:
        raise HTTPException(status_code=503, detail="서버가 아직 준비되지 않았습니다")
    
    try:
        # 각 엔티티 타입별 조회
        queries = {
            "crops": """
                PREFIX ex: <http://example.org/agriculture/>
                PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
                SELECT ?entity ?label WHERE {
                    ?entity a ex:Crop ; rdfs:label ?label .
                } ORDER BY ?label LIMIT 200
            """,
            "topics": """
                PREFIX ex: <http://example.org/agriculture/>
                PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
                SELECT ?entity ?label WHERE {
                    ?entity a ex:Topic ; rdfs:label ?label .
                } ORDER BY ?label LIMIT 100
            """,
            "agritech": """
                PREFIX ex: <http://example.org/agriculture/>
                PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
                SELECT ?entity ?label WHERE {
                    ?entity a ex:AgriTech ; rdfs:label ?label .
                } ORDER BY ?label LIMIT 200
            """,
            "cultivation_modes": """
                PREFIX ex: <http://example.org/agriculture/>
                PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
                SELECT ?entity ?label WHERE {
                    ?entity a ex:CultivationMode ; rdfs:label ?label .
                } ORDER BY ?label LIMIT 20
            """
        }
        
        result = EntitiesResponse(
            crops=[], topics=[], agritech=[], cultivation_modes=[]
        )
        
        for entity_type, query in queries.items():
            query_result = sparql_executor.execute_query(query)
            if query_result.success:
                items = []
                for row in query_result.data:
                    items.append(EntityItem(
                        iri=row.get("entity", ""),
                        label=row.get("label", ""),
                        type=entity_type
                    ))
                setattr(result, entity_type, items)
        
        return result
        
    except Exception as e:
        logger.error(f"엔티티 조회 실패: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/recommend", response_model=RecommendResponse)
async def recommend_education(request: RecommendRequest):
    """
    교육 콘텐츠 추천
    
    1. 질문에서 키워드 추출 및 SPARQL 생성
    2. Phase 0: 엔티티 해소
    3. Phase 1: 교육 콘텐츠 조회
    4. Evidence + Answer 생성
    """
    if not sparql_generator or not sparql_executor or not response_generator:
        raise HTTPException(status_code=503, detail="서버가 아직 준비되지 않았습니다")
    
    try:
        # 프로필 변환
        profile = UserProfile(
            name=request.user_profile.name,
            age=request.user_profile.age,
            gender=request.user_profile.gender,
            region=request.user_profile.region,
            farming_year=request.user_profile.farming_year,
            farming_level=request.user_profile.farming_level,
            prefer_mode=request.user_profile.prefer_mode
        )
        
        # 1. SPARQL 쿼리 생성
        queries: SPARQLQueries = await sparql_generator.generate_queries(
            request.question, profile
        )
        
        # 2. Phase 0 실행 (엔티티 해소)
        phase0_result: Phase0Result = sparql_executor.execute_phase0(
            queries.phase0_entity_resolution
        )
        
        # 3. Phase 1 실행 (교육 콘텐츠 조회)
        phase1_result: Phase1Result = sparql_executor.execute_phase1(
            queries.phase1_education_retrieval
        )
        
        # 4. 응답 생성
        response: Response = await response_generator.generate_response(
            request.question,
            profile,
            phase0_result,
            phase1_result
        )
        
        # 5. 커리큘럼 추천
        curriculum_response = None
        if curriculum_recommender:
            target_crops = queries.extracted_keywords.crop if queries.extracted_keywords else []
            curriculum_result: CurriculumResult = await curriculum_recommender.recommend_curriculum(
                target_crops=target_crops,
                user_level=profile.farming_level or "예비농",
                user_name=profile.name,
                question=request.question,
                top_n=20
            )
            
            curriculum_response = CurriculumResponse(
                curriculum_text=curriculum_result.curriculum_text,
                scored_educations=[
                    CurriculumItem(
                        order=i + 1,
                        title=se.education.title,
                        difficulty=se.education.difficulty,
                        edu_method=se.education.edu_method,
                        url=se.education.url,
                        total_score=se.total_score,
                        crop_score=se.crop_score,
                        difficulty_score=se.difficulty_score,
                        ncs_score=se.ncs_score,
                        score_details=se.score_details
                    )
                    for i, se in enumerate(curriculum_result.scored_educations[:20])  # Top-20
                ],
                target_crops=target_crops,
                user_level=profile.farming_level or "예비농"
            )
        
        # 6. 그래프 데이터 (시각화용)
        education_iris = [edu["iri"] for edu in phase1_result.educations[:10]]
        graph_triples = sparql_executor.get_related_subgraph(education_iris)
        graph_data = _build_graph_data(graph_triples, phase1_result.educations[:10])
        
        # 응답 구성
        return RecommendResponse(
            sparql_queries=SPARQLQueryResponse(
                phase0_entity_resolution=queries.phase0_entity_resolution,
                phase1_education_retrieval=queries.phase1_education_retrieval,
                extracted_keywords={
                    "raw_keywords": queries.extracted_keywords.raw_keywords if queries.extracted_keywords else [],
                    "crop": queries.extracted_keywords.crop if queries.extracted_keywords else [],
                    "topic": queries.extracted_keywords.topic if queries.extracted_keywords else [],
                    "agritech": queries.extracted_keywords.agritech if queries.extracted_keywords else [],
                    "cultivation_mode": queries.extracted_keywords.cultivation_mode if queries.extracted_keywords else []
                }
            ),
            evidence=response.evidence_text,
            answer=response.answer_text,
            recommended_educations=[
                EducationItem(
                    title=edu.get("title", ""),
                    url=edu.get("url", ""),
                    provider=edu.get("provider"),
                    difficulty=edu.get("difficulty"),
                    eduMethod=edu.get("eduMethod"),
                    cost=edu.get("cost"),
                    recogHours=edu.get("recogHours"),
                    related_entities=edu.get("related_entities", [])
                )
                for edu in response.recommended_educations
            ],
            curriculum=curriculum_response,
            graph_data=graph_data
        )
        
    except Exception as e:
        logger.error(f"추천 실패: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/recommend/stream")
async def recommend_education_stream(request: RecommendRequest):
    """
    스트리밍 교육 추천 (SSE)
    
    단계별로 진행 상황을 스트리밍합니다.
    """
    if not sparql_generator or not sparql_executor or not response_generator:
        raise HTTPException(status_code=503, detail="서버가 아직 준비되지 않았습니다")
    
    async def generate():
        try:
            # 프로필 변환
            profile = UserProfile(
                name=request.user_profile.name,
                age=request.user_profile.age,
                gender=request.user_profile.gender,
                region=request.user_profile.region,
                farming_year=request.user_profile.farming_year,
                farming_level=request.user_profile.farming_level,
                prefer_mode=request.user_profile.prefer_mode
            )
            
            # 1. SPARQL 생성
            yield f"data: {json.dumps({'step': 'sparql_generation', 'message': 'SPARQL 쿼리 생성 중...'})}\n\n"
            
            queries = await sparql_generator.generate_queries(request.question, profile)
            
            yield f"data: {json.dumps({'step': 'sparql_generated', 'queries': {'phase0': queries.phase0_entity_resolution, 'phase1': queries.phase1_education_retrieval}})}\n\n"
            
            # 2. Phase 0
            yield f"data: {json.dumps({'step': 'phase0', 'message': '엔티티 해소 중...'})}\n\n"
            
            phase0_result = sparql_executor.execute_phase0(queries.phase0_entity_resolution)
            
            yield f"data: {json.dumps({'step': 'phase0_complete', 'entities': phase0_result.resolved_entities})}\n\n"
            
            # 3. Phase 1
            yield f"data: {json.dumps({'step': 'phase1', 'message': '교육 콘텐츠 조회 중...'})}\n\n"
            
            phase1_result = sparql_executor.execute_phase1(queries.phase1_education_retrieval)
            
            yield f"data: {json.dumps({'step': 'phase1_complete', 'education_count': len(phase1_result.educations)})}\n\n"
            
            # 4. 응답 생성
            yield f"data: {json.dumps({'step': 'response', 'message': '답변 생성 중...'})}\n\n"
            
            response = await response_generator.generate_response(
                request.question, profile, phase0_result, phase1_result
            )
            
            # 5. 그래프 데이터
            education_iris = [edu["iri"] for edu in phase1_result.educations[:10]]
            graph_triples = sparql_executor.get_related_subgraph(education_iris)
            graph_data = _build_graph_data(graph_triples, phase1_result.educations[:10])
            
            # 최종 응답
            final_response = {
                "step": "complete",
                "evidence": response.evidence_text,
                "answer": response.answer_text,
                "recommended_educations": [
                    {
                        "title": edu.get("title", ""),
                        "url": edu.get("url", ""),
                        "provider": edu.get("provider"),
                        "difficulty": edu.get("difficulty"),
                        "eduMethod": edu.get("eduMethod"),
                        "related_entities": edu.get("related_entities", [])
                    }
                    for edu in response.recommended_educations
                ],
                "graph_data": graph_data
            }
            
            yield f"data: {json.dumps(final_response, ensure_ascii=False)}\n\n"
            
        except Exception as e:
            logger.error(f"스트리밍 추천 실패: {e}")
            yield f"data: {json.dumps({'step': 'error', 'message': str(e)})}\n\n"
    
    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        }
    )


@app.get("/api/graph/{education_id}", response_model=GraphDataResponse)
async def get_education_graph(education_id: str):
    """특정 교육의 관련 그래프 데이터 조회"""
    if not sparql_executor:
        raise HTTPException(status_code=503, detail="서버가 아직 준비되지 않았습니다")
    
    try:
        education_iri = f"http://example.org/agriculture/Education_{education_id}"
        triples = sparql_executor.get_related_subgraph([education_iri])
        
        # 교육 정보 조회
        edu_query = f"""
        PREFIX ncs: <http://example.org/ncs/agriculture#>
        SELECT ?title WHERE {{
            <{education_iri}> ncs:Title ?title .
        }}
        """
        edu_result = sparql_executor.execute_query(edu_query)
        educations = []
        if edu_result.success and edu_result.data:
            educations = [{"iri": education_iri, "title": edu_result.data[0].get("title", "")}]
        
        return _build_graph_data(triples, educations)
        
    except Exception as e:
        logger.error(f"그래프 조회 실패: {e}")
        raise HTTPException(status_code=500, detail=str(e))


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
        
        # 노드 타입 추론
        def get_node_type(iri: str) -> str:
            if "Education" in iri:
                return "education"
            elif "Crop" in iri or iri.endswith(tuple("가나다라마바사아자차카타파하".split())):
                return "crop"
            elif "Topic" in iri:
                return "topic"
            elif "AgriTech" in iri:
                return "agritech"
            elif "CultivationMode" in iri or "Facility" in iri or "OpenField" in iri:
                return "cultivation_mode"
            elif "NCS" in iri:
                return "ncs"
            return "unknown"
        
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


# ============================================================
# 메인 실행
# ============================================================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.app_fastapi:app",
        host="0.0.0.0",
        port=8000,
        reload=True
    )
