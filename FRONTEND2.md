# FRONTEND2: simplifications and shadcn swaps for the running workbench

Reviewed 11 Dec 2026 against the code in `frontend/src` (about 7,000 lines excluding mocks) and the endpoint list in `api/server.py`, with both servers up (`/api/health` returns 200 through the Vite proxy). **I read the code; I did not click through the rendered UI**, so anything marked "check" needs a quick look in the browser.

The rule for this plan: every item either **deletes code** or **replaces hand-written code with a standard shadcn piece**. Nothing here adds a screen or a feature.

## What is already good (leave alone)

Radix-based `Tabs`, `Dialog`, `Popover`, `DropdownMenu`, `Tooltip`, `Switch`, `Accordion`, `Skeleton`, `Progress`, `Alert`, `Badge`, `Card`; TanStack Table with virtualisation for the portfolio; `decimal.js` for string amounts; TanStack Query for all server data; a typed `types/bondforge.ts`; the Synthetic-data and identification banners. Keep the six-screen structure and the component names from `FRONTEND.md`.

## 1. Must fix (correctness for the defense and for unseen data)

| # | Problem | Where | Fix |
|---|---|---|---|
| 1 | **Sample-data names are hard-coded in logic.** The DV01 chart drops `"BIG-NOTIONAL"`, and the header button is `"Hand-trace CORP-LONGSTUB"`. On an evaluator's own file these either do nothing or silently hide a real bond. | `PortfolioTable.tsx` lines ~229, 237, 527 | Remove the `BIG-NOTIONAL` filter (rank by DV01 as returned). Replace the button with "Trace first stub bond": the first priced row whose `cashflows` has a `SHORT_STUB`/`LONG_STUB`, hidden if none. Rename `corpScatter`/`sovScatter` to one series per `curve_id`. |
| 2 | **Inaccurate engine label.** Batch is labelled "ragged SIMD". The engine is NumPy packed arrays with `np.add.reduceat`; SIMD is not something we measured or claim. | `EngineToggle.tsx` line 6 | Use "NumPy packed". Keep Scalar = "float64", Reference = "Decimal(50)". |
| 3 | **Untracked build output.** `git status` shows `api/` and `frontend/` untracked; `frontend/node_modules` (171 MB), `dist/`, `tsconfig.tsbuildinfo`, `api/__pycache__` would be committed by `git add -A`. | repo root | Add `frontend/node_modules/`, `frontend/dist/`, `*.tsbuildinfo`, `__pycache__/` to `.gitignore` before the first commit. |

## 2. shadcn swaps that remove code (new dependency in brackets)

Ordered by value for effort.

