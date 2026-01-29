"""
키워드 분류 파이프라인 (Data Pipeline)

course_keywords.json의 키워드를 4가지 엔티티로 분류:
- crop: 작물
- agriTech: 재배/관리/기술
- topic: 강의 주제
- cultivationMode: 재배 방법 (OpenField, Facility, Paddy, Upland)
"""

import asyncio
import csv
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from google import genai
from google.genai import types
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


# 프롬프트 템플릿

SYSTEM_PROMPT = """당신은 농업 교육 데이터를 분류하는 전문 분류기입니다.
주어진 키워드들을 4가지 엔티티 카테고리로 분류합니다.

## 엔티티 정의

1. **crop** (작물): 구체적인 작물명
   - 예시: 토마토, 파프리카, 벼, 딸기, 배추, 사과, 포도, 감자, 고추, 마늘, 양파, 콩, 밀, 보리, 블루베리, 인삼 등
   - 농산물, 과일, 채소, 곡물, 특용작물 등 실제 재배하는 식물

2. **agriTech** (재배/관리/기술): 농업 기술, 재배 방법, 관리 기술
   - 예시: 수경재배, 배양액 관리, 접목, 병해충 방제, 생리장해, 육묘, 정식, 수확, 관수, 시비, 전정, 적과, 온습도 관리, 양액 관리, 초세 관리, 생장상 관리, 토양 관리, 비료, 농약, 유기농, 친환경 재배 등

3. **topic** (강의 주제): 강의의 주제 분야
   - 예시: 빅데이터, 경영, 정책, ICT, 리더십, 마케팅, 품질관리, 시설관리, 장비관리, 농기계, 운전, 안전, 귀농귀촌, 창업, 유통, 수출, 6차산업, 스마트팜, 농촌관광, 축산, 식품가공 등

4. **cultivationMode** (재배 방법): 다음 4가지 중 하나만 해당
   - **OpenField**: 노지재배 (노지, 노지작물, 야외재배)
   - **Facility**: 시설재배 (시설, 하우스, 온실, 비닐하우스, 유리온실)
   - **Paddy**: 논농사 (논, 수도작, 벼농사)
   - **Upland**: 밭농사 (밭, 전작, 밭작물)

## 분류 규칙

1. 하나의 키워드는 여러 카테고리에 동시에 해당할 수 있음
2. 어떤 카테고리에도 확실히 속하지 않으면 분류하지 않음 (discard)
3. cultivationMode는 키워드가 명확히 재배 방식을 나타낼 때만 분류
4. 강의명과 교육내용을 참고하여 문맥에 맞게 분류

## 응답 형식

반드시 아래 JSON 형식으로만 응답하세요. 다른 텍스트는 절대 포함하지 마세요.

{
  "classifications": [
    {
      "keyword": "원본 키워드",
      "crop": ["작물명", ...] 또는 [],
      "agriTech": ["기술명", ...] 또는 [],
      "topic": ["주제명", ...] 또는 [],
      "cultivationMode": ["OpenField"|"Facility"|"Paddy"|"Upland"] 또는 []
    },
    ...
  ]
}
"""


def build_classification_prompt(course: dict) -> str:
    """강의 정보와 키워드를 포함한 분류 요청 프롬프트 생성"""
    lecture_name = course.get("강의명", "")
    objective = course.get("교육목표", "")
    content = course.get("교육내용", "")
    keywords = course.get("키워드", [])
    
    # 교육내용이 너무 길면 축약
    if len(content) > 500:
        content = content[:500] + "..."
    
    keywords_str = ", ".join(f'"{kw}"' for kw in keywords)
    
    prompt = f"""다음 농업 교육 강의의 키워드를 분류해주세요.

[강의명]
{lecture_name}

[교육목표]
{objective}

[교육내용 요약]
{content}

[분류할 키워드]
[{keywords_str}]

위 키워드들을 crop, agriTech, topic, cultivationMode 카테고리로 분류하세요.
반드시 JSON 형식으로만 응답하세요."""

    return prompt


