#!/usr/bin/env python3
"""
커리큘럼 추천 모듈

점수 기반으로 강의를 선별하고, LLM을 활용하여 커리큘럼을 구성합니다.

점수 체계:
1. Crop 매칭: 키워드의 crop과 강의의 crop 관계가 있으면 +2점
2. 난이도 매칭: 같으면 +3점, 1단계 차이 +2점, 2단계 차이 +1점, 3단계 차이 +0점
3. NCS 스케일 점수: Crop-NCS 관계 기반 CSV의 스케일 점수 가산

사용법:
    python curriculum_recommender.py --crop 딸기 --level 예비농 --question "딸기 재배를 배우고 싶어요"
"""

import argparse
import asyncio
import csv
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

# .env 파일 로드
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

# Gemini API
try:
    from google import genai
    from google.genai import types
    GENAI_AVAILABLE = True
except ImportError:
    GENAI_AVAILABLE = False
    genai = None
    types = None

# RDFLib
from rdflib import Graph, Namespace, RDF, RDFS

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# 네임스페이스
NCS = Namespace("http://example.org/ncs/agriculture#")
EX = Namespace("http://example.org/agriculture/")


# 난이도 레벨 순서 (낮은 인덱스 = 초급)
DIFFICULTY_LEVELS = ["예비농", "신규농", "성장농", "전문농"]

# CSV의 매칭 클래스 -> 그래프의 NCS 매핑 (schema.ttl 기준)
# 그래프에 존재하는 NCS: 수도작재배, 전작재배, 채소재배, 과수재배, 화훼재배, 버섯재배, 특용작물재배, 시설원예
NCS_CLASS_MAPPING = {
    "01. 수도작재배": ["수도작재배"],
    "02. 전작재배": ["전작재배"],
    "03. 채소재배": ["채소재배"],
    "04. 과수재배": ["과수재배"],
    "05. 화훼재배": ["화훼재배"],
    "06. 버섯재배": ["버섯재배"],
    "07. 특용작물재배": ["특용작물재배"],
    "08. 시설원예": ["시설원예"],
    # 유기재배는 그래프에 없으므로 관련 NCS 전체에 매핑
    "09. 유기재배": ["채소재배", "과수재배", "특용작물재배", "전작재배", "시설원예"],
    # 기타 매핑
    "02. 농촌체험시설운영": ["시설원예"],
    "02. 육종": ["채소재배", "과수재배"],
    "01. 종자계획": ["채소재배", "과수재배", "전작재배"],
    "01. 작물재배": ["채소재배", "전작재배"],
    "04. 농산물품질관리": ["채소재배", "과수재배"],
    "01. 농촌체험상품개발": ["시설원예"],
    "24. 농림어업": ["채소재배", "과수재배", "전작재배"],
    "NCS 농업 분류 전체": None,  # 전체는 매핑 없음
}


@dataclass
class Education:
    """교육 정보"""
    iri: str
    title: str
    provider: str = ""
    difficulty: str = ""
    edu_method: str = ""
    url: str = ""
    cost: str = ""
    recog_hours: str = ""
    related_crops: List[str] = field(default_factory=list)
    related_ncs: List[str] = field(default_factory=list)


@dataclass
class ScoredEducation:
    """점수가 매겨진 교육"""
    education: Education
    total_score: float = 0.0
    crop_score: float = 0.0
    difficulty_score: float = 0.0
    ncs_score: float = 0.0
    score_details: str = ""


@dataclass
class CurriculumResult:
    """커리큘럼 추천 결과"""
    user_name: Optional[str] = None
    user_level: str = "예비농"
    target_crops: List[str] = field(default_factory=list)
    scored_educations: List[ScoredEducation] = field(default_factory=list)
    filtered_educations: List[ScoredEducation] = field(default_factory=list)
    curriculum_text: str = ""
    curriculum_order: List[Dict] = field(default_factory=list)


