// Runs before the page is drawn, so nobody who chose dark sees a white flash.
try {
  document.documentElement.dataset.theme = localStorage.getItem("milao-theme") || "system";
  document.documentElement.lang = localStorage.getItem("milao-lang") || "en";
} catch {
  // Storage is blocked. The page follows the device instead.
}
