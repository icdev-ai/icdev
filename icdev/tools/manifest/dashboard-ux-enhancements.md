# Dashboard UX Enhancements (OPT-68, 2026-04-12)

> Shard of `tools/manifest.md`. See index at `tools/manifest.md`.

## Dashboard UX Enhancements (OPT-68, 2026-04-12)
| Tool | File | Description | Input | Output |
|------|------|-------------|-------|--------|
| Debounce Filter JS | tools/dashboard/static/js/debounce_filter.js | Filter-as-you-type helper (react-admin useListFilter pattern, MIT). Binds input to onFilter with 250ms debounce | ICDEV.debounceFilter.bind / bindForm | Live DOM updates |
| Undo Toast JS | tools/dashboard/static/js/undo_toast.js | 5-second Snackbar with Undo callback (react-admin undoable mutation pattern, MIT) | ICDEV.undoToast.show({message, undoCallback, durationMs}) | DOM toast element |
| Filter Presets JS | tools/dashboard/static/js/filter_presets.js | Save/load named filter presets to localStorage, per-page namespace (react-admin saved queries pattern, MIT) | ICDEV.filterPresets.init({key, getCurrent, onApply, selectEl}) | {save, deleteCurrent, applyByName, list, refresh} |

| Diagram UX JS | tools/dashboard/static/js/diagram-ux.js | Canvas-agnostic diagram editing (cnvopt-ux): containers, right-angle connectors, clipboard, zoom, align, snap guides, minimap, auto-layout, title block, SVG export, palette search/favorites/recent. Pure helpers run under node | DiagramUx.mount({graph, paper, containers, style, hooks, palette}) | {serialize, restore, adopt, release, createContainer, exportSvg, ...} |
| Diagram Icons (design canvases) | tools/dashboard/static/js/diagram-icons-design.js | Original icon set for the Infra, Data, Boundary, Observability and Migration node types (design-canvas.js). Pure functions, runs under node (cnvopt-ux-02). No CLI. | node type | glyph name, SVG, data URI |
| Diagram UX DOM | tools/dashboard/static/js/diagram-ux-dom.js | Drawing features for the div+SVG editors (Quality, AI/ML, Workflow Studio): containers, hand-drawn and right-angle connectors, copy/paste, align, guides, minimap, auto-layout, SVG/PNG with title block. Reuses diagram-ux.js pure helpers (cnvopt-ux-05) | DiagramUxDom.attach(adapter) | edgePath, parentsOf, buildSvg, graphStore |
| Diagram Icons (Quality, AI/ML, Workflow) | tools/dashboard/static/js/diagram-icons-quality.js, diagram-icons-aiml.js, diagram-icons-workflow.js | Original icon sets for those three editors (cnvopt-ux-05). Pure functions, run under node. No CLI. | node type | glyph name, SVG, data URI |