def build_batch_classification_prompt(courses: list[dict]) -> str:
    """여러 강의의 키워드를 배치로 분류하는 프롬프트 생성"""
    batch_items = []
    
    for i, course in enumerate(courses):
        lecture_name = course.get("강의명", "")
        keywords = course.get("키워드", [])
        keywords_str = ", ".join(keywords)
        
        # 간단한 컨텍스트만 포함
        batch_items.append(f'{i+1}. 강의: "{lecture_name}"\n   키워드: [{keywords_str}]')
    
    batch_text = "\n\n".join(batch_items)
    
    prompt = f"""다음 여러 강의의 키워드들을 분류해주세요.

{batch_text}

각 강의별로 키워드를 crop, agriTech, topic, cultivationMode로 분류하세요.

응답 형식 (JSON):
{{
  "results": [
    {{
      "index": 1,
      "classifications": [
        {{"keyword": "키워드1", "crop": [], "agriTech": [], "topic": [], "cultivationMode": []}},
        ...
      ]
    }},
    ...
  ]
}}

반드시 위 JSON 형식으로만 응답하세요."""

    return prompt


# Gemini 클라이언트

class ClassificationError(Exception):
    """분류 에러"""
    pass


class GeminiClassifier:
    """Gemini를 사용한 키워드 분류기"""
    
    def __init__(self, api_key: str, model_name: str = "gemini-2.0-flash"):
        self.client = genai.Client(api_key=api_key)
        self.model_name = model_name
        self.generation_config = types.GenerateContentConfig(
            temperature=0.2,
            top_p=0.8,
            max_output_tokens=4096,
            response_mime_type="application/json",
            system_instruction=SYSTEM_PROMPT,
        )
        logger.info(f"Gemini 분류기 초기화: {model_name}")
    
    def _parse_json_response(self, text: str) -> dict:
        """JSON 응답 파싱"""
        text = text.strip()
        
        # JSON 블록 추출
        json_match = re.search(r'```(?:json)?\s*(.*?)\s*```', text, re.DOTALL)
        if json_match:
            text = json_match.group(1)
        
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            # 부분 JSON 추출 시도
            match = re.search(r'\{[\s\S]*\}', text)
            if match:
                try:
                    return json.loads(match.group())
                except json.JSONDecodeError:
                    raise ClassificationError(f"JSON 파싱 실패: {text[:300]}") from e
            raise ClassificationError(f"JSON 파싱 실패: {text[:300]}") from e
    
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        retry=retry_if_exception_type(ClassificationError),
        reraise=True,
    )
    async def classify_single(self, course: dict) -> dict:
        """단일 강의 키워드 분류"""
        prompt = build_classification_prompt(course)
        
        try:
            response = await asyncio.to_thread(
                self.client.models.generate_content,
                model=self.model_name,
                contents=prompt,
                config=self.generation_config,
            )
            
            if not response.text:
                raise ClassificationError("빈 응답")
            
            result = self._parse_json_response(response.text)
            return result
            
        except Exception as e:
            error_str = str(e).lower()
            if '429' in error_str or 'rate' in error_str or 'quota' in error_str:
                await asyncio.sleep(2)
                raise ClassificationError(f"Rate limit: {e}")
            if '500' in error_str or '503' in error_str:
                raise ClassificationError(f"Server error: {e}")
            raise
    
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        retry=retry_if_exception_type(ClassificationError),
        reraise=True,
    )
    async def classify_batch(self, courses: list[dict]) -> list[dict]:
        """배치로 여러 강의 키워드 분류"""
        prompt = build_batch_classification_prompt(courses)
        
        try:
            response = await asyncio.to_thread(
                self.client.models.generate_content,
                model=self.model_name,
                contents=prompt,
                config=self.generation_config,
            )
            
            if not response.text:
                raise ClassificationError("빈 응답")
            
            result = self._parse_json_response(response.text)
            return result.get("results", [])
            
        except Exception as e:
            error_str = str(e).lower()
            if '429' in error_str or 'rate' in error_str or 'quota' in error_str:
                await asyncio.sleep(2)
                raise ClassificationError(f"Rate limit: {e}")
            if '500' in error_str or '503' in error_str:
                raise ClassificationError(f"Server error: {e}")
            raise


