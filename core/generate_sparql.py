"""
generate_sparql.py - SPARQL 쿼리 생성 모듈

이 모듈은 사용자의 자연어 질문에서 키워드를 추출하고,
2-Phase GraphRAG 방식의 SPARQL 쿼리를 생성합니다.

Phase 0: 엔티티 해소 (Entity Resolution)
Phase 1: 교육 콘텐츠 조회 (Education Retrieval)

사용법:
    python generate_sparql.py                      # 예시 입력으로 테스트
    python generate_sparql.py -q "토마토 재배 방법"  # 특정 질문으로 테스트
"""

import argparse
import asyncio
import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List
from pathlib import Path

# .env 파일 로드
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

# Gemini API
from google import genai
from google.genai import types

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# SPARQL 쿼리 Prefix (절대 규칙)
SPARQL_PREFIXES = """PREFIX ncs: <http://example.org/ncs/agriculture#>
PREFIX ex:  <http://example.org/agriculture/>
PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX owl:  <http://www.w3.org/2002/07/owl#>
PREFIX xsd:  <http://www.w3.org/2001/XMLSchema#>
"""

# 스키마 요약 (LLM에게 제공)
SCHEMA_SUMMARY = """
[클래스]
- ncs:Education: 교육 콘텐츠 (속성: ncs:Title, ncs:Provider, ncs:Difficulty, ncs:EduMethod, ncs:URL, ncs:Cost, ncs:RecogHours, ncs:Start, ncs:End)
- ex:Crop: 작물 (예: 토마토, 딸기, 고추, 상추, 파프리카, 포도, 사과 등)
- ex:Topic: 주제 (예: 귀농귀촌, 스마트팜, 경영, 마케팅, 창업, ICT, 6차산업 등)
- ex:AgriTech: 농업기술 (예: 재배, 수확, 병해충, 관수, 시비, 육묘, 접목, 수경재배 등)
- ex:CultivationMode: 재배방식 (시설재배, 노지재배, 수도작(논), 밭작물)
- ncs:NCSCompetency: NCS 역량 대분류 (수도작재배, 전작재배, 채소재배, 과수재배, 화훼재배, 버섯재배, 특용작물재배, 시설원예)
- ncs:NCSUnit: NCS 능력단위 (subClassOf ncs:NCSCompetency)

[Object Property]
- ex:related_to: ncs:Education -> ex:Crop/ex:Topic/ex:AgriTech/ex:CultivationMode
- ex:requiresCompetency: ex:Crop -> ncs:NCSCompetency
- ex:hasCultivationMode: ex:Crop -> ex:CultivationMode

[Datatype Property]
- rdfs:label: 모든 엔티티의 표시 이름 (한국어)

[난이도(Difficulty) 값]
- "예비농": 입문/초급
- "전업농": 중급/심화
"""

# 키워드 추출을 위한 Few-shot 예시
KEYWORD_EXTRACTION_EXAMPLES = """
예시 1:
질문: "나는 딸기를 스마트팜으로 키우고 싶어"
키워드: ["딸기", "스마트팜"]
분류: {"crop": ["딸기"], "topic": ["스마트팜"], "agritech": [], "cultivation_mode": []}

예시 2:
질문: "나는 예비농인데 토마토를 전작에서 키우고 싶어"
키워드: ["토마토", "전작"]
분류: {"crop": ["토마토"], "topic": [], "agritech": [], "cultivation_mode": [], "ncs": ["전작재배"]}

예시 3:
질문: "고추 병해충 관리 방법 알려줘"
키워드: ["고추", "병해충"]
분류: {"crop": ["고추"], "topic": [], "agritech": ["병해충"], "cultivation_mode": []}

예시 4:
질문: "귀농 준비하는데 창업에 필요한 교육 찾아줘"
키워드: ["귀농", "창업"]
분류: {"crop": [], "topic": ["귀농", "창업"], "agritech": [], "cultivation_mode": []}

예시 5:
질문: "시설재배로 상추 재배하는 방법"
키워드: ["시설재배", "상추", "재배"]
분류: {"crop": ["상추"], "topic": [], "agritech": ["재배"], "cultivation_mode": ["시설재배"]}

예시 6:
질문: "포도 수확 후 관리 교육"
키워드: ["포도", "수확 후 관리"]
분류: {"crop": ["포도"], "topic": [], "agritech": ["수확 후 관리"], "cultivation_mode": []}
"""

