# Tracking Patterns

## Route-Level Page Views

Use route analytics hooks for tracking when a user visits a page. These fire automatically on route navigation.

**Where:** Inside the top-level component for a route (the component rendered by React Router).

```typescript
import {useRouteAnalyticsEventNames} from 'sentry/utils/routeAnalytics/useRouteAnalyticsEventNames';
import {useRouteAnalyticsParams} from 'sentry/utils/routeAnalytics/useRouteAnalyticsParams';

function MyFeaturePage() {
  const organization = useOrganization();

  // Register the page view event
  useRouteAnalyticsEventNames('my_feature.viewed', 'My Feature: Viewed');

  // Attach contextual parameters
  useRouteAnalyticsParams({
    has_data: true,
    tab: 'overview',
  });

  return <div>...</div>;
}
```

**Rules:**

- Call `useRouteAnalyticsEventNames` exactly once per route component.
- Call `useRouteAnalyticsParams` to add context. It can be called multiple times — params merge.
- `useRouteAnalyticsParams` must be called within 2 seconds of organization context loading.
- Subcomponents can call `useRouteAnalyticsParams` to add their own params (e.g., trace status, replay availability).
- The event fires automatically — do not also call `trackAnalytics` for the same page view.

**Real-world example** (from `static/app/views/issueDetails/groupDetails.tsx`):

```typescript
useRouteAnalyticsEventNames('issue_details.viewed', 'Issue Details: Viewed');
useRouteAnalyticsParams({
  ...getAnalyticsDataForGroup(group),
  ...getAnalyticsDataForEvent(event),
  ...getAnalyicsDataForProject(project),
  tab,
  group_event_type: groupEventType,
});
```

## Button Click Tracking

Use the built-in analytics props for every `<Button>`, `<LinkButton>` and `<Link>` click. No event definition or type registration is required.

```tsx
import {useAnalyticsArea} from 'sentry/components/analyticsArea';

function ApplyFilterButton() {
  const area = useAnalyticsArea();

  return (
    <Button
      analyticsEventKey="feedback.filter-applied"
      analyticsEventName="Feedback: Filter Applied"
      analyticsParams={{area, filter_type: 'status'}}
      onClick={applyFilter}
    >
      Apply Filter
    </Button>
  );
}
```

**Props:**

| Prop                 | Required | Purpose                                         |
| -------------------- | -------- | ----------------------------------------------- |
| `analyticsEventKey`  | Yes      | Reload event key (snake_case with dots)         |
| `analyticsEventName` | No       | Amplitude display name. Omit to skip Amplitude. |
| `analyticsParams`    | No       | Additional key-value pairs sent with the event  |

**Rules:**

- Always add `area` from `useAnalyticsArea()` to `analyticsParams`. The button does not add it for you, and you cannot know where the component will be imported in the future. The area is what tells two uses of the same component apart.
- **Do not call `trackAnalytics()` inside a button's `onClick`.** Use the props instead. With the props, the event is sent by the shared click tracking (it skips clicks while the button is disabled or busy), the key is visible on the element where tools such as Analytics XRay can find it, and `onClick` contains only product logic. A `trackAnalytics()` call in `onClick` is hidden inside a closure and cannot be found from the page.
- Button props do not require registration in the typed event registry. Each button instance is inherently a one-off — even two "Save" buttons are different buttons tied to different forms — so there are no shared call sites that would benefit from centralized types.
- The tracking fires via `TrackingContext` — the GetSentry override wires it to Reload/Amplitude.

## Manual `trackAnalytics()` Calls

Use only for interactions that are not a click on a `<Button>`, `<LinkButton>` or `<Link>`, and not a page view: toggles, drag actions, form submissions, selections, etc. If the element can be a `<Button>`, make it one and use the props above.

```typescript
import {useAnalyticsArea} from 'sentry/components/analyticsArea';
import {trackAnalytics} from 'sentry/utils/analytics';

function FeedbackFilters() {
  const organization = useOrganization();
  const area = useAnalyticsArea();

  function handleFilterChange(filterType: string) {
    trackAnalytics('feedback.filter-applied', {
      organization,
      area,
      filter_type: filterType,
    });
    // ... actual handler logic
  }
}
```

**Rules:**

- Always pass `organization` (string slug or Organization object).
- Always pass `area` from `useAnalyticsArea()`, for the same reason as for buttons.
- The event key must be defined in a `*EventParameters` type and registered in the domain event map.
- Call `trackAnalytics` at the point of user action, not in render or effects (unless tracking a "viewed" event).
- For "viewed" events in components that aren't route-level, use a `useEffect`:

```typescript
useEffect(() => {
  trackAnalytics('feedback.banner-viewed', {organization, area});
}, [organization, area]);
```

## Area Context

Use `AnalyticsArea` to divide the page into named sections. Every event sent from inside a section can then say where it came from, through `useAnalyticsArea()`.

**Where to add it:** wrap each major section of the page. Any time the page has a title or a visible division (a page, a tab, a panel, a drawer, a modal, a card with a heading, a table with a heading), wrap it in an `AnalyticsArea` that names it. Do this when you build the section, not only when you add an event, so that events added later get a useful area.

```tsx
import {AnalyticsArea, useAnalyticsArea} from 'sentry/components/analyticsArea';

function FeedbackDetailsPage() {
  return (
    <AnalyticsArea name="feedback">
      <AnalyticsArea name="details">
        <Heading as="h2">Activity</Heading>
        <AnalyticsArea name="activity">
          <ActivityList /> {/* useAnalyticsArea() returns "feedback.details.activity" */}
        </AnalyticsArea>
      </AnalyticsArea>
    </AnalyticsArea>
  );
}
```

**Rules:**

- Areas nest with dot notation: `outer.inner`.
- Name the section the way the page labels it, in snake_case or kebab-case, so the area reads like a breadcrumb.
- Use `overrideParent` to strip the outer area (e.g., for modals that should have their own top-level area).
- Do not branch app logic on the area value — it is for analytics metadata only.

## Choosing Between Patterns

| Situation                                            | Use                                                                                            |
| ---------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| User navigates to a page                             | `useRouteAnalyticsEventNames()` + `useRouteAnalyticsParams()`                                  |
| User clicks a `<Button>`, `<LinkButton>` or `<Link>` | `analyticsEventKey` + `analyticsEventName` + `analyticsParams={{area, ...}}`                   |
| User clicks a non-Button element                     | Make it a `<Button>` if you can; otherwise `trackAnalytics()` with `area` in the click handler |
| User submits a form                                  | `trackAnalytics()` with `area` in the submit handler                                           |
| Component renders / becomes visible                  | `trackAnalytics()` with `area` in `useEffect`                                                  |
| The page has a title or a visible section            | Wrap it in `<AnalyticsArea name="...">`                                                        |
| Feature flag should be tracked                       | Add flag value as a param to the existing event                                                |

For every click, read `useAnalyticsArea()` and send it as `area`, whatever the element. A component cannot know where it will be imported later.

Do not call `trackAnalytics()` in a `<Button>` `onClick`. Use the button's analytics props.
