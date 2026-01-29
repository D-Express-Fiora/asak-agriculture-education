"""
load_graph.py - RDF/TTL 파일 로드 및 그래프 구성 모듈

이 모듈은 농업교육 지식그래프의 TTL 파일들을 로드하고
RDFLib 그래프로 구성합니다.

사용법:
    python load_graph.py                    # 기본 data/ 디렉터리 로드
    python load_graph.py --path data/       # 특정 디렉터리 로드
    python load_graph.py --file schema.ttl  # 단일 파일 로드
"""

import argparse
import logging
import os
from pathlib import Path
from typing import Optional, Dict, Any

from rdflib import Graph, Namespace, URIRef
from rdflib.namespace import RDF, RDFS, OWL, XSD

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# 네임스페이스 정의 (스키마와 일치)
NCS = Namespace("http://example.org/ncs/agriculture#")
EX = Namespace("http://example.org/agriculture/")


def load_single_file(graph: Graph, filepath: str) -> int:
    """
    단일 TTL 파일을 그래프에 로드
    
    Args:
        graph: RDFLib 그래프 객체
        filepath: TTL 파일 경로
        
    Returns:
        로드된 트리플 수
    """
    before_count = len(graph)
    try:
        graph.parse(filepath, format='turtle')
        added = len(graph) - before_count
        logger.info(f"로드 완료: {filepath} ({added} 트리플)")
        return added
    except Exception as e:
        logger.error(f"파일 로드 실패 [{filepath}]: {e}")
        raise


def load_graph_from_directory(
    directory: str,
    file_pattern: str = "*.ttl"
) -> Graph:
    """
    디렉터리 내 TTL 파일들을 로드하여 그래프 구성
    
    Args:
        directory: TTL 파일이 있는 디렉터리 경로
        file_pattern: 로드할 파일 패턴 (기본: *.ttl)
        
    Returns:
        구성된 RDFLib 그래프
    """
    graph = Graph()
    
    # 네임스페이스 바인딩
    graph.bind("ncs", NCS)
    graph.bind("ex", EX)
    graph.bind("rdf", RDF)
    graph.bind("rdfs", RDFS)
    graph.bind("owl", OWL)
    graph.bind("xsd", XSD)
    
    dir_path = Path(directory)
    
    if not dir_path.exists():
        raise FileNotFoundError(f"디렉터리를 찾을 수 없습니다: {directory}")
    
    # schema.ttl 먼저 로드 (존재하는 경우)
    schema_path = dir_path / "schema.ttl"
    if schema_path.exists():
        load_single_file(graph, str(schema_path))
    
    # 패턴에 맞는 파일들 로드
    ttl_files = list(dir_path.glob(file_pattern))
    
    if not ttl_files:
        logger.warning(f"'{file_pattern}' 패턴에 맞는 파일이 없습니다: {directory}")
        # 모든 TTL 파일 시도
        ttl_files = list(dir_path.glob("*.ttl"))
    
    for ttl_file in sorted(ttl_files):
        if ttl_file.name == "schema.ttl":
            continue  # 이미 로드됨
        if "농업포털_강좌_온톨로지" in ttl_file.name:
            continue  # 별도 온톨로지 파일은 제외
        try:
            load_single_file(graph, str(ttl_file))
        except Exception as e:
            logger.warning(f"파일 스킵: {ttl_file} - {e}")
    
    return graph


def load_graph_from_files(filepaths: list[str]) -> Graph:
    """
    특정 TTL 파일들을 로드하여 그래프 구성
    
    Args:
        filepaths: TTL 파일 경로 리스트
        
    Returns:
        구성된 RDFLib 그래프
    """
    graph = Graph()
    
    # 네임스페이스 바인딩
    graph.bind("ncs", NCS)
    graph.bind("ex", EX)
    graph.bind("rdf", RDF)
    graph.bind("rdfs", RDFS)
    graph.bind("owl", OWL)
    graph.bind("xsd", XSD)
    
    for filepath in filepaths:
        load_single_file(graph, filepath)
    
    return graph


