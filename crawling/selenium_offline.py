import time
import json
import pandas as pd
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
# Alert 관련 예외 처리를 위한 라이브러리 추가
from selenium.common.exceptions import NoSuchElementException, TimeoutException, StaleElementReferenceException, UnexpectedAlertPresentException, NoAlertPresentException
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.service import Service

def setup_driver():
    options = webdriver.ChromeOptions()
    # options.add_argument('--headless')
    options.add_argument('--no-sandbox')
    options.add_argument('--disable-dev-shm-usage')
    options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/110.0.0.0 Safari/537.36")
    
    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)
    return driver

# 팝업창(Alert)이 있으면 닫아주는 헬퍼 함수
def handle_alert(driver):
    try:
        # 알림창이 뜰 때까지 0.5초만 대기해봄
        WebDriverWait(driver, 0.5).until(EC.alert_is_present())
        alert = driver.switch_to.alert
        msg = alert.text
        print(f"    [경고창 감지 및 닫기] 내용: {msg}")
        alert.accept() # 확인 버튼 클릭
        return True
    except (TimeoutException, NoAlertPresentException):
        return False
    except Exception as e:
        print(f"    [알림창 처리 중 오류] {e}")
        return False

def crawl_agriedu_meeting_fixed():
    driver = setup_driver()
    url = "https://agriedu.net/page/client_edu_meeting#appPage_grid_apply"
    driver.get(url)
    
    time.sleep(3)
    
    all_courses = []
    wait = WebDriverWait(driver, 10)

    try:
        # 1. 대분류 Select Box 찾기
        wait.until(EC.presence_of_element_located((By.ID, "eduCategoryCode0")))
        large_select_elem = driver.find_element(By.ID, "eduCategoryCode0")
        
        large_options = [opt for opt in large_select_elem.find_elements(By.TAG_NAME, "option") if opt.get_attribute("value")]
        large_values = {opt.get_attribute("value"): opt.text.strip() for opt in large_options}

        print(f"수집할 대분류 목록: {list(large_values.values())}")

        # --- 대분류 순회 ---
        for l_code, l_name in large_values.items():
            print(f"\n============================================")
            print(f">>> [대분류 진입] {l_name} ({l_code})")
            
            # 혹시 모를 팝업 처리
            handle_alert(driver)

            try:
                select_large = Select(driver.find_element(By.ID, "eduCategoryCode0"))
                select_large.select_by_value(l_code)
                time.sleep(1)
                
                # 대분류 선택 직후 팝업이 뜰 수도 있음
                if handle_alert(driver):
                    time.sleep(1) # 팝업 닫고 잠시 대기

            except UnexpectedAlertPresentException:
                handle_alert(driver)
                continue
            except Exception as e:
                print(f"대분류 선택 실패: {e}")
                continue

            # 2. 중분류 Select Box 옵션 가져오기
            try:
                # 콤보박스 옵션 로딩 대기
                wait.until(lambda d: len(Select(d.find_element(By.ID, "eduCategoryCode1")).options) > 0)
                
                medium_select_elem = driver.find_element(By.ID, "eduCategoryCode1")
                medium_options = [opt for opt in medium_select_elem.find_elements(By.TAG_NAME, "option") if opt.get_attribute("value")]
                medium_values = {opt.get_attribute("value"): opt.text.strip() for opt in medium_options}
            except:
                medium_values = {}

            if not medium_values:
                medium_values = {"ALL": "전체"}

            # --- 중분류 순회 ---
            for m_code, m_name in medium_values.items():
                print(f"  -> [중분류 선택] {m_name}")
                
                # 혹시 이전 단계에서 남은 팝업 처리
                handle_alert(driver)

                if m_code != "ALL":
                    try:
                        select_medium = Select(driver.find_element(By.ID, "eduCategoryCode1"))
                        select_medium.select_by_value(m_code)
                    except UnexpectedAlertPresentException:
                        handle_alert(driver)
                        continue
                    except:
                        # Stale Element 등 발생 시 재시도
                        time.sleep(1)
                        try:
                            select_medium = Select(driver.find_element(By.ID, "eduCategoryCode1"))
                            select_medium.select_by_value(m_code)
                        except:
                            pass
                
                # 3. 검색 버튼 클릭 (가장 에러가 많이 나는 구간)
                try:
                    search_btn = driver.find_element(By.ID, "onlineSubmit")
                    driver.execute_script("arguments[0].click();", search_btn)
                except UnexpectedAlertPresentException:
                    # 검색 클릭했는데 "데이터를 불러오지 못했습니다" 팝업이 뜬 경우
                    print("    [검색 클릭 직후 경고창 발생]")
                    handle_alert(driver)
                    # 팝업이 떴다는 건 검색 실패이므로 다음 루프로 건너뜀
                    continue
                except Exception as e:
                    print(f"    검색 버튼 클릭 에러: {e}")
                    continue
                
                # 데이터 로딩 대기 (이때도 팝업이 뜰 수 있음)
                time.sleep(3)
                if handle_alert(driver):
                    print("    [로딩 중 경고창 발생] 해당 카테고리 건너뜀")
                    continue
                
                # --- 페이지네이션 순회 ---
                page_num = 1
                while True:
                    soup = BeautifulSoup(driver.page_source, 'html.parser')
                    
                    # 데이터 없음 체크
                    no_data = soup.select_one(".nodata")
                    if no_data and "display: none" not in str(no_data) and "데이터가 없습니다" in no_data.get_text():
                         print("      [결과] 데이터 없음")
                         break
                    
                    rows = soup.select("#grid_apply_table tbody tr")
                    if not rows:
                        print("      [결과] 데이터 없음 (Row 미발견)")
                        break

                    count_in_page = 0
                    for row in rows:
                        try:
                            title_elem = row.select_one(".title")
                            if not title_elem: continue
                            title = title_elem.get_text(strip=True)
                            
                            region = "지역정보없음"
                            desc_div = row.select_one(".desc")
                            if desc_div:
                                uls = desc_div.select("ul")
                                for ul in uls:
                                    lis = ul.select("li")
                                    if len(lis) >= 2 and "교육지역" in lis[0].get_text(strip=True):
                                        region = lis[1].get_text(strip=True)
                                        break
                            
                            all_courses.append({
                                "대분류": l_name,
                                "중분류": m_name if m_code != "ALL" else "전체",
                                "강의명": title,
                                "교육지역": region
                            })
                            count_in_page += 1
                        except Exception as e:
                            continue
                    
                    if count_in_page == 0:
                        print("      [결과] 표시된 강의가 없습니다.")
                        break
                        
                    print(f"      - Page {page_num}: {count_in_page}개 강의 수집")

                    # 다음 페이지 이동
                    try:
                        current_page_elem = driver.find_element(By.CSS_SELECTOR, ".btn_page.selected")
                        current_page_num = int(current_page_elem.text)
                        
                        next_btn = driver.find_element(By.CSS_SELECTOR, ".btn_nextPage")
                        driver.execute_script("arguments[0].click();", next_btn)
                        time.sleep(2)
                        
                        # 페이지 이동 중에도 팝업 뜰 수 있음
                        if handle_alert(driver):
                            print("      [페이지 이동 중 경고창] 수집 중단")
                            break

                        new_page_elem = driver.find_element(By.CSS_SELECTOR, ".btn_page.selected")
                        if int(new_page_elem.text) == current_page_num:
                            break
                            
                        page_num += 1
                        
                    except Exception:
                        break

    except Exception as e:
        print(f"오류 발생: {e}")

    finally:
        if all_courses:
            print(f"\n[최종 완료] 총 {len(all_courses)}개의 집합 교육을 수집했습니다.")
            
            df = pd.DataFrame(all_courses)
            df.drop_duplicates(inplace=True)
            
            df.to_csv("agriedu_meeting_courses_fixed.csv", index=False, encoding="utf-8-sig")
            
            with open("agriedu_meeting_courses_fixed.json", "w", encoding="utf-8") as f:
                json.dump(df.to_dict(orient="records"), f, ensure_ascii=False, indent=4)
                
            print("파일 저장 완료: agriedu_meeting_courses_fixed.csv")
        else:
            print("수집된 데이터가 없습니다.")
            
        driver.quit()

if __name__ == "__main__":
    crawl_agriedu_meeting_fixed()