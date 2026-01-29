import time
import json
import pandas as pd
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import NoSuchElementException, TimeoutException, StaleElementReferenceException
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.service import Service

def setup_driver():
    options = webdriver.ChromeOptions()
    # options.add_argument('--headless')  # 디버깅을 위해 주석 처리 유지(화면 보임)
    options.add_argument('--no-sandbox')
    options.add_argument('--disable-dev-shm-usage')
    # 봇 탐지 방지용 User-Agent 설정
    options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/110.0.0.0 Safari/537.36")
    
    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)
    return driver

def crawl_agriedu_fixed():
    driver = setup_driver()
    url = "https://agriedu.net/page/client_edu_online"
    driver.get(url)
    
    # 페이지 로딩 대기
    time.sleep(3)
    
    all_courses = []
    wait = WebDriverWait(driver, 15) # 대기 시간 15초로 증가

    try:
        # 1. 대분류 Select Box 찾기
        wait.until(EC.presence_of_element_located((By.ID, "eduCategoryCode0")))
        large_select_elem = driver.find_element(By.ID, "eduCategoryCode0")
        
        # 대분류 옵션 가져오기
        large_options = [opt for opt in large_select_elem.find_elements(By.TAG_NAME, "option") if opt.get_attribute("value")]
        large_values = {opt.get_attribute("value"): opt.text.strip() for opt in large_options}

        print(f"수집할 대분류 목록: {list(large_values.values())}")

        # --- 대분류 순회 ---
        for l_code, l_name in large_values.items():
            print(f"\n============================================")
            print(f">>> [대분류 진입] {l_name} ({l_code})")
            
            # 대분류 선택
            try:
                select_large = Select(driver.find_element(By.ID, "eduCategoryCode0"))
                select_large.select_by_value(l_code)
                time.sleep(2) # 중분류 로딩 대기
            except Exception as e:
                print(f"대분류 선택 실패: {e}")
                continue

            # 2. 중분류 Select Box 옵션 가져오기
            try:
                # 중분류가 로딩될 때까지 잠시 대기
                wait.until(lambda d: len(Select(d.find_element(By.ID, "eduCategoryCode1")).options) > 1)
                
                medium_select_elem = driver.find_element(By.ID, "eduCategoryCode1")
                medium_options = [opt for opt in medium_select_elem.find_elements(By.TAG_NAME, "option") if opt.get_attribute("value")]
                medium_values = {opt.get_attribute("value"): opt.text.strip() for opt in medium_options}
            except:
                medium_values = {}

            if not medium_values:
                print(f"  * 중분류 없음, 대분류 전체 검색 진행")
                medium_values = {"ALL": "전체"}

            # --- 중분류 순회 ---
            for m_code, m_name in medium_values.items():
                print(f"  -> [중분류 선택] {m_name}")
                
                # 중분류 선택
                if m_code != "ALL":
                    try:
                        select_medium = Select(driver.find_element(By.ID, "eduCategoryCode1"))
                        select_medium.select_by_value(m_code)
                    except:
                        # Stale Element 발생 시 다시 찾아서 선택
                        time.sleep(1)
                        select_medium = Select(driver.find_element(By.ID, "eduCategoryCode1"))
                        select_medium.select_by_value(m_code)
                
                # 3. 검색 버튼 클릭 (JavaScript로 강제 클릭)
                try:
                    search_btn = driver.find_element(By.ID, "onlineSubmit")
                    # 일반 click()보다 JS 클릭이 더 확실함
                    driver.execute_script("arguments[0].click();", search_btn)
                except Exception as e:
                    print(f"    검색 버튼 클릭 에러: {e}")
                    continue
                
                # ================================================================
                # [핵심 수정] 데이터가 로딩될 때까지 '확실하게' 기다리는 로직
                # ================================================================
                time.sleep(3) # 기본적으로 3초 대기 (AJAX 요청 시작 시간 확보)
                
                # "데이터가 없습니다" 메시지 혹은 "강의 리스트(.grid_cell)" 둘 중 하나가 뜰 때까지 대기
                try:
                    wait.until(
                        EC.any_of(
                            EC.presence_of_element_located((By.CSS_SELECTOR, ".grid_cell")), # 데이터가 뜬 경우
                            EC.visibility_of_element_located((By.CSS_SELECTOR, ".nodata"))   # 데이터가 없는 경우
                        )
                    )
                except TimeoutException:
                    print("    로딩 시간 초과 (네트워크 느림)")

                # --- 페이지네이션 순회 ---
                page_num = 1
                while True:
                    # 현재 페이지 HTML 파싱
                    soup = BeautifulSoup(driver.page_source, 'html.parser')
                    
                    # 1. '데이터가 없습니다' 체크
                    no_data = soup.select_one(".nodata")
                    if no_data and "display: none" not in str(no_data) and "데이터가 없습니다" in no_data.text:
                         print("      [결과] 데이터 없음")
                         break
                    
                    # 2. 강의 리스트 추출
                    # HTML 구조상 .grid_cell.l1.contents.name 안에 제목이 있음
                    rows = soup.select("#grid_apply_table tbody tr")
                    
                    if not rows:
                        print("      [결과] 테이블 행(tr)을 찾지 못함 (로딩 실패 가능성)")
                        break

                    count_in_page = 0
                    for row in rows:
                        try:
                            # 제목 추출 (.title 클래스)
                            title_elem = row.select_one(".title")
                            if title_elem:
                                title = title_elem.get_text(strip=True)
                                
                                # 중분류 매핑 로직
                                final_m_name = m_name if m_code != "ALL" else "전체"
                                
                                all_courses.append({
                                    "대분류": l_name,
                                    "중분류": final_m_name,
                                    "강의명": title
                                })
                                count_in_page += 1
                        except Exception as e:
                            continue
                    
                    if count_in_page == 0:
                        # 행은 있는데 제목을 못 찾은 경우 or 데이터 없음 div가 숨겨져 있었는데 실제론 없는 경우
                        print("      [결과] 추출된 강의 없음 (데이터 없음)")
                        break
                        
                    print(f"      - Page {page_num}: {count_in_page}개 강의 수집")

                    # 다음 페이지 이동
                    try:
                        # 현재 선택된 페이지 번호 확인
                        current_page_elem = driver.find_element(By.CSS_SELECTOR, ".btn_page.selected")
                        current_page_num = int(current_page_elem.text)
                        
                        # '다음' 버튼 (>) 찾기
                        next_btn = driver.find_element(By.CSS_SELECTOR, ".btn_nextPage")
                        
                        # 다음 버튼 클릭 (JS로 강제 클릭이 더 안전)
                        driver.execute_script("arguments[0].click();", next_btn)
                        time.sleep(3) # 페이지 로딩 대기
                        
                        # 페이지 번호가 안 바뀌었으면 마지막 페이지임
                        new_page_elem = driver.find_element(By.CSS_SELECTOR, ".btn_page.selected")
                        if int(new_page_elem.text) == current_page_num:
                            # print("      마지막 페이지 도달")
                            break
                            
                        page_num += 1
                        
                    except Exception:
                        # 다음 버튼이 없거나 클릭 불가하면 종료
                        break

    except Exception as e:
        print(f"치명적 오류 발생: {e}")

    finally:
        # --- 결과 저장 ---
        if all_courses:
            print(f"\n[최종 완료] 총 {len(all_courses)}개의 강의를 수집했습니다.")
            
            # CSV 저장
            df = pd.DataFrame(all_courses)
            df.drop_duplicates(inplace=True) # 중복 제거
            df.to_csv("agriedu_final.csv", index=False, encoding="utf-8-sig")
            
            # JSON 저장
            with open("agriedu_final.json", "w", encoding="utf-8") as f:
                json.dump(df.to_dict(orient="records"), f, ensure_ascii=False, indent=4)
                
            print("파일 저장 완료: agriedu_final.csv, agriedu_final.json")
        else:
            print("수집된 데이터가 없습니다. (사이트 구조 변경 또는 로딩 실패)")
            
        driver.quit()

if __name__ == "__main__":
    crawl_agriedu_fixed()