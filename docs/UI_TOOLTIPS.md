# Workspace tooltips

The main portal and standalone Transfer QA preview mount `PageTooltips` once.
Help follows controls loaded after navigation or API responses, including
navigation, shared filters, evaluation actions, reports, failed calls, intake,
settings, assistant controls, and dashboard metrics. Existing `RegradeHint`
content is preserved and excluded from the shared layer to avoid duplicate help.
Timestamp evidence regrading buttons use `marker={false}` to remove their
question-mark badges while retaining detailed help and unavailable-state reasons.

Hover reveals shared help after a short delay. Keyboard focus reveals it
immediately. Escape or activating a control dismisses it. Tooltips can be hovered
and are positioned within the viewport, above the control when necessary.
They introduce no new action, model request, permission, or grading behavior.

`tooltipHelp.ts` contains the common copy. Give a control `data-help` for explicit
help or `data-help-label` when its visible label is an icon. Use `data-help="off"`
to exclude a subtree. Help resolution reads labels, not field values. Descriptive
native titles are retained and temporarily suppressed while shared help is
active. Existing validation IDs in `aria-describedby` are preserved.

Static metric cards can use `data-help` with `tabIndex={0}` to make their help
available from the keyboard. Avoid an extra focus stop when the metric already
has a `RegradeHint` wrapper. The tooltip layer cleans up timers, descriptions,
native titles, and event listeners on unmount, including React StrictMode resets.
