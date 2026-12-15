# labeling/ — blind human labels

Everything a person needs to label a stratified sample of 100 postings in a browser, and
the place where the exported labels go. Full explanation: [`docs/labeling.md`](../docs/labeling.md).
中文说明在标注页面顶部： <https://emmazhao422.github.io/pharma-talent-atlas/label/>

| Path | What | Published on the site? |
|---|---|---|
| `app/` | the labeling page (`index.html`, `label.css`, `label.js`, `config.js`) | yes, as `label/` |
| `sheet.json` | the 100 postings: id, title, company, location, link. **No machine label, no description text.** | yes, as `label/sheet.json` |
| `machine_labels.json` | the tagger's labels at draw time (extractor 0.2.1). **Labelers: do not open.** Read only by the scoring script | **no** |
| `manifest.json` | seed, frame, strata, commit and fingerprint of the rules, file hashes | no |
| `draw_sheet.py` | the draw (refuses to overwrite an existing sheet) | no |
| `submissions/` | exported label files, one or more per labeler | no |

Written by Claude (an AI model) at Emma Zhao's direction, 2026-12-14. Files in
`submissions/` are written by people.
