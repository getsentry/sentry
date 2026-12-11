import {render, screen} from 'sentry-test/reactTestingLibrary';

import {
  NotificationBodyFormattingBlockType,
  NotificationBodyRenderer,
  NotificationBodyTextBlockType,
} from './notificationBodyRenderer';

describe('NotificationBodyRenderer', () => {
  it('renders markdown sections as markdown', async () => {
    const body = [
      {
        type: NotificationBodyFormattingBlockType.MARKDOWN,
        blocks: [
          {
            type: NotificationBodyTextBlockType.PLAIN_TEXT,
            text: '**@Jane Doe** take a look',
          },
        ],
      },
    ];

    render(<NotificationBodyRenderer body={body} />);

    expect(await screen.findByText('@Jane Doe')).toBeInTheDocument();
    expect(screen.getByText('@Jane Doe').tagName).toBe('STRONG');
    expect(screen.queryByText(/\*\*/)).not.toBeInTheDocument();
  });
});
