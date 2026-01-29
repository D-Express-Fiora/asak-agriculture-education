"""
execute_sparql.py - SPARQL 쿼리 실행 모듈

이 모듈은 로컬 RDFLib 그래프 또는 SPARQL 엔드포인트에서
쿼리를 실행하고 결과를 반환합니다.

사용법:
    python execute_sparql.py                 # 기본 sanity 테스트
    python execute_sparql.py --query "..."   # 특정 쿼리 실행
"""

import argparse
import json
import logging
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List, Union

from rdflib import Graph
from rdflib.query import Result

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


@dataclass
class QueryResult:
    """쿼리 결과"""
    success: bool
    data: List[Dict[str, Any]] = field(default_factory=list)
    error: Optional[str] = None
    query: Optional[str] = None
    execution_time_ms: float = 0.0


@dataclass
class Phase0Result:
    """Phase 0 (엔티티 해소) 결과"""
    resolved_entities: Dict[str, List[Dict[str, str]]] = field(default_factory=dict)
    # 키: 엔티티 타입 (crop, topic, agritech, cultivation_mode)
    # 값: [{"iri": "...", "label": "..."}]


@dataclass
class Phase1Result:
    """Phase 1 (교육 콘텐츠 조회) 결과"""
    educations: List[Dict[str, Any]] = field(default_factory=list)
    # 각 항목: {
    #   "iri": "...",
    #   "title": "...",
    #   "url": "...",
    #   "provider": "...",
    #   "difficulty": "...",
    #   "eduMethod": "...",
    #   "cost": "...",
    #   "recogHours": "...",
    #   "related_entities": [{"label": "..."}]
    # }
    crop_info: Optional[Dict[str, Any]] = None
    # 작물 관련 확장 정보: {
    #   "cultivation_modes": [...],
    #   "competencies": [...]
    # }


