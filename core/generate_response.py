"""
generate_response.py - Evidence/Answer 생성 모듈

이 모듈은 SPARQL 쿼리 결과를 바탕으로:
1. Evidence (그래프 조회 근거) 섹션 생성
2. Answer (최종 답변) 섹션 생성

LLM(Gemini)은 문장 생성/정리만 담당하며,
근거 없는 사실은 절대 생성하지 않습니다.

사용법:
    python generate_response.py              # 더미 데이터로 테스트
    python generate_response.py --live       # 실제 쿼리 실행 후 테스트
"""

import argparse
import asyncio
import json
import logging
import os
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


@dataclass
class UserProfile:
    """사용자 프로필"""
    name: Optional[str] = None
    age: Optional[int] = None
    gender: Optional[str] = None
    region: Optional[str] = None  # 희망지역 (도 단위)
    farming_year: Optional[int] = None  # 영농 연차
    farming_level: Optional[str] = None  # 예비농, 신규농, 성장농, 전문농
    prefer_mode: Optional[str] = None  # 선호 재배방식
    
    @property
    def level(self) -> Optional[str]:
        """farming_level을 난이도 필터용으로 변환"""
        if self.farming_level in ["예비농", "신규농"]:
            return "예비농"
        elif self.farming_level in ["성장농", "전문농"]:
            return "전업농"
        return self.farming_level


@dataclass
class Evidence:
    """조회 근거"""
    resolved_entities: List[Dict[str, str]] = field(default_factory=list)
    # [{"type": "crop", "iri": "...", "label": "토마토"}]
    
    educations: List[Dict[str, Any]] = field(default_factory=list)
    # [{
    #   "title": "...",
    #   "provider": "...",
    #   "difficulty": "...",
    #   "eduMethod": "...",
    #   "url": "...",
    #   "related_entities": ["토마토", "스마트팜"]
    # }]
    
    crop_info: Optional[Dict[str, Any]] = None
    # {"crop": "...", "cultivation_modes": [...], "competencies": [...]}
    
    has_results: bool = True


@dataclass
class Response:
    """최종 응답"""
    evidence_text: str = ""
    answer_text: str = ""
    recommended_educations: List[Dict[str, Any]] = field(default_factory=list)


