"""
농업 교육 강의 키워드 추출 스크립트

Gemini API를 사용하여 CSV 파일의 각 강의에서 핵심 키워드를 추출합니다.
"""

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

# 프로젝트 루트를 path에 추가
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from dotenv import load_dotenv
from tqdm import tqdm

from src.gemini_client import GeminiClient, GeminiClientError
from src.io_utils import (
    load_csv,
    load_checkpoint,
    save_checkpoint,
    save_final_result,
    get_checkpoint_path,
)

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
    ]
)
logger = logging.getLogger(__name__)


def parse_args():
    """커맨드라인 인자 파싱"""
    parser = argparse.ArgumentParser(
        description='농업 교육 강의에서 Gemini API를 사용하여 키워드 추출',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    
    parser.add_argument(
        '--input', '-i',
        default='data/농업교육포털/농업포털_전체강의.csv',
        help='입력 CSV 파일 경로',
    )
    
    parser.add_argument(
        '--output', '-o',
        default='data/course_keyword_pipeline/course_keywords.json',
        help='출력 JSON 파일 경로',
    )
    
    parser.add_argument(
        '--max_rows', '-m',
        type=int,
        default=None,
        help='처리할 최대 행 수 (디버그용)',
    )
    
    parser.add_argument(
        '--concurrency', '-c',
        type=int,
        default=4,
        help='동시 API 요청 수',
    )
    
    parser.add_argument(
        '--flush_every', '-f',
        type=int,
        default=50,
        help='체크포인트 저장 간격 (행 수)',
    )
    
    parser.add_argument(
        '--model',
        default='gemini-2.0-flash',
        help='사용할 Gemini 모델명',
    )
    
    parser.add_argument(
        '--verbose', '-v',
        action='store_true',
        help='상세 로그 출력',
    )
    
    return parser.parse_args()


async def main():
    """메인 실행 함수"""
    args = parse_args()
    
    # 상세 로그 설정
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)
    
    # .env 파일 로드
    env_path = project_root / '.env'
    load_dotenv(env_path)
    
    api_key = os.getenv('GEMINI_API_KEY')
    if not api_key:
        logger.error("GEMINI_API_KEY가 설정되지 않았습니다. .env 파일을 확인하세요.")
        sys.exit(1)
    
    # 파일 경로 설정
    input_path = project_root / args.input
    output_path = project_root / args.output
    checkpoint_path = get_checkpoint_path(str(output_path))
    
    logger.info(f"입력 파일: {input_path}")
    logger.info(f"출력 파일: {output_path}")
    logger.info(f"체크포인트 파일: {checkpoint_path}")
    logger.info(f"동시성: {args.concurrency}, 저장 간격: {args.flush_every}")
    
    # CSV 로드
    df = load_csv(str(input_path), args.max_rows)
    total_rows = len(df)
    
    # 체크포인트 로드 (이미 처리된 항목)
    processed = load_checkpoint(checkpoint_path)
    logger.info(f"이미 처리된 항목: {len(processed)}개")
    
    # 처리할 항목 필터링
    items_to_process = []
    for idx, row in df.iterrows():
        lecture_name = str(row.get('강의명', '')).strip()
        if not lecture_name:
            continue
        if lecture_name in processed:
            continue  # 이미 처리됨
        
        objective = str(row.get('교육목표', '')).strip()
        content = str(row.get('교육내용', '')).strip()
        items_to_process.append((idx, lecture_name, objective, content))
    
    logger.info(f"처리할 항목: {len(items_to_process)}개 / 전체 {total_rows}개")
    
    if not items_to_process:
        logger.info("모든 항목이 이미 처리되었습니다.")
        # 최종 결과 저장
        save_final_result(processed, str(output_path))
        return
    
    # Gemini 클라이언트 초기화
    client = GeminiClient(api_key, model_name=args.model)
    
    # 진행률 표시를 위한 tqdm
    pbar = tqdm(total=len(items_to_process), desc="키워드 추출", unit="건")
    
    # 통계
    stats = {'success': 0, 'failed': 0}
    flush_counter = 0
    
    def on_progress(success: bool, lecture_name: str, objective: str, content: str, keywords: list):
        """진행 콜백"""
        nonlocal flush_counter
        
        if success:
            stats['success'] += 1
        else:
            stats['failed'] += 1
        
        # 교육목표, 교육내용, 키워드를 함께 저장
        processed[lecture_name] = {
            "교육목표": objective,
            "교육내용": content,
            "키워드": keywords,
        }
        
        pbar.update(1)
        pbar.set_postfix({
            '성공': stats['success'],
            '실패': stats['failed'],
        })
        
        # 체크포인트 저장
        flush_counter += 1
        if flush_counter >= args.flush_every:
            save_checkpoint(processed, checkpoint_path)
            flush_counter = 0
    
    # 배치 처리
    try:
        # 작은 배치로 나누어 처리 (메모리 효율 + 중간 저장)
        batch_size = args.flush_every
        for i in range(0, len(items_to_process), batch_size):
            batch = items_to_process[i:i + batch_size]
            
            # 비동기 배치 처리
            semaphore = asyncio.Semaphore(args.concurrency)
            
            async def process_item(item):
                idx, lecture_name, objective, content = item
                try:
                    keywords = await client.extract_keywords(
                        lecture_name, objective, content, semaphore
                    )
                    on_progress(True, lecture_name, objective, content, keywords)
                except GeminiClientError as e:
                    logger.warning(f"클라이언트 에러 스킵: {lecture_name}")
                    on_progress(False, lecture_name, objective, content, [])
                except Exception as e:
                    logger.error(f"처리 실패 [{lecture_name}]: {e}")
                    on_progress(False, lecture_name, objective, content, [])
            
            tasks = [process_item(item) for item in batch]
            await asyncio.gather(*tasks)
            
            # 배치 완료 후 체크포인트 저장
            save_checkpoint(processed, checkpoint_path)
    
    except KeyboardInterrupt:
        logger.warning("\n사용자에 의해 중단됨")
        save_checkpoint(processed, checkpoint_path)
        logger.info(f"체크포인트 저장 완료: {checkpoint_path}")
        raise
    
    finally:
        pbar.close()
    
    # 최종 결과 저장
    save_final_result(processed, str(output_path))
    
    # 결과 요약
    logger.info("=" * 50)
    logger.info("처리 완료!")
    logger.info(f"  - 전체: {total_rows}개")
    logger.info(f"  - 성공: {stats['success']}개")
    logger.info(f"  - 실패: {stats['failed']}개")
    logger.info(f"  - 총 처리됨: {len(processed)}개")
    logger.info(f"  - 출력 파일: {output_path}")


if __name__ == '__main__':
    asyncio.run(main())
