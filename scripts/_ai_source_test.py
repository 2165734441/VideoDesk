from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge",headless=True)
    page=b.new_page(viewport={"width":1440,"height":1000})
    errors=[]
    page.on("pageerror",lambda e: errors.append(str(e)))
    page.goto("http://127.0.0.1:3879/",wait_until="domcontentloaded",timeout=30000)
    page.wait_for_function("typeof goto === 'function' && typeof refreshAnalysisSources === 'function'",timeout=20000)
    page.evaluate("goto('analysis')")
    page.wait_for_timeout(1200)
    options=page.eval_on_selector_all("#analysisSourceJob option","els=>els.map(e=>e.textContent)")
    print("count",len(options)-1)
    print("first",options[:4])
    print("errors",errors[:5])
    b.close()
