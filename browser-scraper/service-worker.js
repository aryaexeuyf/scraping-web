// Intentionally minimal MV3 service worker.
// Browser actions run from the popup after the user opens the extension.
chrome.runtime.onInstalled.addListener(() => {
  console.info("ScoutScrape installed.");
});