# 데이터 처리 유틸리티

def normalize_string(s: str) -> str:
    """문자열 정규화: 앞뒤 공백 제거, 연속 공백 1개로, 특수기호 통일"""
    if not s:
        return ""
    s = s.strip()
    s = re.sub(r'\s+', ' ', s)  # 연속 공백 -> 1개
    s = re.sub(r'[·・]', '·', s)  # 가운뎃점 통일
    return s


def merge_classifications(classifications: list[dict]) -> dict:
    """분류 결과를 병합하여 매핑된 결과 생성"""
    result = {
        "crop": set(),
        "agriTech": set(),
        "topic": set(),
        "cultivationMode": set(),
    }
    
    valid_modes = {"OpenField", "Facility", "Paddy", "Upland"}
    
    for item in classifications:
        for entity in ["crop", "agriTech", "topic"]:
            values = item.get(entity, [])
            if isinstance(values, list):
                for v in values:
                    normalized = normalize_string(str(v))
                    if normalized:
                        result[entity].add(normalized)
        
        # cultivationMode는 유효한 값만 추가
        modes = item.get("cultivationMode", [])
        if isinstance(modes, list):
            for m in modes:
                if m in valid_modes:
                    result["cultivationMode"].add(m)
    
    # set -> sorted list
    return {k: sorted(list(v)) for k, v in result.items()}


def process_api_response(course: dict, api_result: dict) -> dict:
    """API 응답을 처리하여 매핑된 강의 데이터 생성"""
    classifications = api_result.get("classifications", [])
    merged = merge_classifications(classifications)
    
    return {
        "강의명": course.get("강의명", ""),
        "키워드": course.get("키워드", []),
        "매핑된 결과": merged,
    }


# 메인 파이프라인

