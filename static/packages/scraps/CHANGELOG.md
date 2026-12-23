# Changelog

## 0.10.0

> [!IMPORTANT]
> The shadcn registry theme now sets Tailwind's breakpoints to the Scraps breakpoints, so Tailwind's responsive variants switch at different widths: `sm:` at 800px instead of 640px, `md:` at 992px instead of 768px, `lg:` at 1200px instead of 1024px, `xl:` at 1440px instead of 1280px, and `2xl:` at 2560px instead of 1536px.

### Breaking Changes 🛠

- (scraps) Use the same prop names across menus and selects by @priscilawebdev in [#135073](https://github.com/getsentry/sentry/pull/135073)

### New Features ✨

#### Scraps

- Drag the BottomSheet from anywhere to close it by @TkDodo in [#134272](https://github.com/getsentry/sentry/pull/134272)
- Build the shadcn component items from the ui folder by @priscilawebdev with @sentry-junior in [#133370](https://github.com/getsentry/sentry/pull/133370)
- Add a custom header cell to Table by @JoshuaKGoldberg in [#133478](https://github.com/getsentry/sentry/pull/133478)
- Add BottomSheet primitive by @TkDodo in [#133412](https://github.com/getsentry/sentry/pull/133412)
- Reduce the chroma of neutral colors by @Jesse-Box in [#133171](https://github.com/getsentry/sentry/pull/133171)
- Publish Heading in the shadcn registry by @sentry-junior in [#133337](https://github.com/getsentry/sentry/pull/133337)
- Publish Text in the shadcn registry by @sentry-junior in [#133333](https://github.com/getsentry/sentry/pull/133333)
- Dim the page once when backdrops stack by @TkDodo in [#133399](https://github.com/getsentry/sentry/pull/133399)

#### Other

- (analytics) Highlight tracked buttons in Analytics XRay Mode by @ryan953 in [#134628](https://github.com/getsentry/sentry/pull/134628)

### Bug Fixes 🐛

#### Scraps

- Rank Select search matches and ignore object values by @JoshuaKGoldberg in [#135119](https://github.com/getsentry/sentry/pull/135119)
- Make interactive tooltips keyboard accessible by @TkDodo in [#134893](https://github.com/getsentry/sentry/pull/134893)
- Match the InfoText underline to the inherited text color by @TkDodo in [#135106](https://github.com/getsentry/sentry/pull/135106)
- Flip overlays that fit on neither side of their trigger by @JoshuaKGoldberg in [#134933](https://github.com/getsentry/sentry/pull/134933)
- Route link clicks outside an open overlay client-side by @natemoo-re with @sentry-junior in [#134950](https://github.com/getsentry/sentry/pull/134950)
- Let clicks through modal padding reach the backdrop by @TkDodo in [#134907](https://github.com/getsentry/sentry/pull/134907)
- Hide focus ring when the modal dialog takes focus by @cleptric with @sentry-junior in [#134905](https://github.com/getsentry/sentry/pull/134905)
- Make only the app inert while a modal is open by @TkDodo in [#134451](https://github.com/getsentry/sentry/pull/134451)
- Keep menus open when users click tooltips by @TkDodo in [#133661](https://github.com/getsentry/sentry/pull/133661)
- Stop the modal from making the page inert by @scttcper with @claude in [#134353](https://github.com/getsentry/sentry/pull/134353)
- Guard Tooltip portal creation against missing document.body by @TkDodo with @sentry in [#133744](https://github.com/getsentry/sentry/pull/133744)
- Hide decorative DropdownButton chevron from assistive tech by @sentry-junior in [#133968](https://github.com/getsentry/sentry/pull/133968)
- Fix resize handle once and for all I hope by @TkDodo in [#133560](https://github.com/getsentry/sentry/pull/133560)
- Keep the drag handle accent bar above the top bar by @billyvg with @sentry-junior in [#133468](https://github.com/getsentry/sentry/pull/133468)
- Fix shadcn destructive contrast and make CSS-only peers optional by @dcramer with @sentry-junior in [#133433](https://github.com/getsentry/sentry/pull/133433)
- Keep Select open on empty message clicks by @TkDodo in [#133360](https://github.com/getsentry/sentry/pull/133360)
- Add metric-matched fallback fonts to the Scraps font family variables and tokens by @priscilawebdev with @sentry-junior in [#133352](https://github.com/getsentry/sentry/pull/133352)
- Set Tailwind's breakpoints to the Scraps breakpoints in the shadcn registry theme by @priscilawebdev with @sentry-junior in [#133352](https://github.com/getsentry/sentry/pull/133352)
- Ship component docs (`.mdx`) in the package by @priscilawebdev with @sentry-junior in [#133352](https://github.com/getsentry/sentry/pull/133352)

#### Seer

- Move the chat effort picker into a submenu by @vaind in [#134672](https://github.com/getsentry/sentry/pull/134672)
- Render the chat model picker menu in a portal by @natemoo-re with @sentry-junior in [#134581](https://github.com/getsentry/sentry/pull/134581)

#### Other

- (drawer) Keep keyboard focus inside blocking drawers by @TkDodo in [#133398](https://github.com/getsentry/sentry/pull/133398)
- (stories) Fix type errors in MDX stories by @natemoo-re with @sentry-junior in [#134943](https://github.com/getsentry/sentry/pull/134943)
- (tooltip) Announce tooltip content to screen readers by @priscilawebdev in [#133571](https://github.com/getsentry/sentry/pull/133571)

### Documentation 📚

- (scraps) Add a consumer quick start and document custom menu triggers by @priscilawebdev with @sentry-junior in [#133353](https://github.com/getsentry/sentry/pull/133353)

### Internal Changes 🔧

#### Deps

- Replace the framer-motion alias with motion itself by @JoshuaKGoldberg in [#134328](https://github.com/getsentry/sentry/pull/134328)
- Remove classnames by @JoshuaKGoldberg in [#134323](https://github.com/getsentry/sentry/pull/134323)

#### Lint

- Prefer array entries when loops need the index and item by @TkDodo in [#135281](https://github.com/getsentry/sentry/pull/135281)
- Disallow local named export lists by @natemoo-re in [#134721](https://github.com/getsentry/sentry/pull/134721)
- Drop typescript from no-default-exports by @scttcper with @claude in [#133970](https://github.com/getsentry/sentry/pull/133970)

#### Scraps

- Remove the modal CloseButton render prop by @priscilawebdev in [#135268](https://github.com/getsentry/sentry/pull/135268)
- Reduce Select inference cost by @scttcper with @codex in [#135060](https://github.com/getsentry/sentry/pull/135060)
- Make the blocking drawer a modal overlay by @TkDodo in [#134507](https://github.com/getsentry/sentry/pull/134507)
- Share overlay focus management with Drawer by @TkDodo in [#134277](https://github.com/getsentry/sentry/pull/134277)
- Give Select an explicit inline mode by @TkDodo in [#134128](https://github.com/getsentry/sentry/pull/134128)
- Use React Aria for modal focus by @TkDodo in [#133589](https://github.com/getsentry/sentry/pull/133589)
- Use real names for button types and helpers by @TkDodo in [#134118](https://github.com/getsentry/sentry/pull/134118)
- Stop exporting TableCore by @JoshuaKGoldberg in [#133480](https://github.com/getsentry/sentry/pull/133480)
- Use Separator for Table header dividers by @natemoo-re with @sentry-junior in [#133813](https://github.com/getsentry/sentry/pull/133813)
- Move SimpleTable into Scraps as Table by @JoshuaKGoldberg in [#133477](https://github.com/getsentry/sentry/pull/133477)
- Rename the low-level Table to TableCore by @JoshuaKGoldberg in [#133474](https://github.com/getsentry/sentry/pull/133474)
- Keep the virtual width lock in SelectMenu by @TkDodo in [#133359](https://github.com/getsentry/sentry/pull/133359)
- Remove the fixed id from Backdrop by @TkDodo in [#133408](https://github.com/getsentry/sentry/pull/133408)

#### UI

- Name and describe modals and always show their close button by @priscilawebdev in [#134862](https://github.com/getsentry/sentry/pull/134862)
- Replace automatic console logs with explicit Sentry logs by @nsdeschenes in [#135118](https://github.com/getsentry/sentry/pull/135118)
- Reduce project selector renders on open and scroll by @scttcper with @codex in [#134954](https://github.com/getsentry/sentry/pull/134954)
- Make modal Header and Footer consistent by @priscilawebdev in [#134853](https://github.com/getsentry/sentry/pull/134853)
- Unify page, navigation, and content surfaces by @natemoo-re in [#133765](https://github.com/getsentry/sentry/pull/133765)
- Make useDimensions a React 19 ref callback by @scttcper with @claude in [#132476](https://github.com/getsentry/sentry/pull/132476)

#### Other

- (explore) Speed up opening and searching Group By by @scttcper with @codex in [#134978](https://github.com/getsentry/sentry/pull/134978)
- (forms) Remove pulsing animation from field error icon by @aidenbordner with @sentry-junior in [#135126](https://github.com/getsentry/sentry/pull/135126)
- Move CommonJS global reads to ESM equivalents by @JoshuaKGoldberg in [#133590](https://github.com/getsentry/sentry/pull/133590)

### Other

- deps(ui): Upgrade tsrs to 7.1.0-beta.tsrs9 by @scttcper with @claude in [#132606](https://github.com/getsentry/sentry/pull/132606)

## 0.9.0

### Breaking Changes 🛠

- (scraps) Require accessible names for SegmentedControl and Tabs by @TkDodo in [#133191](https://github.com/getsentry/sentry/pull/133191)

### New Features ✨

#### Scraps

- Publish simple components in the shadcn registry by @priscilawebdev with @sentry-junior in [#133355](https://github.com/getsentry/sentry/pull/133355)
- Export the props types of 10 components by @priscilawebdev in [#133369](https://github.com/getsentry/sentry/pull/133369)
- Add a shadcn theme provider that keeps dark mode in sync by @natemoo-re with @sentry-junior in [#133311](https://github.com/getsentry/sentry/pull/133311)

### Bug Fixes 🐛

#### Scraps

- Disallow non-searchable Selects and openMenuOnFocus by @TkDodo in [#133361](https://github.com/getsentry/sentry/pull/133361)
- Preserve Select footer focus and blur by @TkDodo in [#133358](https://github.com/getsentry/sentry/pull/133358)
- Keep Select option data out of the DOM by @TkDodo in [#133362](https://github.com/getsentry/sentry/pull/133362)
- Require columns on Table by @priscilawebdev in [#133354](https://github.com/getsentry/sentry/pull/133354)
- Match accented and non-ASCII labels in search by @TkDodo in [#133190](https://github.com/getsentry/sentry/pull/133190)
- Wait for Select menu positioning before scrolling by @TkDodo in [#133230](https://github.com/getsentry/sentry/pull/133230)

## 0.8.0

### New Features ✨

#### Scraps

- Host the shadcn registry at scraps.sentry.dev by @natemoo-re with @sentry-junior in [#133298](https://github.com/getsentry/sentry/pull/133298)
- Add ScrapsProvider and ThemeScope by @natemoo-re with @sentry-junior in [#133297](https://github.com/getsentry/sentry/pull/133297)
- Ship theme.css with fonts, variables, and a reset by @natemoo-re with @sentry-junior in [#133293](https://github.com/getsentry/sentry/pull/133293)
- Add a shadcn registry for Scraps theme tokens by @natemoo-re with @sentry-junior in [#133288](https://github.com/getsentry/sentry/pull/133288)
- Invert light themes to the user's dark variant by @natemoo-re with @sentry-junior in [#133285](https://github.com/getsentry/sentry/pull/133285)
- Add darkAshTheme and darkMidnightTheme by @natemoo-re with @sentry-junior in [#133137](https://github.com/getsentry/sentry/pull/133137)

#### Other

- (theme) Pass var() theme tokens to Emotion for theme variants by @natemoo-re with @sentry-junior in [#133139](https://github.com/getsentry/sentry/pull/133139)

## 0.7.0

### New Features ✨

#### Scraps

- Add useResolvedTheme for literal theme values by @natemoo-re with @sentry-junior in [#133127](https://github.com/getsentry/sentry/pull/133127)
- Virtualize Select above an option threshold by @TkDodo in [#132686](https://github.com/getsentry/sentry/pull/132686)
- Ship theme tokens as CSS variables in theme.css by @natemoo-re with @sentry-junior in [#131861](https://github.com/getsentry/sentry/pull/131861)
- Add borderWidth and rename border props to borderColor in Container by @priscilawebdev and @claude in [#132312](https://github.com/getsentry/sentry/pull/132312)
- Virtualize CompactSelect lists with sections by @priscilawebdev and @claude in [#132510](https://github.com/getsentry/sentry/pull/132510)

#### Sdk

- Bump sentry-javascript to 11.20.0 by @logaretm in [#132781](https://github.com/getsentry/sentry/pull/132781)
- Bump sentry-javascript to 11.18.0 by @nicohrubec with @sentry-junior in [#132561](https://github.com/getsentry/sentry/pull/132561)

#### Other

- (settings) Add a theme variant picker to the Appearance page by @natemoo-re with @sentry-junior in [#132283](https://github.com/getsentry/sentry/pull/132283)

### Bug Fixes 🐛

#### Scraps

- Center floating tabs vertically by @priscilawebdev in [#133000](https://github.com/getsentry/sentry/pull/133000)
- Stop CompactSelect from reserving a scrollbar gutter it never needs by @priscilawebdev in [#132524](https://github.com/getsentry/sentry/pull/132524)

### Internal Changes 🔧

#### Scraps

- Resolve type suppressions by @JoshuaKGoldberg in [#133185](https://github.com/getsentry/sentry/pull/133185)
- Simplify Select style overrides by @TkDodo in [#132390](https://github.com/getsentry/sentry/pull/132390)
- Replace react-select with React Aria by @TkDodo in [#131792](https://github.com/getsentry/sentry/pull/131792)
- Inject diagnostics through context by @TkDodo in [#133002](https://github.com/getsentry/sentry/pull/133002)
- Use Text for alert messages by @TkDodo in [#132653](https://github.com/getsentry/sentry/pull/132653)
- Cut DropdownMenu hover re-render cost by @priscilawebdev in [#132495](https://github.com/getsentry/sentry/pull/132495)
- Share virtual menu width measurement by @TkDodo in [#132384](https://github.com/getsentry/sentry/pull/132384)

#### Other

- (deps-dev) Bump @testing-library/jest-dom from 7.0.1 to 8.0.0 in the react-testing-library-dependencies group across 1 directory by @dependabot in [#132960](https://github.com/getsentry/sentry/pull/132960)
- (inbox) Use the shared SplitPanel by @TkDodo in [#132994](https://github.com/getsentry/sentry/pull/132994)
- (theme) Use literal theme values in SVG attributes and library options by @natemoo-re with @sentry-junior in [#133146](https://github.com/getsentry/sentry/pull/133146)

### Other

- deps(ui): Upgrade Oxlint and Oxfmt by @scttcper and @codex in [#132976](https://github.com/getsentry/sentry/pull/132976)

## 0.6.0

### New Features ✨

#### Scraps

- Accept every background token in Container background prop by @priscilawebdev in [#131997](https://github.com/getsentry/sentry/pull/131997)
- Accept every border token in Container border props by @priscilawebdev with @sentry-junior in [#129843](https://github.com/getsentry/sentry/pull/129843)

#### Sdk

- Bump sentry-javascript to 11.17.0 by @logaretm in [#132209](https://github.com/getsentry/sentry/pull/132209)
- Bump sentry-javascript to 11.15.0 by @nicohrubec and @codex in [#131871](https://github.com/getsentry/sentry/pull/131871)
- Bump sentry-javascript to 11.14.0 and report SDK config by @logaretm in [#131480](https://github.com/getsentry/sentry/pull/131480)

#### Other

- (entity-header) Add a date metadata item type by @Jesse-Box in [#132147](https://github.com/getsentry/sentry/pull/132147)
- (explore) Add search and title to the traces visualize aggregate selector by @nsdeschenes with @sentry-junior in [#131434](https://github.com/getsentry/sentry/pull/131434)

### Bug Fixes 🐛

#### Scraps

- Stop CompactSelect wrappers from adding baseline space by @evanpurkhiser and @natemoo-re with @sentry-junior in [#131662](https://github.com/getsentry/sentry/pull/131662)
- Address date formatting review follow-ups by @natemoo-re with @sentry-junior in [#131710](https://github.com/getsentry/sentry/pull/131710)
- Match DropdownMenu search to CompactSelect by @TkDodo in [#131847](https://github.com/getsentry/sentry/pull/131847)
- Treat hovering a trailing action as hovering its item by @priscilawebdev and @claude in [#130600](https://github.com/getsentry/sentry/pull/130600)
- Tighten Tag padding and trim label text by @itsdangold in [#131145](https://github.com/getsentry/sentry/pull/131145)

#### Other

- (code-block) Keep copy button below sticky elements by @cleptric in [#132341](https://github.com/getsentry/sentry/pull/132341)
- (explore) Portal attribute row action menus out of clipping containers by @JoshuaKGoldberg in [#131068](https://github.com/getsentry/sentry/pull/131068)
- (fonts) Align web fonts and calibrate system fallbacks by @natemoo-re in [#132382](https://github.com/getsentry/sentry/pull/132382)
- (settings) Fix Next, Previous, and the All Projects submenu in the settings tour by @priscilawebdev with @sentry-junior in [#131461](https://github.com/getsentry/sentry/pull/131461)

### Internal Changes 🔧

#### Frontend

- Use tsrs for standalone type checks by @TkDodo in [#131670](https://github.com/getsentry/sentry/pull/131670)
- Use tsrs for type-aware lint by @TkDodo in [#131641](https://github.com/getsentry/sentry/pull/131641)
- Upgrade Oxlint to 1.94.0 by @TkDodo in [#131639](https://github.com/getsentry/sentry/pull/131639)

#### Scraps

- Package the self-hosted web fonts by @natemoo-re in [#132410](https://github.com/getsentry/sentry/pull/132410)
- Allow relative parent imports by @TkDodo in [#132188](https://github.com/getsentry/sentry/pull/132188)
- Add a data-button-label hook and move label overrides onto it by @natemoo-re with @sentry-junior in [#130955](https://github.com/getsentry/sentry/pull/130955)
- Write out each button variant's styles instead of overriding them by @natemoo-re and @priscilawebdev with @sentry-junior in [#130950](https://github.com/getsentry/sentry/pull/130950)
- Use Temporal for date and relative-time formatting by @natemoo-re with @sentry-junior in [#129904](https://github.com/getsentry/sentry/pull/129904)
- Normalize date and duration formatting APIs by @natemoo-re with @getsantry and @sentry-junior in [#129901](https://github.com/getsentry/sentry/pull/129901)
- Centralize date and duration formatting by @natemoo-re with @sentry-junior in [#129591](https://github.com/getsentry/sentry/pull/129591)
- Use react-aria submenu triggers in DropdownMenu by @priscilawebdev with @sentry-junior in [#130410](https://github.com/getsentry/sentry/pull/130410)
- Separate link tabs from state selection by @TkDodo in [#130758](https://github.com/getsentry/sentry/pull/130758)
- Make Tabs type-safe by @TkDodo in [#130609](https://github.com/getsentry/sentry/pull/130609)

#### Other

- (lint) Forbid shadowing browser and built-in globals by @ericapisani in [#131127](https://github.com/getsentry/sentry/pull/131127)
- (oxfmt) Collapse object literals that fit on one line by @TkDodo in [#131758](https://github.com/getsentry/sentry/pull/131758)
- (utils) Replace query-string with a native query string module by @nsdeschenes and @natemoo-re with @sentry-junior in [#131324](https://github.com/getsentry/sentry/pull/131324)

### Other

- deps(ui): Upgrade rspack to 2.3.4 to fix React Compiler sourcemaps by @scttcper and @claude in [#132438](https://github.com/getsentry/sentry/pull/132438)

## 0.5.0

### New Features ✨

#### Scraps

- Virtualize long DropdownMenu lists by @priscilawebdev in [#130390](https://github.com/getsentry/sentry/pull/130390)
- Add useVirtualCollection to window React Aria collections by @priscilawebdev with @sentry-junior in [#130388](https://github.com/getsentry/sentry/pull/130388)
- Let menu option details hold links by @JoshuaKGoldberg in [#128590](https://github.com/getsentry/sentry/pull/128590)

#### Settings

- Simplify the settings-v3 secondary navigation header by @priscilawebdev with @sentry-junior in [#130883](https://github.com/getsentry/sentry/pull/130883)
- Indent settings v3 navigation with a leading slot by @priscilawebdev in [#128511](https://github.com/getsentry/sentry/pull/128511)

### Bug Fixes 🐛

#### Drawer

- Handle non-Element targets in click-outside listener by @TkDodo with @sentry in [#130329](https://github.com/getsentry/sentry/pull/130329)
- Keep the Seer divider beneath open drawers by @priscilawebdev with @sentry-junior in [#129148](https://github.com/getsentry/sentry/pull/129148)

#### Scraps

- Revert the transparent button label selector change by @natemoo-re and @priscilawebdev with @sentry-junior in [#130945](https://github.com/getsentry/sentry/pull/130945)
- Opt search inputs out of password manager autofill by @trevor-e and @claude in [#130710](https://github.com/getsentry/sentry/pull/130710)
- Constrain DropdownMenu wrapper width by @evanpurkhiser in [#130798](https://github.com/getsentry/sentry/pull/130798)
- Respect CodeBlock wrapping on the code element by @evanpurkhiser in [#130488](https://github.com/getsentry/sentry/pull/130488)
- Use String coercion for density line-height tokens by @natemoo-re with @sentry in [#129849](https://github.com/getsentry/sentry/pull/129849)
- Read link colors from the current theme by @priscilawebdev in [#129161](https://github.com/getsentry/sentry/pull/129161)

#### Other

- (forms) Stack FieldGroup rows in narrow containers by @natemoo-re and @JPeer264 with @sentry-junior in [#130446](https://github.com/getsentry/sentry/pull/130446)
- (invite-members) Make the invite modal usable on mobile by @sentry-junior in [#130113](https://github.com/getsentry/sentry/pull/130113)
- (scope) Keep internal APIs private by @natemoo-re in [#129476](https://github.com/getsentry/sentry/pull/129476)
- (settings) Match org menu project stars to the project filter by @priscilawebdev and @claude with @sentry-junior in [#130192](https://github.com/getsentry/sentry/pull/130192)
- (tables) Keep a resized column's handle under the pointer by @JoshuaKGoldberg in [#128521](https://github.com/getsentry/sentry/pull/128521)
- (ui) Replace question mark icons with info icons by @TkDodo in [#130015](https://github.com/getsentry/sentry/pull/130015)

### Internal Changes 🔧

#### Hotkeys

- Upgrade TanStack Hotkeys and drop the zoom workaround by @KevinVandy and @TkDodo in [#129309](https://github.com/getsentry/sentry/pull/129309)
- Use TanStack Hotkeys and add devtools by @TkDodo in [#129176](https://github.com/getsentry/sentry/pull/129176)

#### Scraps

- Centralize pagination with navigation context by @natemoo-re in [#129534](https://github.com/getsentry/sentry/pull/129534)
- Split DropdownMenu list into smaller modules by @priscilawebdev in [#130594](https://github.com/getsentry/sentry/pull/130594)
- Remove CompactSelect virtualization metrics by @priscilawebdev in [#130588](https://github.com/getsentry/sentry/pull/130588)
- Make radio group items type-safe by @TkDodo in [#130231](https://github.com/getsentry/sentry/pull/130231)
- Extract Tabs into scraps by @TkDodo in [#130448](https://github.com/getsentry/sentry/pull/130448)
- Make checkbox group items type-safe by @TkDodo in [#130232](https://github.com/getsentry/sentry/pull/130232)
- Move the form system into the package by @natemoo-re with @sentry-junior in [#130251](https://github.com/getsentry/sentry/pull/130251)
- Move component docs next to their package components by @natemoo-re with @sentry-junior in [#130087](https://github.com/getsentry/sentry/pull/130087)
- Extract the complete modal by @TkDodo in [#129847](https://github.com/getsentry/sentry/pull/129847)
- Extract DropdownMenu with app link behavior by @natemoo-re in [#129521](https://github.com/getsentry/sentry/pull/129521)
- Extract PictureInPicture with app styling adapters by @natemoo-re in [#129589](https://github.com/getsentry/sentry/pull/129589)
- Extract CompactSelect and CompositeSelect by @natemoo-re in [#129596](https://github.com/getsentry/sentry/pull/129596)
- Extract clipboard button with app feedback by @natemoo-re and @priscilawebdev in [#129520](https://github.com/getsentry/sentry/pull/129520)
- Replace defined helpers with null checks by @natemoo-re in [#129685](https://github.com/getsentry/sentry/pull/129685)
- Give NumberInput and NumberDragInput their own entry by @billyvg, @claude and @TkDodo in [#127111](https://github.com/getsentry/sentry/pull/127111)
- Isolate CodeBlock and Prism in their own entry point by @natemoo-re in [#129522](https://github.com/getsentry/sentry/pull/129522)
- Extract legacy Select and virtual rows by @natemoo-re in [#129523](https://github.com/getsentry/sentry/pull/129523)
- Extract drawer and slide-over panel by @TkDodo in [#129163](https://github.com/getsentry/sentry/pull/129163)
- Move useMedia into package by @TkDodo in [#129294](https://github.com/getsentry/sentry/pull/129294)
- Move useOnClickOutside into scraps by @TkDodo in [#129170](https://github.com/getsentry/sentry/pull/129170)
- Replace unreachable helper with satisfies never by @TkDodo in [#129044](https://github.com/getsentry/sentry/pull/129044)

#### Other

- (deps) Bump sentry-javascript to 11.12.0 and rrweb to 2.46.0 by @gggritso with @sentry-junior in [#130930](https://github.com/getsentry/sentry/pull/130930)
- (tests) Run workspace suites in isolation by @TkDodo and @natemoo-re in [#127351](https://github.com/getsentry/sentry/pull/127351)
- (ui) Let tab links own focus and navigation by @TkDodo in [#130055](https://github.com/getsentry/sentry/pull/130055)

### Other

- deps(ui): Upgrade rspack to 2.3.1 and swc packages by @scttcper and @claude in [#129407](https://github.com/getsentry/sentry/pull/129407)
- deps(ui): Upgrade oxlint to 1.90 and oxfmt to 0.75 by @scttcper and @claude in [#129397](https://github.com/getsentry/sentry/pull/129397)

## 0.4.0

### New Features ✨

#### Components

- Add split panel by @natemoo-re in [#128834](https://github.com/getsentry/sentry/pull/128834)
- Add menu by @natemoo-re in [#128833](https://github.com/getsentry/sentry/pull/128833)
- Add spinner by @natemoo-re in [#128817](https://github.com/getsentry/sentry/pull/128817)

#### Other

- (scraps) Add `ToggleCard` component by @natemoo-re in [#128676](https://github.com/getsentry/sentry/pull/128676)

### Internal Changes 🔧

- (scraps) Extract toast provider and API by @TkDodo in [#129033](https://github.com/getsentry/sentry/pull/129033)

## 0.3.0

### Bug Fixes 🐛

- (button-bar) Stop clamping dropdown menus in table headers by @sentry-junior in [#128430](https://github.com/getsentry/sentry/pull/128430)
- (menu) Stop clipping tag and pill labels in menu items by @sentry-junior in [#128425](https://github.com/getsentry/sentry/pull/128425)
- (overlay) Ignore overflow ancestors inside the real containing block by @sentry-junior in [#128429](https://github.com/getsentry/sentry/pull/128429)

### Internal Changes 🔧

#### Scraps

- Isolate input and textarea controls by @natemoo-re in [#128649](https://github.com/getsentry/sentry/pull/128649)
- Isolate table and resize controls by @natemoo-re in [#128651](https://github.com/getsentry/sentry/pull/128651)
- Isolate form presentation components by @natemoo-re in [#128650](https://github.com/getsentry/sentry/pull/128650)

## 0.2.0

#### Features

- Adds `theme.tokens.dataviz.sequential.magma.series5`, `series6`, and `series7` color scales for heatmaps in light and dark themes. ([#126947](https://github.com/getsentry/sentry/pull/126947))
- Updates `theme.tokens.syntax.ansi` colors to match Figma, including distinct cyan colors and revised light-mode yellows. ([#126948](https://github.com/getsentry/sentry/pull/126948))

#### Fixes

- Fixes `@sentry/scraps/theme` imports throwing `process is not defined` in apps built with Vite or webpack 5. ([#127595](https://github.com/getsentry/sentry/pull/127595))

#### Improvements

- Adds `Button`, `LinkButton`, `ButtonBar`, `InfoTip`, `InfoText`, `Checkbox`, `Chip`, `Disclosure`, `SegmentedControl`, `Alert`, and generic badges to `@sentry/scraps`. ([#127639](https://github.com/getsentry/sentry/pull/127639))
- Adds `Tooltip` and shared overlay helpers to `@sentry/scraps`, with support for server rendering without a document. ([#127630](https://github.com/getsentry/sentry/pull/127630))
- Adds `Image`, `DescriptionList`, `Prose`, `Radio`, `StatusIndicator`, and `Hotkey` to `@sentry/scraps`. ([#127628](https://github.com/getsentry/sentry/pull/127628))
- Adds `Link` and `ExternalLink` to `@sentry/scraps`, rendering native links without a router and supporting custom routing through `LinkBehaviorContext`. ([#127423](https://github.com/getsentry/sentry/pull/127423))
- Improves TypeScript declarations so consumers no longer need a global `React` namespace. ([#127532](https://github.com/getsentry/sentry/pull/127532))
- Adds `Backdrop`, `EmptyState`, `RevealOnHover`, `Slider`, `Slot`, `Switch`, and the theme, datetime, `renderToString`, and `useScrollLock` utilities to `@sentry/scraps`. ([#127513](https://github.com/getsentry/sentry/pull/127513))
- Removes the circular dependency between `Separator` and layout components while preserving their public APIs and rendering behavior. ([#127222](https://github.com/getsentry/sentry/pull/127222))

## 0.1.0

- Publish the first curated Scraps entries for themes, tokens, layout, typography, separators, quotes, loaders, inline code, and keyboard key labels.
