# Dashboard Design Guidelines

## Direction

Use IBM Carbon Design System v11 as the component and token source. The visual
language is compact industrial operations software: neutral surfaces, structured
grids, tabular values, and semantic status signals. Do not invent a parallel
design system or use decorative gradients, glass effects, or emoji icons.

## App Structure

- `Header`: product name, active site, notification bell with unacknowledged-alert badge, avatar menu, and supervisor sign-out.
- Show the exact unacknowledged-alert count as a small badge on the header notification bell; clear it only after acknowledgement.
- Avatar menu: header panel dropdown with Monitor, Alerts, History, Devices, Settings.
- `Content`: one task-oriented page per route with a clear page title and context.
- The site selector lives in the header beside the product name; with a single configured site it shows the current site read-only.
- Preserve deep links for event detail, device detail, and settings.

## Monitor Page

1. Critical alerts appear first as a persistent inline notification, never a toast only.
2. Stream-view layout: the camera panel overlays the camera name, an Active/Offline status dot, and a Detect on/error dot on the frame; the right pane holds the environment status (Environment OK/error) with Humidity, Temp, Wind, and WBGT metrics plus a Data OK/Data error dot, followed by a live alerts pane.
3. Alert history and acknowledgement workflows live in the Alerts and History pages.
4. Label outdoor values `Estimated WBGT`; label sensor values `Measured WBGT`.
5. Indoor sites without a colocated sensor show `WBGT unavailable` rather than a weather estimate.

## Alert Workflow

- Each alert row shows severity text and icon in addition to Tag color.
- Detail uses a right-side panel or dedicated route: event timeline, stored snapshot,
  evidence, delivery attempts, acknowledgement, and resolution controls.
- Acknowledge requires an explicit supervisor action and records actor/time.
- Critical alerts remain visible until acknowledged. Notification delivery does not mean acknowledgement.
- Provide a persistent notification center so critical events remain reviewable after transient feedback.

## Semantic States

| State | Carbon treatment | Required text |
| --- | --- | --- |
| Normal | Green tag or status icon | Normal |
| Caution | Yellow tag | Caution |
| High risk | Orange warning treatment | High risk |
| Critical fall/heat risk | Red tag plus warning icon | Immediate review required |
| Unknown/stale/offline | Gray tag plus warning icon | Data unavailable or stale |

Use red only for active critical conditions and destructive operations. Do not rely on color alone.

## Data And Density

- Use Carbon `Tile` for status groups, `Tag` for compact status, and `DataTable` for events/history.
- Alert tables expose status, severity, time, device, event, acknowledgement, and row actions. Use an inline acknowledge action for one event and a batch-action bar for selected events.
- Use tabular numerals for temperatures, WBGT, elapsed time, and event IDs.
- Tables are keyboard sortable and expose current sort state. Include empty, loading, and failure states.
- Charts require units, text summaries, a visible legend, and a table alternative.

## Responsive Rules

- Desktop (>=1056px): two-column monitor layout; navigation lives in the header avatar menu.
- Tablet (672-1055px): primary panels stack when constrained.
- Mobile (<672px): header menu; status strip, active alert, and acknowledgement controls precede live preview.
- At narrow widths, prioritize essential alert columns and use row expansion or event detail for supporting information rather than a cramped table.
- Do not make acknowledgement, retry, or settings hover-only. Interactive targets are at least 44 px.

## Accessibility

- Use Carbon component accessibility semantics without suppressing focus rings.
- Heading order: one `h1`, then section `h2` elements.
- All state changes use an appropriate `aria-live` region.
- Use `alertdialog` when acknowledgement is required, `alert` for critical changes, and `status` or `log` for noncritical updates.
- Include a skip link, logical landmarks/tab order, visible focus, and accessible table sorting.
- Snapshots have meaningful alternative text describing event, camera, and timestamp.
- Respect `prefers-reduced-motion`; no autoplaying attention animation beyond essential status updates.
- Meet WCAG AA contrast. Pair status color with a label and icon.

## References

- Carbon UI Shell: Header and SideNav.
- Carbon DataTable, Tag, InlineNotification, ToastNotification, and Tile.
- Carbon uses IBM Plex Sans and its own tokens; do not import competing fonts.