class ResponseGenerator:
    """응답 생성기"""
    
    def __init__(
        self, 
        api_key: Optional[str] = None, 
        model_name: str = "gemini-2.0-flash"
    ):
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
            logger.warning("API 키 없음 - 템플릿 기반 응답만 사용")
    
    def _build_evidence_text(self, evidence: Evidence) -> str:
        """Evidence 섹션 텍스트 생성"""
        lines = []
        
        if not evidence.has_results:
            return "이번 실행에서는 그래프 쿼리 결과가 제공되지 않음. 아래는 쿼리 계획만 제시함."
        
        # (a) 해소된 엔티티
        lines.append("### (a) 해소된 엔티티")
        if evidence.resolved_entities:
            for entity in evidence.resolved_entities:
                entity_type = entity.get("type", "unknown")
                label = entity.get("label", "N/A")
                iri = entity.get("iri", "N/A")
                lines.append(f"- **{entity_type}**: {label} (`{iri}`)")
        else:
            lines.append("- 해소된 엔티티 없음")
        
        lines.append("")
        
        # (b) 조회된 교육 콘텐츠
        lines.append("### (b) 조회된 교육 콘텐츠")
        if evidence.educations:
            for i, edu in enumerate(evidence.educations[:10], 1):
                title = edu.get("title", "N/A")
                provider = edu.get("provider", "정보 없음")
                difficulty = edu.get("difficulty", "정보 없음")
                edu_method = edu.get("eduMethod", "정보 없음")
                url = edu.get("url", "")
                related = edu.get("related_entities", [])
                related_str = ", ".join(related) if related else "정보 없음"
                
                lines.append(f"{i}. **{title}**")
                lines.append(f"   - 제공기관: {provider}")
                lines.append(f"   - 난이도: {difficulty}")
                lines.append(f"   - 교육방식: {edu_method}")
                lines.append(f"   - 관련 엔티티: {related_str}")
                lines.append(f"   - URL: {url}")
                lines.append("")
        else:
            lines.append("- 조회된 교육 콘텐츠 없음")
        
        # (c) 작물 확장 정보 (있을 경우)
        if evidence.crop_info:
            lines.append("### (c) 작물 확장 정보")
            crop = evidence.crop_info.get("crop", "N/A")
            modes = evidence.crop_info.get("cultivation_modes", [])
            comps = evidence.crop_info.get("competencies", [])
            
            lines.append(f"- 작물: {crop}")
            lines.append(f"- 재배방식: {', '.join(modes) if modes else '정보 없음'}")
            lines.append(f"- 관련 NCS 역량: {', '.join(comps) if comps else '정보 없음'}")
        
        return "\n".join(lines)
    
    def _build_answer_prompt(
        self, 
        question: str,
        profile: UserProfile,
        evidence: Evidence
    ) -> str:
        """답변 생성 프롬프트 구성"""
        
        # 프로필 정보
        profile_info = []
        if profile.name:
            profile_info.append(f"이름: {profile.name}")
        if profile.age:
            profile_info.append(f"나이: {profile.age}세")
        if profile.gender:
            profile_info.append(f"성별: {profile.gender}")
        if profile.region:
            profile_info.append(f"희망지역: {profile.region}")
        if profile.farming_year is not None:
            profile_info.append(f"영농연차: {profile.farming_year}년")
        if profile.farming_level:
            profile_info.append(f"영농경력수준: {profile.farming_level}")
        if profile.prefer_mode:
            mode_names = {
                "Facility": "시설재배",
                "OpenField": "노지재배", 
                "Paddy": "수도작(논)",
                "Upland": "밭작물"
            }
            profile_info.append(f"선호재배방식: {mode_names.get(profile.prefer_mode, profile.prefer_mode)}")
        
        profile_str = "\n".join(profile_info) if profile_info else "프로필 정보 없음"
        
        # 이름 호명 지시
        name_instruction = ""
        if profile.name:
            name_instruction = f"- 답변 시작 시 \"{profile.name}님,\"으로 시작하여 친근하게 인사하세요.\n"
        
        # 재배방식 선호 지시
        mode_instruction = ""
        if profile.prefer_mode:
            mode_names = {"Facility": "시설재배", "OpenField": "노지재배", "Paddy": "수도작", "Upland": "밭작물"}
            mode_instruction = f"- 사용자가 선호하는 재배방식({mode_names.get(profile.prefer_mode)})과 관련된 교육을 우선 추천하세요.\n"
        
        # Evidence 요약
        evidence_summary = self._build_evidence_text(evidence)
        
        # 교육 콘텐츠 목록 (JSON 형태)
        edu_list = []
        for edu in evidence.educations[:10]:
            edu_list.append({
                "title": edu.get("title", ""),
                "provider": edu.get("provider", ""),
                "difficulty": edu.get("difficulty", ""),
                "eduMethod": edu.get("eduMethod", ""),
                "url": edu.get("url", ""),
                "related_entities": edu.get("related_entities", [])
            })
        
        # 영농 경력에 따른 톤 지시
        level_tone = "예비농/신규농에게는 기초 개념 위주로, 성장농/전문농에게는 심화 기술 위주로 설명하세요."
        
        return f"""당신은 농업 교육 추천 전문가입니다.
아래 Evidence(그래프 조회 근거)에 기반하여 사용자에게 농업 교육 강의를 추천해주세요.

[절대 규칙]
1. Evidence에 있는 정보만 사용하세요. 근거 없는 사실을 만들지 마세요.
2. 추천 교육은 반드시 Evidence의 교육 목록에서 선택하세요.
3. 각 추천에 대해 "왜 추천하는지" 근거를 설명하세요 (관련 작물/주제/기술 매칭).
4. URL은 그대로 복사 가능하게 출력하세요.
5. 사용자 영농경력수준({profile.farming_level or '정보 없음'})에 맞게 톤을 조절하세요. {level_tone}
6. 개인 정보는 프로필에 있는 것만 사용하고 절대 지어내지 마세요.
7. 한국어로 간결하지만 실용적으로 답변하세요.
{name_instruction}{mode_instruction}
---
[사용자 프로필]
{profile_str}

[사용자 질문]
{question}

---
[Evidence - 그래프 조회 근거]
{evidence_summary}

---
[조회된 교육 콘텐츠 (JSON)]
{json.dumps(edu_list, ensure_ascii=False, indent=2)}

---
위 Evidence에 기반하여 3~5개의 교육을 추천하고, 왜 추천하는지 설명해주세요.
만약 관련 교육이 없다면 솔직하게 없다고 말하고, 대안을 제시하세요.

답변:"""

    async def generate_answer_with_llm(
        self,
        question: str,
        profile: UserProfile,
        evidence: Evidence
    ) -> str:
        """LLM을 사용한 답변 생성"""
        if not self.client:
            return self._generate_template_answer(question, profile, evidence)
        
        prompt = self._build_answer_prompt(question, profile, evidence)
        
        try:
            response = await asyncio.to_thread(
                self.client.models.generate_content,
                model=self.model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.5,
                    max_output_tokens=2000,
                ),
            )
            
            if response.text:
                return response.text.strip()
        except Exception as e:
            logger.warning(f"LLM 답변 생성 실패, 템플릿으로 폴백: {e}")
        
        return self._generate_template_answer(question, profile, evidence)
    
    def _generate_template_answer(
        self,
        question: str,
        profile: UserProfile,
        evidence: Evidence
    ) -> str:
        """템플릿 기반 답변 생성 (LLM 사용 불가 시)"""
        lines = []
        
        # 이름 호명
        name_greeting = ""
        if profile.name:
            name_greeting = f"{profile.name}님, "
        
        # 영농 경력에 따른 설명
        level_greeting = ""
        if profile.farming_level == "예비농":
            level_greeting = "예비농업인을 위한 기초 "
        elif profile.farming_level == "신규농":
            level_greeting = "신규 농업인을 위한 입문 "
        elif profile.farming_level == "성장농":
            level_greeting = "성장 단계 농업인을 위한 "
        elif profile.farming_level == "전문농":
            level_greeting = "전문 농업인을 위한 심화 "
        
        if not evidence.educations:
            lines.append(f"{name_greeting}죄송합니다. '{question}'에 대한 관련 교육 콘텐츠를 찾지 못했습니다.")
            lines.append("")
            lines.append("다른 키워드로 검색해 보시거나, 아래 방법을 시도해 보세요:")
            lines.append("- 더 일반적인 작물/기술 키워드 사용")
            lines.append("- '귀농', '스마트팜' 등 주제 키워드 추가")
            return "\n".join(lines)
        
        lines.append(f"{name_greeting}질문하신 내용에 대해 {level_greeting}교육 강의를 추천해 드립니다.")
        lines.append("")
        
        # 프로필 기반 추가 정보
        if profile.prefer_mode:
            mode_names = {"Facility": "시설재배", "OpenField": "노지재배", "Paddy": "수도작", "Upland": "밭작물"}
            lines.append(f"*선호하시는 {mode_names.get(profile.prefer_mode, profile.prefer_mode)} 방식을 고려하여 추천드립니다.*")
            lines.append("")
        
        # 관련 엔티티 언급
        if evidence.resolved_entities:
            entity_labels = [e.get("label", "") for e in evidence.resolved_entities]
            lines.append(f"**관련 키워드**: {', '.join(entity_labels)}")
            lines.append("")
        
        lines.append("## 추천 교육 강의")
        lines.append("")
        
        for i, edu in enumerate(evidence.educations[:5], 1):
            title = edu.get("title", "제목 없음")
            provider = edu.get("provider", "정보 없음")
            difficulty = edu.get("difficulty", "정보 없음")
            edu_method = edu.get("eduMethod", "정보 없음")
            url = edu.get("url", "")
            related = edu.get("related_entities", [])
            
            lines.append(f"### {i}. {title}")
            lines.append(f"- **제공기관**: {provider}")
            lines.append(f"- **난이도**: {difficulty}")
            lines.append(f"- **교육방식**: {edu_method}")
            
            if related:
                lines.append(f"- **추천 이유**: {', '.join(related)} 관련 교육")
            
            lines.append(f"- **URL**: {url}")
            lines.append("")
        
        # 작물 확장 정보
        if evidence.crop_info:
            lines.append("---")
            lines.append(f"**참고**: {evidence.crop_info.get('crop', '')}의 경우")
            modes = evidence.crop_info.get("cultivation_modes", [])
            if modes:
                lines.append(f"- 재배방식: {', '.join(modes)}")
            comps = evidence.crop_info.get("competencies", [])
            if comps:
                lines.append(f"- 관련 NCS 역량: {', '.join(comps)}")
        
        return "\n".join(lines)
    
    async def generate_response(
        self,
        question: str,
        profile: UserProfile,
        phase0_result: Any,  # Phase0Result
        phase1_result: Any,  # Phase1Result
    ) -> Response:
        """
        전체 응답 생성
        
        Args:
            question: 사용자 질문
            profile: 사용자 프로필
            phase0_result: Phase 0 실행 결과
            phase1_result: Phase 1 실행 결과
            
        Returns:
            최종 응답
        """
        # Evidence 구성
        evidence = Evidence()
        
        # Phase 0 결과에서 해소된 엔티티 추출
        if phase0_result and hasattr(phase0_result, 'resolved_entities'):
            for entity_type, entities in phase0_result.resolved_entities.items():
                for entity in entities:
                    evidence.resolved_entities.append({
                        "type": entity_type,
                        "iri": entity.get("iri", ""),
                        "label": entity.get("label", "")
                    })
        
        # Phase 1 결과에서 교육 콘텐츠 추출
        if phase1_result and hasattr(phase1_result, 'educations'):
            for edu in phase1_result.educations:
                related_labels = [e.get("label", "") for e in edu.get("related_entities", [])]
                evidence.educations.append({
                    "title": edu.get("title", ""),
                    "provider": edu.get("provider", ""),
                    "difficulty": edu.get("difficulty", ""),
                    "eduMethod": edu.get("eduMethod", ""),
                    "url": edu.get("url", ""),
                    "cost": edu.get("cost", ""),
                    "recogHours": edu.get("recogHours", ""),
                    "related_entities": related_labels
                })
            
            if hasattr(phase1_result, 'crop_info') and phase1_result.crop_info:
                evidence.crop_info = phase1_result.crop_info
        
        evidence.has_results = bool(evidence.resolved_entities or evidence.educations)
        
        # Evidence 텍스트 생성
        evidence_text = self._build_evidence_text(evidence)
        
        # Answer 텍스트 생성
        answer_text = await self.generate_answer_with_llm(question, profile, evidence)
        
        return Response(
            evidence_text=evidence_text,
            answer_text=answer_text,
            recommended_educations=evidence.educations[:5]
        )
    
    def generate_response_sync(
        self,
        question: str,
        profile: UserProfile,
        phase0_result: Any,
        phase1_result: Any,
    ) -> Response:
        """동기 버전의 응답 생성"""
        return asyncio.run(
            self.generate_response(question, profile, phase0_result, phase1_result)
        )


