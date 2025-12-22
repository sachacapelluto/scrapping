import asyncio  # Library for asynchronous programming (allows doing multiple things at once)
import csv  # Library for reading and writing CSV (Comma Separated Values) files
import random  # Library for generating random numbers, used for delays
from playwright.async_api import async_playwright  # Import the main entry point for Playwright, the browser automation tool

# --- CONFIGURATION SETTINGS ---

# Define the name of the output file where results will be saved.
output_file = 'vdab_full_test.csv'

# MAX_JOBS_TO_SCRAPE controls the total number of jobs to fetch before stopping.
# Set to 100000 to effectively scrape all available jobs.
MAX_JOBS_TO_SCRAPE = 100000

# CONCURRENCY controls how many job detail pages we scrape simultaneously.
# Setting this to 5 means we open 5 tabs at once.
CONCURRENCY = 5

# --- HELPER FUNCTIONS ---

# This asynchronous function scrapes the details from a single job page.
# Arguments:
# - context: The browser context (like a private window session).
# - job_info: Dictionary containing the job's Title, URL, etc.
# - semaphore: A traffic controller that limits how many of these run at a time.
async def scrape_detail(context, job_info, semaphore):
    async with semaphore:  # Acquire a "token" from the semaphore.
        # Open a new tab (page) in the browser
        page = await context.new_page()
        try:
            # Sleep for a random time between 0.5 and 1.5 seconds.
            # This makes our bot look more human and reduces load on the server.
            await asyncio.sleep(random.uniform(0.5, 1.5))
            
            # Navigate to the specific job detail URL.
            # Timeout set to 30s to prevent hang-ups.
            await page.goto(job_info['URL'], timeout=30000)
            
            # Wait for content to load
            try:
                # Wait for either the custom VDAB element or main tag
                await page.wait_for_selector("vej-vacature-detail, main", timeout=10000)
                
                # Try to get the full text from the VDAB specific component
                description_elem = page.locator("vej-vacature-detail").first
                if await description_elem.count() > 0:
                    description = await description_elem.inner_text()
                else:
                    # Fallback strategies if specific component is missing
                    description = await page.locator("main").inner_text()

            except Exception as e:
                # Desperation move: grab the entire body text
                description = await page.locator("body").inner_text()

            # Clean and save the description
            job_info['Full Description'] = description.strip()
            print(f"[Done] {job_info['Title']}")
            
        except Exception as e:
            # If an error occurs during scraping, log it and save description as Error
            print(f"[Error] {job_info['URL']}: {e}")
            job_info['Full Description'] = f"Error: {str(e)}"
        finally:
            # ALWAYS close the page to free up resources
            await page.close()
            return job_info

# --- MAIN EXECUTABLE ---

