(() => {
  if (window.__scoutScrapeLoaded) return;
  window.__scoutScrapeLoaded = true;

  const textOf = (node) => (node && (node.innerText || node.textContent) || "").trim();

  function findOne(selector) {
    if (!selector || typeof selector !== "string") {
      throw new Error("CSS selector wajib diisi.");
    }
    let element;
    try {
      element = document.querySelector(selector);
    } catch (error) {
      throw new Error("CSS selector ora valid: " + error.message);
    }
    if (!element) throw new Error("Elemen ora ditemokake: " + selector);
    return element;
  }

  function run(action) {
    const selector = action.selector || "";
    switch (action.type) {
      case "click": {
        const element = findOne(selector);
        if (element.matches(":disabled")) throw new Error("Elemen lagi disabled.");
        element.scrollIntoView({ behavior: "instant", block: "center" });
        element.click();
        return { clicked: selector, tag: element.tagName };
      }
      case "fill": {
        const element = findOne(selector);
        const type = (element.getAttribute("type") || "").toLowerCase();
        if (type === "password" || type === "hidden") {
          throw new Error("Kolom password/hidden ora diisi dening ScoutScrape.");
        }
        if (!(element instanceof HTMLInputElement ||
              element instanceof HTMLTextAreaElement ||
              element instanceof HTMLSelectElement ||
              element.isContentEditable)) {
          throw new Error("Elemen iki dudu kolom input sing didhukung.");
        }
        element.scrollIntoView({ behavior: "instant", block: "center" });
        const value = String(action.value == null ? "" : action.value);
        if (element instanceof HTMLSelectElement) {
          element.value = value;
        } else if (element.isContentEditable) {
          element.textContent = value;
        } else {
          const proto = element instanceof HTMLTextAreaElement
            ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
          const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
          setter.call(element, value);
        }
        element.dispatchEvent(new Event("input", { bubbles: true }));
        element.dispatchEvent(new Event("change", { bubbles: true }));
        return { filled: selector, length: value.length };
      }
      case "select": {
        const element = findOne(selector);
        if (!(element instanceof HTMLSelectElement)) throw new Error("Selector kudu nuding elemen select.");
        element.value = String(action.value == null ? "" : action.value);
        element.dispatchEvent(new Event("change", { bubbles: true }));
        return { selected: element.value };
      }
      case "extract_text": {
        const element = selector ? findOne(selector) : document.body;
        return { selector: selector || "body", text: textOf(element).slice(0, 12000) };
      }
      case "extract_links": {
        const root = selector ? findOne(selector) : document;
        return Array.from(root.querySelectorAll("a[href]")).slice(0, 300).map((link) => ({
          text: textOf(link).slice(0, 300),
          href: link.href
        }));
      }
      case "extract_table": {
        const tables = selector ? [findOne(selector)] : Array.from(document.querySelectorAll("table")).slice(0, 20);
        return tables.map((table) => Array.from(table.querySelectorAll("tr")).slice(0, 150).map((row) =>
          Array.from(row.querySelectorAll("th,td")).slice(0, 30).map((cell) => textOf(cell).slice(0, 500))
        ));
      }
      case "scroll": {
        const amount = Math.min(2000, Math.max(100, Number(action.amount) || 600));
        const direction = action.direction === "up" ? -1 : 1;
        window.scrollBy({ top: amount * direction, behavior: "smooth" });
        return { scrolled: amount * direction };
      }
      default:
        throw new Error("Tipe aksi ora dikenal: " + action.type);
    }
  }

  chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (message && message.type === "SCOUT_PING") {
      sendResponse({ ok: true });
      return false;
    }
    if (message && message.type === "SCOUT_ACTION") {
      try {
        sendResponse({ ok: true, data: run(message.action || {}) });
      } catch (error) {
        sendResponse({ ok: false, error: error.message || String(error) });
      }
      return false;
    }
    return false;
  });
})();