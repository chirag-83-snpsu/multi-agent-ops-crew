"""
Comprehensive Selenium End-to-End Frontend Test Suite for Multi Agent Ops Crew (OPS//CREW).

Tests every route, RBAC guard, interactive component, modal, workflow run, HITL approval,
admin governance control, and the 100 Free OSS Integrations directory against live servers.
"""
import os
import sys
import tempfile
import time
import urllib.request

from selenium import webdriver
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    StaleElementReferenceException,
)
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait

FRONTEND_URL = os.environ.get("E2E_FRONTEND_URL", "http://127.0.0.1:3011")
BACKEND_URL = os.environ.get("E2E_BACKEND_URL", "http://127.0.0.1:8011")
SCRATCH_DIR = os.environ.get(
    "E2E_SCRATCH_DIR",
    os.path.join(tempfile.gettempdir(), "maoc-selenium"),
)


def wait_for_servers(timeout: int = 45) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{BACKEND_URL}/api/v1/health", timeout=2) as r1:
                if r1.status == 200:
                    with urllib.request.urlopen(FRONTEND_URL, timeout=2) as r2:
                        if r2.status == 200:
                            return
        except Exception:
            time.sleep(1)
    raise RuntimeError("Backend or Frontend server did not become ready within timeout")


def make_driver() -> webdriver.Chrome:
    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument("--window-size=1440,900")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.set_capability("goog:loggingPrefs", {"browser": "ALL"})
    driver = webdriver.Chrome(options=opts)
    driver.set_page_load_timeout(30)
    return driver


def wait_text(driver: webdriver.Chrome, text: str, timeout: int = 20) -> None:
    target = text.lower()
    WebDriverWait(driver, timeout).until(
        lambda d: target in d.find_element(By.TAG_NAME, "body").text.lower()
    )


def click_button_containing(driver: webdriver.Chrome, text: str, timeout: int = 15):
    def _try_click(d: webdriver.Chrome):
        try:
            btn = d.find_element(
                By.XPATH, f"//button[contains(normalize-space(.), '{text}')]"
            )
            if not btn.is_displayed() or not btn.is_enabled():
                return False
            d.execute_script("arguments[0].scrollIntoView({block:'center'});", btn)
            try:
                btn.click()
            except ElementClickInterceptedException:
                d.execute_script("arguments[0].click();", btn)
            return btn
        except StaleElementReferenceException:
            return False

    return WebDriverWait(driver, timeout).until(_try_click)


def click_link_containing(driver: webdriver.Chrome, text: str, timeout: int = 15):
    def _try_click(d: webdriver.Chrome):
        try:
            lnk = d.find_element(
                By.XPATH, f"//a[contains(normalize-space(.), '{text}')]"
            )
            if not lnk.is_displayed():
                return False
            d.execute_script("arguments[0].scrollIntoView({block:'center'});", lnk)
            try:
                lnk.click()
            except ElementClickInterceptedException:
                d.execute_script("arguments[0].click();", lnk)
            return lnk
        except StaleElementReferenceException:
            return False

    return WebDriverWait(driver, timeout).until(_try_click)


def login_with_credentials(driver: webdriver.Chrome, email: str, password: str) -> None:
    driver.get(f"{FRONTEND_URL}/login")
    wait_text(driver, "OPERATOR SIGN IN")
    email_inp = driver.find_element(By.CSS_SELECTOR, "input[type='email']")
    pwd_inp = driver.find_element(By.CSS_SELECTOR, "input[type='password']")
    email_inp.clear()
    email_inp.send_keys(email)
    pwd_inp.clear()
    pwd_inp.send_keys(password)
    click_button_containing(driver, "SIGN IN")


def sign_out_if_logged_in(driver: webdriver.Chrome) -> None:
    btns = driver.find_elements(
        By.XPATH, "//header//button[contains(@title, 'Sign out')]"
    )
    if btns:
        btns[0].click()
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.XPATH, "//header//a[contains(., 'LOGIN')]"))
        )


