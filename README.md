# ScoutScrape Cloud Desktop

ScoutScrape is now a browser-based cloud desktop workspace. A GitHub Actions runner starts a real Google Chrome window inside an XFCE virtual desktop, mirrors it through noVNC, and exposes a same-session Playwright controller.

## What it does

- Real Chrome desktop with tabs, address bar, mouse, keyboard and extension support.
- Remote desktop mirror through noVNC, including touch input on supported mobile browsers.
- Manual Chrome extension installation. The ScoutScrape unpacked extension is copied to the remote desktop.
- Same-session automation using Chrome DevTools Protocol and Playwright.
- Click, fill ordinary form fields, navigate, select, extract page text, links and tables, scroll, and take page screenshots.
- Saved automation sequences, task history and screenshots live in the remote profile data folder.
- Chrome profile, cookies, installed extensions and settings are encrypted before they are uploaded as a GitHub Actions artifact. A later session restores the latest successful profile automatically.

## One-time setup

Open the repository Settings → Secrets and variables → Actions → New repository secret and add:

| Secret | Requirement |
| --- | --- |
| CLOUD_DESKTOP_PASSWORD | At least 16 characters. Do not use colon or newline characters. This protects the public temporary desktop URL with HTTP Basic Authentication. |
| PROFILE_ENCRYPTION_KEY | At least 20 characters. Use a different, long random passphrase. It encrypts the saved Chrome profile. |

Do not put either value in source files, workflow inputs, issues, screenshots, or chat messages. If the encryption key is lost, old encrypted profiles cannot be restored.

## Start a session

1. Open the repository Actions tab.
2. Select ScoutScrape Cloud Desktop.
3. Click Run workflow.
4. Choose a session length (up to 300 minutes) and run it.
5. Open the session URL in the workflow run summary.
6. Sign in with username scout and the password stored in CLOUD_DESKTOP_PASSWORD.

The Cloudflare Quick Tunnel address changes between sessions and only works while its GitHub Actions job is running. The runner is temporary; it is not a permanent VPS.

## Install extensions manually

Inside the mirrored Chrome desktop:

1. Open chrome://extensions.
2. Enable Developer mode.
3. Click Load unpacked.
4. Select /home/runner/Desktop/ScoutScrape-Extension.
5. Pin ScoutScrape from Chrome's Extensions menu.

Other extensions can be installed through Chrome's normal extension UI when the website and extension permit it.

## Automation

The dashboard controls the same Chrome session visible in the mirror. It does not launch a second hidden browser.

Example sequence:

    [
      { "type": "navigate", "url": "https://example.com" },
      { "type": "wait", "seconds": 2 },
      { "type": "extract_text", "selector": "body" },
      { "type": "extract_links" },
      { "type": "screenshot", "full_page": true }
    ]

Supported actions:

- navigate, new_tab, back, forward, reload
- click, fill, select
- extract_text, extract_links, extract_table
- scroll, wait, screenshot

Sequences are limited to 50 actions. Password and hidden fields are intentionally blocked by the automation API. The activity history does not store typed field values or extracted page contents. Saved task definitions are stored in the profile and encrypted when the profile artifact is created.

## Save and restore

Use Stop session in the dashboard to request a clean shutdown. The workflow closes Chrome, encrypts its profile with AES-GCM using a key derived from PROFILE_ENCRYPTION_KEY, and uploads ScoutScrape-Encrypted-Profile.

When a later session starts, it tries to restore the latest successful Cloud Desktop run. You can also supply a previous run ID through the workflow's optional restore_run_id input. Profile artifacts are retained for 30 days by default.

Wait for the workflow to finish and for the encrypted profile artifact to upload before starting another session. Force-cancelling a runner can interrupt profile saving.

## Security and limits

- The public tunnel is protected by HTTP Basic Authentication. Keep the password private.
- VNC, the Chrome DevTools endpoint and the automation API bind to loopback; they are not exposed as separate public ports.
- The encrypted profile contains browser session data such as cookies and extension storage. Treat the encryption passphrase as important.
- Use this only on websites you own or are authorized to inspect. Respect site terms, privacy and rate limits. Do not use automation to bypass access controls, CAPTCHAs or anti-bot protections.
- Avoid signing into highly sensitive accounts on a temporary runner. Do not store payment, identity, or private health information in this cloud profile.
- GitHub-hosted jobs are temporary and have a six-hour execution ceiling. This workflow caps the desktop session at five hours to leave time for shutdown and profile encryption.

## Project layout

- index.html — responsive Cloud Desktop dashboard, mirror and automation UI.
- scripts/agent.py — authenticated-by-proxy same-session Playwright controller.
- scripts/profile_store.py — encrypted browser profile snapshot and restore.
- scripts/start-cloud-desktop.sh — XFCE, Chrome, noVNC, websockify, nginx and temporary tunnel startup.
- .github/workflows/cloud-desktop.yml — manually triggered cloud session workflow.
- browser-scraper/ — unpacked Chrome extension source.
