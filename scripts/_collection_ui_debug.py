from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge",headless=True)
    page=b.new_page(viewport={"width":1440,"height":1000})
    errors=[]
    page.on("console",lambda m: errors.append(f"{m.type}: {m.text}") if m.type in ("error","warning") else None)
    page.on("pageerror",lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://127.0.0.1:3879/",wait_until="domcontentloaded",timeout=30000)
    page.wait_for_timeout(3000)
    print("collectionRecord", page.eval_on_selector_all("#collectionRecord","x=>x.length"))
    print("downloadBtn", page.eval_on_selector_all("#downloadBtn","x=>x.length"))
    print("page-download hidden", page.get_attribute("#page-download","hidden"))
    print("errors", errors[:10])
    print("script", page.eval_on_selector_all("script[src*=collection]","x=>x.map(y=>y.src)"))
    b.close()
