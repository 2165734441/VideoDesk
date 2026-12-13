from playwright.sync_api import sync_playwright
import time
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge",headless=True); page=b.new_page(viewport={"width":1440,"height":1000})
    t0=time.time(); page.goto("http://127.0.0.1:3879/?perf=1", wait_until="domcontentloaded", timeout=30000)
    page.wait_for_function("document.body.classList.contains('ui-ready')", timeout=30000)
    print("ready_ms", round((time.time()-t0)*1000))
    page.click('[data-page="library"]'); t1=time.time()
    page.wait_for_selector('#jobs .job', timeout=30000)
    print("library_first_job_ms", round((time.time()-t1)*1000), "job_count", page.locator('#jobs .job').count())
    print("total_jobs_text", page.locator('#totalJobs').inner_text())
    print("job_count_nav", page.locator('#jobCount').inner_text())
    b.close()
