import * as Sentry from '@sentry/react';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {SeerMarkdown} from 'sentry/views/seer/markdown';

const GIT_DIFF = `diff --git a/src/a.ts b/src/a.ts
--- a/src/a.ts
+++ b/src/a.ts
@@ -10,2 +10,2 @@
 keep
-before
+after`;

function fence(lang: string, code: string) {
  return `\`\`\`${lang}\n${code}\n\`\`\``;
}

describe('DiffCodeBlock', () => {
  it.each(['diff', 'patch'])(
    'renders a %s block with file names and line numbers',
    lang => {
      render(<SeerMarkdown raw={fence(lang, GIT_DIFF)} />);

      expect(screen.getByText('src/a.ts')).toBeInTheDocument();
      expect(screen.getByText('+1')).toBeInTheDocument();
      expect(screen.getByText('-1')).toBeInTheDocument();
      expect(screen.getAllByText('10')).toHaveLength(2);
      expect(screen.getByText('after')).toBeInTheDocument();
    }
  );

  it('renders a diff without headers', () => {
    render(<SeerMarkdown raw={fence('diff', ' keep\n...\n+added')} />);

    expect(screen.getByTestId('seer-diff-code-block')).toBeInTheDocument();
    expect(screen.getByText('...')).toBeInTheDocument();
    expect(screen.getByText('added')).toBeInTheDocument();
    expect(screen.queryByText(/^@@/)).not.toBeInTheDocument();
  });

  it('copies the diff as it was written', async () => {
    const writeText = jest.fn().mockResolvedValue(undefined);
    Object.assign(navigator, {clipboard: {writeText}});
    render(<SeerMarkdown raw={fence('diff', GIT_DIFF)} />);

    await userEvent.click(screen.getByRole('button', {name: 'Copy diff'}));

    expect(writeText).toHaveBeenCalledWith(GIT_DIFF);
  });

  it.each([
    ['another language', 'ts', '-x;'],
    ['a diff block with no changes', 'diff', 'nothing changed'],
  ])('leaves %s as a code block', (_, lang, code) => {
    render(<SeerMarkdown raw={fence(lang, code)} />);

    expect(screen.queryByTestId('seer-diff-code-block')).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Copy snippet'})).toBeInTheDocument();
  });

  describe('tracking', () => {
    let info!: jest.SpyInstance;

    beforeEach(() => {
      info = jest.spyOn(Sentry.logger, 'info').mockImplementation(() => {});
    });

    afterEach(() => {
      info.mockRestore();
    });

    it.each([
      ['line_numbers', GIT_DIFF],
      [
        'line_numbers',
        `diff --git a/b.ts b/c.ts\nrename from b.ts\nrename to c.ts\n${GIT_DIFF}`,
      ],
      ['no_line_numbers', ' keep\n...\n+added'],
      ['code_block', 'nothing changed'],
    ])('logs a diff rendered as %s once, without its content', (rendering, diff) => {
      const scope = {conversationId: rendering, messageId: 'block-1', surface: 'test'};
      const raw = fence('diff', diff);
      const {unmount} = render(<SeerMarkdown raw={raw} scope={scope} />);
      unmount();
      render(<SeerMarkdown raw={raw} scope={scope} />);

      expect(info).toHaveBeenCalledTimes(1);
      expect(info).toHaveBeenCalledWith(
        'Seer diff rendered',
        expect.objectContaining({
          'seer_diff.rendering': rendering,
          'seer_diff.surface': 'test',
          'seer_diff.message_key': `${rendering}:block-1`,
        })
      );
      expect(JSON.stringify(info.mock.calls)).not.toContain(diff.split('\n').at(-1));
    });

    it('does not log a message that is still streaming', () => {
      render(<SeerMarkdown raw={fence('diff', GIT_DIFF)} variant="streaming" />);

      expect(info).not.toHaveBeenCalled();
    });
  });
});
