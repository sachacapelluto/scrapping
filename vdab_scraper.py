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
CONCURRENCY = 15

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
        # We start by initializing the file (overwrite existing)
        with open(output_file, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=["Title", "Company", "URL", "Full Description"])
            writer.writeheader()

        print(f"Starting VDAB scrape (Robust Infinite Scroll). Target: {MAX_JOBS_TO_SCRAPE} jobs.")
        print("Running with VISIBLE browser for debugging...")
        
        total_saved = 0
        seen_urls = set() # Keep track of global unique URLs
        
        # Initialize semaphore for concurrency control
        semaphore = asyncio.Semaphore(CONCURRENCY)
        
        # Create the page for the listing view
        page = await context.new_page()
        
        try:
            print("Navigating to VDAB...")
            await page.goto("https://www.vdab.be/vindeenjob/vacatures", timeout=30000)
            
            # --- COOKIE CONSENT HANDLING ---
            print("Handling cookies...")
            await asyncio.sleep(3)
            
            # List of possible selectors for the 'Accept All' button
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
            
            # --- INITIAL WAIT FOR CONTENT ---
            print("Waiting for job items to appear (up to 60s)...")
            try:
                # Wait for at least one item
                await page.wait_for_selector("vej-vacature-result-item, .c-vacature-item, a[href*='/vindeenjob/vacatures/']", state="attached", timeout=60000)
                print("Initial items found!")
            except:
                print("Initial load timed out. Running JS trigger...")
                try:
                    await page.evaluate("""
                        const allJobsRadio = document.querySelector('input[id*="vej_sinds"]');
                        if (allJobsRadio) allJobsRadio.click();
                        const searchBtn = document.querySelector('button[type="submit"], button.c-search-bar__button');
                        if (searchBtn) searchBtn.click();
                    """)
                    await asyncio.sleep(10)
                    await page.wait_for_selector("vej-vacature-result-item, .c-vacature-item", timeout=30000)
                    print("Items found after trigger!")
                except Exception as e:
                    print(f"Failed to find items even after trigger: {e}")
            
            # --- ROBUST INFINITE SCROLL & SCRAPE LOOP ---
            print("Starting robust scroll loop...")
            no_new_items_count = 0
            
            while total_saved < MAX_JOBS_TO_SCRAPE:
                # 1. Scroll to bottom
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await asyncio.sleep(3) # Wait for load
                
                # 2. Find ALL current visible items
                # We use a broad selector to catch everything
                current_items = await page.locator("vej-vacature-result-item, .c-vacature-item, a[href*='/vindeenjob/vacatures/'][href*='reference']").all()
                
                print(f"Loop: Found {len(current_items)} items in DOM.")
                
                if not current_items:
                    no_new_items_count += 1
                    if no_new_items_count >= 5:
                        print("No items found for 5 consecutive checks. Stopping.")
                        break
                    continue
                
                # 3. Process these items
                new_jobs_batch = []
                items_to_remove = [] # List of JS handles to remove
                
                for item in current_items:
                    try:
                        # Get URL first (fastest check)
                        href = await item.get_attribute("href")
                        if not href:
                            link = item.locator("a").first
                            if await link.count() > 0:
                                href = await link.get_attribute("href")
                        
                        if not href:
                            continue
                            
                        if not href.startswith("http"):
                            href = "https://www.vdab.be" + href
                            
                        # If we already did this one, mark for removal to save memory
                        if href in seen_urls:
                            items_to_remove.append(item)
                            continue
                        
                        seen_urls.add(href)
                        
                        # Extract Title
                        title_elem = item.locator("h2, h3, .title").first
                        if await title_elem.count() > 0:
                            title = await title_elem.inner_text()
                        else:
                            title = "Unknown"
                            
                        # Extract Company
                        company_elem = item.locator(".company, .bedrijf").first
                        if await company_elem.count() > 0:
                            company = await company_elem.inner_text()
                        else:
                            company = "VDAB"
                            
                        new_jobs_batch.append({
                            "Title": title.strip()[:200],
                            "Company": company.strip(),
                            "URL": href,
                            "Full Description": ""
                        })
                        
                        # Mark this item's DOM element for removal to free up browser memory
                        items_to_remove.append(item)
                        
                    except Exception as e:
                        # If stale element, ignore
                        # print(f"Item error: {e}")
                        continue

                # 4. Scrape details for the new batch immediately
                if new_jobs_batch:
                    no_new_items_count = 0 # Reset counter
                    print(f"Scraping details for {len(new_jobs_batch)} new jobs...")
                    
                    # Scrape details concurrently
                    tasks = [scrape_detail(context, job, semaphore) for job in new_jobs_batch]
                    results = await asyncio.gather(*tasks)
                    
                    # SAVE immediately
                    with open(output_file, 'a', newline='', encoding='utf-8') as f:
                        writer = csv.DictWriter(f, fieldnames=["Title", "Company", "URL", "Full Description"])
                        writer.writerows(results)
                    
                    total_saved += len(results)
                    print(f"Saved batch. Total saved: {total_saved}")
                else:
                    no_new_items_count += 1
                    if no_new_items_count >= 3:
                        print("No new unique jobs found. Ending scroll.")
                        break
                
                # 5. MEMORY CLEANUP: Remove processed items from DOM
                # This prevents the browser from crashing with 50k elements
                if items_to_remove:
                    # We remove them using JS evaluate to be safe/fast
                    # Getting the parent or self and removing
                    count_removed = 0
                    for item in items_to_remove:
                        try:
                            # Use evaluate to remove the element
                            await item.evaluate("el => el.remove()")
                            count_removed += 1
                        except:
                            pass
                    # print(f"Cleaned {count_removed} items from DOM.")
            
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