class SPARQLExecutor:
    """SPARQL 쿼리 실행기"""
    
    def __init__(
        self, 
        graph: Optional[Graph] = None,
        endpoint_url: Optional[str] = None
    ):
        """
        Args:
            graph: RDFLib 그래프 (로컬 실행용)
            endpoint_url: SPARQL 엔드포인트 URL (원격 실행용)
        """
        self.graph = graph
        self.endpoint_url = endpoint_url
        
        if not graph and not endpoint_url:
            # 기본 그래프 로드
            from load_graph import get_graph
            self.graph = get_graph()
            logger.info("기본 그래프 로드 완료")
    
    def execute_query(self, query: str) -> QueryResult:
        """
        단일 SPARQL 쿼리 실행
        
        Args:
            query: SPARQL 쿼리 문자열
            
        Returns:
            쿼리 결과
        """
        import time
        start_time = time.time()
        
        try:
            if self.graph:
                # 로컬 그래프에서 실행
                result = self.graph.query(query)
                data = self._parse_rdflib_result(result)
            elif self.endpoint_url:
                # 원격 엔드포인트에서 실행
                data = self._execute_remote(query)
            else:
                raise ValueError("그래프 또는 엔드포인트가 설정되지 않음")
            
            execution_time = (time.time() - start_time) * 1000
            
            return QueryResult(
                success=True,
                data=data,
                query=query,
                execution_time_ms=execution_time
            )
            
        except Exception as e:
            execution_time = (time.time() - start_time) * 1000
            logger.error(f"쿼리 실행 실패: {e}")
            return QueryResult(
                success=False,
                error=str(e),
                query=query,
                execution_time_ms=execution_time
            )
    
    def _parse_rdflib_result(self, result: Result) -> List[Dict[str, Any]]:
        """RDFLib 결과를 딕셔너리 리스트로 변환"""
        data = []
        for row in result:
            row_dict = {}
            for var in result.vars:
                value = getattr(row, str(var), None)
                if value is not None:
                    row_dict[str(var)] = str(value)
                else:
                    row_dict[str(var)] = None
            data.append(row_dict)
        return data
    
    def _execute_remote(self, query: str) -> List[Dict[str, Any]]:
        """원격 SPARQL 엔드포인트에서 실행 (미래 확장용)"""
        import requests
        
        response = requests.post(
            self.endpoint_url,
            data={"query": query},
            headers={"Accept": "application/sparql-results+json"}
        )
        response.raise_for_status()
        
        result = response.json()
        data = []
        for binding in result.get("results", {}).get("bindings", []):
            row = {}
            for var, val in binding.items():
                row[var] = val.get("value")
            data.append(row)
        return data
    
    def execute_phase0(self, queries: List[str]) -> Phase0Result:
        """
        Phase 0 쿼리들 실행 및 엔티티 해소
        
        Args:
            queries: Phase 0 SPARQL 쿼리 리스트
            
        Returns:
            해소된 엔티티 정보
        """
        result = Phase0Result()
        
        for query in queries:
            query_result = self.execute_query(query)
            
            if query_result.success and query_result.data:
                for row in query_result.data:
                    entity_iri = row.get("entity", "")
                    label = row.get("label", "")
                    entity_type = row.get("type", "")
                    
                    # 엔티티 타입 추론
                    if "Crop" in entity_iri or "Crop" in entity_type:
                        type_key = "crop"
                    elif "Topic" in entity_iri or "Topic" in entity_type:
                        type_key = "topic"
                    elif "AgriTech" in entity_iri or "AgriTech" in entity_type:
                        type_key = "agritech"
                    elif "CultivationMode" in entity_iri or "CultivationMode" in entity_type:
                        type_key = "cultivation_mode"
                    elif "NCS" in entity_iri:
                        type_key = "ncs"
                    else:
                        type_key = "unknown"
                    
                    if type_key not in result.resolved_entities:
                        result.resolved_entities[type_key] = []
                    
                    # 중복 제거
                    existing_iris = [e["iri"] for e in result.resolved_entities[type_key]]
                    if entity_iri not in existing_iris:
                        result.resolved_entities[type_key].append({
                            "iri": entity_iri,
                            "label": label
                        })
        
        return result
    
    def execute_phase1(self, queries: List[str]) -> Phase1Result:
        """
        Phase 1 쿼리들 실행 및 교육 콘텐츠 수집
        
        쿼리 순서대로 처리하며, 먼저 나온 결과가 우선 (작물 직접 매칭 우선)
        
        Args:
            queries: Phase 1 SPARQL 쿼리 리스트
            
        Returns:
            교육 콘텐츠 정보
        """
        result = Phase1Result()
        seen_educations = set()  # 중복 제거용
        
        for query_idx, query in enumerate(queries):
            query_result = self.execute_query(query)
            
            if not query_result.success:
                logger.warning(f"Phase1 쿼리 {query_idx+1} 실패: {query_result.error}")
                continue
            
            logger.info(f"Phase1 쿼리 {query_idx+1}: {len(query_result.data)}개 결과")
            
            for row in query_result.data:
                # 교육 콘텐츠 처리
                edu_iri = row.get("edu", "")
                
                # 관련 엔티티 라벨 수집 (여러 컬럼에서 가져옴)
                entity_labels = []
                for label_col in ["entityLabel", "cropLabel", "otherLabel"]:
                    label = row.get(label_col, "")
                    if label and label not in entity_labels:
                        entity_labels.append(label)
                
                if edu_iri and edu_iri not in seen_educations:
                    seen_educations.add(edu_iri)
                    
                    education = {
                        "iri": edu_iri,
                        "title": row.get("title", ""),
                        "url": row.get("url", ""),
                        "provider": row.get("provider", ""),
                        "difficulty": row.get("difficulty", ""),
                        "eduMethod": row.get("eduMethod", ""),
                        "cost": row.get("cost", ""),
                        "recogHours": row.get("recogHours", ""),
                        "related_entities": [{"label": lbl} for lbl in entity_labels],
                        "match_priority": query_idx  # 쿼리 순서 = 우선순위
                    }
                    
                    result.educations.append(education)
                
                elif edu_iri in seen_educations:
                    # 기존 교육에 관련 엔티티 추가
                    for edu in result.educations:
                        if edu["iri"] == edu_iri:
                            existing_labels = [e["label"] for e in edu["related_entities"]]
                            for label in entity_labels:
                                if label not in existing_labels:
                                    edu["related_entities"].append({"label": label})
                            break
                
                # 작물 확장 정보 처리 (마지막 쿼리에서 처리)
                crop_label = row.get("cropLabel", "")
                mode_label = row.get("modeLabel", "")
                comp_label = row.get("compLabel", "")
                
                # 확장 정보 쿼리 결과 처리 (edu가 없는 경우)
                if crop_label and not edu_iri:
                    if result.crop_info is None:
                        result.crop_info = {
                            "crop": crop_label,
                            "cultivation_modes": [],
                            "competencies": []
                        }
                    
                    if mode_label and mode_label not in result.crop_info["cultivation_modes"]:
                        result.crop_info["cultivation_modes"].append(mode_label)
                    
                    if comp_label and comp_label not in result.crop_info["competencies"]:
                        result.crop_info["competencies"].append(comp_label)
        
        # 우선순위로 정렬 (작물 직접 매칭이 먼저)
        result.educations.sort(key=lambda x: x.get("match_priority", 999))
        
        return result
    
    def get_related_subgraph(
        self, 
        education_iris: List[str],
        depth: int = 1
    ) -> List[Dict[str, str]]:
        """
        교육 콘텐츠의 관련 서브그래프 추출 (시각화용)
        
        Args:
            education_iris: 교육 콘텐츠 IRI 리스트
            depth: 탐색 깊이
            
        Returns:
            트리플 리스트 [{"subject": ..., "predicate": ..., "object": ...}]
        """
        if not education_iris:
            return []
        
        # VALUES 절 생성
        values = " ".join([f"<{iri}>" for iri in education_iris[:10]])  # 최대 10개
        
        query = f"""
PREFIX ncs: <http://example.org/ncs/agriculture#>
PREFIX ex:  <http://example.org/agriculture/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT DISTINCT ?s ?p ?o ?sLabel ?oLabel
WHERE {{
    VALUES ?edu {{ {values} }}
    
    {{
        # 교육 -> 엔티티 관계
        ?edu ex:related_to ?entity .
        ?edu ncs:Title ?eduTitle .
        ?entity rdfs:label ?entityLabel .
        BIND(?edu AS ?s)
        BIND(ex:related_to AS ?p)
        BIND(?entity AS ?o)
        BIND(?eduTitle AS ?sLabel)
        BIND(?entityLabel AS ?oLabel)
    }}
    UNION
    {{
        # 작물 -> 재배방식 관계
        ?edu ex:related_to ?crop .
        ?crop a ex:Crop .
        ?crop ex:hasCultivationMode ?mode .
        ?crop rdfs:label ?cropLabel .
        ?mode rdfs:label ?modeLabel .
        BIND(?crop AS ?s)
        BIND(ex:hasCultivationMode AS ?p)
        BIND(?mode AS ?o)
        BIND(?cropLabel AS ?sLabel)
        BIND(?modeLabel AS ?oLabel)
    }}
    UNION
    {{
        # 작물 -> NCS 역량 관계
        ?edu ex:related_to ?crop .
        ?crop a ex:Crop .
        ?crop ex:requiresCompetency ?comp .
        ?crop rdfs:label ?cropLabel .
        ?comp rdfs:label ?compLabel .
        BIND(?crop AS ?s)
        BIND(ex:requiresCompetency AS ?p)
        BIND(?comp AS ?o)
        BIND(?cropLabel AS ?sLabel)
        BIND(?compLabel AS ?oLabel)
    }}
}}
LIMIT 100
"""
        
        result = self.execute_query(query)
        
        triples = []
        if result.success:
            for row in result.data:
                triples.append({
                    "subject": row.get("s", ""),
                    "predicate": row.get("p", ""),
                    "object": row.get("o", ""),
                    "subject_label": row.get("sLabel", ""),
                    "object_label": row.get("oLabel", "")
                })
        
        return triples