# The main function that orchestrates the scraping process.
async def run():
    async with async_playwright() as p:
        # Launch Chromium. headless=False means valid UI window will open.
        # This is useful for debugging and also helps bypass some anti-bot detection
        # that checks if a graphics stack is present.
        browser = await p.chromium.launch(
            headless=False,  # VISIBLE to see what's happening
            args=[
                "--disable-blink-features=AutomationControlled", # Hides "Chrome is being controlled by test software" bar
                "--disable-dev-shm-usage",
                "--no-sandbox"
            ]
        )
        
        # Create a browser context with a realistic User Agent string.
        # This helps trick the website into thinking we are a real user on a Mac.
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={'width': 1920, 'height': 1080}
        )
        
        # Add extra scripts to further hide the automation.
        # This overwrites the 'navigator.webdriver' property which exists in headless browsers.
        await context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined
            });
        """)
        
        # --- PREPARE CSV ---
        with open(output_file, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=["Title", "Company", "URL", "Full Description"])
            writer.writeheader()

        print(f"Starting VDAB scrape (Advanced Strategy). Target: {MAX_JOBS_TO_SCRAPE} jobs.")
        print("Running with VISIBLE browser for debugging...")
        
        total_saved = 0
        
        # Initialize semaphore for concurrency control
        semaphore = asyncio.Semaphore(CONCURRENCY)
        
        # Create the page for the listing view
        page = await context.new_page()
        
        try:
            print("Navigating to VDAB...")
            await page.goto("https://www.vdab.be/vindeenjob/vacatures", timeout=30000)
            
            # --- COOKIE CONSENT HANDLING ---
            # VDAB often pops up a cookie consent that blocks interaction.
            print("Handling cookies...")
            await asyncio.sleep(3)
            
            # List of possible selectors for the 'Accept All' button
            cookie_selectors = [
                "button:has-text('Alles aanvaarden')",
                "button:has-text('Accepteren')",
                "button[data-testid='uc-accept-all-button']",
                "#usercentrics-root button"
            ]
            
            # Try finding and clicking any of the known cookie buttons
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
            
            # --- TRIGGER DYNAMIC CONTENT (INFINITE SCROLL) ---
            # The site uses lazy loading. We loop and scroll until no new items appear.
            print("Starting infinite scroll to load all jobs...")
            
            last_item_count = 0
            same_count_retries = 0
            
            while True:
                # Scroll to bottom
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await asyncio.sleep(2) # Wait for load
                
                # Check current count of job items (using a fast selector)
                current_items = await page.locator("vej-vacature-result-item, .c-vacature-item").count()
                
                print(f"Scroll... Found {current_items} items so far.")
                
                if current_items == last_item_count:
                    same_count_retries += 1
                    # If count hasn't changed for 3 checks (6 seconds), we likely hit the end
                    if same_count_retries >= 3:
                        print("No new items loaded after multiple scrolls. Reached end of list.")
                        break
                else:
                    # Reset retry counter if we found new items
                    same_count_retries = 0
                    last_item_count = current_items
                
                # Safety break if we simply have too many (e.g. > 10000 which is unlikely for one page load)
                if current_items >= MAX_JOBS_TO_SCRAPE:
                    print(f"Reached target limit of {MAX_JOBS_TO_SCRAPE}. Stopping scroll.")
                    break
            
            # Force click the "Alle jobs" radio button using JavaScript injected into the page.
            # This is often more reliable than using Playwright's click() which can be intercepted.
            print("Attempting to trigger job list by clicking filters...")
            try:
                # Use JavaScript to force click since Playwright click times out or is blocked
                await page.evaluate("""
                    // Try to find and click the "Alle jobs" radio
                    const allJobsRadio = document.querySelector('input[id*="vej_sinds"]');
                    if (allJobsRadio) {
                        allJobsRadio.click();
                        console.log('Clicked Alle jobs radio');
                    }
                    
                    // Also try clicking any search/submit button to force refresh
                    const searchBtn = document.querySelector('button[type="submit"], button.c-search-bar__button');
                    if (searchBtn) {
                        searchBtn.click();
                        console.log('Clicked search button');
                    }
                """)
                
                print("Triggered search via JavaScript. Waiting for results...")
                await asyncio.sleep(10) # Give the site time to make AJAX requests
                
            except Exception as e:
                print(f"JS trigger error (continuing anyway): {e}")
            
            # Save screenshot for debugging purposes (to see if jobs loaded)
            await page.screenshot(path="vdab_after_trigger.png", full_page=True)
            print("Screenshot saved to vdab_after_trigger.png")
            
            # --- FIND JOB CARDS ---
            print("Looking for job items...")
            
            # Try multiple selectors to find job listings (layout might change or test vs prod)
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
            
            # --- FALLBACK EXTRACTION ---
            # If no items found with standard selectors, try parsing all links (last resort)
            if not job_items:
                print("No items found with locators. Trying to extract from page source...")
                
                # Get all links and filtering for those that look like job postings
                all_links = await page.locator("a").all()
                job_items = []
                
                for link in all_links:
                    href = await link.get_attribute("href")
                    if href and "/vindeenjob/vacatures/" in href and "reference" in href:
                        job_items.append(link)
                
                print(f"Found {len(job_items)} job links in page source")
            
            # --- FINAL FALLBACK: MANUAL INTERACTION ---
            if not job_items:
                print("\n❌ Still no jobs found. The page might need manual interaction.")
                print("Check vdab_after_trigger.png to see current state.")
                print("\nPausing for 30 seconds so you can manually interact with the browser...")
                print("Try clicking filters or entering search terms manually.")
                await asyncio.sleep(30)
                
                # Try finding items again after user manual interaction
                job_items = await page.locator("vej-vacature-result-item, a[href*='/vindeenjob/vacatures/']").all()
                print(f"After waiting: Found {len(job_items)} items")
            
            if not job_items:
                print("No jobs could be extracted. Exiting.")
                await browser.close()
                return
            
            # --- EXTRACT DATA FROM LIST ---
            print(f"\nProcessing {len(job_items)} job items...")
            page_jobs = []
            seen_urls = set() # Keep track to avoid duplicates
            
            for item in job_items[:MAX_JOBS_TO_SCRAPE]:
                try:
                    # EXTRACT TITLE
                    title_elem = item.locator("h2, h3, .title").first
                    if await title_elem.count() > 0:
                        title = await title_elem.inner_text()
                    else:
                        title = await item.inner_text()
                    
                    title = title.strip()[:200]
                    
                    # EXTRACT URL
                    href = await item.get_attribute("href")
                    if not href:
                        link = item.locator("a").first
                        if await link.count() > 0:
                            href = await link.get_attribute("href")
                    
                    if not href:
                        continue
                    
                    # Ensure absolute URL
                    if not href.startswith("http"):
                        href = "https://www.vdab.be" + href
                    
                    # Skip duplicates
                    if href in seen_urls:
                        continue
                    
                    seen_urls.add(href)
                    
                    # EXTRACT COMPANY
                    company_elem = item.locator(".company, .bedrijf").first
                    if await company_elem.count() > 0:
                        company = await company_elem.inner_text()
                    else:
                        company = "VDAB"
                    
                    # Add to list
                    page_jobs.append({
                        "Title": title.strip(),
                        "Company": company.strip(),
                        "URL": href,
                        "Full Description": "" # Placeholder for detailed text
                    })
                    
                    print(f"Extracted: {title[:50]}...")
                    
                except Exception as e:
                    print(f"Error parsing job: {e}")
                    continue
            
            # Close the listing page as we have the links now
            await page.close()
            
            if not page_jobs:
                print("No valid jobs extracted.")
                await browser.close()
                return
            
            print(f"\n✓ Successfully extracted {len(page_jobs)} jobs!")
            print("Now scraping full descriptions...")
            
            # --- PARALLEL DETAIL SCRAPING ---
            # Create a list of async tasks for scraping details
            tasks = [scrape_detail(context, job, semaphore) for job in page_jobs]
            # Execute all tasks concurrently (limited by semaphore)
            results = await asyncio.gather(*tasks)
            
            # --- SAVE FINAL RESULTS ---
            with open(output_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=["Title", "Company", "URL", "Full Description"])
                writer.writerows(results)
            
            total_saved = len(results)
            
        except Exception as e:
            print(f"Fatal error: {e}")
            import traceback
            traceback.print_exc()

        # Final Summary
        print(f"\n{'='*60}")
        print(f"✓ Done! Saved {total_saved} jobs to {output_file}")
        print(f"{'='*60}")
        
        # Keep browser open briefly
        print("\nBrowser will stay open for 10 seconds for inspection...")
        await asyncio.sleep(10)
        
        await browser.close()

if __name__ == "__main__":
    asyncio.run(run())
