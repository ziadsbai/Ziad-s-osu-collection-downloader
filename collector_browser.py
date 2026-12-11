"""App-owned osu!collector browser window and safe collection URL handoff."""
from __future__ import annotations

import json
import re
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def collection_id_from_url(value: str) -> int | None:
    """Return an ID only for a real osu!collector collection URL."""
    try:
        parsed = urlsplit((value or "").strip())
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"}:
        return None
    if (parsed.hostname or "").lower() not in {"osucollector.com", "www.osucollector.com"}:
        return None
    match = re.match(r"^/collections/(\d+)(?:/|$)", parsed.path, re.IGNORECASE)
    return int(match.group(1)) if match else None


class CollectorBridge:
    """Small JS bridge that hands the selected public collection to the app."""

    def __init__(self, port: int, token: str) -> None:
        self.port = int(port)
        self.token = str(token)

    def _send(self, payload: dict) -> bool:
        request = Request(
            f"http://127.0.0.1:{self.port}/collector",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Collector-Token": self.token,
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=3) as response:
                return 200 <= response.status < 300
        except (OSError, URLError, TimeoutError):
            return False

    def download_collection(self, url: str) -> dict:
        """Request a real download, not merely an import into the main window."""
        collection_id = collection_id_from_url(url)
        if collection_id is None:
            return {"ok": False, "message": "Open an osu!collector collection page first."}
        sent = self._send({"type": "download", "url": url})
        return {
            "ok": sent,
            "collection_id": collection_id,
            "message": "Preparing collection download…" if sent else "The downloader is busy or no longer available.",
        }

    def report_error(self, message: str) -> None:
        self._send({"type": "error", "message": str(message)[:1200]})


TOOLBAR_SCRIPT = r"""
(() => {
    const barId = 'ziads-collector-import-toolbar';
    const existing = document.getElementById(barId);
    if (existing) existing.remove();
    const oldStyle = document.getElementById(barId + '-style');
    if (oldStyle) oldStyle.remove();

    const style = document.createElement('style');
    style.id = barId + '-style';
    style.textContent = `
      #${barId} {
        position: fixed; z-index: 2147483647; right: 18px; bottom: 18px;
        display: flex; align-items: center; gap: 8px; padding: 10px;
        color: #f4f6ff; background: rgba(11, 19, 35, .96);
        border: 1px solid #405477; border-radius: 14px;
        box-shadow: 0 12px 38px rgba(0,0,0,.34);
        font: 12px/1.2 'Segoe UI', sans-serif; backdrop-filter: blur(14px);
      }
      #${barId} .ziads-status { margin: 0 5px; color: #b8c6df; max-width: 210px; }
      #${barId} button {
        border: 0; border-radius: 9px; padding: 9px 12px; cursor: pointer;
        color: #f4f6ff; background: #263957; font: 600 12px 'Segoe UI', sans-serif;
      }
      #${barId} button:hover { background: #365071; }
      #${barId} button:disabled { opacity: .45; cursor: not-allowed; }
      #${barId} .ziads-import { background: #ff5f9f; color: white; }
      #${barId} .ziads-import:hover { background: #ff83b7; }
    `;
    document.head.appendChild(style);

    const bar = document.createElement('div');
    bar.id = barId;
    const back = document.createElement('button');
    back.textContent = '← Back';
    back.title = 'Go back';
    back.onclick = () => history.back();
    const forward = document.createElement('button');
    forward.textContent = 'Forward →';
    forward.title = 'Go forward';
    forward.onclick = () => history.forward();
    const home = document.createElement('button');
    home.textContent = 'Home';
    home.title = 'Open osu!collector home';
    home.onclick = () => location.href = 'https://osucollector.com/';
    const status = document.createElement('span');
    status.className = 'ziads-status';
    let queuedCollectionId = null;
    const use = document.createElement('button');
    use.className = 'ziads-import';
    use.textContent = 'Download collection ↓';
    use.disabled = true;
    use.onclick = async () => {
      const target = location.pathname.match(/^\/collections\/(\d+)(?:\/|$)/i);
      if (!target) return;
      queuedCollectionId = target[1];
      use.disabled = true;
      use.textContent = 'Preparing…';
      status.textContent = 'Sending collection to the downloader…';
      try {
        const result = await window.pywebview.api.download_collection(location.href);
        if (result.ok) {
          use.textContent = 'Download queued ✓';
          status.textContent = 'App accepted it · loading maps before download…';
        } else {
          queuedCollectionId = null;
          use.textContent = 'Download collection ↓';
          use.disabled = false;
          status.textContent = result.message || 'Could not start download.';
        }
      } catch (error) {
        queuedCollectionId = null;
        use.textContent = 'Download collection ↓';
        use.disabled = false;
        status.textContent = 'Could not contact the downloader. Try again.';
      }
    };
    bar.append(back, forward, home, status, use);
    document.body.appendChild(bar);

    const update = () => {
      const match = location.hostname.toLowerCase().replace(/^www\./, '') === 'osucollector.com'
        ? location.pathname.match(/^\/collections\/(\d+)(?:\/|$)/i)
        : null;
      if (match) {
        if (queuedCollectionId === match[1]) {
          use.disabled = true;
          use.textContent = 'Download queued ✓';
          return;
        }
        queuedCollectionId = null;
        status.textContent = 'Collection #' + match[1] + ' ready · one click downloads it';
        use.textContent = 'Download collection ↓';
        use.disabled = false;
      } else {
        queuedCollectionId = null;
        status.textContent = 'Browse to a collection page';
        use.textContent = 'Download collection ↓';
        use.disabled = true;
      }
    };
    update();
    if (!window.__ziadsCollectorHistoryHooked) {
      window.__ziadsCollectorHistoryHooked = true;
      for (const method of ['pushState', 'replaceState']) {
        const original = history[method];
        history[method] = function(...args) {
          const result = original.apply(this, args);
          setTimeout(update, 80);
          return result;
        };
      }
      window.addEventListener('popstate', () => setTimeout(update, 80));
      window.addEventListener('hashchange', update);
    }
    setInterval(update, 900);
})();
"""


def run_browser(port: int, token: str) -> None:
    """Start the app-owned Chromium window. Requires the WebView2 Runtime."""
    import webview

    bridge = CollectorBridge(port, token)
    window = webview.create_window(
        "osu!Collector  ·  Ziad's Collection Studio",
        url="https://osucollector.com/",
        js_api=bridge,
        width=1260,
        height=860,
        min_size=(900, 620),
        text_select=True,
        background_color="#080D19",
    )

    def inject_toolbar(*_args) -> None:
        try:
            window.evaluate_js(TOOLBAR_SCRIPT)
        except Exception as exc:
            bridge.report_error(f"Could not add the Download collection button: {exc}")

    window.events.loaded += inject_toolbar
    try:
        webview.start(gui="edgechromium", debug=False)
    except Exception as exc:
        bridge.report_error(str(exc))
        raise