# 엔티티별 예시 키워드
ENTITY_EXAMPLES = {
    "crop": "토마토, 딸기, 고추, 상추, 파프리카, 오이, 배추, 사과, 포도, 감귤, 벼, 콩, 마늘, 양파, 감자, 고구마, 호박, 수박, 참외, 멜론, 블루베리, 버섯, 표고버섯, 느타리버섯",
    "topic": "귀농, 귀농귀촌, 스마트팜, 경영, 마케팅, 창업, ICT, 6차산업, 유통, 식품가공, 금융, 정책, 수출, 농촌관광, 빅데이터, 회계, 자금, 안전",
    "agritech": "재배, 수확, 병해충, 관수, 시비, 육묘, 접목, 수경재배, 양액재배, 토양, 비료, 농약, 수분, 정식, 파종, 전정, 적과, 수형, 온습도 관리, 환경관리, 품종",
    "cultivation_mode": "시설재배, 노지재배, 수도작(논), 밭작물",
    "ncs": "수도작재배, 전작재배, 채소재배, 과수재배, 화훼재배, 버섯재배, 특용작물재배, 시설원예"
}


@dataclass
class UserProfile:
    """사용자 프로필"""
    name: Optional[str] = None
    age: Optional[int] = None
    gender: Optional[str] = None
    region: Optional[str] = None  # 희망지역 (도 단위)
    farming_year: Optional[int] = None  # 영농 연차
    farming_level: Optional[str] = None  # 예비농, 신규농, 성장농, 전문농
    prefer_mode: Optional[str] = None  # 선호 재배방식: OpenField, Facility, Paddy, Upland
    
    # 하위 호환성을 위한 level 프로퍼티
    @property
    def level(self) -> Optional[str]:
        """farming_level을 난이도 필터용으로 변환"""
        if self.farming_level in ["예비농", "신규농"]:
            return "예비농"
        elif self.farming_level in ["성장농", "전문농"]:
            return "전업농"
        return self.farming_level


@dataclass
class ExtractedKeywords:
    """추출된 키워드"""
    raw_keywords: List[str] = field(default_factory=list)
    crop: List[str] = field(default_factory=list)
    topic: List[str] = field(default_factory=list)
    agritech: List[str] = field(default_factory=list)
    cultivation_mode: List[str] = field(default_factory=list)
    ncs: List[str] = field(default_factory=list)


@dataclass 
class SPARQLQueries:
    """생성된 SPARQL 쿼리들"""
    phase0_entity_resolution: List[str] = field(default_factory=list)
    phase1_education_retrieval: List[str] = field(default_factory=list)
    extracted_keywords: Optional[ExtractedKeywords] = None


