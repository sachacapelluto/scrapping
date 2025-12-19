import asyncio
import csv
import random
from playwright.async_api import async_playwright

output_file = 'vdab_full_test.csv'
MAX_JOBS_TO_SCRAPE = 50
CONCURRENCY = 5

async def scrape_detail(context, job_info, semaphore):
    async with semaphore:
        page = await context.new_page()
        try:
            await asyncio.sleep(random.uniform(0.5, 1.5))
            await page.goto(job_info['URL'], timeout=30000)
            
            # Wait for content
            try:
                await page.wait_for_selector("vej-vacature-detail, main", timeout=10000)
                
                # Try to get the full text
                description_elem = page.locator("vej-vacature-detail").first
                if await description_elem.count() > 0:
                    description = await description_elem.inner_text()
                else:
                    description = await page.locator("main").inner_text()

            except Exception as e:
                description = await page.locator("body").inner_text()

            job_info['Full Description'] = description.strip()
            print(f"[Done] {job_info['Title']}")
            
        except Exception as e:
            print(f"[Error] {job_info['URL']}: {e}")
            job_info['Full Description'] = f"Error: {str(e)}"
        finally:
            await page.close()
            return job_info

async def run():
    async with async_playwright() as p:
        # Try with visible browser first to debug
        browser = await p.chromium.launch(
            headless=False,  # VISIBLE to see what's happening
            args=[
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--no-sandbox"
            ]
        )
        
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={'width': 1920, 'height': 1080}
        )
        
        # Add extra scripts to avoid detection
        await context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined
            });
        """)
        
        with open(output_file, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=["Title", "Company", "URL", "Full Description"])
            writer.writeheader()

        print(f"Starting VDAB scrape (Advanced Strategy). Target: {MAX_JOBS_TO_SCRAPE} jobs.")
        print("Running with VISIBLE browser for debugging...")
        
        total_saved = 0
        semaphore = asyncio.Semaphore(CONCURRENCY)
        
        page = await context.new_page()
        
        try:
            print("Navigating to VDAB...")
            await page.goto("https://www.vdab.be/vindeenjob/vacatures", timeout=30000)
            
            # Handle cookies - be more aggressive
            print("Handling cookies...")
            await asyncio.sleep(3)
            
            # Try multiple cookie selectors
            cookie_selectors = [
                "button:has-text('Alles aanvaarden')",
                "button:has-text('Accepteren')",
                "button[data-testid='uc-accept-all-button']",
                "#usercentrics-root button"
            ]
            
            for selector in cookie_selectors:
                try:
                    btn = page.locator(selector).first
                    if await btn.count() > 0:
                        await btn.click()
                        print(f"Clicked cookie button: {selector}")
                        await asyncio.sleep(2)
                        break
                except: 
                    continue
            
            # Scroll down to load dynamic content
            print("Scrolling to trigger content loading...")
            for i in range(3):
                await page.evaluate("window.scrollBy(0, 500)")
                await asyncio.sleep(1)
            
            # Force click the "Alle jobs" radio button using JavaScript
            print("Attempting to trigger job list by clicking filters...")
            try:
                # Use JavaScript to force click since Playwright click times out
                await page.evaluate("""
                    // Try to find and click the "Alle jobs" radio
                    const allJobsRadio = document.querySelector('input[id*="vej_sinds"]');
                    if (allJobsRadio) {
                        allJobsRadio.click();
                        console.log('Clicked Alle jobs radio');
                    }
                    
                    // Also try clicking any search/submit button
                    const searchBtn = document.querySelector('button[type="submit"], button.c-search-bar__button');
                    if (searchBtn) {
                        searchBtn.click();
                        console.log('Clicked search button');
                    }
                """)
                
                print("Triggered search via JavaScript. Waiting for results...")
                await asyncio.sleep(10)
                
            except Exception as e:
                print(f"JS trigger error (continuing anyway): {e}")
            
            # Take screenshot for debugging
            await page.screenshot(path="vdab_after_trigger.png", full_page=True)
            print("Screenshot saved to vdab_after_trigger.png")
            
            # Wait for and locate job items
            print("Looking for job items...")
            
            # Try multiple selectors
            job_items = []
            selectors_to_try = [
                "vej-vacature-result-item",
                ".c-vacature-item",
                "a[href*='/vindeenjob/vacatures/'][href*='reference']",
                "[data-reference]"
            ]
            
            for selector in selectors_to_try:
                job_items = await page.locator(selector).all()
                if job_items:
                    print(f"Found {len(job_items)} items with selector: {selector}")
                    break
                await asyncio.sleep(1)
            
            # If still no items, try scraping from the HTML directly
            if not job_items:
                print("No items found with locators. Trying to extract from page source...")
                
                # Get all links and filter for job URLs
                all_links = await page.locator("a").all()
                job_items = []
                
                for link in all_links:
                    href = await link.get_attribute("href")
                    if href and "/vindeenjob/vacatures/" in href and "reference" in href:
                        job_items.append(link)
                
                print(f"Found {len(job_items)} job links in page source")
            
            if not job_items:
                print("\n❌ Still no jobs found. The page might need manual interaction.")
                print("Check vdab_after_trigger.png to see current state.")
                print("\nPausing for 30 seconds so you can manually interact with the browser...")
                print("Try clicking filters or entering search terms manually.")
                await asyncio.sleep(30)
                
                # Try again after manual interaction
                job_items = await page.locator("vej-vacature-result-item, a[href*='/vindeenjob/vacatures/']").all()
                print(f"After waiting: Found {len(job_items)} items")
            
            if not job_items:
                print("No jobs could be extracted. Exiting.")
                await browser.close()
                return
            
            # Extract job data
            print(f"\nProcessing {len(job_items)} job items...")
            page_jobs = []
            seen_urls = set()
            
            for item in job_items[:MAX_JOBS_TO_SCRAPE]:
                try:
                    # Get title
                    title_elem = item.locator("h2, h3, .title").first
                    if await title_elem.count() > 0:
                        title = await title_elem.inner_text()
                    else:
                        title = await item.inner_text()
                    
                    title = title.strip()[:200]
                    
                    # Get URL
                    href = await item.get_attribute("href")
                    if not href:
                        link = item.locator("a").first
                        if await link.count() > 0:
                            href = await link.get_attribute("href")
                    
                    if not href:
                        continue
                    
                    if not href.startswith("http"):
                        href = "https://www.vdab.be" + href
                    
                    if href in seen_urls:
                        continue
                    
                    seen_urls.add(href)
                    
                    # Get company name if available
                    company_elem = item.locator(".company, .bedrijf").first
                    if await company_elem.count() > 0:
                        company = await company_elem.inner_text()
                    else:
                        company = "VDAB"
                    
                    page_jobs.append({
                        "Title": title.strip(),
                        "Company": company.strip(),
                        "URL": href,
                        "Full Description": ""
                    })
                    
                    print(f"Extracted: {title[:50]}...")
                    
                except Exception as e:
                    print(f"Error parsing job: {e}")
                    continue
            
            await page.close()
            
            if not page_jobs:
                print("No valid jobs extracted.")
                await browser.close()
                return
            
            print(f"\n✓ Successfully extracted {len(page_jobs)} jobs!")
            print("Now scraping full descriptions...")
            
            # Scrape details
            tasks = [scrape_detail(context, job, semaphore) for job in page_jobs]
            results = await asyncio.gather(*tasks)
            
            with open(output_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=["Title", "Company", "URL", "Full Description"])
                writer.writerows(results)
            
            total_saved = len(results)
            
        except Exception as e:
            print(f"Fatal error: {e}")
            import traceback
            traceback.print_exc()

        print(f"\n{'='*60}")
        print(f"✓ Done! Saved {total_saved} jobs to {output_file}")
        print(f"{'='*60}")
        
        print("\nBrowser will stay open for 10 seconds for inspection...")
        await asyncio.sleep(10)
        
        await browser.close()

if __name__ == "__main__":
    asyncio.run(run())