def main():
    """CLI 진입점 - 자체 테스트 수행"""
    parser = argparse.ArgumentParser(
        description="SPARQL 쿼리 실행 테스트"
    )
    parser.add_argument(
        "--query", "-q",
        type=str,
        help="실행할 SPARQL 쿼리"
    )
    parser.add_argument(
        "--limit", "-l",
        type=int,
        default=5,
        help="결과 제한 수 (기본: 5)"
    )
    
    args = parser.parse_args()
    
    print("=" * 70)
    print("SPARQL 쿼리 실행 테스트")
    print("=" * 70)
    
    try:
        # 실행기 초기화
        executor = SPARQLExecutor()
        
        if args.query:
            # 사용자 지정 쿼리 실행
            print(f"\n쿼리:\n{args.query}")
            result = executor.execute_query(args.query)
        else:
            # 기본 sanity 쿼리
            sanity_query = f"""
PREFIX ncs: <http://example.org/ncs/agriculture#>
PREFIX ex:  <http://example.org/agriculture/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?edu ?title ?difficulty ?url
WHERE {{
    ?edu a ncs:Education ;
         ncs:Title ?title ;
         ncs:URL ?url .
    OPTIONAL {{ ?edu ncs:Difficulty ?difficulty }}
}}
LIMIT {args.limit}
"""
            print(f"\nSanity Query: Education {args.limit}개 조회")
            result = executor.execute_query(sanity_query)
        
        print(f"\n실행 시간: {result.execution_time_ms:.2f}ms")
        print(f"성공: {result.success}")
        
        if result.success:
            print(f"결과 수: {len(result.data)}")
            print("\n결과:")
            for i, row in enumerate(result.data, 1):
                print(f"\n--- {i} ---")
                for key, value in row.items():
                    if value:
                        display_value = value[:80] + "..." if len(str(value)) > 80 else value
                        print(f"  {key}: {display_value}")
        else:
            print(f"오류: {result.error}")
        
        # 추가 테스트: Phase0/Phase1 실행
        print("\n" + "=" * 70)
        print("Phase0 + Phase1 통합 테스트")
        print("=" * 70)
        
        # 간단한 Phase0 쿼리
        phase0_query = """
PREFIX ncs: <http://example.org/ncs/agriculture#>
PREFIX ex:  <http://example.org/agriculture/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?entity ?label
WHERE {
    ?entity a ex:Crop ;
            rdfs:label ?label .
    FILTER(CONTAINS(LCASE(STR(?label)), "토마토"))
}
LIMIT 5
"""
        phase0_result = executor.execute_phase0([phase0_query])
        print(f"\nPhase0 결과: {phase0_result.resolved_entities}")
        
        # Phase1 쿼리
        phase1_query = """
PREFIX ncs: <http://example.org/ncs/agriculture#>
PREFIX ex:  <http://example.org/agriculture/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT DISTINCT ?edu ?title ?url ?provider ?difficulty ?entityLabel
WHERE {
    ?edu a ncs:Education ;
         ncs:Title ?title ;
         ncs:URL ?url .
    
    OPTIONAL { ?edu ncs:Provider ?provider }
    OPTIONAL { ?edu ncs:Difficulty ?difficulty }
    
    ?edu ex:related_to ?entity .
    ?entity rdfs:label ?entityLabel .
    
    FILTER(CONTAINS(LCASE(STR(?entityLabel)), "토마토"))
}
LIMIT 5
"""
        phase1_result = executor.execute_phase1([phase1_query])
        print(f"\nPhase1 결과: {len(phase1_result.educations)}개 교육 콘텐츠 조회")
        for edu in phase1_result.educations[:3]:
            print(f"  - {edu['title'][:50]}...")
        
        print("\n✅ 실행 테스트 완료!")
        
    except Exception as e:
        logger.error(f"테스트 실패: {e}")
        print(f"\n❌ 오류 발생: {e}")
        print("\n해결 방법:")
        print("  1. data/ 디렉터리에 TTL 파일들이 있는지 확인하세요")
        print("  2. load_graph.py가 정상 동작하는지 확인하세요")
        return 1
    
    return 0


if __name__ == "__main__":
    exit(main())
