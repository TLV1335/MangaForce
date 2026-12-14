---
description: "Local Web Reviewer UI and HTTP server conventions"
globs: ["web/**/*", "scripts/reviewer_server.py"]
alwaysApply: false
---

# Web Reviewer Rules

- Follow `modern-web-guidance` for semantic HTML, clean CSS, and responsive canvas interaction.
- Bind the local reviewer server strictly to `127.0.0.1` (never `0.0.0.0`) so local files and Kaggle tunnel configs stay private.
- Saving edits from the reviewer must validate `storyboard.json` against `schemas/storyboard.schema.json` before re-composing pages.
