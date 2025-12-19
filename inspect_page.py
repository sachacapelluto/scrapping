import asyncio
from playwright.async_api import async_playwright

url = "https://www.actiris.brussels/fr/citoyens/offres-d-emploi/?localisation=Tout&page=1&keywordSearchType=Partout&localisations=Bruxelles%20(19%20communes)|provinces|5"

async def run():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        print(f"Navigating to {url}...")
        await page.goto(url)
        
        # Wait for something that looks like the list to load
        try:
            # We wait a bit to ensure potential JS rendering is done
            await page.wait_for_timeout(5000)
            
            # Dump the body content to a file
            content = await page.content()
            with open("page_dump.html", "w", encoding="utf-8") as f:
                f.write(content)
            print("Page content saved to page_dump.html")
            
        except Exception as e:
            print(f"Error: {e}")
        
        await browser.close()

if __name__ == "__main__":
    asyncio.run(run())
