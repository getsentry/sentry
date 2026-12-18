import {FeedbackIssueFixture} from 'sentry-fixture/feedbackIssue';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {MessageSection} from './messageSection';

describe('MessageSection', () => {
  it('copies the original feedback including line breaks', async () => {
    const user = userEvent.setup();
    const message = 'First line\n  Second line';
    const issue = FeedbackIssueFixture({metadata: {message}});
    render(<MessageSection feedbackItem={issue} eventData={undefined} />);

    await user.click(screen.getByRole('button', {name: 'Copy feedback message'}));

    expect(await navigator.clipboard.readText()).toBe(message);
  });

  it('omits the quote and copy action for whitespace-only feedback', () => {
    const issue = FeedbackIssueFixture({metadata: {message: '  \n '}});
    render(<MessageSection feedbackItem={issue} eventData={undefined} />);

    expect(screen.queryByRole('blockquote')).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Copy feedback message'})
    ).not.toBeInTheDocument();
  });
});
