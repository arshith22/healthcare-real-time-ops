# Frontend UI/UX (`frontend/`)

Vanilla ES6-module frontend designed with **Glassmorphism** and **Circadian Design**, requiring no Node build step or external CDN dependencies.

## Files

- **`index.html`**: Houses the **4-Desk PLAS Login Portal**, the **Glassmorphism Workspace Shell**, the **Admin All-Desk Quick Switcher**, and the reusable modal container.
- **`styles.css`**: Defines frosted-glass surface primitives (`backdrop-filter: blur(18px)`), ambient gradient orbs, responsive mobile layout, print stylesheet (`@media print`), and 4 Circadian CSS themes (`html[data-circadian="morning|afternoon|evening|night"]`).
- **`js/app.js`**: Application state controller, Circadian local-clock detector, per-tab `sessionStorage` PLAS token handling, form modals, and action delegation.
- **`js/views.js`**: Role-scoped view renderers for Admin Desk (All-Desk Overview + every module), Nurse Desk (Patient Details), Pharmacy Desk (Medicine Details), and Transport Desk (Ambulance Fleet + Medicine Transport).
- **`js/api.js`**: Fetch wrapper injecting `Authorization: Bearer <token>`, CSV downloader, and `EventSource` SSE client with polling fallback.
- **`js/charts.js`**: Offline SVG chart builders for stock health, inventory movement, attendance trends, and pipeline funnels.
- **`js/qr.js`**: Deterministic SVG matrix QR and Code-128 style barcode label generator.