def create_dummy_results():
    """테스트용 더미 결과 생성"""
    from execute_sparql import Phase0Result, Phase1Result
    
    phase0 = Phase0Result()
    phase0.resolved_entities = {
        "crop": [
            {"iri": "http://example.org/agriculture/토마토", "label": "토마토"}
        ],
        "topic": [
            {"iri": "http://example.org/agriculture/스마트팜", "label": "스마트팜"}
        ]
    }
    
    phase1 = Phase1Result()
    phase1.educations = [
        {
            "iri": "http://example.org/agriculture/Education_1",
            "title": "스마트팜 토마토 재배 기초",
            "url": "https://agriedu.net/course/1",
            "provider": "농림수산식품교육문화정보원",
            "difficulty": "예비농",
            "eduMethod": "온라인",
            "cost": "0",
            "recogHours": "100",
            "related_entities": [{"label": "토마토"}, {"label": "스마트팜"}]
        },
        {
            "iri": "http://example.org/agriculture/Education_2",
            "title": "토마토 병해충 관리",
            "url": "https://agriedu.net/course/2",
            "provider": "농림수산식품교육문화정보원",
            "difficulty": "예비농",
            "eduMethod": "온라인",
            "cost": "0",
            "recogHours": "80",
            "related_entities": [{"label": "토마토"}, {"label": "병해충"}]
        },
        {
            "iri": "http://example.org/agriculture/Education_3",
            "title": "시설재배 환경관리",
            "url": "https://agriedu.net/course/3",
            "provider": "농림수산식품교육문화정보원",
            "difficulty": "전업농",
            "eduMethod": "온라인",
            "cost": "0",
            "recogHours": "120",
            "related_entities": [{"label": "시설재배"}, {"label": "환경관리"}]
        }
    ]
    
    phase1.crop_info = {
        "crop": "토마토",
        "cultivation_modes": ["시설재배", "노지재배"],
        "competencies": ["채소재배", "시설원예"]
    }
    
    return phase0, phase1


