"""
입출력 유틸리티 - CSV 읽기, JSON 저장, 체크포인트 관리
"""

import json
import logging
from pathlib import Path
from typing import Optional

import pandas as pd

logger = logging.getLogger(__name__)


def load_csv(filepath: str, max_rows: Optional[int] = None) -> pd.DataFrame:
    """
    CSV 파일을 읽어 DataFrame 반환
    줄바꿈이 포함된 필드를 안전하게 처리
    
    Args:
        filepath: CSV 파일 경로
        max_rows: 최대 행 수 (디버그용)
        
    Returns:
        pandas DataFrame
    """
    logger.info(f"CSV 파일 로드: {filepath}")
    
    df = pd.read_csv(
        filepath,
        encoding='utf-8',
        dtype=str,  # 모든 컬럼을 문자열로
        na_values=[''],
        keep_default_na=True,
    )
    
    # NaN을 빈 문자열로 변환
    df = df.fillna('')
    
    if max_rows is not None and max_rows > 0:
        df = df.head(max_rows)
        logger.info(f"max_rows 제한: {max_rows}개 행만 처리")
    
    logger.info(f"총 {len(df)}개 행 로드 완료")
    return df


def load_checkpoint(checkpoint_path: str) -> dict:
    """
    체크포인트 파일 로드
    
    Args:
        checkpoint_path: 체크포인트 파일 경로
        
    Returns:
        {강의명: {"교육목표": ..., "교육내용": ..., "키워드": [...]}} 형태의 딕셔너리
    """
    if not Path(checkpoint_path).exists():
        logger.info("체크포인트 파일 없음, 새로 시작")
        return {}
    
    try:
        with open(checkpoint_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        # 리스트 형태를 딕셔너리로 변환 (강의명을 키로)
        result = {}
        for item in data:
            lecture_name = item.get('강의명', '')
            if lecture_name:
                result[lecture_name] = {
                    "교육목표": item.get('교육목표', ''),
                    "교육내용": item.get('교육내용', ''),
                    "키워드": item.get('키워드', []),
                }
        
        logger.info(f"체크포인트에서 {len(result)}개 항목 로드")
        return result
        
    except (json.JSONDecodeError, KeyError) as e:
        logger.warning(f"체크포인트 파일 파싱 실패: {e}, 새로 시작")
        return {}


def save_checkpoint(results: dict, checkpoint_path: str) -> None:
    """
    체크포인트 저장 (중간 결과)
    
    Args:
        results: {강의명: {"교육목표": ..., "교육내용": ..., "키워드": [...]}} 형태의 딕셔너리
        checkpoint_path: 저장할 파일 경로
    """
    data = [
        {
            "강의명": name,
            "교육목표": info.get("교육목표", ""),
            "교육내용": info.get("교육내용", ""),
            "키워드": info.get("키워드", []),
        }
        for name, info in results.items()
    ]
    
    with open(checkpoint_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    
    logger.debug(f"체크포인트 저장: {len(data)}개 항목")


def save_final_result(results: dict, output_path: str) -> None:
    """
    최종 결과를 JSON 파일로 저장
    
    Args:
        results: {강의명: {"교육목표": ..., "교육내용": ..., "키워드": [...]}} 형태의 딕셔너리
        output_path: 저장할 파일 경로
    """
    data = [
        {
            "강의명": name,
            "교육목표": info.get("교육목표", ""),
            "교육내용": info.get("교육내용", ""),
            "키워드": info.get("키워드", []),
        }
        for name, info in results.items()
    ]
    
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    
    logger.info(f"최종 결과 저장 완료: {output_path} ({len(data)}개 항목)")


def get_checkpoint_path(output_path: str) -> str:
    """
    출력 파일 경로에서 체크포인트 파일 경로 생성
    
    Args:
        output_path: 출력 파일 경로
        
    Returns:
        체크포인트 파일 경로
    """
    path = Path(output_path)
    return str(path.parent / f"{path.stem}.partial{path.suffix}")
