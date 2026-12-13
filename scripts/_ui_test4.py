from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge",headless=True); page=b.new_page(viewport={"width":1440,"height":1000})
    page.goto("http://127.0.0.1:3879/?ui-test=4", wait_until="domcontentloaded", timeout=30000); page.wait_for_timeout(2300)
    page.click('[data-page="live"]'); page.wait_for_timeout(1500)
    page.locator('#liveAnchors .anchor26').first.screenshot(path=r"E:\VideoDesk\reports\ui-refresh-first-anchor-20261126.png")
    print(page.locator('#liveAnchors .anchor26').first.inner_text())
    b.close()