class CurriculumRecommender:
    """커리큘럼 추천기"""
    
    def __init__(
        self,
        graph: Graph = None,
        csv_path: str = None,
        api_key: Optional[str] = None,
        model_name: str = "gemini-2.0-flash"
    ):
        """
        Args:
            graph: RDF 그래프 (None이면 로드)
            csv_path: lecture_class_crop_similarity_result.csv 경로
            api_key: Gemini API 키
            model_name: 모델명
        """
        self.graph = graph
        self.csv_path = csv_path or str(Path(__file__).parent.parent / "data" / "lecture_class_crop_similarity_result.csv")
        self.api_key = api_key or os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        self.model_name = model_name
        self.client = None
        
        if self.api_key and GENAI_AVAILABLE:
            self.client = genai.Client(api_key=self.api_key)
            logger.info(f"Gemini 클라이언트 초기화 완료 (모델: {model_name})")
        elif not GENAI_AVAILABLE:
            logger.warning("google-genai 라이브러리 없음 - LLM 기반 커리큘럼 정렬 불가")
        else:
            logger.warning("API 키 없음 - LLM 기반 커리큘럼 정렬 불가")
        
        # CSV에서 강의-NCS 스케일 점수 로드
        self.lecture_ncs_scores: Dict[str, Dict[str, float]] = {}
        self._load_csv_scores()
        
        # Crop -> NCS 매핑 캐시
        self.crop_ncs_mapping: Dict[str, Set[str]] = {}
        
        # CultivationMode -> NCS 매핑 캐시
        self.cultivation_ncs_mapping: Dict[str, Set[str]] = {}
        
    def _load_csv_scores(self):
        """CSV에서 강의별 NCS 스케일 점수 로드"""
        logger.debug(f"CSV 파일 경로: {self.csv_path}")
        
        if not Path(self.csv_path).exists():
            logger.warning(f"CSV 파일 없음: {self.csv_path}")
            return
        
        try:
            loaded_count = 0
            matched_count = 0
            unmatched_classes = set()
            
            with open(self.csv_path, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    loaded_count += 1
                    lecture_name = row.get('강의명', '').strip()
                    match_class = row.get('매칭_클래스', '').strip()
                    
                    # 디버그: 처음 3개 행 출력
                    if loaded_count <= 3:
                        logger.debug(f"  CSV Row {loaded_count}: 강의명='{lecture_name}', 매칭_클래스='{match_class}'")
                        logger.debug(f"    NCS_CLASS_MAPPING에 있음? {match_class in NCS_CLASS_MAPPING}")
                    try:
                        scale_score = float(row.get('스케일_점수', 0))
                    except ValueError:
                        scale_score = 0.0
                    
                    if lecture_name:
                        if lecture_name not in self.lecture_ncs_scores:
                            self.lecture_ncs_scores[lecture_name] = {}
                        
                        # 매칭 클래스를 NCS 이름 리스트로 변환
                        ncs_names = NCS_CLASS_MAPPING.get(match_class)
                        if ncs_names:  # 리스트 또는 None
                            matched_count += 1
                            for ncs_name in ncs_names:
                                # 가장 높은 점수 유지
                                if ncs_name not in self.lecture_ncs_scores[lecture_name]:
                                    self.lecture_ncs_scores[lecture_name][ncs_name] = scale_score
                                else:
                                    self.lecture_ncs_scores[lecture_name][ncs_name] = max(
                                        self.lecture_ncs_scores[lecture_name][ncs_name],
                                        scale_score
                                    )
                        elif match_class:  # 매칭 안됨
                            unmatched_classes.add(match_class)
            
            logger.info(f"CSV에서 {len(self.lecture_ncs_scores)}개 강의의 NCS 점수 로드 완료 (총 {loaded_count}행, 매칭 {matched_count}건)")
            
            if unmatched_classes:
                logger.warning(f"매칭되지 않은 클래스 ({len(unmatched_classes)}개): {list(unmatched_classes)[:10]}...")
            
            # 디버그: 처음 몇 개 강의 출력
            if self.lecture_ncs_scores:
                sample_lectures = list(self.lecture_ncs_scores.items())[:3]
                for lec_name, ncs_scores in sample_lectures:
                    logger.debug(f"  샘플 - {lec_name}: {ncs_scores}")
                    
        except Exception as e:
            logger.error(f"CSV 로드 실패: {e}", exc_info=True)
    
    def _load_crop_ncs_mapping(self):
        """그래프에서 Crop -> NCS 매핑 로드"""
        if not self.graph:
            return
        
        if self.crop_ncs_mapping:  # 이미 로드됨
            return
        
        query = """
        PREFIX ex: <http://example.org/agriculture/>
        PREFIX ncs: <http://example.org/ncs/agriculture#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        
        SELECT ?crop ?cropLabel ?ncs ?ncsLabel
        WHERE {
            ?crop ex:requiresCompetency ?ncs .
            ?crop rdfs:label ?cropLabel .
            OPTIONAL { ?ncs rdfs:label ?ncsLabel }
        }
        """
        
        try:
            results = self.graph.query(query)
            for row in results:
                crop_label = str(row.cropLabel).replace("@ko", "")
                ncs_iri = str(row.ncs)
                ncs_name = ncs_iri.split("#")[-1] if "#" in ncs_iri else ncs_iri.split("/")[-1]
                
                if crop_label not in self.crop_ncs_mapping:
                    self.crop_ncs_mapping[crop_label] = set()
                self.crop_ncs_mapping[crop_label].add(ncs_name)
            
            logger.info(f"Crop-NCS 매핑 로드: {len(self.crop_ncs_mapping)}개 작물")
        except Exception as e:
            logger.error(f"Crop-NCS 매핑 로드 실패: {e}")
    
    def _load_cultivation_ncs_mapping(self):
        """그래프에서 CultivationMode -> NCS 매핑 로드"""
        if not self.graph:
            return
        
        if self.cultivation_ncs_mapping:  # 이미 로드됨
            return
        
        # 하드코딩된 매핑 (Cultivation_to_NCS.ttl 기반)
        # 그래프 쿼리보다 확실한 방법
        self.cultivation_ncs_mapping = {
            "Facility": {"버섯재배", "시설원예"},
            "시설재배": {"버섯재배", "시설원예"},
            "OpenField": {"채소재배", "과수재배", "화훼재배", "특용작물재배"},
            "노지재배": {"채소재배", "과수재배", "화훼재배", "특용작물재배"},
            "Paddy": {"수도작재배"},
            "수도작": {"수도작재배"},
            "논": {"수도작재배"},
            "Upland": {"전작재배"},
            "전작": {"전작재배"},
            "밭": {"전작재배"},
            "밭작물": {"전작재배"},
        }
        
        # 그래프에서도 로드 시도 (보완용)
        query = """
        PREFIX ex: <http://example.org/ex#>
        PREFIX ncs: <http://example.org/ncs/agriculture#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        
        SELECT ?mode ?modeLabel ?ncs
        WHERE {
            ?mode a ex:CultivationMode ;
                  rdfs:label ?modeLabel ;
                  ex:isMethodFor ?ncs .
        }
        """
        
        try:
            results = self.graph.query(query)
            for row in results:
                mode_label = str(row.modeLabel).replace("@ko", "")
                mode_iri = str(row.mode)
                mode_name = mode_iri.split("#")[-1] if "#" in mode_iri else mode_iri.split("/")[-1]
                ncs_iri = str(row.ncs)
                ncs_name = ncs_iri.split("#")[-1] if "#" in ncs_iri else ncs_iri.split("/")[-1]
                
                # IRI 이름으로 매핑
                if mode_name not in self.cultivation_ncs_mapping:
                    self.cultivation_ncs_mapping[mode_name] = set()
                self.cultivation_ncs_mapping[mode_name].add(ncs_name)
                
                # 라벨로도 매핑
                if mode_label not in self.cultivation_ncs_mapping:
                    self.cultivation_ncs_mapping[mode_label] = set()
                self.cultivation_ncs_mapping[mode_label].add(ncs_name)
            
            logger.info(f"CultivationMode-NCS 매핑 로드: {len(self.cultivation_ncs_mapping)}개 모드")
            logger.debug(f"  매핑 내용: {self.cultivation_ncs_mapping}")
        except Exception as e:
            logger.warning(f"CultivationMode-NCS 그래프 쿼리 실패 (하드코딩 매핑 사용): {e}")
    
    def _get_all_educations(self, target_crops: List[str] = None) -> List[Education]:
        """그래프에서 모든 교육 정보 조회"""
        if not self.graph:
            return []
        
        # 기본 교육 정보 조회
        query = """
        PREFIX ncs: <http://example.org/ncs/agriculture#>
        PREFIX ex: <http://example.org/agriculture/>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        
        SELECT DISTINCT ?edu ?title ?provider ?difficulty ?eduMethod ?url ?cost ?recogHours
        WHERE {
            ?edu a ncs:Education ;
                 ncs:Title ?title .
            OPTIONAL { ?edu ncs:Provider ?provider }
            OPTIONAL { ?edu ncs:Difficulty ?difficulty }
            OPTIONAL { ?edu ncs:EduMethod ?eduMethod }
            OPTIONAL { ?edu ncs:URL ?url }
            OPTIONAL { ?edu ncs:Cost ?cost }
            OPTIONAL { ?edu ncs:RecogHours ?recogHours }
        }
        """
        
        educations: Dict[str, Education] = {}
        
        try:
            results = self.graph.query(query)
            for row in results:
                edu_iri = str(row.edu)
                edu = Education(
                    iri=edu_iri,
                    title=str(row.title) if row.title else "",
                    provider=str(row.provider) if row.provider else "",
                    difficulty=str(row.difficulty) if row.difficulty else "",
                    edu_method=str(row.eduMethod) if row.eduMethod else "",
                    url=str(row.url) if row.url else "",
                    cost=str(row.cost) if row.cost else "",
                    recog_hours=str(row.recogHours) if row.recogHours else "",
                )
                educations[edu_iri] = edu
        except Exception as e:
            logger.error(f"교육 조회 실패: {e}")
            return []
        
        # 교육-작물 관계 조회
        crop_query = """
        PREFIX ncs: <http://example.org/ncs/agriculture#>
        PREFIX ex: <http://example.org/agriculture/>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        
        SELECT ?edu ?cropLabel
        WHERE {
            ?edu a ncs:Education ;
                 ex:related_to ?crop .
            ?crop a ex:Crop ;
                  rdfs:label ?cropLabel .
        }
        """
        
        try:
            results = self.graph.query(crop_query)
            for row in results:
                edu_iri = str(row.edu)
                crop_label = str(row.cropLabel).replace("@ko", "")
                if edu_iri in educations:
                    if crop_label not in educations[edu_iri].related_crops:
                        educations[edu_iri].related_crops.append(crop_label)
        except Exception as e:
            logger.warning(f"교육-작물 관계 조회 실패: {e}")
        
        return list(educations.values())
    
    def _calculate_crop_score(self, education: Education, target_crops: List[str]) -> float:
        """작물 매칭 점수 계산"""
        if not target_crops:
            return 0.0
        
        for crop in target_crops:
            crop_lower = crop.lower()
            # 직접 매칭
            for edu_crop in education.related_crops:
                if crop_lower in edu_crop.lower() or edu_crop.lower() in crop_lower:
                    return 2.0
            # 제목에 작물명 포함
            if crop_lower in education.title.lower():
                return 1.5
        
        return 0.0
    
    def _calculate_difficulty_score(self, education: Education, user_level: str) -> float:
        """난이도 매칭 점수 계산
        
        같으면 +3점, 1단계 차이 +2점, 2단계 차이 +1점, 3단계 차이 +0점
        """
        edu_difficulty = education.difficulty
        
        # 난이도가 없으면 기본 점수
        if not edu_difficulty or edu_difficulty not in DIFFICULTY_LEVELS:
            return 1.0
        
        if user_level not in DIFFICULTY_LEVELS:
            return 1.0
        
        user_idx = DIFFICULTY_LEVELS.index(user_level)
        edu_idx = DIFFICULTY_LEVELS.index(edu_difficulty)
        
        diff = abs(user_idx - edu_idx)
        
        if diff == 0:
            return 2.1
        elif diff == 1:
            return 1.5
        elif diff == 2:
            return 1.0
        else:
            return 0.0
    
    def _calculate_ncs_score(
        self, 
        education: Education, 
        target_crops: List[str],
        cultivation_modes: List[str] = None
    ) -> Tuple[float, str]:
        """NCS 스케일 점수 계산
        
        Crop -> NCS 관계 및 CultivationMode -> NCS 관계에서 
        해당 NCS와 강의의 스케일 점수 매칭
        
        Returns:
            Tuple[float, str]: (점수, 점수 출처 설명)
        """
        self._load_crop_ncs_mapping()
        self._load_cultivation_ncs_mapping()
        
        # 타겟 NCS 수집
        target_ncs: Set[str] = set()
        ncs_sources: List[str] = []
        
        # 1. Crop에서 NCS 수집
        if target_crops:
            for crop in target_crops:
                if crop in self.crop_ncs_mapping:
                    target_ncs.update(self.crop_ncs_mapping[crop])
                    ncs_sources.append(f"crop:{crop}")
        
        # 2. CultivationMode에서 NCS 수집
        if cultivation_modes:
            for mode in cultivation_modes:
                if mode in self.cultivation_ncs_mapping:
                    target_ncs.update(self.cultivation_ncs_mapping[mode])
                    ncs_sources.append(f"mode:{mode}")
        
        if not target_ncs:
            logger.debug(f"  [{education.title[:20]}...] 타겟 NCS 없음")
            return 0.0, ""
        
        logger.debug(f"  [{education.title[:20]}...] 타겟 NCS: {target_ncs} (출처: {ncs_sources})")
        
        # 강의 제목으로 CSV에서 스케일 점수 찾기
        title = education.title
        
        # 정확한 제목 매칭
        if title in self.lecture_ncs_scores:
            ncs_scores = self.lecture_ncs_scores[title]
            max_score = 0.0
            matched_ncs = ""
            for ncs in target_ncs:
                if ncs in ncs_scores:
                    if ncs_scores[ncs] > max_score:
                        max_score = ncs_scores[ncs]
                        matched_ncs = ncs
            if max_score > 0:
                logger.debug(f"  [{title[:20]}...] 정확 매칭 NCS={matched_ncs}, 점수={max_score:.3f}")
            return max_score, f"NCS:{matched_ncs}" if matched_ncs else ""
        
        # 부분 매칭 (제목의 일부가 CSV에 있는 경우)
        best_score = 0.0
        matched_ncs = ""
        for csv_title, ncs_scores in self.lecture_ncs_scores.items():
            if csv_title in title or title in csv_title:
                for ncs in target_ncs:
                    if ncs in ncs_scores:
                        partial_score = ncs_scores[ncs] * 0.8  # 부분 매칭은 80%
                        if partial_score > best_score:
                            best_score = partial_score
                            matched_ncs = ncs
        
        if best_score > 0:
            logger.debug(f"  [{title[:20]}...] 부분 매칭 NCS={matched_ncs}, 점수={best_score:.3f}")
        
        return best_score, f"NCS:{matched_ncs}(부분)" if matched_ncs else ""
    
    def score_educations(
        self,
        target_crops: List[str],
        user_level: str,
        educations: List[Education] = None,
        cultivation_modes: List[str] = None
    ) -> List[ScoredEducation]:
        """모든 교육에 점수 부여
        
        Args:
            target_crops: 대상 작물 목록
            user_level: 사용자 레벨
            educations: 교육 목록 (None이면 전체 조회)
            cultivation_modes: 재배 방식 목록 (예: ["Facility", "시설재배"])
        """
        
        if educations is None:
            educations = self._get_all_educations(target_crops)
        
        scored = []
        
        # 디버그용 카운터
        ncs_scored_count = 0
        
        for edu in educations:
            ncs_score, ncs_detail = self._calculate_ncs_score(edu, target_crops, cultivation_modes)
            crop_score = self._calculate_crop_score(edu, target_crops)
            difficulty_score = self._calculate_difficulty_score(edu, user_level)
            
            total = crop_score + difficulty_score + ncs_score
            
            if ncs_score > 0:
                ncs_scored_count += 1
            
            details = []
            if crop_score > 0:
                details.append(f"작물매칭: +{crop_score:.1f}")
            if difficulty_score > 0:
                details.append(f"난이도매칭: +{difficulty_score:.1f}")
            if ncs_score > 0:
                detail_str = f"NCS스케일: +{ncs_score:.2f}"
                if ncs_detail:
                    detail_str += f" ({ncs_detail})"
                details.append(detail_str)
            
            scored_edu = ScoredEducation(
                education=edu,
                total_score=total,
                crop_score=crop_score,
                difficulty_score=difficulty_score,
                ncs_score=ncs_score,
                score_details=" / ".join(details) if details else "기본점수"
            )
            scored.append(scored_edu)
        
        logger.info(f"NCS 점수 부여된 교육 수: {ncs_scored_count}/{len(educations)}")
        
        # 총점 기준 정렬
        scored.sort(key=lambda x: x.total_score, reverse=True)
        
        return scored
    
    def filter_by_level(
        self,
        scored_educations: List[ScoredEducation],
        user_level: str,
        allow_adjacent: bool = True
    ) -> List[ScoredEducation]:
        """사용자 레벨에 맞는 교육만 필터링
        
        Args:
            scored_educations: 점수가 매겨진 교육 목록
            user_level: 사용자 레벨
            allow_adjacent: 인접 레벨도 허용할지 여부
        """
        if user_level not in DIFFICULTY_LEVELS:
            return scored_educations
        
        user_idx = DIFFICULTY_LEVELS.index(user_level)
        
        # 허용 레벨 설정
        allowed_levels = {user_level}
        if allow_adjacent:
            if user_idx > 0:
                allowed_levels.add(DIFFICULTY_LEVELS[user_idx - 1])
            if user_idx < len(DIFFICULTY_LEVELS) - 1:
                allowed_levels.add(DIFFICULTY_LEVELS[user_idx + 1])
        
        filtered = []
        for se in scored_educations:
            edu_level = se.education.difficulty
            # 난이도 정보가 없거나, 허용 레벨에 포함되면 통과
            if not edu_level or edu_level in allowed_levels:
                filtered.append(se)
        
        return filtered
    
    async def generate_curriculum_order(
        self,
        user_name: Optional[str],
        user_level: str,
        target_crops: List[str],
        educations: List[ScoredEducation],
        question: str = ""
    ) -> Tuple[str, List[Dict]]:
        """LLM을 사용하여 커리큘럼 순서 생성
        
        조건:
        1. 사용자 정보/질문과 유사한 강의 최대 5개 선택
        2. 분야가 많이 겹치지 않도록 구성
        3. 난이도를 낮은 것부터 높은 것으로 배치
        """
        
        if not self.client or not educations:
            return self._generate_template_curriculum(user_name, user_level, educations), []
        
        # 교육 정보 정리 (Top-20 전달)
        edu_list = []
        for i, se in enumerate(educations[:20], 1):
            edu = se.education
            # 분야/카테고리 추출 (제목에서 유추)
            category = self._extract_category(edu.title)
            edu_list.append({
                "번호": i,
                "제목": edu.title,
                "난이도": edu.difficulty or "정보없음",
                "난이도순서": DIFFICULTY_LEVELS.index(edu.difficulty) if edu.difficulty in DIFFICULTY_LEVELS else 99,
                "교육방식": edu.edu_method or "정보없음",
                "관련작물": edu.related_crops[:3] if edu.related_crops else [],
                "추정분야": category,
                "점수": round(se.total_score, 2),
                "URL": edu.url
            })
        
        name_part = f"{user_name}님" if user_name else "농업인님"
        crops_str = ", ".join(target_crops) if target_crops else "농업 전반"
        
        # 난이도 순서 설명
        difficulty_order = "예비농(가장 쉬움) → 신규농 → 성장농 → 전문농(가장 어려움)"
        
        prompt = f"""당신은 농업 교육 커리큘럼 전문가입니다.
아래 Top-20 교육 목록에서 **정확히 5개**를 선별하여 최적의 학습 커리큘럼을 구성해주세요.

[사용자 정보]
- 이름: {user_name or '미입력'}
- 영농경력수준: {user_level}
- 관심 작물/키워드: {crops_str}
- 사용자 질문: "{question or '농업 교육 추천'}"

[Top-20 교육 목록]
{json.dumps(edu_list, ensure_ascii=False, indent=2)}

[커리큘럼 선별 기준 - 반드시 준수]
1. **최대 5개만 선택**: 20개 중 가장 적합한 5개만 엄선
2. **질문 관련성**: 사용자의 질문 "{question}"과 가장 관련 있는 강의 우선
3. **분야 다양성**: 같은 분야(예: 재배관리, 시설관리, 병해충 등)가 2개 이상 겹치지 않도록
4. **난이도 순서**: 반드시 낮은 난이도부터 높은 난이도 순으로 배치
   - 난이도 순서: {difficulty_order}
   - 사용자 레벨({user_level})에 맞거나 약간 낮은 수준부터 시작

[출력 형식 - 반드시 이 형식으로]
{name_part}에게 적합한 커리큘럼은 다음과 같아요!

📚 **추천 학습 순서** (5개 과정):

**학습 로드맵:**
[과정명1] → [과정명2] → [과정명3] → [과정명4] → [과정명5]

**상세 정보:**

1️⃣ **[과정명1]**
   - 난이도: OO | 분야: OO
   - 선정 이유: (왜 이 강의를 선택했는지, 질문과의 관련성)
   - URL: (링크)

2️⃣ **[과정명2]**
   - 난이도: OO | 분야: OO
   - 선정 이유: (왜 이 강의를 선택했는지, 질문과의 관련성)
   - URL: (링크)

3️⃣ **[과정명3]**
   - 난이도: OO | 분야: OO
   - 선정 이유: (왜 이 강의를 선택했는지, 질문과의 관련성)
   - URL: (링크)

4️⃣ **[과정명4]**
   - 난이도: OO | 분야: OO
   - 선정 이유: (왜 이 강의를 선택했는지, 질문과의 관련성)
   - URL: (링크)

5️⃣ **[과정명5]**
   - 난이도: OO | 분야: OO
   - 선정 이유: (왜 이 강의를 선택했는지, 질문과의 관련성)
   - URL: (링크)

💡 **학습 팁:** (사용자 레벨과 관심 분야에 맞는 한 줄 조언)

---
선택하지 않은 강의 중 추가 학습 추천: (1-2개 간략히 언급)

답변:"""

        try:
            response = await asyncio.to_thread(
                self.client.models.generate_content,
                model=self.model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.4,  # 더 일관된 결과를 위해 낮춤
                    max_output_tokens=2500,
                ),
            )
            
            if response.text:
                # 순서 정보 추출 (상위 5개 기준)
                curriculum_order = []
                for i, se in enumerate(educations[:5]):
                    curriculum_order.append({
                        "order": i + 1,
                        "title": se.education.title,
                        "url": se.education.url,
                        "difficulty": se.education.difficulty,
                        "score": se.total_score
                    })
                
                return response.text.strip(), curriculum_order
                
        except Exception as e:
            logger.warning(f"LLM 커리큘럼 생성 실패: {e}")
        
        return self._generate_template_curriculum(user_name, user_level, educations), []
    
    def _extract_category(self, title: str) -> str:
        """제목에서 분야/카테고리 추출"""
        categories = {
            "재배관리": ["재배관리", "재배 관리", "작물관리", "작물 관리"],
            "시설관리": ["시설관리", "시설 관리", "하우스", "온실"],
            "병해충": ["병해충", "병충해", "방제", "해충"],
            "수확관리": ["수확", "수확관리", "수확 후"],
            "토양관리": ["토양", "시비", "비료", "양분"],
            "스마트팜": ["스마트", "ICT", "데이터", "센서", "자동화"],
            "경영관리": ["경영", "세무", "창업", "마케팅", "판매"],
            "기초이론": ["기초", "입문", "길라잡이", "이론"],
            "품질관리": ["품질", "등급", "선별", "저장"],
            "유기농": ["유기농", "친환경", "무농약"],
        }
        
        title_lower = title.lower()
        for category, keywords in categories.items():
            for keyword in keywords:
                if keyword in title_lower:
                    return category
        
        return "일반"
    
    def _generate_template_curriculum(
        self,
        user_name: Optional[str],
        user_level: str,
        educations: List[ScoredEducation]
    ) -> str:
        """템플릿 기반 커리큘럼 생성 (LLM 사용 불가 시)
        
        - 최대 5개 선택
        - 분야 중복 최소화
        - 난이도 낮은 것부터 배치
        """
        
        name_greeting = f"{user_name}님" if user_name else "농업인님"
        
        # 분야 중복 제거 및 난이도 정렬
        selected = self._select_diverse_courses(educations[:20], max_count=5)
        
        # 난이도 순으로 정렬
        selected.sort(key=lambda x: DIFFICULTY_LEVELS.index(x.education.difficulty) 
                     if x.education.difficulty in DIFFICULTY_LEVELS else 99)
        
        lines = [f"{name_greeting}에게 적합한 커리큘럼은 다음과 같아요!"]
        lines.append("")
        lines.append("📚 **추천 학습 순서** (5개 과정):")
        lines.append("")
        
        # 로드맵 먼저 출력
        roadmap_titles = [se.education.title for se in selected[:5]]
        lines.append("**학습 로드맵:**")
        lines.append(" → ".join(roadmap_titles))
        lines.append("")
        lines.append("**상세 정보:**")
        lines.append("")
        
        emoji_numbers = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]
        
        for i, se in enumerate(selected[:5]):
            edu = se.education
            emoji = emoji_numbers[i] if i < len(emoji_numbers) else f"{i+1}."
            category = self._extract_category(edu.title)
            
            lines.append(f"{emoji} **{edu.title}**")
            lines.append(f"   - 난이도: {edu.difficulty or '정보없음'} | 분야: {category}")
            lines.append(f"   - 추천 점수: {se.total_score:.1f}점 ({se.score_details})")
            lines.append(f"   - URL: {edu.url}")
            lines.append("")
        
        level_tips = {
            "예비농": "기초 개념을 탄탄히 익히고, 실습 기회를 찾아보세요!",
            "신규농": "기초를 복습하면서 실전 기술을 익히는 것이 중요해요!",
            "성장농": "심화 기술을 배우고 경영 관리 역량도 키워보세요!",
            "전문농": "최신 기술 트렌드와 전문 분야 심화 학습을 추천드려요!"
        }
        tip = level_tips.get(user_level, "꾸준한 학습이 성공의 비결이에요!")
        lines.append(f"💡 **학습 팁:** {tip}")
        
        return "\n".join(lines)
    
    def _select_diverse_courses(
        self,
        educations: List[ScoredEducation],
        max_count: int = 5
    ) -> List[ScoredEducation]:
        """분야가 겹치지 않도록 다양한 과정 선택"""
        selected = []
        used_categories = set()
        
        for se in educations:
            if len(selected) >= max_count:
                break
            
            category = self._extract_category(se.education.title)
            
            # 같은 분야가 2개 이상이면 스킵 (단, 점수가 매우 높으면 예외)
            category_count = sum(1 for s in selected 
                               if self._extract_category(s.education.title) == category)
            
            if category_count < 2 or se.total_score > 4.0:  # 높은 점수는 예외
                selected.append(se)
                used_categories.add(category)
        
        return selected
    
    async def recommend_curriculum(
        self,
        target_crops: List[str],
        user_level: str,
        user_name: Optional[str] = None,
        question: str = "",
        top_n: int = 20,
        cultivation_modes: List[str] = None
    ) -> CurriculumResult:
        """커리큘럼 추천 메인 함수
        
        Args:
            target_crops: 대상 작물 목록
            user_level: 사용자 레벨 (예비농, 신규농, 성장농, 전문농)
            user_name: 사용자 이름
            question: 사용자 질문
            top_n: 상위 N개 선택
            cultivation_modes: 재배 방식 목록 (예: ["Facility", "시설재배"])
        """
        
        result = CurriculumResult(
            user_name=user_name,
            user_level=user_level,
            target_crops=target_crops
        )
        
        logger.info(f"커리큘럼 추천 시작 - 작물: {target_crops}, 재배방식: {cultivation_modes}, 레벨: {user_level}")
        
        # 1. 모든 교육에 점수 부여
        all_educations = self._get_all_educations(target_crops)
        logger.info(f"전체 교육 수: {len(all_educations)}")
        
        scored = self.score_educations(target_crops, user_level, all_educations, cultivation_modes)
        result.scored_educations = scored[:top_n]  # Top N
        
        logger.info(f"점수 기준 Top-{top_n} 선별 완료")
        
        # 2. 사용자 레벨에 맞게 필터링
        filtered = self.filter_by_level(result.scored_educations, user_level, allow_adjacent=True)
        result.filtered_educations = filtered
        
        logger.info(f"레벨 필터링 후: {len(filtered)}개")
        
        # 3. LLM으로 커리큘럼 순서 생성
        curriculum_text, curriculum_order = await self.generate_curriculum_order(
            user_name, user_level, target_crops, filtered, question
        )
        
        result.curriculum_text = curriculum_text
        result.curriculum_order = curriculum_order
        
        return result


