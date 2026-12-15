# Put exported label files here

Upload the file that "Export my labels" downloaded (for example
`labels_talent-atlas_ez_2026-12-20.json`): **Add file → Upload files → Commit changes**.
把标注页面导出的文件上传到这个文件夹即可，其余全部自动完成。

* A few minutes after the upload, the `human-labels` workflow rewrites
  `docs/human_eval/report.md` and `docs/human_eval/summary.json`.
* Several files from the same nickname are merged; the newest label of each item wins.
* A second person uses a different nickname; the report then adds inter-annotator kappa.
* Files here are a person's work. Do not edit them by hand and do not generate them
  with an AI: a file whose labeler id starts with `test` is the only allowed non-human
  file, and it is never counted.
