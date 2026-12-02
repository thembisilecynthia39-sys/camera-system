# Evaluation layout redesign

**Goal:** Make the RX chart readable and retain useful GT/Render comparison sizes on menu 04.

**Design skills:** design and qt-ui-design. Retain the existing Chinese desktop Qt design system. Prioritize readable content over fitting everything into one screen.

**Final design:** Stack a compact metric summary, full-width chart, and full-width comparison. Keep the selector beside the comparison heading. Preserve image aspect ratios. Chart height follows its aspect ratio; minimum rendered width is 1000 px, with horizontal scrolling inside the chart on narrower windows. The page scrolls vertically. Comparison height follows available width within 480–760 px.

**Implementation:** Compact EvaluationView branch only. Ignore image size hints to allow shrinking after enlargement; refresh after layout settles. Keep dialog behavior and evaluation data unchanged.

- [x] Replace the old equal-column/35:65 geometry checks with chart width and stacked-order checks.
- [x] Implement stacked regions and aspect-based chart height.
- [x] Keep narrow-window chart text readable through a minimum image width.
- [x] Run evaluation and UI design-system checks: 41 passed.
- [x] Render real evaluation images at 1350×870 and 776×680. Chart rendering is 1258×455 and 1000×361 respectively. Only the narrow chart needs horizontal scrolling.

Preview artifacts: `/tmp/evaluation-readable-wide.png`, `/tmp/evaluation-readable-wide-comparison.png`, `/tmp/evaluation-readable-narrow.png`.
