# Northeast snow report

A one-page snow report for ski areas in New York, Vermont, New Hampshire, Massachusetts and Maine: a map by region, a top 10, every resort by region and A to Z, and a full table.

- `index.html` is the page. It reads its numbers from `data.json`.
- `data.json` is refreshed once a week in ski season.
- `build/` holds the source the page is built from (`template.html` and `build.mjs`).

Sources: OnTheSnow (resort reports) and the MET Norway forecast model. Drive times and wind are rough estimates.
