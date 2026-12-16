# Browser smoke test (optional)
Drives the real editor in headless Chromium: select, edge-trim, drag-reorder, split, undo, drag-and-drop a sound effect,
inspector edits, live playback across a cut, and a full "Render preview" from the UI button.

    npm i puppeteer            # (or @sparticuz/chromium + puppeteer-core on locked-down machines)
    # start the server on port 8801 with CUTCRAFT_HOME=/tmp/uiws CUTCRAFT_ASR=mock CUTCRAFT_LLM=mock
    python tests/ui/prepare_project.py   # builds a project through the API, writes /tmp/pid.txt
    node tests/ui/ui_smoke.mjs
