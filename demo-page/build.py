"""Bundles the real Steward UI + an in-browser mock server into one self-contained demo page."""
import re, sys
from pathlib import Path
root = Path(__file__).resolve().parent.parent
html = (root / "static/index.html").read_text()
css = (root / "static/styles.css").read_text()
js = (root / "static/app.js").read_text()
mock = (root / "demo-page/mock.js").read_text()
data = Path(sys.argv[1]).read_text()

# The viewer sets data-theme; the app's own toggle is hidden here
js = js.replace("async function openLink(itemId) {",
                "async function openLink(itemId) {\n  return banner(\"Linking banks is turned off in this demo. Run Steward on your own server to link real accounts.\", 6000);", 1)
assert "turned off in this demo" in js
# Pop-ups are blocked inside the demo viewer, so the digest preview opens in a dialog instead
js = js.replace('const w = window.open("", "_blank");', 'const w = null;', 1)
js = js.replace('else banner("Allow pop-ups to see the preview.", 5000);', 'else demoPreview(html);', 1)
assert "demoPreview(html)" in js
css = css.replace('[data-theme-pref="light"]', '[data-theme="light"]').replace('[data-theme-pref="dark"]', '[data-theme="dark"]')
css += """
/* demo page: viewer gutters and safe areas */
.topbar { top: env(safe-area-inset-top, 0px); padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px)); }
body::before { content: ""; position: fixed; inset: 0 0 auto; height: env(safe-area-inset-top, 0px); z-index: 10; background: var(--surface-1); }
main { padding-block: 16px; padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px)); }
#theme-btn, a[href="/api/export.csv"], #mi-csv { display: none; }
#demo-preview { width: min(720px, calc(100vw - 32px)); height: min(86vh, 900px); padding: 0; border: 1px solid var(--border); border-radius: 12px; background: var(--surface-1); color: var(--text-primary); }
#demo-preview form { display: flex; justify-content: space-between; align-items: center; padding: 8px 12px; border-bottom: 1px solid var(--border); }
#demo-preview iframe { width: 100%; height: calc(100% - 50px); border: 0; background: #fff; }
.demo-note { background: var(--plane); border-bottom: 1px solid var(--border); color: var(--text-secondary); font-size: 0.85rem;
             padding-block: 8px; padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px)); }
.demo-note strong { color: var(--text-primary); }
"""
body = re.search(r"<body[^>]*>(.*?)<script", html, re.S).group(1)
body = body.replace("Upload photos or PDFs of receipts. Steward reads the store, date and total, and attaches each receipt to the matching transaction.",
                    "Upload photos or PDFs of receipts and attach each to its transaction. The real app reads the store, date and total for you; in this demo you type them in after uploading.", 1)
body = body.replace("Install the free ntfy app,", "In this demo nothing is sent. Install the free ntfy app,", 1)
body = body.replace('<div id="banner"', '<div class="demo-note"><strong>Demo with made-up data.</strong> Everything works, from recategorizing and budgets to custom date ranges and adding a house. Changes reset when you reload. Linking real banks needs Steward running on your own server.</div>\n<div id="banner"', 1)

page = f"""<title>Steward</title>
<meta name="claude:viewport-fit-sides" content="cover">
<style>
{css}
</style>
{body}
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
<script type="application/json" id="demo-data">{data}</script>
<script>
{mock}
</script>
<script>
{js}
</script>
"""
out = root / "demo-page/steward-demo.html"
out.write_text(page)
print(out, len(page))
