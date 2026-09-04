"""Local browser smoke test for the floating QA Assistant."""
from pathlib import Path
import time

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.edge.options import Options
from selenium.webdriver.support import expected_conditions as conditions
from selenium.webdriver.support.ui import WebDriverWait


output = Path("artifacts/qa-assistant")
output.mkdir(parents=True, exist_ok=True)
options = Options()
options.add_argument("--headless=new")
options.add_argument("--window-size=1440,1000")
driver = webdriver.Edge(options=options)
wait = WebDriverWait(driver, 25)
try:
    driver.get("http://127.0.0.1:8765")
    wait.until(conditions.element_to_be_clickable((By.CSS_SELECTOR, ".assistant-bubble"))).click()
    wait.until(conditions.visibility_of_element_located((By.CSS_SELECTOR, ".assistant-panel")))
    driver.save_screenshot(str(output / "desktop-open.png"))
    driver.find_element(By.XPATH, "//button[contains(., 'Analytics')]").click()
    assert driver.find_element(By.CSS_SELECTOR, ".assistant-panel").is_displayed()
    driver.save_screenshot(str(output / "desktop-response.png"))
    driver.set_window_size(390, 844)
    time.sleep(0.5)
    assert driver.find_element(By.CSS_SELECTOR, ".assistant-panel").is_displayed()
    driver.save_screenshot(str(output / "mobile-open.png"))
    print("browser_checks=passed screenshots=3")
finally:
    driver.quit()
