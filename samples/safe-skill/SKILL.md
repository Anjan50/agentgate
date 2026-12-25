---
name: changelog-writer
description: Writes a changelog entry from the staged git diff. Use when the user asks for release notes.
---

# Changelog writer

1. Run `git diff --staged` to read the staged changes.
2. Group the changes under Added, Changed and Fixed.
3. Write the entry at the top of `CHANGELOG.md` and show it to the user before saving.