async def main():
    """CLI 메인 함수"""
    parser = argparse.ArgumentParser(description="커리큘럼 추천 모듈 테스트")
    parser.add_argument("--crop", "-c", type=str, nargs="+", default=["딸기"],
                        help="대상 작물 (예: 딸기 토마토)")
    parser.add_argument("--level", "-l", type=str, default="예비농",
                        choices=DIFFICULTY_LEVELS,
                        help="사용자 영농 경력 수준")
    parser.add_argument("--mode", "-m", type=str, nargs="+", default=None,
                        choices=["Facility", "OpenField", "Paddy", "Upland", 
                                 "시설재배", "노지재배", "수도작", "전작", "밭"],
                        help="재배 방식 (예: Facility 시설재배)")
    parser.add_argument("--name", "-n", type=str, default=None,
                        help="사용자 이름")
    parser.add_argument("--question", "-q", type=str, default="",
                        help="질문")
    parser.add_argument("--top-n", "-t", type=int, default=20,
                        help="점수 기준 상위 N개")
    parser.add_argument("--data-dir", "-d", type=str, 
                        default=str(Path(__file__).parent.parent / "data" / "ontology"),
                        help="온톨로지 데이터 디렉토리 경로 (기본: data/ontology)")
    parser.add_argument("--debug", action="store_true",
                        help="디버그 로깅 활성화")
    
    args = parser.parse_args()
    
    # 디버그 모드
    if args.debug:
        logging.getLogger(__name__).setLevel(logging.DEBUG)
        logging.getLogger().setLevel(logging.DEBUG)
    
    print("=" * 60)
    print("🎓 커리큘럼 추천 모듈 테스트")
    print("=" * 60)
    print(f"대상 작물: {args.crop}")
    print(f"재배 방식: {args.mode or '없음'}")
    print(f"사용자 레벨: {args.level}")
    print(f"사용자 이름: {args.name or '미입력'}")
    print()
    
    # 그래프 로드
    from load_graph import load_graph_from_directory
    
    print("📊 그래프 로드 중...")
    graph = load_graph_from_directory(args.data_dir)
    print(f"   트리플 수: {len(graph)}")
    
    # CSV 경로 확인 (data 디렉토리 기준)
    data_root = Path(args.data_dir).parent if args.data_dir.endswith("ontology") else Path(args.data_dir)
    csv_path = str(data_root / "lecture_class_crop_similarity_result.csv")
    print(f"📄 CSV 경로: {csv_path}")
    print(f"   파일 존재: {Path(csv_path).exists()}")
    
    # 추천기 초기화
    recommender = CurriculumRecommender(
        graph=graph,
        csv_path=csv_path
    )
    
    # 커리큘럼 추천
    print("\n🔍 커리큘럼 추천 중...")
    result = await recommender.recommend_curriculum(
        target_crops=args.crop,
        user_level=args.level,
        user_name=args.name,
        question=args.question,
        top_n=args.top_n,
        cultivation_modes=args.mode
    )
    
    # 결과 출력
    print("\n" + "=" * 60)
    print("📋 점수 기준 Top-10:")
    print("-" * 60)
    for i, se in enumerate(result.scored_educations[:10], 1):
        edu = se.education
        ncs_info = f" [NCS: {se.ncs_score:.2f}]" if se.ncs_score > 0 else ""
        print(f"{i}. [{se.total_score:.2f}점]{ncs_info} {edu.title}")
        print(f"   난이도: {edu.difficulty} / {se.score_details}")
        if edu.related_crops:
            print(f"   관련 작물: {', '.join(edu.related_crops[:3])}")
    
    print("\n" + "=" * 60)
    print("🎯 필터링 후 커리큘럼:")
    print("-" * 60)
    print(result.curriculum_text)
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