def get_graph_statistics(graph: Graph) -> Dict[str, Any]:
    """
    그래프 통계 정보 반환
    
    Args:
        graph: RDFLib 그래프
        
    Returns:
        통계 딕셔너리
    """
    stats = {
        "total_triples": len(graph),
        "classes": {},
        "predicates": set()
    }
    
    # 클래스별 인스턴스 수 계산
    class_uris = [
        (NCS.Education, "Education"),
        (EX.Crop, "Crop"),
        (EX.Topic, "Topic"),
        (EX.AgriTech, "AgriTech"),
        (EX.CultivationMode, "CultivationMode"),
        (NCS.NCSCompetency, "NCSCompetency"),
        (NCS.NCSUnit, "NCSUnit"),
    ]
    
    for class_uri, class_name in class_uris:
        query = f"""
        SELECT (COUNT(DISTINCT ?s) AS ?count)
        WHERE {{
            ?s a <{class_uri}> .
        }}
        """
        result = list(graph.query(query))
        if result:
            stats["classes"][class_name] = int(result[0][0])
    
    # 사용된 predicate 목록
    for _, p, _ in graph:
        stats["predicates"].add(str(p))
    
    stats["predicates"] = list(stats["predicates"])
    
    return stats


def create_default_graph() -> Graph:
    """
    기본 데이터 디렉터리에서 그래프 생성
    
    Returns:
        구성된 RDFLib 그래프
    """
    # 현재 스크립트 위치 기준으로 data/ontology 디렉터리 찾기
    script_dir = Path(__file__).parent
    data_dir = script_dir.parent / "data" / "ontology"
    
    if not data_dir.exists():
        raise FileNotFoundError(f"data/ontology 디렉터리를 찾을 수 없습니다: {data_dir}")
    
    return load_graph_from_directory(str(data_dir))


# 전역 그래프 인스턴스 (싱글톤 패턴)
_global_graph: Optional[Graph] = None


def get_graph() -> Graph:
    """
    전역 그래프 인스턴스 반환 (lazy loading)
    
    Returns:
        RDFLib 그래프
    """
    global _global_graph
    if _global_graph is None:
        _global_graph = create_default_graph()
    return _global_graph


def reset_graph():
    """전역 그래프 초기화"""
    global _global_graph
    _global_graph = None


def main():
    """CLI 진입점 - 자체 테스트 수행"""
    parser = argparse.ArgumentParser(
        description="RDF/TTL 파일 로드 및 그래프 구성"
    )
    parser.add_argument(
        "--path", "-p",
        type=str,
        default="data/ontology",
        help="TTL 파일이 있는 디렉터리 경로 (기본: data/ontology)"
    )
    parser.add_argument(
        "--file", "-f",
        type=str,
        help="단일 TTL 파일 경로"
    )
    parser.add_argument(
        "--pattern",
        type=str,
        default="*.ttl",
        help="파일 패턴 (기본: *.ttl, schema.ttl과 농업포털_강좌_온톨로지.ttl 제외)"
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="상세 출력"
    )
    
    args = parser.parse_args()
    
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)
    
    print("=" * 60)
    print("농업교육 지식그래프 로드 테스트")
    print("=" * 60)
    
    try:
        if args.file:
            # 단일 파일 로드
            graph = load_graph_from_files([args.file])
        else:
            # 디렉터리 로드
            graph = load_graph_from_directory(args.path, args.pattern)
        
        # 통계 출력
        stats = get_graph_statistics(graph)
        
        print(f"\n총 트리플 수: {stats['total_triples']:,}")
        print("\n클래스별 인스턴스 수:")
        for class_name, count in stats["classes"].items():
            print(f"  - {class_name}: {count:,}")
        
        print(f"\n사용된 Predicate 수: {len(stats['predicates'])}")
        
        # 샘플 쿼리 테스트
        print("\n" + "=" * 60)
        print("샘플 쿼리 테스트: Education 5개 조회")
        print("=" * 60)
        
        sample_query = """
        PREFIX ncs: <http://example.org/ncs/agriculture#>
        PREFIX ex:  <http://example.org/agriculture/>
        
        SELECT ?edu ?title ?difficulty
        WHERE {
            ?edu a ncs:Education ;
                 ncs:Title ?title .
            OPTIONAL { ?edu ncs:Difficulty ?difficulty }
        }
        LIMIT 5
        """
        
        results = list(graph.query(sample_query))
        for row in results:
            print(f"  - {row.title[:50]}... (난이도: {row.difficulty or 'N/A'})")
        
        print("\n✅ 그래프 로드 테스트 완료!")
        
    except Exception as e:
        logger.error(f"테스트 실패: {e}")
        print(f"\n❌ 오류 발생: {e}")
        print("\n해결 방법:")
        print("  1. data/ 디렉터리가 존재하는지 확인하세요")
        print("  2. TTL 파일들이 올바른 형식인지 확인하세요")
        print("  3. --path 옵션으로 다른 경로를 지정해 보세요")
        return 1
    
    return 0


if __name__ == "__main__":
    exit(main())
