from playwright.sync_api import sync_playwright
import time
URL = r"https://www.bilibili.com/video/BV1vryoz2ENo/?p=14&spm_id_from=333.1007.top_right_bar_window_history.content.click"
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True)
    page = b.new_page(viewport={"width": 1440, "height": 1200})
    errors = []
    page.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://127.0.0.1:3879/", wait_until="domcontentloaded", timeout=30000)
    page.wait_for_function("typeof goto === 'function' && !!document.getElementById('downloadBtn')", timeout=20000)
    page.evaluate("goto('download')")
    page.wait_for_selector("#collectionRecord", timeout=10000)
    page.check("#downloadCollectionMode")
    page.fill("#downloadUrls", URL)
    page.click("#downloadCollectionRead")
    page.wait_for_function("document.querySelectorAll('#downloadCollectionList input[data-collection-url]').length > 0", timeout=90000)
    count = page.eval_on_selector_all("#downloadCollectionList input[data-collection-url]", "els => els.length")
    summary = page.text_content("#downloadCollectionSummary")
    first = page.eval_on_selector("#downloadCollectionList .collection-record-row", "el => el.innerText")
    page.screenshot(path=r"E:\VideoDesk\reports\collection-record-ui-20261126.png", full_page=False)
    print("count", count)
    print("summary", summary)
    print("first", first)
    print("errors", errors[:5])
    b.close()
