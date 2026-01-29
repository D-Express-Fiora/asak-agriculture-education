#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NCS.xls (HTML 형식) 파일을 CSV로 변환하는 스크립트
"""

import sys

try:
    import pandas as pd
except ImportError:
    print("pandas가 설치되어 있지 않습니다. 다음 명령어로 설치해주세요:")
    print("pip install pandas lxml html5lib")
    sys.exit(1)

def convert_ncs_to_csv(input_file='data/NCS/NCS.xls', output_file='data/NCS/NCS.csv'):
    """HTML 형식의 NCS.xls 파일을 CSV로 변환"""
    try:
        print(f"파일 읽는 중: {input_file}")
        # HTML 테이블 읽기
        dfs = pd.read_html(input_file, encoding='utf-8')
        
        if not dfs:
            print("오류: HTML 테이블을 찾을 수 없습니다.")
            return False
        
        # 첫 번째 테이블 사용
        df = dfs[0]
        
        print(f"읽은 데이터: {len(df)}행, {len(df.columns)}개 컬럼")
        print(f"컬럼명: {list(df.columns)}")
        
        # 마지막 컬럼(능력단위)의 첫 4글자 제거
        if len(df.columns) > 0:
            last_col = df.columns[-1]
            print(f"마지막 컬럼 '{last_col}'의 첫 4글자 제거 중...")
            df[last_col] = df[last_col].astype(str).apply(
                lambda x: x[4:] if len(x) > 4 else x
            )
        
        # CSV로 저장
        df.to_csv(output_file, index=False, encoding='utf-8-sig')
        print(f"변환 완료! 결과 파일: {output_file}")
        
        return True
        
    except Exception as e:
        print(f"오류 발생: {e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == '__main__':
    convert_ncs_to_csv()
