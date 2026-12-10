"use strict";
(() => {
  if (window.desktop || !window.__TAURI__) return;
  const { invoke } = window.__TAURI__.core;
  const { listen } = window.__TAURI__.event;
  window.desktop = {
    call: (action, args = {}) => invoke("desktop_call", { action, args }),
    cancel: (taskId = "") => { invoke("desktop_cancel", { taskId }).catch(() => {}); },
    cancelSearch: () => { invoke("desktop_cancel_search").catch(() => {}); },
    appearance: (theme, size) => invoke("desktop_appearance", { theme, size }),
    onThemeChanged: (listener) => { listen("theme-changed", (event) => listener(event.payload)); },
    status: (listener) => { listen("scan-status", (event) => listener(event.payload)); },
    ready: () => { invoke("desktop_ready").catch(() => {}); }
  };
})();
