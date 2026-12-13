from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge",headless=True)
    page=b.new_page(viewport={"width":1440,"height":900})
    errs=[]
    page.on("pageerror",lambda e: errs.append(str(e)))
    page.goto("http://127.0.0.1:3879/",wait_until="domcontentloaded",timeout=30000)
    page.wait_for_function("typeof goto === 'function'",timeout=20000)
    page.wait_for_timeout(2500)
    page.evaluate("goto('analysis')")
    page.wait_for_timeout(1000)
    data=page.evaluate("""() => {
      const cand=jobs.filter(j=>(j.files||[]).some(f=>isVideo(f.name)));
      const sample=jobs.find(j=>j.id==='4312e740ee2c');
      return {jobs:jobs.length, candidates:cand.length, files:sample?sample.files:null, sampleStatus:sample?sample.status:null, select:document.getElementById('analysisSourceJob').options.length, errs:[]};
    }""")
    print(data)
    print("errs",errs[:10])
    b.close()
