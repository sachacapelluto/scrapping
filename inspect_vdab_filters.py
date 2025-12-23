import asyncio
from playwright.async_api import async_playwright

async def run():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
        page = await context.new_page()
        
        print("Navigating...")
        await page.goto("https://www.vdab.be/vindeenjob/vacatures", timeout=60000)
        
        await asyncio.sleep(5)
        
        # Check for provinces specifically in the visible text
        text = await page.inner_text("body")
        print("\n--- CONTENT CHECK ---")
        provinces = ["Antwerpen", "Limburg", "Oost-Vlaanderen", "West-Vlaanderen", "Vlaams-Brabant", "Brussel"]
        for prov in provinces:
            if prov in text:
                print(f"FOUND: {prov}")
            else:
                print(f"NOT FOUND: {prov}")

        await browser.close()

if __name__ == "__main__":
    asyncio.run(run())
