from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge",headless=True)
    page=b.new_page(viewport={"width":1440,"height":1000})
    errors=[]
    page.on("pageerror",lambda e: errors.append(str(e)))
    page.goto("http://127.0.0.1:3879/",wait_until="domcontentloaded",timeout=30000)
    page.wait_for_function("typeof goto === 'function' && typeof shortJobTitle === 'function'",timeout=20000)
    page.evaluate("goto('library')")
    page.wait_for_timeout(1200)
    titles=page.eval_on_selector_all("#jobs .job-title","els=>els.slice(0,20).map(e=>e.textContent)")
    print("titles",titles[:6])
    page.screenshot(path=r"E:\VideoDesk\reports\collection-library-20261126.png",full_page=False)
    print("errors",errors[:5])
    b.close()
