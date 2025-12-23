import asyncio  # Library for asynchronous programming
import csv  # Library for reading and writing CSV files
import random  # Library for random delays
from playwright.async_api import async_playwright  # Browser automation tool

# --- CONFIGURATION SETTINGS ---

# Define the name of the output file.
output_file = 'leforem_full_test.csv'

# MAX_JOBS_TO_SCRAPE controls the total number of jobs to fetch.
# Set to 100000 to effectively scrape all available jobs.
MAX_JOBS_TO_SCRAPE = 100000

# CONCURRENCY controls how many job detail pages we scrape simultaneously.
# Recommended: 5-15. Going higher (e.g. 20+) risks getting blocked (429 errors).
CONCURRENCY = 15

# Base URL for the job search results
BASE_URL = "https://www.leforem.be/recherche-offres/resultat-recherche-offre"

# --- HELPER FUNCTIONS ---

# This asynchronous function scrapes the details from a single job page.
async def scrape_detail(context, job_info, semaphore):
    async with semaphore:  # Acquire a token to control concurrency
        page = await context.new_page()
        try:
            # Random delay to mimic human behavior
            await asyncio.sleep(random.uniform(0.5, 1.5))
            
            # Navigate to the job detail page
            await page.goto(job_info['URL'], timeout=30000)
            
            # Wait for the main detail container to load
            try:
                # The description is usually in a card with class .offre-detail-card
                await page.wait_for_selector(".offre-detail-card, h1", timeout=10000)
                
                # Extract the full description text
                # We try the main card first, if not, fallback to body
                description_elem = page.locator(".offre-detail-card").first
                if await description_elem.count() > 0:
                    description = await description_elem.inner_text()
                else:
                    description = await page.locator("body").inner_text()
                
            except Exception as e:
                # Fallback: grab everything visible
                description = await page.locator("body").inner_text()
            
            job_info['Full Description'] = description.strip()
            print(f"[Done] {job_info['Title']}")
            
        except Exception as e:
            print(f"[Error] {job_info['URL']}: {e}")
            job_info['Full Description'] = f"Error: {str(e)}"
            
        finally:
            await page.close()
            return job_info

# --- MAIN EXECUTABLE ---

async def run():
    async with async_playwright() as p:
        # Launch browser (Headless=True is faster, False is good for debugging)
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context()
        
        # --- PREPARE CSV FILE ---
        with open(output_file, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=["Title", "Company", "URL", "Full Description"])
            writer.writeheader()

        print(f"Starting Le Forem scrape. Target: {MAX_JOBS_TO_SCRAPE} jobs.")
        
        # Initialize scraping variables
        total_saved = 0
        page_num = 1
        semaphore = asyncio.Semaphore(CONCURRENCY)
        
        # Open the main listing page
        page = await context.new_page()
        
        try:
            print(f"Navigating to {BASE_URL}...")
            await page.goto(BASE_URL, timeout=30000)
            
            # --- COOKIE CONSENT ---
            # Wait for the popup and click "Accept All"
            try:
                # Wait a bit for the popup to appear
                await asyncio.sleep(2)
                # Selector for "J'autorise tous les cookies" or similar
                cookie_btn = page.locator("button#onetrust-accept-btn-handler, button:has-text('Tous accepter'), button:has-text('J\\'autorise')").first
                if await cookie_btn.count() > 0:
                    await cookie_btn.click()
                    print("Cookie consent accepted.")
                    await asyncio.sleep(1)
            except Exception as e:
                print(f"Cookie warning (ignorable): {e}")

            # --- PAGINATION LOOP ---
            while total_saved < MAX_JOBS_TO_SCRAPE:
                print(f"Scraping Listing Page {page_num}...")
                
                # Wait for job cards to load
                try:
                    # '.formated-card-content' wraps the job card link
                    await page.wait_for_selector(".formated-card-content, .card-result-search", timeout=10000)
                except:
                    print(f"No job cards found on page {page_num}. Stopping.")
                    break
                
                # Find all job cards
                job_cards = await page.locator(".formated-card-content").all()
                
                if not job_cards:
                    print(f"No cards found on page {page_num}. Stopping.")
                    break
                
                print(f"Found {len(job_cards)} cards on page {page_num}.")
                
                page_jobs = []
                
                # --- EXTRACT LINKS FROM LIST ---
                for card in job_cards:
                    if total_saved + len(page_jobs) >= MAX_JOBS_TO_SCRAPE:
                        break
                        
                    try:
                        # Extract Title
                        # Usually in an h3 tag inside the card
                        title_elem = card.locator("h3").first
                        if await title_elem.count() > 0:
                            title = await title_elem.inner_text()
                        else:
                            title = "Unknown Title"
                        
                        # Extract URL
                        # The card itself is often an anchor, or contains one
                        href = await card.get_attribute("href")
                        if not href:
                            link = card.locator("a").first
                            if await link.count() > 0:
                                href = await link.get_attribute("href")
                        
                        if not href:
                            continue
                            
                        # Ensure absolute URL
                        if not href.startswith("http"):
                            href = "https://www.leforem.be" + href
                            
                        # Extract Company (often just "Nom d'entreprise" text or hidden)
                        # We try to find a paragraph that might contain it
                        company = "Le Forem" # Default
                        
                        page_jobs.append({
                            "Title": title.strip(),
                            "Company": company,
                            "URL": href,
                            "Full Description": ""
                        })
                        
                    except Exception as e:
                        print(f"Error extracting card info: {e}")
                        continue
                
                # --- PROCESS DETAILS ---
                if page_jobs:
                    print(f"Scraping details for {len(page_jobs)} jobs...")
                    tasks = [scrape_detail(context, job, semaphore) for job in page_jobs]
                    results = await asyncio.gather(*tasks)
                    
                    # Save results
                    with open(output_file, 'a', newline='', encoding='utf-8') as f:
                        writer = csv.DictWriter(f, fieldnames=["Title", "Company", "URL", "Full Description"])
                        writer.writerows(results)
                    
                    total_saved += len(results)
                    print(f"Saved {len(results)} jobs. Total: {total_saved}")
                
                # --- GO TO NEXT PAGE ---
                if total_saved >= MAX_JOBS_TO_SCRAPE:
                    break
                    
                try:
                    # Find the "Next Page" button
                    # Selector .refNextPage or standard bootstrap .page-link.next-page
                    next_btn = page.locator(".refNextPage, li.next-page a").first
                    
                    # Check if it exists and is not disabled
                    if await next_btn.count() > 0 and await next_btn.is_enabled():
                        print("Clicking Next Page...")
                        await next_btn.click()
                        page_num += 1
                        # Wait for the next page to load (look for spinner to disappear or list to refresh)
                        await asyncio.sleep(2) 
                    else:
                        print("Next page button not found or disabled. End of list.")
                        break
                except Exception as e:
                    print(f"Pagination error: {e}")
                    break
                
        except Exception as e:
            print(f"Fatal Error: {e}")
        finally:
            await page.close()
            await browser.close()
            print("Done.")

if __name__ == "__main__":
    asyncio.run(run())
