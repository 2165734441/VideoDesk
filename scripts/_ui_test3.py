from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser=p.chromium.launch(channel="msedge",headless=True)
    page=browser.new_page(viewport={"width":1440,"height":1000})
    page.goto("http://127.0.0.1:3879/?ui-test=3", wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(2300)
    page.click('[data-page="live"]')
    page.wait_for_timeout(1600)
    page.locator('#page-live .two-columns').screenshot(path=r"E:\VideoDesk\reports\ui-refresh-live-top-20261126.png")
    page.locator('#liveAnchors .anchor26').first.screenshot(path=r"E:\VideoDesk\reports\ui-refresh-first-anchor-20261126.png")
    print('ok')
    browser.close()
