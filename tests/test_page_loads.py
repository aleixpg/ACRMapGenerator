"""The GUI page loads without a script error, in a headless Chrome or Edge (skipped when there is none).

The page is plain scripts sharing one global scope (web/app.js and the files after it). A function declared in a
later file does not exist yet while an earlier one loads, so a call to it at the top of a file fails only in the
app, at start. Loading the page here catches that, without pywebview: the code that waits for it does not run.
"""

import re

from browser_page import dump

# put first in the page: every error from a script, written into the page once it has loaded
COLLECT = """<script>window.__errs = [];
addEventListener("error", (e) => __errs.push(`${e.message} @${(e.filename || "").split("/").pop()}:${e.lineno}`));
addEventListener("load", () => setTimeout(() => {
  const d = document.createElement("pre"); d.id = "__errs"; d.textContent = "ERRS[" + __errs.join(" | ") + "]";
  document.body.append(d);
}, 1000));</script>
"""


def test_the_page_loads_without_a_script_error(tmp_path):
    dom = dump(tmp_path, COLLECT)
    found = re.search(r'<pre id="__errs">ERRS\[(.*?)\]</pre>', dom, re.S)
    assert found, "the page did not finish loading"
    assert found.group(1) == "", found.group(1)