def main():
    """CLI 진입점 - 자체 테스트 수행"""
    parser = argparse.ArgumentParser(
        description="Evidence/Answer 생성 테스트"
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
        help="사용자 레벨"
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="실제 쿼리 실행 후 테스트"
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="LLM 없이 템플릿 기반만 사용"
    )
    
    args = parser.parse_args()
    
    print("=" * 70)
    print("Evidence/Answer 생성 테스트")
    print("=" * 70)
    print(f"\n질문: {args.question}")
    print(f"레벨: {args.level}")
    
    profile = UserProfile(level=args.level)
    
    try:
        if args.live:
            # 실제 쿼리 실행
            from generate_sparql import SPARQLGenerator, UserProfile as SPProfile
            from execute_sparql import SPARQLExecutor
            
            print("\n실제 쿼리 실행 중...")
            
            sp_profile = SPProfile(level=args.level)
            generator = SPARQLGenerator()
            queries = generator.generate_queries_sync(args.question, sp_profile)
            
            executor = SPARQLExecutor()
            phase0_result = executor.execute_phase0(queries.phase0_entity_resolution)
            phase1_result = executor.execute_phase1(queries.phase1_education_retrieval)
        else:
            # 더미 데이터 사용
            print("\n더미 데이터 사용...")
            phase0_result, phase1_result = create_dummy_results()
        
        # 응답 생성
        api_key = None if args.no_llm else os.getenv("GOOGLE_API_KEY")
        response_gen = ResponseGenerator(api_key=api_key)
        
        response = response_gen.generate_response_sync(
            args.question,
            profile,
            phase0_result,
            phase1_result
        )
        
        print("\n" + "=" * 70)
        print("## Evidence (그래프 조회 근거)")
        print("=" * 70)
        print(response.evidence_text)
        
        print("\n" + "=" * 70)
        print("## Answer (최종 답변)")
        print("=" * 70)
        print(response.answer_text)
        
        print("\n✅ 응답 생성 완료!")
        
    except Exception as e:
        logger.error(f"테스트 실패: {e}")
        import traceback
        traceback.print_exc()
        print(f"\n❌ 오류 발생: {e}")
        return 1
    
    return 0


if __name__ == "__main__":
    exit(main())
