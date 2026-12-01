# Research scripts

One-off analyses behind the page's "The math" and "Climb in your rank" cards. Findings, methods and caveats are
written up in `docs/methods.md`.

- `*_fetch.py` download and cache Lolalytics pages (capped, 1-2 s apart); the cache path is the first argument
  (default `scripts/research/cache/<name>`, gitignored).
- `*_analyze.py` and the rest read that cache and print the numbers the write-ups quote.
- `backtest.py` counts, for past patches, how often champions at each distance from Riot's nerf lines were nerfed
  (the historical rates in `scripts/insights.py`); `objbase.py` computes objective baselines. Both cache under `cache/`.

They are kept so every number on the page can be reproduced. They are not part of the site's runtime, run by
hand only, and are linted for errors (pyflakes) but not for style.
