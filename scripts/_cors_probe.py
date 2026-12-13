from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge",headless=True); page=b.new_page()
    page.goto("http://127.0.0.1:3879/?cors=1", wait_until="domcontentloaded", timeout=30000)
    result=page.evaluate("""async () => {
      try {
        const r = await fetch('https://api.bilibili.com/x/player/pagelist?bvid=BV1vryoz2ENo', {headers:{'Referer':'https://www.bilibili.com/'}});
        const t = await r.text();
        return {ok:r.ok, status:r.status, text:t.slice(0,200)};
      } catch(e) { return {error:String(e)}; }
    }""")
    print(result)
    b.close()