async def run_pipeline(
    input_path: str,
    output_dir: str,
    batch_size: int = 5,
    concurrency: int = 3,
):
    """키워드 분류 파이프라인 실행"""
    
    # .env 로드
    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        logger.error("GEMINI_API_KEY 환경변수가 설정되지 않았습니다.")
        sys.exit(1)
    
    # 입력 파일 로드
    logger.info(f"입력 파일 로드: {input_path}")
    with open(input_path, 'r', encoding='utf-8') as f:
        courses = json.load(f)
    
    total_courses = len(courses)
    total_keywords = sum(len(c.get("키워드", [])) for c in courses)
    logger.info(f"총 {total_courses}개 강의, {total_keywords}개 키워드")
    
    # 분류기 초기화
    classifier = GeminiClassifier(api_key)
    
    # 결과 저장용
    mapped_courses = []
    all_entities = {
        "crop": set(),
        "agriTech": set(),
        "topic": set(),
        "cultivationMode": set(),
    }
    
    # 통계
    stats = {
        "processed": 0,
        "success": 0,
        "failed": 0,
        "total_keywords": total_keywords,
        "mapped_keywords": 0,
        "discarded_keywords": 0,
    }
    
    # 세마포어로 동시성 제한
    semaphore = asyncio.Semaphore(concurrency)
    
    async def process_course(course: dict) -> Optional[dict]:
        """단일 강의 처리"""
        async with semaphore:
            try:
                result = await classifier.classify_single(course)
                processed = process_api_response(course, result)
                
                # 전역 엔티티 수집
                for entity, values in processed["매핑된 결과"].items():
                    all_entities[entity].update(values)
                
                # 통계 업데이트
                keywords_count = len(course.get("키워드", []))
                mapped_count = sum(len(v) for v in processed["매핑된 결과"].values())
                stats["mapped_keywords"] += min(keywords_count, mapped_count)
                
                stats["success"] += 1
                return processed
                
            except Exception as e:
                logger.error(f"처리 실패 [{course.get('강의명', 'Unknown')}]: {e}")
                stats["failed"] += 1
                
                # 실패해도 빈 결과로 저장
                return {
                    "강의명": course.get("강의명", ""),
                    "키워드": course.get("키워드", []),
                    "매핑된 결과": {
                        "crop": [],
                        "agriTech": [],
                        "topic": [],
                        "cultivationMode": [],
                    },
                }
    
    # 배치 처리
    logger.info(f"분류 시작 (동시성: {concurrency})")
    
    for i in range(0, total_courses, batch_size):
        batch = courses[i:i + batch_size]
        
        tasks = [process_course(course) for course in batch]
        results = await asyncio.gather(*tasks)
        
        for result in results:
            if result:
                mapped_courses.append(result)
        
        stats["processed"] += len(batch)
        logger.info(f"진행: {stats['processed']}/{total_courses} "
                   f"(성공: {stats['success']}, 실패: {stats['failed']})")
    
    # 출력 디렉토리 생성
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    
    # 1) 강의별 엔티티 매핑 결과 저장
    mapped_path = output_path / "course_entities_mapped.json"
    with open(mapped_path, 'w', encoding='utf-8') as f:
        json.dump(mapped_courses, f, ensure_ascii=False, indent=2)
    logger.info(f"저장: {mapped_path}")
    
    # 2) 엔티티 목록(타입별) 저장
    entities_dict = {k: sorted(list(v)) for k, v in all_entities.items()}
    entities_path = output_path / "entities_by_type.json"
    with open(entities_path, 'w', encoding='utf-8') as f:
        json.dump(entities_dict, f, ensure_ascii=False, indent=2)
    logger.info(f"저장: {entities_path}")
    
    # 3) 엔티티 CSV 파일들 저장 (타입별)
    for entity_name, values in entities_dict.items():
        # entity_name: crop / agriTech / topic / cultivationMode
        csv_name_map = {
            "crop": "entities_crop.csv",
            "topic": "entities_topic.csv",
            "agriTech": "entities_agritech.csv",
            "cultivationMode": "entities_cultivation_mode.csv",
        }
        csv_filename = csv_name_map.get(entity_name, f"entities_{entity_name}.csv")
        csv_path = output_path / csv_filename
        with open(csv_path, 'w', encoding='utf-8', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(["value"])
            for v in values:
                writer.writerow([v])
        logger.info(f"저장: {csv_path}")
    
    # 결과 요약
    logger.info("=" * 50)
    logger.info("파이프라인 완료!")
    logger.info(f"  - 전체 강의: {total_courses}개")
    logger.info(f"  - 성공: {stats['success']}개")
    logger.info(f"  - 실패: {stats['failed']}개")
    logger.info(f"  - 전체 키워드: {total_keywords}개")
    logger.info(f"  - 추출된 엔티티:")
    for entity, values in entities_dict.items():
        logger.info(f"      {entity}: {len(values)}개")


def main():
    """CLI 엔트리포인트"""
    import argparse
    
    parser = argparse.ArgumentParser(
        description='키워드 분류 파이프라인 - Gemini API 사용',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    
    parser.add_argument(
        '--input', '-i',
        default='data/course_keyword_pipeline/course_keywords.json',
        help='입력 JSON 파일 경로',
    )
    
    parser.add_argument(
        '--output-dir', '-o',
        default='data/course_keyword_pipeline',
        help='출력 파일 저장 디렉토리',
    )
    
    parser.add_argument(
        '--batch-size', '-b',
        type=int,
        default=5,
        help='배치 크기 (로깅 단위)',
    )
    
    parser.add_argument(
        '--concurrency', '-c',
        type=int,
        default=3,
        help='동시 API 요청 수',
    )
    
    args = parser.parse_args()
    
    asyncio.run(run_pipeline(
        input_path=args.input,
        output_dir=args.output_dir,
        batch_size=args.batch_size,
        concurrency=args.concurrency,
    ))


if __name__ == '__main__':
    main()
