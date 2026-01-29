"""
Gemini API용 프롬프트 템플릿 정의
"""

SYSTEM_PROMPT = """당신은 농업 교육 콘텐츠 분석 전문가입니다.
주어진 강의 정보를 분석하여 핵심 키워드를 추출합니다.

반드시 아래 규칙을 따르세요:
1. JSON 형식으로만 응답하세요. 다른 텍스트는 절대 포함하지 마세요.
2. 키워드는 최소 1개, 최대 10개까지 추출합니다.
3. 키워드는 한국어로 작성하되, 필요시 영문을 혼합할 수 있습니다 (예: ICT, AI).
4. 다음 단어는 제외합니다: 교육, 강의, 학습, 과정, 이해, 습득, 함양, 향상, 배양, 프로그램, 방법, 내용, 목표, 역량
5. 조사, 접속사, 일반적인 동사(하다, 되다, 있다 등)는 제외합니다.
6. 유사한 표현은 하나로 통합합니다 (예: "귀농", "귀농하기" → "귀농").
7. 구체적이고 의미 있는 전문 용어를 우선합니다.
8. 중복된 키워드는 제거합니다.

응답 형식:
{"keywords": ["키워드1", "키워드2", ...]}
"""


def build_user_prompt(lecture_name: str, objective: str, content: str) -> str:
    """
    키워드 추출을 위한 사용자 프롬프트 생성
    
    Args:
        lecture_name: 강의명
        objective: 교육목표
        content: 교육내용
        
    Returns:
        완성된 사용자 프롬프트 문자열
    """
    # 빈 값 처리
    lecture_name = lecture_name.strip() if lecture_name else ""
    objective = objective.strip() if objective else ""
    content = content.strip() if content else ""
    
    prompt = f"""다음 농업 교육 강의 정보를 분석하여 핵심 키워드를 추출해주세요.

[강의명]
{lecture_name}

[교육목표]
{objective}

[교육내용]
{content}

위 정보를 바탕으로 이 강의와 관련된 핵심 키워드를 최대 10개 추출해주세요.
반드시 JSON 형식으로만 응답하세요: {{"keywords": ["키워드1", "키워드2", ...]}}"""
    
    return prompt


def get_json_schema() -> dict:
    """
    Gemini 응답을 위한 JSON 스키마 정의
    """
    return {
        "type": "object",
        "properties": {
            "keywords": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
                "maxItems": 10,
                "description": "추출된 키워드 목록"
            }
        },
        "required": ["keywords"]
    }
