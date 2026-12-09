from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge",headless=True); page=b.new_page(viewport={"width":1440,"height":1000})
    page.goto("http://127.0.0.1:3879/?ui-test=6", wait_until="domcontentloaded", timeout=30000)
    page.click('[data-page="live"]'); page.wait_for_timeout(1500)
    print('search exists', page.locator('#liveAnchorSearch').count())
    print('anchors count', page.locator('#liveAnchors .anchor26').count())
    print(page.locator('#liveAnchors').inner_text()[:1500])
    page.fill('#liveAnchorSearch','抖音电商'); page.wait_for_timeout(500)
    print('after search cards', page.locator('#liveAnchors .anchor26').count())
    print(page.locator('#liveAnchors').inner_text()[:500])
    page.screenshot(path=r"E:\VideoDesk\reports\ui-refresh-live-search-20261126.png", full_page=False)
    b.close()
