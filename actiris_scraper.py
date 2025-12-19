import asyncio  # Library for asynchronous programming (allows doing multiple things at once, like waiting for IO)
import csv  # Library for reading and writing CSV (Comma Separated Values) files
import random  # Library to generate random numbers, used here for random sleep times
from playwright.async_api import async_playwright  # Import the main entry point for Playwright, the browser automation tool

# Define the name of the output file where results will be saved.
output_file = 'actiris_full_test.csv'

# Define the template URL for the Actiris job search.
# The `{}` is a placeholder that will be replaced by the page number (1, 2, 3...) using .format()
base_url = "https://www.actiris.brussels/fr/citoyens/offres-d-emploi/?localisation=Tout&page={}&keywordSearchType=Partout&localisations=Bruxelles%20(19%20communes)|provinces|5"

# --- CONFIGURATION SETTINGS ---

# CONCURRENCY controls how many job detail pages we scrape simultaneously.
# Setting this to 5 means we open 5 tabs at once.
# Higher = faster, but higher risk of being blocked or crashing the browser.
CONCURRENCY = 5  

# MAX_JOBS_TO_SCRAPE controls the total number of jobs to fetch before stopping.
# Currently set to 50 for testing. change this to 50000 to scrape approximately all jobs.
MAX_JOBS_TO_SCRAPE = 50 

# --- END CONFIGURATION ---

# This asynchronous function scrapes the details from a single job page.
# Arguments:
# - context: The browser context (like a private window session) to create new pages in.
# - job_info: Dictionary containing the job's Title and URL found in the list.
# - semaphore: A traffic controller that limits how many of these functions run at the same time.
async def scrape_detail(context, job_info, semaphore):
    async with semaphore:  # Acquire a "token" from the semaphore. If 5 are already in use, this waits.
        # Open a new tab (page) in the browser.
        page = await context.new_page()
        try:
            # Sleep for a random time between 0.5 and 1.5 seconds.
            # This makes our bot look more human and reduces load on the server.
            await asyncio.sleep(random.uniform(0.5, 1.5))
            
            # Navigate to the specific job detail URL. 
            # Timeout is strictly set to 30 seconds to prevent hanging forever on a stuck page.
            await page.goto(job_info['URL'], timeout=30000)
            
            description = ""  # Variable to hold the extracted text
            
            # Try to extract the description using the best known selector first.
            try:
                # Wait up to 5 seconds for the 'div.content-zone' element to appear.
                # This is where the job text usually lives on Actiris.
                await page.wait_for_selector("div.content-zone", timeout=5000)
                # content-zone found? Great, extract the text.
                description = await page.locator("div.content-zone").inner_text()
            except:
                # If 'div.content-zone' wasn't found (maybe a different page layout), try fallback strategies.
                try:
                    # Fallback 1: Try to grab the entire <main> tag content.
                    description = await page.locator("main").inner_text()
                except:
                    # Fallback 2: Desperation move - grab the entire <body> text. 
                    # This will include headers/footers but ensures we get *something*.
                    description = await page.locator("body").inner_text()
            
            # Save the cleaned text (strip() removes leading/trailing whitespace) to our dictionary.
            job_info['Full Description'] = description.strip()
            
            # Print a success message to the console.
            print(f"[Done] {job_info['Title']}")
        
        except Exception as e:
            # If ANY error occurs (network fail, crash, etc.), print it and mark description as Error.
            print(f"[Error] {job_info['URL']}: {e}")
            job_info['Full Description'] = "Error"
        
        finally:
            # This block ALWAYS runs, even if there was an error.
            # Crucial: Close the page/tab to free up memory. failing to do this causes "memory leaks".
            await page.close()
            
            # Return the updated dictionary with the description added.
            return job_info

