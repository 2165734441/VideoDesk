from playwright.sync_api import sync_playwright
import time
with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    page = browser.new_page(viewport={"width":1440,"height":1000}, device_scale_factor=1)
    errors=[]
    page.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type in ("error","warning") else None)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://127.0.0.1:3879/?ui-test=1", wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(2500)
    page.screenshot(path=r"E:\VideoDesk\reports\ui-refresh-import-20261126.png", full_page=False)
    page.click('[data-page="live"]')
    page.wait_for_timeout(2200)
    page.screenshot(path=r"E:\VideoDesk\reports\ui-refresh-live-20261126.png", full_page=False)
    print("errors:", len(errors))
    for e in errors[:20]: print(e)
    browser.close()
