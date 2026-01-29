"""
Gemini API 클라이언트 - 비동기 키워드 추출 (google-genai 패키지 사용)
"""

import asyncio
import json
import logging
import random
import re
from typing import Optional

from google import genai
from google.genai import types
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    before_sleep_log,
)

from .prompt import SYSTEM_PROMPT, build_user_prompt

logger = logging.getLogger(__name__)


class GeminiRateLimitError(Exception):
    """Rate limit 에러 (429)"""
    pass


class GeminiServerError(Exception):
    """서버 에러 (5xx)"""
    pass


class GeminiClientError(Exception):
    """클라이언트 에러 (4xx, 429 제외)"""
    pass


class GeminiClient:
    """Gemini API를 사용한 키워드 추출 클라이언트"""
    
    def __init__(self, api_key: str, model_name: str = "gemini-2.0-flash"):
        """
        Args:
            api_key: Gemini API 키
            model_name: 사용할 모델명 (gemini-2.0-flash, gemini-1.5-pro 등)
        """
        self.client = genai.Client(api_key=api_key)
        self.model_name = model_name
        
        # 생성 설정
        self.generation_config = types.GenerateContentConfig(
            temperature=0.3,  # 일관된 결과를 위해 낮은 temperature
            top_p=0.8,
            max_output_tokens=500,
            response_mime_type="application/json",  # JSON 응답 강제
            system_instruction=SYSTEM_PROMPT,
        )
        
        logger.info(f"Gemini 클라이언트 초기화: {model_name}")
    
    def _parse_json_response(self, response_text: str) -> list[str]:
        """
        Gemini 응답에서 키워드 추출
        
        Args:
            response_text: API 응답 텍스트
            
        Returns:
            키워드 리스트
            
        Raises:
            ValueError: JSON 파싱 실패 시
        """
        # 응답 정리
        text = response_text.strip()
        
        # JSON 블록 추출 시도 (```json ... ``` 형태 처리)
        json_match = re.search(r'```(?:json)?\s*(.*?)\s*```', text, re.DOTALL)
        if json_match:
            text = json_match.group(1)
        
        # JSON 파싱
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            # 부분 JSON 추출 시도
            match = re.search(r'\{[^}]+\}', text)
            if match:
                try:
                    data = json.loads(match.group())
                except json.JSONDecodeError:
                    raise ValueError(f"JSON 파싱 실패: {text[:200]}") from e
            else:
                raise ValueError(f"JSON 파싱 실패: {text[:200]}") from e
        
        # 키워드 추출
        if isinstance(data, dict) and 'keywords' in data:
            keywords = data['keywords']
            if isinstance(keywords, list):
                # 문자열만 필터링, 빈 문자열 제거, 최대 10개
                return [str(k).strip() for k in keywords if k and str(k).strip()][:10]
        
        raise ValueError(f"올바른 형식이 아님: {data}")
    
    @retry(
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=2, max=60),
        retry=retry_if_exception_type((GeminiRateLimitError, GeminiServerError)),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    async def extract_keywords(
        self, 
        lecture_name: str, 
        objective: str, 
        content: str,
        semaphore: Optional[asyncio.Semaphore] = None,
    ) -> list[str]:
        """
        강의 정보에서 키워드 추출 (비동기, 재시도 포함)
        
        Args:
            lecture_name: 강의명
            objective: 교육목표
            content: 교육내용
            semaphore: 동시성 제한용 세마포어
            
        Returns:
            추출된 키워드 리스트
        """
        async def _call_api():
            # 프롬프트 생성
            prompt = build_user_prompt(lecture_name, objective, content)
            
            try:
                # Gemini API 호출 (동기 -> 비동기 래핑)
                response = await asyncio.to_thread(
                    self.client.models.generate_content,
                    model=self.model_name,
                    contents=prompt,
                    config=self.generation_config,
                )
                
                # 응답 파싱
                if response.text:
                    keywords = self._parse_json_response(response.text)
                    return keywords
                else:
                    raise ValueError("빈 응답")
                    
            except Exception as e:
                error_str = str(e).lower()
                
                # Rate limit 에러
                if '429' in error_str or 'rate' in error_str or 'quota' in error_str or 'resource_exhausted' in error_str:
                    # jitter 추가
                    await asyncio.sleep(random.uniform(1, 3))
                    raise GeminiRateLimitError(f"Rate limit: {e}")
                
                # 서버 에러
                if '500' in error_str or '503' in error_str or 'server' in error_str:
                    raise GeminiServerError(f"Server error: {e}")
                
                # 클라이언트 에러 (재시도 불가)
                if '400' in error_str or '401' in error_str or '403' in error_str:
                    raise GeminiClientError(f"Client error: {e}")
                
                # 404 에러 (모델 없음)
                if '404' in error_str:
                    raise GeminiClientError(f"Model not found: {e}")
                
                # 기타 에러 (파싱 실패 등) - 재시도
                if 'json' in error_str or '파싱' in error_str or '형식' in error_str:
                    raise GeminiServerError(f"Parse error, retrying: {e}")
                
                raise
        
        # 세마포어로 동시성 제한
        if semaphore:
            async with semaphore:
                return await _call_api()
        else:
            return await _call_api()
    
    async def extract_keywords_batch(
        self,
        items: list[tuple[str, str, str, str]],  # (id, 강의명, 목표, 내용)
        concurrency: int = 4,
        on_progress: Optional[callable] = None,
    ) -> dict[str, list[str]]:
        """
        여러 강의에 대해 배치로 키워드 추출
        
        Args:
            items: (강의명, 강의명, 교육목표, 교육내용) 튜플 리스트
            concurrency: 동시 요청 수
            on_progress: 진행 콜백 (성공/실패/강의명)
            
        Returns:
            {강의명: 키워드 리스트} 딕셔너리
        """
        semaphore = asyncio.Semaphore(concurrency)
        results = {}
        
        async def process_one(item):
            idx, lecture_name, objective, content = item
            try:
                keywords = await self.extract_keywords(
                    lecture_name, objective, content, semaphore
                )
                results[lecture_name] = keywords
                if on_progress:
                    on_progress(True, lecture_name, keywords)
                return True
            except GeminiClientError as e:
                # 클라이언트 에러는 스킵
                logger.error(f"클라이언트 에러로 스킵 [{lecture_name}]: {e}")
                results[lecture_name] = []  # 빈 키워드로 저장
                if on_progress:
                    on_progress(False, lecture_name, [])
                return False
            except Exception as e:
                logger.error(f"키워드 추출 실패 [{lecture_name}]: {e}")
                if on_progress:
                    on_progress(False, lecture_name, [])
                raise
        
        # 모든 태스크 실행
        tasks = [process_one(item) for item in items]
        await asyncio.gather(*tasks, return_exceptions=True)
        
        return results
