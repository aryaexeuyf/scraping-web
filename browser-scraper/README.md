# ScoutScrape

ScoutScrape is a small browser automation and scraping toolkit. It includes a Chrome/Edge Manifest V3 extension for the active tab and an optional Playwright command-line runner.

## Chrome / Edge extension

1. Download or clone this repository.
2. Open chrome://extensions in Chrome, or edge://extensions in Edge.
3. Enable Developer mode.
4. Choose Load unpacked.
5. Select the browser-scraper folder.
6. Open a page you own or are authorized to test, then click the ScoutScrape extension icon.

The extension can click a CSS-selected element, fill ordinary input fields, extract visible text, collect links, read HTML tables, scroll, and save a screenshot of the visible tab. It can also run a JSON sequence of up to 50 actions and export the collected results as JSON.

## Quick action selectors

Use ordinary CSS selectors. Examples:
- input[name="q"]
- button[type="submit"]
- main article
- table.results

The extension deliberately refuses to fill password and hidden fields. It cannot run on browser-internal pages such as chrome:// pages.

## JSON sequence example

Paste an array into the Automation sequence box:

[
  { "type": "fill", "selector": "input[name='q']", "value": "sample" },
  { "type": "click", "selector": "button[type='submit']" },
  { "type": "wait", "seconds": 2 },
  { "type": "extract_text", "selector": "main" },
  { "type": "screenshot" }
]

Supported types: click, fill, select, wait, screenshot, extract_text, extract_links, extract_table, and scroll.

## Playwright CLI

Install Python 3.10 or newer, then run:

    cd browser-scraper
    python -m pip install -r requirements.txt
    python -m playwright install chromium
    python runner.py example.json

Add --headed to show the browser window. Output files are saved in scout-output by default. You can choose another directory with --output.

A task config contains a starting URL, an allowed_domains list, and an actions array. The runner stops if the page navigates outside the listed domains. It supports up to 100 actions.

## Build ZIP

Every push that changes browser-scraper or the build workflow triggers the GitHub Actions workflow. The workflow creates a ZIP containing the unpacked extension source and publishes it as a downloadable Actions artifact.

## Responsible use

Use ScoutScrape only on pages you own or are authorized to inspect. Respect site terms, robots policies where applicable, rate limits, and privacy. Do not use it to bypass logins, paywalls, CAPTCHAs, access controls, or anti-bot protections, or to collect passwords, private data, or information without permission. This project does not include stealth, proxy rotation, or CAPTCHA bypass features. Actions that click buttons can submit forms, so inspect your sequence before running it.