def assert_no_unexpected_severe_logs(driver: webdriver.Chrome, allow_http_error: bool = False) -> None:
    logs = driver.get_log("browser")
    severe = []
    for entry in logs:
        if entry.get("level") != "SEVERE":
            continue
        msg = entry["message"]
        if "favicon.ico" in msg:
            continue
        if "/api/v1/auth/refresh" in msg and "status of 401" in msg:
            continue
        if allow_http_error and ("status of 401" in msg or "status of 403" in msg):
            continue
        severe.append(msg)
    assert not severe, f"Browser SEVERE console errors detected: {severe}"


def run_all_tests() -> None:
    wait_for_servers()
    driver = make_driver()
    try:
        # ------------------------------------------------------------------
        # 1. Home Page, Kinetic Sections & Keyboard Shortcuts Modal
        # ------------------------------------------------------------------
        print("[1/7] Testing Home Page, CrewDrawers, SkewedMarquee & Shortcuts Modal...")
        driver.get(FRONTEND_URL)
        wait_text(driver, "OPS//CREW")
        wait_text(driver, "THE BRIGADE ARCHITECTURE")
        wait_text(driver, "BRUTALIST OPS CONSOLE")
        wait_text(driver, "OPERATIONAL KPI & RUN LEDGER")

        # Exercise CrewDrawerList accordion rows (02..05)
        for drawer_title in ("EXECUTOR NODE", "VERIFIER CRITIC", "HITL APPROVAL", "NOTIFIER & TRACE"):
            click_button_containing(driver, drawer_title)
        wait_text(driver, "Redis SETNX idempotency key")

        # Open & close keyboard shortcuts modal
        kb_btn = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, "button[aria-label='Keyboard Shortcuts']"))
        )
        kb_btn.click()
        wait_text(driver, "GLOBAL KEYBOARD SHORTCUTS")
        close_kb = driver.find_element(
            By.XPATH, "//h2[contains(., 'GLOBAL KEYBOARD SHORTCUTS')]/following-sibling::button"
        )
        close_kb.click()
        WebDriverWait(driver, 5).until(
            lambda d: "GLOBAL KEYBOARD SHORTCUTS" not in d.find_element(By.TAG_NAME, "body").text
        )
        assert_no_unexpected_severe_logs(driver)
        print("  -> PASS")

        # ------------------------------------------------------------------
        # 2. Login Validation & Viewer RBAC Guards
        # ------------------------------------------------------------------
        print("[2/7] Testing Login Validation & Viewer RBAC Guards...")
        login_with_credentials(driver, "viewer@opscrew.dev", "WrongPass!999")
        wait_text(driver, "ERROR:")
        assert_no_unexpected_severe_logs(driver, allow_http_error=True)

        # Login as Viewer via valid credentials
        login_with_credentials(driver, "viewer@opscrew.dev", "ViewerOpsCrew!2026")
        WebDriverWait(driver, 15).until(lambda d: d.current_url.rstrip("/") == FRONTEND_URL)
        wait_text(driver, "VIEWER")
        # SETTINGS nav link must NOT appear for Viewer
        assert not driver.find_elements(By.XPATH, "//header//a[contains(., 'SETTINGS')]")

        # Viewer blocked on /runs/new, /approvals, /settings
        driver.get(f"{FRONTEND_URL}/runs/new")
        wait_text(driver, "RBAC GUARD // OPERATOR+ REQUIRED")

        driver.get(f"{FRONTEND_URL}/approvals")
        wait_text(driver, "OPERATOR OR ADMIN ROLE REQUIRED")

        driver.get(f"{FRONTEND_URL}/settings")
        wait_text(driver, "403 FORBIDDEN // ADMIN ROLE REQUIRED")
        assert_no_unexpected_severe_logs(driver, allow_http_error=True)

        # Self-service user registration (POST /api/v1/auth/register -> Viewer)
        sign_out_if_logged_in(driver)
        driver.get(f"{FRONTEND_URL}/login")
        wait_text(driver, "OPERATOR SIGN IN")
        click_button_containing(driver, "REGISTER NEW USER")
        wait_text(driver, "CREATE ACCOUNT")
        reg_email = driver.find_element(By.CSS_SELECTOR, "input[type='email']")
        reg_pwd = driver.find_element(By.CSS_SELECTOR, "input[type='password']")
        reg_email.clear()
        reg_email.send_keys(f"selenium.{int(time.time())}@acme.example")
        reg_pwd.clear()
        reg_pwd.send_keys("CustomerOps!2026")
        click_button_containing(driver, "CREATE ACCOUNT ->")
        WebDriverWait(driver, 15).until(lambda d: d.current_url.rstrip("/") == FRONTEND_URL)
        wait_text(driver, "VIEWER")

        # Sign out & sign in as Admin
        sign_out_if_logged_in(driver)
        login_with_credentials(driver, "admin@opscrew.dev", "AdminOpsCrew!2026")
        WebDriverWait(driver, 15).until(lambda d: d.current_url.rstrip("/") == FRONTEND_URL)
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.XPATH, "//header//a[contains(., 'SETTINGS')]"))
        )
        print("  -> PASS")

        # ------------------------------------------------------------------
        # 3. 100 Free OSS Integrations Directory (/integrations)
        # ------------------------------------------------------------------
        print("[3/7] Testing /integrations (100 Free OSS Apps, Filters, Vault, Manifest Gen)...")
        click_link_containing(driver, "100 APPS")
        wait_text(driver, "100 FREE OSS INTEGRATIONS")
        wait_text(driver, "SHOWING 100 APPS")
        wait_text(driver, "Twenty CRM")

        # Search filter
        search_box = driver.find_element(
            By.CSS_SELECTOR, "input[placeholder*='Search 100 OSS apps']"
        )
        search_box.send_keys("Zendesk")
        wait_text(driver, "SHOWING 10 APPS")
        wait_text(driver, "Chatwoot")
        search_box.send_keys(Keys.CONTROL, "a")
        search_box.send_keys(Keys.BACKSPACE)
        wait_text(driver, "SHOWING 100 APPS")

        # Category filter -> 01 CRM (Verify all 10 Free CRM Apps & Auth Metadata)
        selects = driver.find_elements(By.TAG_NAME, "select")
        Select(selects[0]).select_by_value("1")
        wait_text(driver, "SHOWING 10 APPS")
        for crm_name in ("Twenty CRM", "EspoCRM", "SuiteCRM", "Frappe CRM", "Odoo Community CRM", "Dolibarr CRM", "Mautic"):
            wait_text(driver, crm_name)

        # Category filter -> 07 Finance
        Select(selects[0]).select_by_value("7")
        wait_text(driver, "SHOWING 10 APPS")
        wait_text(driver, "Invoice Ninja")
        Select(selects[0]).select_by_value("all")
        wait_text(driver, "SHOWING 100 APPS")

        # Wave filter -> Wave 1
        Select(selects[1]).select_by_value("1")
        wait_text(driver, "SHOWING 22 APPS")
        Select(selects[1]).select_by_value("all")
        wait_text(driver, "SHOWING 100 APPS")

        # Open Manifest Viewer modal on Twenty CRM
        manifest_btn = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable(
                (By.XPATH, "//article[contains(., 'Twenty CRM')]//button[contains(., 'MANIFEST')]")
            )
        )
        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", manifest_btn)
        manifest_btn.click()
        wait_text(driver, "Twenty CRM // connector.manifest.json")
        click_button_containing(driver, "CLOSE")

        # Configure Vault Instance on Chatwoot
        cfg_btn = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable(
                (By.XPATH, "//article[contains(., 'Chatwoot')]//button[contains(., 'CONFIGURE')]")
            )
        )
        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", cfg_btn)
        cfg_btn.click()
        wait_text(driver, "CONNECT Chatwoot")

        modal = driver.find_element(By.XPATH, "//form[.//h2[contains(., 'CONNECT Chatwoot')]]")
        inputs = modal.find_elements(By.CSS_SELECTOR, "input:not([type='checkbox'])")
        inputs[0].clear()
        inputs[0].send_keys("chatwoot-e2e")
        inputs[2].send_keys("http://chatwoot:3000")
        inputs[3].send_keys("e2e-vault-secret-777")
        inputs[4].send_keys("e2e-webhook-hmac")
        click_button_containing(driver, "SAVE TO CONTROL PLANE VAULT")

        wait_text(driver, "CONFIGURED VAULT INSTANCES")
        wait_text(driver, "chatwoot-e2e")
        # Secret must NEVER leak to UI DOM
        assert "e2e-vault-secret-777" not in driver.page_source

        # Test + SSRF Check & Dry-Run Toggle
        click_button_containing(driver, "TEST + SSRF CHECK")
        wait_text(driver, "[chatwoot-e2e] HEALTHY")
        click_button_containing(driver, "DRY-RUN: ON")
        wait_text(driver, "DRY-RUN: OFF")

        # 2-Min Manifest Generator + Import
        click_button_containing(driver, "2-MIN MANIFEST GENERATOR")
        wait_text(driver, "DECLARATIVE CONNECTOR.MANIFEST.JSON GENERATOR")
        gen_form = driver.find_element(
            By.XPATH, "//div[.//h2[contains(., 'DECLARATIVE CONNECTOR.MANIFEST.JSON GENERATOR')]]//form"
        )
        gen_inputs = gen_form.find_elements(By.TAG_NAME, "input")
        gen_inputs[0].clear()
        gen_inputs[0].send_keys("custom_e2e_app")
        gen_inputs[1].clear()
        gen_inputs[1].send_keys("Custom E2E App")
        click_button_containing(driver, "GENERATE STRICT MANIFEST")
        wait_text(driver, "IMPORT & REGISTER INTO TOOL GATEWAY")
        click_button_containing(driver, "IMPORT & REGISTER INTO TOOL GATEWAY")
        wait_text(driver, "SHOWING 101 APPS")
        wait_text(driver, "Custom E2E App")

        # Clean up Chatwoot instance
        click_button_containing(driver, "DELETE")
        wait_text(driver, "Removed connector instance chatwoot-e2e")
        assert_no_unexpected_severe_logs(driver)
        print("  -> PASS")

        # ------------------------------------------------------------------
        # 4. Deploy Dry-Run Workflow (/runs/new -> /runs/[runId])
        # ------------------------------------------------------------------
        print("[4/7] Testing Dry-Run Workflow Launch & Trace Inspector...")
        driver.get(f"{FRONTEND_URL}/runs/new")
        wait_text(driver, "LAUNCH BOUNDED CREW RUN")

        # Ensure dry_run checkbox is checked
        dry_cb = driver.find_element(By.CSS_SELECTOR, "input[type='checkbox']")
        if not dry_cb.is_selected():
            dry_cb.click()

        inc_inp = driver.find_element(By.NAME, "incident_id")
        inc_inp.clear()
        inc_inp.send_keys("INC-E2E-DRY")
        click_button_containing(driver, "EXECUTE CREW RUN")

        WebDriverWait(driver, 15).until(lambda d: "/runs/" in d.current_url and "/runs/new" not in d.current_url)
        wait_text(driver, "COMPLETED", timeout=25)
        wait_text(driver, "INC-E2E-DRY")

        # Verify RunTraceFlow React Flow canvas rendered
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, ".react-flow"))
        )

        # Click through step tabs if rendered
        for role_label in ("PLANNER", "EXECUTOR", "VERIFIER", "NOTIFIER"):
            btns = driver.find_elements(
                By.XPATH, f"//button[contains(translate(., 'abcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'), '{role_label}')]"
            )
            if btns:
                btns[0].click()
        assert_no_unexpected_severe_logs(driver)
        print("  -> PASS")

        # Launch CRM Lead Ops (Category 01 Free CRM) Dry-Run via Run Launcher
        print("[4b/7] Testing CRM Lead Enrichment Workflow (crm_lead_ops -> Dolibarr CRM)...")
        driver.get(f"{FRONTEND_URL}/runs/new")
        wait_text(driver, "LAUNCH BOUNDED CREW RUN")
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "option[value='crm_lead_ops']"))
        )
        wf_sel = driver.find_element(By.NAME, "workflow_id")
        Select(wf_sel).select_by_value("crm_lead_ops")
        wait_text(driver, "TARGET FREE CRM SYSTEM (CAT 01)")
        crm_sel = driver.find_element(By.NAME, "crm_app")
        Select(crm_sel).select_by_value("dolibarr_crm")
        dry_cb = driver.find_element(By.CSS_SELECTOR, "input[type='checkbox']")
        if not dry_cb.is_selected():
            dry_cb.click()
        click_button_containing(driver, "EXECUTE CREW RUN")
        WebDriverWait(driver, 15).until(lambda d: "/runs/" in d.current_url and "/runs/new" not in d.current_url)
        wait_text(driver, "COMPLETED", timeout=25)
        wait_text(driver, "dolibarr_crm")
        assert_no_unexpected_severe_logs(driver)
        print("  -> PASS")

        # ------------------------------------------------------------------
        # 5. Live HITL Approval Flow (/runs/new -> /approvals -> COMPLETED)
        # ------------------------------------------------------------------
        print("[5/7] Testing Live Run -> WAITING_APPROVAL -> Approvals Inbox -> COMPLETED...")
        driver.get(f"{FRONTEND_URL}/runs/new")
        wait_text(driver, "LAUNCH BOUNDED CREW RUN")

        dry_cb = driver.find_element(By.CSS_SELECTOR, "input[type='checkbox']")
        if dry_cb.is_selected():
            dry_cb.click()

        inc_inp = driver.find_element(By.NAME, "incident_id")
        inc_inp.clear()
        inc_inp.send_keys("INC-E2E-LIVE")
        click_button_containing(driver, "EXECUTE CREW RUN")

        WebDriverWait(driver, 15).until(lambda d: "/runs/" in d.current_url and "/runs/new" not in d.current_url)
        live_run_url = driver.current_url
        wait_text(driver, "WAITING_APPROVAL", timeout=25)

        # Go to Approvals Inbox and approve
        click_link_containing(driver, "APPROVALS")
        wait_text(driver, "APPROVALS INBOX (1)", timeout=15)
        wait_text(driver, "SHA-256 TOCTOU HASH")
        reason_inp = driver.find_element(
            By.CSS_SELECTOR, "input[placeholder*='Decision rationale']"
        )
        reason_inp.send_keys("Selenium E2E verified approval")
        click_button_containing(driver, "APPROVE & RESUME")
        wait_text(driver, "NO PENDING WAITING_APPROVAL GATES IN QUEUE", timeout=15)

        # Return to run detail and confirm COMPLETED + test Replay
        driver.get(live_run_url)
        wait_text(driver, "COMPLETED", timeout=25)
        replay_btns = driver.find_elements(By.XPATH, "//button[contains(., 'REPLAY')]")
        if replay_btns:
            click_button_containing(driver, "REPLAY")
            WebDriverWait(driver, 15).until(lambda d: d.current_url != live_run_url)
        assert_no_unexpected_severe_logs(driver)
        print("  -> PASS")

        # ------------------------------------------------------------------
        # 6. Admin Settings Governance Controls (/settings)
        # ------------------------------------------------------------------
        print("[6/7] Testing /settings (Policies, API Keys, Prompts, Kill Switch, Audit)...")
        driver.get(f"{FRONTEND_URL}/settings")
        wait_text(driver, "ADMIN SETTINGS")
        wait_text(driver, "COST & LATENCY ANOMALY MONITOR")
        wait_text(driver, "WORKFLOW BUDGETS, QUOTAS & TOOL ALLOW-LISTS")
        wait_text(driver, "incident_triage")

        # Save policy
        click_button_containing(driver, "SAVE POLICY")
        wait_text(driver, "Saved workflow policy")

        # Issue and revoke Service API Key
        click_button_containing(driver, "ISSUE API KEY")
        wait_text(driver, "COPY SECRET ONCE")
        wait_text(driver, "maoc_live_")
        wait_text(driver, "Created Service API Key")
        click_button_containing(driver, "REVOKE")
        wait_text(driver, "Service API key revoked")

        # Publish Prompt Version
        ver_inp = driver.find_element(By.CSS_SELECTOR, "input[placeholder='Version tag']")
        ver_inp.clear()
        ver_inp.send_keys(f"v1.2.{int(time.time())}")
        click_button_containing(driver, "PUBLISH PROMPT")
        wait_text(driver, "Published prompt")

        # Toggle Kill Switch ON then OFF
        click_button_containing(driver, "ACTIVATE EMERGENCY KILL SWITCH")
        wait_text(driver, "Emergency Kill Switch ACTIVATED")
        wait_text(driver, "CLEAR EMERGENCY KILL SWITCH")
        click_button_containing(driver, "CLEAR EMERGENCY KILL SWITCH")
        wait_text(driver, "Emergency Kill Switch CLEARED")
        wait_text(driver, "ACTIVATE EMERGENCY KILL SWITCH")

        # Verify Audit Events rendered
        wait_text(driver, "APPEND-ONLY AUDIT EVENTS")
        wait_text(driver, "admin.kill_switch_toggled")
        assert_no_unexpected_severe_logs(driver)
        print("  -> PASS")

        # ------------------------------------------------------------------
        # 7. Docs Page (/docs) & Home Console + KPI Ledger Components
        # ------------------------------------------------------------------
        print("[7/7] Testing /docs, BrutalistOpsConsole & KpiAndRunsSection Components...")
        driver.get(f"{FRONTEND_URL}/docs")
        wait_text(driver, "ARCHITECTURE & OPS RUNBOOKS")
        wait_text(driver, "6-LAYER DETERMINISTIC CONTROL STACK")
        wait_text(driver, "SIGNED WEBHOOKS & SECURITY GUARANTEES")

        driver.get(FRONTEND_URL)
        wait_text(driver, "INC-E2E-LIVE")

        # Exercise BrutalistOpsConsole controls (preset selector, launch, tabs, PII toggle)
        preset_sel = driver.find_element(By.CSS_SELECTOR, "select[aria-label='Select Incident Preset']")
        Select(preset_sel).select_by_value("INC-819")
        click_button_containing(driver, "LAUNCH CREW RUN")
        wait_text(driver, "launched (DRY-RUN)", timeout=15)
        click_button_containing(driver, "APPROVALS INBOX (")
        click_button_containing(driver, "APPEND-ONLY AUDIT LOG (")
        click_button_containing(driver, "PII REDACTION: ON")
        wait_text(driver, "PII REDACTION: OFF")
        click_button_containing(driver, "LIVE JSON TRACE")

        # Exercise KpiAndRunsSection filter pills, search box, and date window
        click_button_containing(driver, "COMPLETED")
        kpi_search = driver.find_element(By.CSS_SELECTOR, "input[placeholder*='SEARCH INCIDENT']")
        kpi_search.send_keys("INC-E2E-LIVE")
        wait_text(driver, "INC-E2E-LIVE")
        Select(driver.find_element(By.CSS_SELECTOR, "select[aria-label='Date window filter']")).select_by_value("today")
        wait_text(driver, "INC-E2E-LIVE")

        assert_no_unexpected_severe_logs(driver)
        print("  -> PASS")
        print("\nALL 7 SELENIUM E2E SUITES PASSED SUCCESSFULLY!")

    except Exception:
        os.makedirs(SCRATCH_DIR, exist_ok=True)
        shot_path = os.path.join(SCRATCH_DIR, "selenium_failure.png")
        driver.save_screenshot(shot_path)
        print(f"\n[SELENIUM FAILURE] URL={driver.current_url} Screenshot={shot_path}", file=sys.stderr)
        raise
    finally:
        driver.quit()


if __name__ == "__main__":
    run_all_tests()
