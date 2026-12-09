from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser=p.chromium.launch(channel="msedge",headless=True)
    page=browser.new_page(viewport={"width":1440,"height":1000})
    errors=[]
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto("http://127.0.0.1:3879/?ui-test=2", wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(2200)
    page.click('[data-page="live"]')
    page.wait_for_timeout(1800)
    print("search:", page.locator('#liveAnchorSearch').count(), "count:", page.locator('#liveAnchorCount').inner_text() if page.locator('#liveAnchorCount').count() else 'none')
    page.locator('#liveAnchors').screenshot(path=r"E:\VideoDesk\reports\ui-refresh-anchor-list-20261126.png")
    page.locator('.two-columns').first.screenshot(path=r"E:\VideoDesk\reports\ui-refresh-live-top-20261126.png")
    print("console errors:", len(errors))
    for e in errors[:10]: print(e)
    browser.close()
