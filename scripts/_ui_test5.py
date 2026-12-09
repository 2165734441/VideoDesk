from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge",headless=True); page=b.new_page(viewport={"width":1440,"height":1000})
    page.goto("http://127.0.0.1:3879/?ui-test=5", wait_until="domcontentloaded", timeout=30000)
    page.click('[data-page="live"]'); page.wait_for_timeout(1200)
    page.fill('#liveAnchorSearch','抖音电商')
    page.wait_for_timeout(500)
    cards=page.locator('#liveAnchors .anchor26')
    print('cards',cards.count())
    if cards.count():
        print(cards.first.inner_text())
        cards.first.screenshot(path=r"E:\VideoDesk\reports\ui-refresh-live-new-anchor-20261126.png")
    b.close()