1. **Use the `Table` you already have.** `components/ui/table.tsx` exists but about 14 tables across 6 files (`ElasticityScreen`, `EvidenceScreen`, `BondInspector`, `CurveScenariosScreen`, `InputsScreen`, `PortfolioTable` summary) are hand-written `<table className="w-full text-xs border-collapse">` with the same header and cell classes repeated. Replace them with `Table`, `TableHeader`, `TableRow`, `TableHead`, `TableCell`. *No new dependency; the largest single reduction.*
2. **One small `DataTable` for the read-only tables.** Props: `columns: {key, header, align?, render?}[]` and `rows`. Use it for the elasticity, evidence, scenario and cash-flow tables (everything except the virtualised portfolio grid). Do **not** put TanStack Table behind it; it only needs to map arrays to `Table` cells. Right-align numeric columns and apply `font-mono tabular-nums` in one place.
3. **`ToggleGroup`** (`@radix-ui/react-toggle-group`, one package) for `EngineToggle` and the ALL / OK / ERROR / MATURED filter. Today that is a 48-line custom component plus four hand-made buttons; the shadcn version gives keyboard arrows and `aria-pressed` for free.
4. **`Command`** (shadcn's cmdk wrapper; `cmdk`) for `CommandPalette` (254 lines, own keydown listener, own filtering). The shadcn `CommandDialog` already handles Cmd/Ctrl+K, search and arrow-key selection, so the file should shrink to a list of items. Keep it: it is the quickest way to jump to a bond during the live defense. Check whether the current one supports arrow keys; if it does not, this is a correctness fix for keyboard users, not just tidy-up.
5. **`Alert`** (already present) for every inline notice: failed API call (`ErrorState`), `bridge_unavailable` entries, the "stale session" 409 message, and the identification banner. Use the `destructive` and a `warning` variant instead of bespoke bordered divs.
6. **`Sheet`** instead of the custom `Drawer` in `primitives.tsx`. It is the same Radix Dialog underneath; the swap only removes a bespoke component and gives slide animation and a standard close button. Low priority, do it while touching `BondInspector`.
7. **`Skeleton`** (already present) in `StateViews` for the loading state of the table and the inspector instead of any spinner text. Check that screens 3 to 6 use it too.
8. **Native date input** for the settlement override: `<Input type="date">`. It validates the format for free and removes the draft-string/Apply logic in the popover. Do not add a calendar library.
9. **Optional, only if wanted:** `Sonner` toasts for three events only (file loaded, export finished, API error). Skip if inline `Alert`s are enough; do not add toasts elsewhere.

Not recommended (would add weight without benefit): shadcn `Form`/react-hook-form (there is one upload form), `Calendar`/`react-day-picker`, `Chart` wrapper over Recharts, `Resizable`, a second table library.

## 3. Simplifications (no new parts)

1. **Split `PortfolioTable.tsx` (1,205 lines, 18 props).** Four near-identical `Card`s become one `MetricCard({title, icon, tooltip, children})`. Move the toolbar, the "Analytics Panel" and the table into their own files. Read `engine`, `shiftBp`, `settlementDate`, `statusFilter` and `searchQuery` from `useWorkbenchStore` inside the components; they are already in the store but are also passed down as props, which is where most of the 18 props come from. Target: `PortfolioTable` takes only `rows` and `riskRows`.
2. **Cut the portfolio header to what the defense needs.** Keep three metric cards (priced coverage, summed dirty by currency, aggregate curve DV01). Remove the "Bond Extremes" card and its `spotlightBonds` logic. Keep **one** chart in the analytics panel (duration vs YTM scatter) and move the other two (par difference, top DV01) to the Curve & Scenarios screen, or drop them. Fewer views of the same table is easier to explain.
3. **Single source of session info.** `App.tsx` holds `sessionInfo` in `useState` while the store also holds `session`, `snapshotId`, `valuationDate`, `dataSource`, `hasDemand`. Keep one (the store) and delete the other.
4. **Move queries out of `App.tsx` (397 lines, 11 queries/mutations)** into one `hooks/useBondforge.ts` (`usePrices`, `useRisk`, `useVerify`, `useElasticity`, `useResults`). `App.tsx` then only wires the shell, screens and dialogs.
5. **One `ChartCard`** for the 9 `ResponsiveContainer` blocks: title, height, shared axis/grid/tooltip styling from the CSS tokens. Saves the repeated `margin`, `CartesianGrid` and tooltip props.
6. **One `Num` component** for numbers (`value`, `kind: "price" | "amount" | "bp" | "pct"`, `digits`) built on `lib/format.ts`, so mono font, right alignment and the Decimal-string handling live in one place instead of `font-mono text-right block` in every cell.
7. **Error-type help.** Add a single map `error_type -> one-line meaning` and show it in a `Tooltip` on failed cells (for example `UnsupportedConventionError`: "outside the engine's scope by design"). It is the cheapest way to make the per-row rejections self-explanatory.
8. **Mocks.** `src/mocks/data` copies about 8,000 lines from `results/` (including a 3,746-line `prices.json`). Replace the copies with a `npm run sync-mocks` script that copies from `../results`, or drop the mocks now that the API runs; otherwise they will drift from the engine.

## 4. Backend wrapper (`api/server.py`, 778 lines)

It hand-parses multipart bodies (`_parse_multipart`) and keeps a small session store (8 sessions, 64 MB cap). I did not review it line by line. If the parsing ever misbehaves, FastAPI with `python-multipart` would delete most of that code, but it adds two packages to `requirements.lock` and the Docker image, so **leave it as is unless a bug appears**. Add a test that uploads a file with an invalid field and checks the typed error JSON (`error_type`, `message`, `field`, `bond_id`) and HTTP 422/409 as specified in `FRONTEND.md`.

## 5. Suggested order (about half a day)

1. Section 1 (three fixes, 20 minutes), then `npm run build` to confirm the type check still passes.
2. Swap raw tables for `Table`, then add `DataTable` (section 2 items 1 and 2).
3. `ToggleGroup`, then `Command`.
4. Split `PortfolioTable`, remove the extra cards and charts (section 3 items 1 to 3).
5. Hooks file, `ChartCard`, `Num`, error-type tooltip, mock sync.

After each step re-check the rules in `FRONTEND.md` section B: failed rows show their typed error, exact fractions are shown, units are visible, rows stay in input order, and clean and dirty are always labelled.
