export type FeedbackEventParameters = {
  'feedback.details-integration-issue-clicked': {integration_key: string};
  'feedback.feedback-item-copy-as-markdown': Record<string, unknown>;
  'feedback.feedback-item-not-found': {feedbackId: string};
  'feedback.feedback-item-rendered': {is_agent: boolean};
  'feedback.index-setup-viewed': Record<string, unknown>;
  'feedback.list-item-selected': Record<string, unknown>;
  'feedback.list-view-setup-sidebar': {platform: string};
  'feedback.mark-spam-clicked': {type: 'bulk' | 'details'};
  'feedback.no_associated_event_found': {orgSlug: string};
  'feedback.summary.categories-empty': Record<string, unknown>;
  'feedback.summary.categories-error': Record<string, unknown>;
  'feedback.summary.categories-rendered': {num_categories: number};
  'feedback.summary.categories-too-few-feedbacks': Record<string, unknown>;
  'feedback.summary.category-selected': {category: string};
  'feedback.summary.summary-error': Record<string, unknown>;
  'feedback.summary.summary-rendered': Record<string, unknown>;
  'feedback.summary.summary-too-few-feedbacks': Record<string, unknown>;
  'feedback.tool-call-expanded': {failed: boolean; reported: boolean};
};

type FeedbackEventKey = keyof FeedbackEventParameters;

export const feedbackEventMap: Record<FeedbackEventKey, string | null> = {
  'feedback.feedback-item-copy-as-markdown': 'Copied Feedback Item as Markdown',
  'feedback.feedback-item-not-found': 'Feedback item not found',
  'feedback.feedback-item-rendered': 'Loaded and rendered a feedback item',
  'feedback.index-setup-viewed': 'Viewed Feedback Onboarding Setup',
  'feedback.list-item-selected': 'Selected Item in Feedback List',
  'feedback.details-integration-issue-clicked':
    'Clicked Integration Issue Button in Feedback Details',
  'feedback.mark-spam-clicked': 'Marked Feedback as Spam',
  'feedback.list-view-setup-sidebar': 'Viewed Feedback Onboarding Sidebar',
  'feedback.no_associated_event_found': 'Associated Event Not Found in Feedback',
  'feedback.summary.categories-empty': 'No Feedback Categories To Render',
  'feedback.summary.categories-error': 'Error Rendering Feedback Categories',
  'feedback.summary.categories-rendered': 'Rendered Feedback Categories',
  'feedback.summary.categories-too-few-feedbacks':
    'Too Few Feedbacks to Render Feedback Categories',
  'feedback.summary.category-selected': 'Selected Feedback Category',
  'feedback.summary.summary-error': 'Error Rendering Feedback Summary',
  'feedback.summary.summary-rendered': 'Rendered Feedback Summary',
  'feedback.summary.summary-too-few-feedbacks':
    'Too Few Feedbacks to Render Feedback Summary',
  'feedback.tool-call-expanded': 'Expanded Tool Call in Feedback Details',
};