class SPARQLGenerator:
    """SPARQL 쿼리 생성기"""
    
    def __init__(self, api_key: Optional[str] = None, model_name: str = "gemini-2.0-flash"):
        """
        Args:
            api_key: Gemini API 키 (없으면 환경변수에서 로드)
            model_name: 사용할 모델명
        """
        self.api_key = api_key or os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        self.model_name = model_name
        self.client = None
        
        if self.api_key:
            self.client = genai.Client(api_key=self.api_key)
            logger.info(f"Gemini 클라이언트 초기화: {model_name}")
        else:
            logger.warning("API 키 없음 - 규칙 기반 키워드 추출만 사용")
    
    def _build_keyword_extraction_prompt(self, question: str, profile: UserProfile) -> str:
        """키워드 추출 프롬프트 생성"""
        profile_info = ""
        if profile.level:
            profile_info = f"\n사용자 레벨: {profile.level}"
        
        return f"""당신은 농업 교육 검색 시스템의 키워드 추출 전문가입니다.
사용자의 질문에서 농업 관련 키워드를 추출하고 분류해주세요.

{SCHEMA_SUMMARY}

[엔티티별 예시 키워드]
- 작물(crop): {ENTITY_EXAMPLES['crop']}
- 주제(topic): {ENTITY_EXAMPLES['topic']}
- 농업기술(agritech): {ENTITY_EXAMPLES['agritech']}
- 재배방식(cultivation_mode): {ENTITY_EXAMPLES['cultivation_mode']}
- NCS역량(ncs): {ENTITY_EXAMPLES['ncs']}

{KEYWORD_EXTRACTION_EXAMPLES}

---
사용자 질문: {question}{profile_info}

위 질문에서 농업 관련 키워드를 추출하고, 아래 JSON 형식으로 응답하세요:
{{
  "raw_keywords": ["키워드1", "키워드2", ...],
  "crop": ["작물명"],
  "topic": ["주제"],
  "agritech": ["기술명"],
  "cultivation_mode": ["재배방식"],
  "ncs": ["NCS역량"]
}}

JSON만 출력하세요:"""

    async def extract_keywords_with_llm(
        self, 
        question: str, 
        profile: UserProfile
    ) -> ExtractedKeywords:
        """
        LLM을 사용한 키워드 추출
        
        Args:
            question: 사용자 질문
            profile: 사용자 프로필
            
        Returns:
            추출된 키워드
        """
        if not self.client:
            return self.extract_keywords_rule_based(question)
        
        prompt = self._build_keyword_extraction_prompt(question, profile)
        
        try:
            response = await asyncio.to_thread(
                self.client.models.generate_content,
                model=self.model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.2,
                    max_output_tokens=500,
                    response_mime_type="application/json",
                ),
            )
            
            if response.text:
                # JSON 파싱
                text = response.text.strip()
                # JSON 블록 추출
                if "```" in text:
                    match = re.search(r'```(?:json)?\s*(.*?)\s*```', text, re.DOTALL)
                    if match:
                        text = match.group(1)
                
                data = json.loads(text)
                return ExtractedKeywords(
                    raw_keywords=data.get("raw_keywords", []),
                    crop=data.get("crop", []),
                    topic=data.get("topic", []),
                    agritech=data.get("agritech", []),
                    cultivation_mode=data.get("cultivation_mode", []),
                    ncs=data.get("ncs", [])
                )
        except Exception as e:
            logger.warning(f"LLM 키워드 추출 실패, 규칙 기반으로 폴백: {e}")
        
        return self.extract_keywords_rule_based(question)
    
    def extract_keywords_rule_based(self, question: str) -> ExtractedKeywords:
        """
        규칙 기반 키워드 추출 (LLM 사용 불가 시 폴백)
        
        Args:
            question: 사용자 질문
            
        Returns:
            추출된 키워드
        """
        keywords = ExtractedKeywords()
        question_lower = question.lower()
        
        # 간단한 키워드 매칭
        crop_keywords = ["토마토", "딸기", "고추", "상추", "파프리카", "오이", "배추", 
                        "사과", "포도", "감귤", "벼", "콩", "마늘", "양파", "감자",
                        "고구마", "호박", "수박", "참외", "멜론", "블루베리", "버섯"]
        topic_keywords = ["귀농", "귀촌", "스마트팜", "경영", "마케팅", "창업", "ICT",
                         "6차산업", "유통", "식품가공", "금융", "정책", "수출"]
        tech_keywords = ["재배", "수확", "병해충", "관수", "시비", "육묘", "접목",
                        "수경재배", "양액재배", "토양", "비료", "농약", "수분", "정식"]
        mode_keywords = ["시설재배", "노지재배", "수도작", "밭작물", "시설", "노지"]
        
        for kw in crop_keywords:
            if kw in question:
                keywords.crop.append(kw)
                keywords.raw_keywords.append(kw)
        
        for kw in topic_keywords:
            if kw in question:
                keywords.topic.append(kw)
                keywords.raw_keywords.append(kw)
        
        for kw in tech_keywords:
            if kw in question:
                keywords.agritech.append(kw)
                keywords.raw_keywords.append(kw)
        
        for kw in mode_keywords:
            if kw in question:
                keywords.cultivation_mode.append(kw)
                keywords.raw_keywords.append(kw)
        
        return keywords
    
    def generate_phase0_queries(self, keywords: ExtractedKeywords) -> List[str]:
        """
        Phase 0: 엔티티 해소 쿼리 생성
        
        rdfs:label 기반으로 질문의 키워드를 IRI로 매핑
        """
        queries = []
        
        # 작물 엔티티 탐색
        if keywords.crop:
            for crop in keywords.crop:
                query = f"""{SPARQL_PREFIXES}
SELECT ?entity ?label
WHERE {{
    ?entity a ex:Crop ;
            rdfs:label ?label .
    FILTER(LCASE(STR(?label)) = LCASE("{crop}") || 
           CONTAINS(LCASE(STR(?label)), LCASE("{crop}")))
}}
LIMIT 5"""
                queries.append(query)
        
        # 주제 엔티티 탐색
        if keywords.topic:
            for topic in keywords.topic:
                query = f"""{SPARQL_PREFIXES}
SELECT ?entity ?label
WHERE {{
    ?entity a ex:Topic ;
            rdfs:label ?label .
    FILTER(LCASE(STR(?label)) = LCASE("{topic}") || 
           CONTAINS(LCASE(STR(?label)), LCASE("{topic}")))
}}
LIMIT 5"""
                queries.append(query)
        
        # 농업기술 엔티티 탐색
        if keywords.agritech:
            for tech in keywords.agritech:
                query = f"""{SPARQL_PREFIXES}
SELECT ?entity ?label
WHERE {{
    ?entity a ex:AgriTech ;
            rdfs:label ?label .
    FILTER(LCASE(STR(?label)) = LCASE("{tech}") || 
           CONTAINS(LCASE(STR(?label)), LCASE("{tech}")))
}}
LIMIT 5"""
                queries.append(query)
        
        # 재배방식 엔티티 탐색
        if keywords.cultivation_mode:
            for mode in keywords.cultivation_mode:
                query = f"""{SPARQL_PREFIXES}
SELECT ?entity ?label
WHERE {{
    ?entity a ex:CultivationMode ;
            rdfs:label ?label .
    FILTER(CONTAINS(LCASE(STR(?label)), LCASE("{mode}")))
}}
LIMIT 5"""
                queries.append(query)
        
        # NCS 역량 탐색
        if keywords.ncs:
            for ncs in keywords.ncs:
                query = f"""{SPARQL_PREFIXES}
SELECT ?entity ?label
WHERE {{
    ?entity a ncs:NCSCompetency ;
            rdfs:label ?label .
    FILTER(CONTAINS(LCASE(STR(?label)), LCASE("{ncs}")))
}}
LIMIT 5"""
                queries.append(query)
        
        # 키워드가 없거나 너무 적으면 넓은 탐색 추가
        if not queries:
            # 전체 질문에서 단어 추출하여 넓은 탐색
            query = f"""{SPARQL_PREFIXES}
SELECT ?entity ?label ?type
WHERE {{
    VALUES ?type {{ ex:Crop ex:Topic ex:AgriTech ex:CultivationMode }}
    ?entity a ?type ;
            rdfs:label ?label .
}}
LIMIT 20"""
            queries.append(query)
        
        return queries
    
    def generate_phase1_queries(
        self, 
        keywords: ExtractedKeywords,
        resolved_entities: List[str] = None,
        profile: UserProfile = None
    ) -> List[str]:
        """
        Phase 1: 교육 콘텐츠 조회 쿼리 생성
        
        우선순위:
        1. 작물 직접 매칭 (작물 키워드가 있을 때 최우선)
        2. 작물 + 주제/기술 조합 매칭
        3. 주제/기술만 있을 때 해당 키워드로 검색
        
        Args:
            keywords: 추출된 키워드
            resolved_entities: Phase 0에서 해소된 엔티티 IRI 목록
            profile: 사용자 프로필 (난이도 조절용)
        """
        queries = []
        
        # 난이도 필터 (선택적)
        difficulty_filter = ""
        difficulty_optional_filter = ""
        if profile and profile.level:
            difficulty_optional_filter = f'FILTER(!BOUND(?difficulty) || ?difficulty = "{profile.level}")'
        
        # ============================================================
        # 쿼리 1: 작물 직접 매칭 (최우선)
        # - 작물 키워드가 있으면 해당 작물과 directly related된 교육 검색
        # ============================================================
        if keywords.crop:
            crop_filters = " || ".join([
                f'LCASE(STR(?cropLabel)) = LCASE("{crop}")'
                for crop in keywords.crop
            ])
            
            query = f"""{SPARQL_PREFIXES}
SELECT DISTINCT ?edu ?title ?url ?provider ?difficulty ?eduMethod ?cost ?recogHours ?cropLabel AS ?entityLabel
WHERE {{
    # 작물 엔티티 찾기
    ?crop a ex:Crop ;
          rdfs:label ?cropLabel .
    FILTER({crop_filters})
    
    # 해당 작물과 연결된 교육 찾기
    ?edu ex:related_to ?crop .
    ?edu a ncs:Education ;
         ncs:Title ?title ;
         ncs:URL ?url .
    
    OPTIONAL {{ ?edu ncs:Provider ?provider }}
    OPTIONAL {{ ?edu ncs:Difficulty ?difficulty }}
    OPTIONAL {{ ?edu ncs:EduMethod ?eduMethod }}
    OPTIONAL {{ ?edu ncs:Cost ?cost }}
    OPTIONAL {{ ?edu ncs:RecogHours ?recogHours }}
    
    {difficulty_optional_filter}
}}
LIMIT 20"""
            queries.append(query)
        
        # ============================================================
        # 쿼리 2: 작물 + 주제/기술 조합 매칭
        # - 작물 교육 중에서 주제/기술도 함께 연결된 것 우선
        # ============================================================
        if keywords.crop and (keywords.topic or keywords.agritech):
            crop_filter = " || ".join([
                f'LCASE(STR(?cropLabel)) = LCASE("{crop}")'
                for crop in keywords.crop
            ])
            
            other_keywords = keywords.topic + keywords.agritech
            other_filter = " || ".join([
                f'LCASE(STR(?otherLabel)) = LCASE("{kw}")'
                for kw in other_keywords
            ])
            
            query = f"""{SPARQL_PREFIXES}
SELECT DISTINCT ?edu ?title ?url ?provider ?difficulty ?eduMethod ?cropLabel ?otherLabel
WHERE {{
    # 작물과 연결된 교육
    ?crop a ex:Crop ;
          rdfs:label ?cropLabel .
    FILTER({crop_filter})
    ?edu ex:related_to ?crop .
    
    # 동시에 주제/기술과도 연결된 교육
    ?edu ex:related_to ?other .
    ?other rdfs:label ?otherLabel .
    FILTER(?other != ?crop)
    FILTER({other_filter})
    
    ?edu a ncs:Education ;
         ncs:Title ?title ;
         ncs:URL ?url .
    
    OPTIONAL {{ ?edu ncs:Provider ?provider }}
    OPTIONAL {{ ?edu ncs:Difficulty ?difficulty }}
    OPTIONAL {{ ?edu ncs:EduMethod ?eduMethod }}
    
    {difficulty_optional_filter}
}}
LIMIT 15"""
            queries.append(query)
        
        # ============================================================
        # 쿼리 3: 주제/기술만 있을 때 (작물 없는 경우)
        # ============================================================
        if not keywords.crop and (keywords.topic or keywords.agritech or keywords.cultivation_mode):
            other_keywords = keywords.topic + keywords.agritech + keywords.cultivation_mode
            other_filter = " || ".join([
                f'LCASE(STR(?entityLabel)) = LCASE("{kw}")'
                for kw in other_keywords
            ])
            
            query = f"""{SPARQL_PREFIXES}
SELECT DISTINCT ?edu ?title ?url ?provider ?difficulty ?eduMethod ?cost ?recogHours ?entityLabel
WHERE {{
    ?edu a ncs:Education ;
         ncs:Title ?title ;
         ncs:URL ?url .
    
    ?edu ex:related_to ?entity .
    ?entity rdfs:label ?entityLabel .
    FILTER({other_filter})
    
    OPTIONAL {{ ?edu ncs:Provider ?provider }}
    OPTIONAL {{ ?edu ncs:Difficulty ?difficulty }}
    OPTIONAL {{ ?edu ncs:EduMethod ?eduMethod }}
    OPTIONAL {{ ?edu ncs:Cost ?cost }}
    OPTIONAL {{ ?edu ncs:RecogHours ?recogHours }}
    
    {difficulty_optional_filter}
}}
LIMIT 15"""
            queries.append(query)
        
        # ============================================================
        # 쿼리 4: 제목 기반 보조 검색 (폴백)
        # ============================================================
        if keywords.raw_keywords:
            title_filters = " || ".join([
                f'CONTAINS(LCASE(STR(?title)), LCASE("{kw}"))'
                for kw in keywords.raw_keywords[:3]
            ])
            
            query = f"""{SPARQL_PREFIXES}
SELECT DISTINCT ?edu ?title ?url ?provider ?difficulty ?eduMethod
WHERE {{
    ?edu a ncs:Education ;
         ncs:Title ?title ;
         ncs:URL ?url .
    
    OPTIONAL {{ ?edu ncs:Provider ?provider }}
    OPTIONAL {{ ?edu ncs:Difficulty ?difficulty }}
    OPTIONAL {{ ?edu ncs:EduMethod ?eduMethod }}
    
    FILTER({title_filters})
}}
LIMIT 10"""
            queries.append(query)
        
        # ============================================================
        # 쿼리 5: 작물 확장 정보 (재배방식/NCS 역량)
        # ============================================================
        if keywords.crop:
            crop_name = keywords.crop[0]
            query = f"""{SPARQL_PREFIXES}
SELECT ?crop ?cropLabel ?mode ?modeLabel ?comp ?compLabel
WHERE {{
    ?crop a ex:Crop ;
          rdfs:label ?cropLabel .
    FILTER(LCASE(STR(?cropLabel)) = LCASE("{crop_name}"))
    
    OPTIONAL {{
        ?crop ex:hasCultivationMode ?mode .
        ?mode rdfs:label ?modeLabel .
    }}
    OPTIONAL {{
        ?crop ex:requiresCompetency ?comp .
        ?comp rdfs:label ?compLabel .
    }}
}}"""
            queries.append(query)
        
        return queries
    
    async def generate_queries(
        self, 
        question: str, 
        profile: UserProfile = None
    ) -> SPARQLQueries:
        """
        전체 SPARQL 쿼리 생성
        
        Args:
            question: 사용자 질문
            profile: 사용자 프로필
            
        Returns:
            생성된 SPARQL 쿼리들
        """
        if profile is None:
            profile = UserProfile()
        
        # 키워드 추출
        keywords = await self.extract_keywords_with_llm(question, profile)
        logger.info(f"추출된 키워드: {keywords}")
        
        # Phase 0 쿼리 생성
        phase0_queries = self.generate_phase0_queries(keywords)
        
        # Phase 1 쿼리 생성
        phase1_queries = self.generate_phase1_queries(keywords, profile=profile)
        
        return SPARQLQueries(
            phase0_entity_resolution=phase0_queries,
            phase1_education_retrieval=phase1_queries,
            extracted_keywords=keywords
        )
    
    def generate_queries_sync(
        self, 
        question: str, 
        profile: UserProfile = None
    ) -> SPARQLQueries:
        """동기 버전의 쿼리 생성"""
        return asyncio.run(self.generate_queries(question, profile))


