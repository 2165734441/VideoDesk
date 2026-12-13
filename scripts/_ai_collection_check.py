import json
from playwright.sync_api import sync_playwright
manifest=json.load(open(r"E:\新建文件夹 (2)\B站合集-AI漫剧教程\合集清单.json",encoding="utf-8"))
ids=[x["job_id"] for x in manifest["items"]]
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge",headless=True)
    page=b.new_page(viewport={"width":1440,"height":900})
    page.goto("http://127.0.0.1:3879/",wait_until="domcontentloaded",timeout=30000)
    page.wait_for_function("typeof goto === 'function' && typeof refreshAnalysisSources === 'function'",timeout=20000)
    page.wait_for_timeout(2500)
    page.evaluate("goto('analysis')")
    page.wait_for_timeout(1000)
    present=page.evaluate("""(ids) => {
      const vals=[...document.querySelectorAll('#analysisSourceJob option')].map(o=>o.value);
      return ids.filter(id=>vals.includes(id));
    }""", ids)
    print("bili ids in AI source:",len(present),"of",len(ids))
    print("missing",[x for x in ids if x not in present])
    b.close()
