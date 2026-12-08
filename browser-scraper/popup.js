const $ = (id) => document.getElementById(id);

let activeTab = null;
let resultLog = [];

function setStatus(message, isError = false) {
  $("status").textContent = message;
  $("status").classList.toggle("error", isError);
}

function showResult(value) {
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  $("output").textContent = text.length > 14000 ? text.slice(0, 14000) + "\n... output dipotong ..." : text;
  $("downloadJson").disabled = resultLog.length === 0;
}

async function loadActiveTab() {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  activeTab = tabs[0] || null;
  $("pageTitle").textContent = activeTab ? (activeTab.title || "Untitled page") : "Tab tidak ditemukan";
  $("pageUrl").textContent = activeTab ? (activeTab.url || "-") : "-";
}

async function ensureContentScript() {
  if (!activeTab || typeof activeTab.id !== "number") {
    throw new Error("Tab aktif ora ditemokake.");
  }
  const url = activeTab.url || "";
  if (/^(chrome|edge|about|chrome-extension):/i.test(url)) {
    throw new Error("Halaman internal browser ora bisa diotomasi.");
  }
  try {
    await chrome.tabs.sendMessage(activeTab.id, { type: "SCOUT_PING" });
  } catch (_) {
    await chrome.scripting.executeScript({
      target: { tabId: activeTab.id },
      files: ["content.js"]
    });
  }
}

async function sendAction(action) {
  await ensureContentScript();
  const response = await chrome.tabs.sendMessage(activeTab.id, {
    type: "SCOUT_ACTION",
    action
  });
  if (!response || response.ok !== true) {
    throw new Error(response && response.error ? response.error : "Aksi gagal dijalankan.");
  }
  return response.data;
}

function record(type, data) {
  const entry = { type, at: new Date().toISOString(), data };
  resultLog.push(entry);
  showResult(entry);
  return entry;
}

async function runQuick(type) {
  try {
    setStatus("Menjalankan " + type + "...");
    let data;
    if (type === "screenshot") {
      data = await takeScreenshot();
    } else {
      const selector = $("selector").value.trim();
      if (["click", "fill"].includes(type) && !selector) {
        throw new Error("Isi CSS selector dhisik.");
      }
      const action = { type, selector };
      if (type === "fill") action.value = $("value").value;
      data = await sendAction(action);
    }
    record(type, data);
    setStatus("Berhasil: " + type);
  } catch (error) {
    setStatus(error.message || String(error), true);
    showResult({ error: error.message || String(error) });
  }
}

async function takeScreenshot() {
  if (!activeTab) await loadActiveTab();
  const dataUrl = await chrome.tabs.captureVisibleTab(activeTab.windowId, { format: "png" });
  const filename = "ScoutScrape/screenshot-" + Date.now() + ".png";
  await chrome.downloads.download({ url: dataUrl, filename, saveAs: true });
  return { savedAs: filename, note: "Screenshot tab aktif wis digawe." };
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function runSequence() {
  let actions;
  try {
    actions = JSON.parse($("plan").value);
  } catch (error) {
    setStatus("JSON ora valid: " + error.message, true);
    return;
  }
  if (!Array.isArray(actions) || actions.length === 0) {
    setStatus("Sequence kudu awujud array aksi.", true);
    return;
  }
  if (actions.length > 50) {
    setStatus("Maksimal 50 aksi saben sequence.", true);
    return;
  }

  $("runPlan").disabled = true;
  try {
    for (let i = 0; i < actions.length; i++) {
      const action = actions[i];
      if (!action || typeof action.type !== "string") {
        throw new Error("Aksi nomer " + (i + 1) + " ora valid.");
      }
      setStatus("Aksi " + (i + 1) + "/" + actions.length + ": " + action.type);
      let data;
      if (action.type === "wait") {
        const seconds = Math.min(30, Math.max(0, Number(action.seconds) || 0));
        await sleep(seconds * 1000);
        data = { waitedSeconds: seconds };
      } else if (action.type === "screenshot") {
        data = await takeScreenshot();
      } else {
        data = await sendAction(action);
      }
      resultLog.push({ step: i + 1, type: action.type, at: new Date().toISOString(), data });
      showResult(resultLog[resultLog.length - 1]);
      await sleep(250);
    }
    setStatus("Sequence rampung. " + actions.length + " aksi diproses.");
    showResult(resultLog.slice(-actions.length));
  } catch (error) {
    setStatus(error.message || String(error), true);
    showResult({ error: error.message || String(error), completed: resultLog.length });
  } finally {
    $("runPlan").disabled = false;
    $("downloadJson").disabled = resultLog.length === 0;
  }
}

async function downloadResults() {
  const blob = new Blob([JSON.stringify(resultLog, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  try {
    await chrome.downloads.download({
      url,
      filename: "ScoutScrape/results-" + Date.now() + ".json",
      saveAs: true
    });
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  await loadActiveTab();
  $("refreshTab").addEventListener("click", loadActiveTab);
  $("clickBtn").addEventListener("click", () => runQuick("click"));
  $("fillBtn").addEventListener("click", () => runQuick("fill"));
  $("textBtn").addEventListener("click", () => runQuick("extract_text"));
  $("linksBtn").addEventListener("click", () => runQuick("extract_links"));
  $("tableBtn").addEventListener("click", () => runQuick("extract_table"));
  $("shotBtn").addEventListener("click", () => runQuick("screenshot"));
  $("runPlan").addEventListener("click", runSequence);
  $("downloadJson").addEventListener("click", downloadResults);
  $("clearLog").addEventListener("click", () => {
    resultLog = [];
    showResult("Log dibersihno.");
    setStatus("Siap digunakake");
  });
});