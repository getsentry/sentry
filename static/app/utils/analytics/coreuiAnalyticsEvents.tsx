interface DateSelector {
  field_changed: 'start' | 'end';
  path: string;
  time: string;
}

export type CoreUIEventParameters = {
  'chart.copied_as_image': {path: string};
  'dateselector.time_changed': DateSelector;
  'dateselector.utc_changed': {path: string; utc: boolean};
  'deprecated_urls.redirect': {feature: string; url: string};
  'environmentselector.direct_selection': {path: string};
  'environmentselector.toggle': {action: 'removed' | 'added'; path: string};
  'environmentselector.update': {count: number; path: string};
  'projectselector.bookmark_toggle': {bookmarked: boolean};
  'user_feedback.dialog_opened': {projects: string};
  'user_feedback.viewed': {projects: string};
};

type CoreUIAnalyticsKey = keyof CoreUIEventParameters;

export const coreUIEventMap: Record<CoreUIAnalyticsKey, string | null> = {
  'chart.copied_as_image': 'Chart: Copied as Image',
  'user_feedback.dialog_opened': 'User Feedback Dialog Opened',
  'user_feedback.viewed': null, // volume high
  'dateselector.utc_changed': null, // volume high
  'dateselector.time_changed': null, // volume high
  'environmentselector.toggle': null, // volume high
  'environmentselector.update': null, // volume high
  'environmentselector.direct_selection': null, // volume high
  'deprecated_urls.redirect': null, // volume high
  'projectselector.bookmark_toggle': null, // volume high
};