def main():
    """CLI 진입점 - 자체 테스트 수행"""
    parser = argparse.ArgumentParser(
        description="SPARQL 쿼리 생성 테스트"
    )
    parser.add_argument(
        "-q", "--question",
        type=str,
        default="토마토를 스마트팜으로 재배하고 싶어요",
        help="테스트할 질문"
    )
    parser.add_argument(
        "-l", "--level",
        type=str,
        default="예비농",
        help="사용자 레벨 (예비농, 전업농)"
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="LLM 없이 규칙 기반만 사용"
    )
    
    args = parser.parse_args()
    
    print("=" * 70)
    print("SPARQL 쿼리 생성 테스트")
    print("=" * 70)
    print(f"\n질문: {args.question}")
    print(f"레벨: {args.level}")
    
    # 프로필 생성
    profile = UserProfile(level=args.level)
    
    # 생성기 초기화
    api_key = None if args.no_llm else os.getenv("GOOGLE_API_KEY")
    generator = SPARQLGenerator(api_key=api_key)
    
    try:
        # 쿼리 생성
        queries = generator.generate_queries_sync(args.question, profile)
        
        # 결과 출력
        print("\n" + "=" * 70)
        print("추출된 키워드")
        print("=" * 70)
        if queries.extracted_keywords:
            kw = queries.extracted_keywords
            print(f"  원본: {kw.raw_keywords}")
            print(f"  작물: {kw.crop}")
            print(f"  주제: {kw.topic}")
            print(f"  기술: {kw.agritech}")
            print(f"  재배방식: {kw.cultivation_mode}")
            print(f"  NCS: {kw.ncs}")
        
        print("\n" + "=" * 70)
        print("## SPARQL (phase0_엔티티해소)")
        print("=" * 70)
        for i, query in enumerate(queries.phase0_entity_resolution, 1):
            print(f"\n--- 쿼리 {i} ---")
            print(query)
        
        print("\n" + "=" * 70)
        print("## SPARQL (phase1_교육콘텐츠조회)")
        print("=" * 70)
        for i, query in enumerate(queries.phase1_education_retrieval, 1):
            print(f"\n--- 쿼리 {i} ---")
            print(query)
        
        print("\n✅ 쿼리 생성 완료!")
        
    except Exception as e:
        logger.error(f"테스트 실패: {e}")
        print(f"\n❌ 오류 발생: {e}")
        return 1
    
    return 0


if __name__ == "__main__":
    exit(main())