# The main function that orchestrates the entire scraping process.
async def run():
    # Start Playwright. usage: 'async with' handles cleanup automatically when done.
    async with async_playwright() as p:
        # Launch the Chromium browser (Open Source version of Chrome).
        # headless=True means it runs in the background without a visible UI window (faster).
        # Set headless=False if you want to watch it work (good for debugging).
        browser = await p.chromium.launch(headless=True)
        
        # Create a new browser context. This isolates cookies/session storage.
        context = await browser.new_context()
        
        # --- PREPARE CSV FILE ---
        # Open the output file in 'write' mode ('w') to start fresh.
        # newline='' is a technical requirement for the CSV library to handle line breaks correctly.
        with open(output_file, 'w', newline='', encoding='utf-8') as f:
            # Define the column names
            writer = csv.DictWriter(f, fieldnames=["Title", "Company", "URL", "Full Description"])
            # Write the header row (Title, Company, URL...)
            writer.writeheader()

        # Print start message showing configuration
        print(f"Starting scrape. Target: {MAX_JOBS_TO_SCRAPE} jobs. Concurrency: {CONCURRENCY}")

        # Initialize counters
        total_saved = 0  # How many jobs have we successfully saved to CSV so far?
        page_num = 1     # Which result page are we on? (Start at page 1)
        
        # Create the semaphore to control concurrency for the helper function.
        # It allows `CONCURRENCY` (5) tasks to hold it at once.
        semaphore = asyncio.Semaphore(CONCURRENCY)

        # Loop until we have saved enough jobs (or run out of pages).
        while total_saved < MAX_JOBS_TO_SCRAPE:
            # Generate the URL for the current page number (e.g. "...&page=1...", "...&page=2...")
            url = base_url.format(page_num)
            print(f"Scraping Listing Page {page_num}...")
            
            # Open a page to view the list of jobs.
            page = await context.new_page()
            try:
                # Go to the list URL.
                await page.goto(url, timeout=30000)
                
                # Wait for the job cards to load.
                try:
                    # 'article.tile--job' is the specific HTML tag Actiris uses for job cards.
                    # We identified this during the inspection phase.
                    # state="attached" means we verify it exists in the DOM.
                    await page.wait_for_selector("article.tile--job", timeout=10000, state="attached")
                except:
                    # If selector times out, it likely means the page is empty -> we reached the end.
                    print(f"No more jobs found on page {page_num}. Stopping.")
                    await page.close()
                    break

                # Get all elements matching the job card selector.
                job_cards = await page.locator("article.tile--job").all()
                
                # Double check if we actually found anything.
                if not job_cards:
                    print(f"No cards on page {page_num}. Stopping.")
                    await page.close()
                    break
                
                print(f"Found {len(job_cards)} cards on page {page_num}.")
                
                # List to hold the job info found on *this specific page*.
                page_jobs = []
                
                # Iterate through each card found on the page.
                for card in job_cards:
                    # Safety Check: If we already have enough jobs queued up to reach our limit, stop.
                    if total_saved + len(page_jobs) >= MAX_JOBS_TO_SCRAPE:
                        break

                    # --- EXTRACTION BLOCK ---
                    
                    # Extract Title
                    try:
                        # Find the first h3 with class 'title' inside the card.
                        title = await card.locator("h3.title").first.inner_text()
                        title = title.strip()
                    except:
                        title = "Unknown"
                        
                    # Extract URL
                    try:
                        # Find the first anchor (<a>) tag that has 'detail-offre-d-emploi' in the link.
                        url_element = card.locator("a[href*='detail-offre-d-emploi']").first
                        job_url = await url_element.get_attribute("href")
                        
                        # Use absolute URL: if link starts with '/', prepend domain.
                        if job_url and not job_url.startswith("http"):
                            job_url = "https://www.actiris.brussels" + job_url
                    except:
                        job_url = None
                    
                    # If no URL found, skip this card (useless).
                    if not job_url: 
                        continue
                        
                    # Extract Company/Reference info
                    # Note: Actiris often doesn't show Company names publicly on the list, finding Reference instead.
                    company = "Actiris Ref"
                    try:
                        # '.under-title' usually contains location or reference ID.
                        meta_text = await card.locator(".under-title").inner_text()
                        company = f"Ref: {meta_text.strip()}"
                    except:
                        pass
                        
                    # Add this basic info to our list. 'Full Description' is empty for now.
                    page_jobs.append({
                        "Title": title,
                        "Company": company,
                        "URL": job_url,
                        "Full Description": "" # Placeholder
                    })
                
                # Close the listing page now that we extracted all links.
                await page.close()
                
                # If no valid jobs were extracted from this page, break loop.
                if not page_jobs:
                    break

                # --- PARALLEL PROCESSING BLOCK ---
                
                print(f"Scraping details for {len(page_jobs)} jobs from page {page_num}...")
                
                # Create a list of 'tasks'. Each task is a call to scrape_detail().
                # We do NOT await them yet. We just prepare them.
                tasks = [scrape_detail(context, job, semaphore) for job in page_jobs]
                
                # asyncio.gather runs ALL tasks in the list simultaneously (up to concurrency limit).
                # It waits for ALL of them to finish and returns their results as a list.
                results = await asyncio.gather(*tasks)
                
                # --- INCREMENTAL SAVING ---
                # Open the CSV in 'append' mode ('a') to add these new results at the end.
                with open(output_file, 'a', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=["Title", "Company", "URL", "Full Description"])
                    writer.writerows(results)
                
                # Update our global counter
                total_saved += len(results)
                
                # Move to the next page of results
                page_num += 1
                
            except Exception as e:
                # Catch page-level errors (e.g. internet down)
                print(f"Page Error: {e}")
                await page.close()
                break
        
        # Cleanup and finish
        print(f"Done. Saved {total_saved} jobs to {output_file}.")
        await browser.close()

# Python boiler plate to run the async 'run' function when script is executed.
if __name__ == "__main__":
    asyncio.run(run())
