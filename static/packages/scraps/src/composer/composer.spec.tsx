/* eslint-disable testing-library/no-node-access -- Lexical input tests simulate DOM selection and inspect atomic mention nodes. */
import type * as React from 'react';
import {useState} from 'react';
import {ThemeProvider} from '@emotion/react';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {act, render, screen, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import {
  Composer,
  type ComposerPlugin,
  type ComposerProps,
  type Mention,
  type ComposerValue,
  type ComposerSource,
} from '@sentry/scraps/composer';
import {lightTheme} from '@sentry/scraps/theme';
import {
  TranslationContextProvider,
  type TranslationContextValue,
} from '@sentry/scraps/translation';

import {placeCaret} from '../../test/contentEditable';

const translations: TranslationContextValue = {
  t: (template, ...args) => {
    let index = 0;
    return template.replace(/%s/g, () => {
      const value = args[index++];
      return typeof value === 'string' || typeof value === 'number' ? String(value) : '';
    });
  },
  tct: template => template,
};

function ComposerProviders({children}: {children: React.ReactNode}) {
  const [queryClient] = useState(
    () => new QueryClient({defaultOptions: {queries: {retry: false}}})
  );

  return (
    <ThemeProvider theme={lightTheme}>
      <QueryClientProvider client={queryClient}>
        <TranslationContextProvider value={translations}>
          {children}
        </TranslationContextProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
}

interface PersonSuggestion {
  id: string;
  label: string;
}

type TestComposerSource = ComposerSource<PersonSuggestion>;

const MEMBER_SOURCE: TestComposerSource = {
  id: 'members',
  label: 'Members',
  trigger: '@',
  getSuggestions: query =>
    [
      {id: 'user:1', label: 'Alice Example'},
      {id: 'user:2', label: 'Alex Engineer'},
    ].filter(suggestion =>
      suggestion.label.toLocaleLowerCase().startsWith(query.toLocaleLowerCase())
    ),
  getId: suggestion => suggestion.id,
  getText: suggestion => `@${suggestion.label}`,
  renderSuggestion: suggestion => suggestion.label,
};

const TEAM_SOURCE: TestComposerSource = {
  id: 'teams',
  label: 'Teams',
  trigger: '@',
  getSuggestions: query =>
    [{id: 'team:3', label: '#infra-alerts'}].filter(suggestion =>
      suggestion.label.toLocaleLowerCase().includes(query.toLocaleLowerCase())
    ),
  getId: suggestion => suggestion.id,
  getText: suggestion => suggestion.label,
};

const MENTION_PLUGIN: ComposerPlugin = {
  id: 'mentions',
  getSources: () => [MEMBER_SOURCE],
};

interface CommandSuggestion {
  id: 'new' | 'snippet';
  title: string;
}

const COMMAND_SOURCE: ComposerSource<CommandSuggestion> = {
  id: 'commands',
  label: 'Commands',
  trigger: '/',
  restrictToStart: true,
  getSuggestions: query =>
    (
      [
        {id: 'new', title: 'new'},
        {id: 'snippet', title: 'snippet'},
      ] satisfies CommandSuggestion[]
    ).filter(suggestion => suggestion.title.startsWith(query)),
  getId: suggestion => suggestion.id,
  renderSuggestion: suggestion => `/${suggestion.title}`,
  onSelect: (suggestion, actions) => {
    if (suggestion.id === 'new') {
      actions.clear();
    } else {
      actions.insertText('Inserted snippet ');
    }
  },
};

function makePlugins(
  sources: ReadonlyArray<ComposerSource<unknown>>
): readonly ComposerPlugin[] {
  return [{id: 'test', getSources: () => sources}];
}

function ControlledComposer({
  sources = [MEMBER_SOURCE],
  initialValue = '',
  initialMentions = [],
  ...props
}: {
  initialMentions?: readonly Mention[];
  initialValue?: string;
  sources?: ReadonlyArray<ComposerSource<unknown>>;
} & Pick<ComposerProps, 'markdown' | 'onCopy' | 'onPaste' | 'onFilesDrop'>) {
  const [value, setValue] = useState<ComposerValue>({
    text: initialValue,
    mentions: initialMentions,
  });

  return (
    <div>
      <Composer
        {...props}
        aria-label="Comment"
        plugins={makePlugins(sources)}
        value={value}
        onChange={setValue}
      />
      <output aria-label="Editor value">
        {value.text}|{value.mentions.map(mention => mention.id).join(',')}
      </output>
    </div>
  );
}

function getEditor() {
  return screen.getByRole('combobox', {name: 'Comment'});
}

function getEditorValue() {
  return screen.getByRole('status', {name: 'Editor value'});
}

/**
 * Simulates the DOM changes a browser makes while an input method composes
 * text at the end of the editor, which jsdom and user-event cannot produce.
 */
function composeAtEnd(editor: HTMLElement, text: string) {
  act(() => {
    editor.dispatchEvent(new CompositionEvent('compositionstart', {bubbles: true}));
  });
  const textNodes = editor.querySelectorAll('[data-lexical-text]');
  const textNode = textNodes[textNodes.length - 1]?.firstChild;
  if (!(textNode instanceof Text)) {
    throw new Error('composeAtEnd needs existing text');
  }
  act(() => {
    textNode.appendData(text);
    document.getSelection()?.collapse(textNode, textNode.length);
    editor.dispatchEvent(
      new InputEvent('input', {
        bubbles: true,
        data: text,
        inputType: 'insertCompositionText',
        isComposing: true,
      })
    );
  });
}

describe('Composer', () => {
  it('copies, cuts, and pastes structured mentions with one-step paste undo', async () => {
    const user = userEvent.setup();
    const value: ComposerValue = {
      text: 'Hi @Alice Example',
      mentions: [
        {id: 'user:1', sourceId: 'members', text: '@Alice Example', start: 3, end: 17},
      ],
    };
    const mime = 'application/x-composer';
    render(
      <ControlledComposer
        initialValue={value.text}
        initialMentions={value.mentions}
        onCopy={({clipboardData, value: selectedValue}) => {
          clipboardData.setData(mime, JSON.stringify(selectedValue));
          clipboardData.setData('text/plain', selectedValue.text);
          return true;
        }}
        onPaste={({clipboardData}) => (clipboardData.getData(mime) ? value : undefined)}
      />,
      {wrapper: ComposerProviders}
    );

    const textbox = getEditor();
    await user.click(textbox);
    await user.keyboard('{Control>}a{/Control}');
    const clipboard = await user.copy();
    expect(clipboard?.getData(mime)).toBe(JSON.stringify(value));
    expect(clipboard?.getData('text/plain')).toBe(value.text);

    await user.cut();
    expect(getEditorValue()).toHaveTextContent(/^\|$/);
    await user.paste(clipboard);
    expect(getEditorValue()).toHaveTextContent('Hi @Alice Example|user:1');
    expect(within(textbox).getByText('@Alice Example')).toBeVisible();
    await user.keyboard('{Control>}z{/Control}');
    expect(getEditorValue()).toHaveTextContent(/^\|$/);
  });

  it('uses plain-text paste when the handler does not return a fragment', async () => {
    const user = userEvent.setup();
    render(<ControlledComposer initialValue="Draft " onPaste={() => {}} />, {
      wrapper: ComposerProviders,
    });
    const textbox = getEditor();
    await user.click(textbox);
    placeCaret(textbox);
    await user.paste('plain\ntext');
    expect(getEditorValue()).toHaveTextContent('Draft plain text|');
  });

  it('uses updated paste handlers without resetting the draft', async () => {
    const user = userEvent.setup();
    const {rerender} = render(
      <ControlledComposer onPaste={() => ({text: 'first ', mentions: []})} />,
      {wrapper: ComposerProviders}
    );
    await user.click(getEditor());
    await user.paste('clipboard text');
    rerender(<ControlledComposer onPaste={() => ({text: 'second', mentions: []})} />);
    await user.paste('clipboard text');
    expect(getEditorValue()).toHaveTextContent('first second|');
  });

  it('hands dropped files to the caller without editing the draft', () => {
    const file = new File(['attachment'], 'example.txt', {type: 'text/plain'});
    const onFilesDrop = jest.fn();
    render(<ControlledComposer initialValue="Draft" onFilesDrop={onFilesDrop} />, {
      wrapper: ComposerProviders,
    });
    const dataTransfer = {files: [file], types: ['Files']};
    const dragOver = Object.assign(
      new Event('dragover', {bubbles: true, cancelable: true}),
      {dataTransfer}
    );
    const drop = Object.assign(new Event('drop', {bubbles: true, cancelable: true}), {
      dataTransfer,
    });
    act(() => {
      getEditor().dispatchEvent(dragOver);
      getEditor().dispatchEvent(drop);
    });

    expect(dragOver.defaultPrevented).toBe(true);
    expect(drop.defaultPrevented).toBe(true);
    expect(onFilesDrop).toHaveBeenCalledWith([file]);
    expect(getEditorValue()).toHaveTextContent('Draft|');
  });

  it('shows the placeholder only while the value is empty', async () => {
    function PlaceholderComposer() {
      const [value, setValue] = useState<ComposerValue>({text: 'Draft', mentions: []});
      return (
        <Composer
          aria-label="Comment"
          placeholder="Write something"
          plugins={[MENTION_PLUGIN]}
          value={value}
          onChange={setValue}
        />
      );
    }
    render(<PlaceholderComposer />, {wrapper: ComposerProviders});
    const textbox = getEditor();
    expect(textbox).not.toHaveAttribute('data-empty');
    expect(textbox).toHaveAttribute('aria-placeholder', 'Write something');

    await userEvent.click(textbox);
    await userEvent.keyboard('{Control>}a{/Control}{Backspace}');

    expect(textbox).toHaveAttribute('data-empty');
    expect(textbox).toHaveAttribute('data-placeholder', 'Write something');
  });

  it('keeps the editor attached when the owner passes a new ref on every render', async () => {
    function RefChangingComposer() {
      const [value, setValue] = useState<ComposerValue>({text: '', mentions: []});
      return (
        <Composer
          // A new callback ref per render, like form fields that merge refs inline.
          ref={() => {}}
          aria-label="Comment"
          plugins={[MENTION_PLUGIN]}
          value={value}
          onChange={setValue}
        />
      );
    }
    render(<RefChangingComposer />, {wrapper: ComposerProviders});
    const textbox = getEditor();
    const paragraph = textbox.querySelector('p');

    await userEvent.type(textbox, 'abc');

    expect(textbox).toHaveTextContent(/^abc$/);
    // Reattaching the editor root rebuilds its DOM and resets the selection.
    expect(paragraph).toBeInTheDocument();
  });

  it('keeps the editor aligned with a controlled value that rejects an edit', async () => {
    const onChange = jest.fn();
    render(
      <Composer
        aria-label="Comment"
        plugins={[MENTION_PLUGIN]}
        value={{text: 'Fixed', mentions: []}}
        onChange={onChange}
      />,
      {wrapper: ComposerProviders}
    );

    const textbox = getEditor();
    await userEvent.click(textbox);
    placeCaret(textbox);
    await userEvent.keyboard('!');

    expect(onChange).toHaveBeenCalledWith({text: 'Fixed!', mentions: []});
    expect(textbox).toHaveTextContent(/^Fixed$/);
  });

  it('allows typing with an input method', () => {
    const onChange = jest.fn();
    render(
      <Composer
        aria-label="Comment"
        plugins={[MENTION_PLUGIN]}
        value={{text: 'Draft', mentions: []}}
        onChange={onChange}
      />,
      {wrapper: ComposerProviders}
    );
    const textbox = getEditor();
    act(() => textbox.focus());
    placeCaret(textbox);

    composeAtEnd(textbox, '日本語');

    expect(onChange).not.toHaveBeenCalled();
    // Lexical may add a zero-width placeholder while composing.
    expect(textbox.textContent.replace(/\u200B/g, '')).toBe('Draft日本語');

    act(() => {
      textbox.dispatchEvent(
        new CompositionEvent('compositionend', {bubbles: true, data: '日本語'})
      );
    });
    expect(onChange).toHaveBeenLastCalledWith({text: 'Draft日本語', mentions: []});
  });

  it('selects a suggestion with the arrow keys', async () => {
    render(<ControlledComposer />, {wrapper: ComposerProviders});

    const textbox = getEditor();
    await userEvent.type(textbox, '@al');

    const aliceOption = await screen.findByRole('option', {name: 'Alice Example'});
    const alexOption = screen.getByRole('option', {name: 'Alex Engineer'});
    expect(textbox).toHaveAttribute('aria-activedescendant', aliceOption.id);
    await userEvent.keyboard('{ArrowDown}');
    expect(textbox).toHaveAttribute('aria-activedescendant', alexOption.id);
    await userEvent.keyboard('{Enter}');

    expect(textbox).toHaveTextContent('@Alex Engineer');
    expect(textbox).toHaveFocus();
    expect(screen.getByRole('status', {name: 'Editor value'})).toHaveTextContent(
      '@Alex Engineer |user:2'
    );
  });

  it('dismisses suggestions without changing the draft', async () => {
    render(<ControlledComposer />, {wrapper: ComposerProviders});

    const textbox = getEditor();
    await userEvent.type(textbox, '@al');
    expect(
      await screen.findByRole('listbox', {name: 'Members suggestions'})
    ).toBeVisible();
    await userEvent.keyboard('{Escape}');

    expect(textbox).toHaveTextContent('@al');
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
  });

  it('filters a large suggestion list and selects a matching mention', async () => {
    const height = jest
      .spyOn(HTMLElement.prototype, 'offsetHeight', 'get')
      .mockReturnValue(200);
    const suggestions = Array.from({length: 50}, (_, index) => ({
      id: `user:${index}`,
      label: `Person${index}`,
    }));
    const source: TestComposerSource = {
      ...MEMBER_SOURCE,
      getSuggestions: query =>
        suggestions.filter(suggestion => suggestion.label.includes(query)),
    };

    render(<ControlledComposer sources={[source]} />, {wrapper: ComposerProviders});
    const textbox = getEditor();
    await userEvent.type(textbox, '@');
    expect(await screen.findByRole('option', {name: 'Person0'})).toBeVisible();
    expect(screen.queryByRole('option', {name: 'Person49'})).not.toBeInTheDocument();

    await userEvent.keyboard('Person49');
    await screen.findByRole('option', {name: 'Person49'});
    await userEvent.keyboard('{Enter}');

    expect(screen.getByRole('status', {name: 'Editor value'})).toHaveTextContent(
      '@Person49 |user:49'
    );
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
    height.mockRestore();
  });

  it('selects the current suggestion with Tab', async () => {
    render(<ControlledComposer />, {wrapper: ComposerProviders});

    const textbox = getEditor();
    await userEvent.type(textbox, '@ali');
    await screen.findByRole('option', {name: 'Alice Example'});
    await userEvent.keyboard('{Tab}');

    expect(textbox).toHaveTextContent('@Alice Example');
    expect(textbox).toHaveFocus();
  });

  it('deletes a mention as one unit and restores it with undo', async () => {
    render(<ControlledComposer />, {wrapper: ComposerProviders});

    const textbox = getEditor();
    await userEvent.type(textbox, '@ali');
    await screen.findByRole('option', {name: 'Alice Example'});
    await userEvent.keyboard('{Enter}');
    expect(getEditorValue()).toHaveTextContent('@Alice Example |user:1');

    await userEvent.keyboard('{Backspace}{Backspace}');
    expect(getEditorValue()).toHaveTextContent(/^\|$/);
    expect(textbox.querySelector('[data-mention]')).not.toBeInTheDocument();

    await userEvent.keyboard('{Control>}z{/Control}');
    expect(getEditorValue()).toHaveTextContent(/^@Alice Example\|user:1$/);
    expect(within(textbox).getByText('@Alice Example')).toBeVisible();
  });

  it('does not let typing edit the text of a mention', async () => {
    render(
      <ControlledComposer
        initialValue="@Alice Example"
        initialMentions={[
          {id: 'user:1', sourceId: 'members', start: 0, end: 14, text: '@Alice Example'},
        ]}
      />,
      {wrapper: ComposerProviders}
    );

    const textbox = getEditor();
    expect(textbox.querySelector('[data-mention]')).toHaveAttribute(
      'contenteditable',
      'false'
    );
    await userEvent.click(textbox);
    placeCaret(textbox);
    await userEvent.keyboard(' thanks');

    expect(getEditorValue()).toHaveTextContent('@Alice Example thanks|user:1');
  });

  it('places the caret beside a clicked mention', async () => {
    render(
      <ControlledComposer
        initialValue="Ask @Alice Example"
        initialMentions={[
          {id: 'user:1', sourceId: 'members', start: 4, end: 18, text: '@Alice Example'},
        ]}
      />,
      {wrapper: ComposerProviders}
    );

    const mention = getEditor().querySelector('[data-mention]');
    if (!(mention instanceof HTMLElement)) {
      throw new Error('Expected a rendered mention');
    }
    jest
      .spyOn(mention, 'getBoundingClientRect')
      .mockReturnValue(DOMRect.fromRect({x: 100, y: 0, width: 80, height: 20}));

    await userEvent.pointer({
      target: mention,
      coords: {clientX: 170, clientY: 10},
      keys: '[MouseLeft]',
    });
    await userEvent.keyboard('!');
    expect(getEditorValue()).toHaveTextContent('Ask @Alice Example!|user:1');

    await userEvent.pointer({
      target: mention,
      coords: {clientX: 110, clientY: 10},
      keys: '[MouseLeft]',
    });
    await userEvent.keyboard('?');
    expect(getEditorValue()).toHaveTextContent('Ask ?@Alice Example!|user:1');
  });

  it('renders mentions with the source renderer', async () => {
    render(
      <ControlledComposer
        sources={[
          {
            ...MEMBER_SOURCE,
            renderMention: mention => (
              <span data-test-id="mention-chip">
                <img alt="" src="avatar.png" />
                {mention.text}
              </span>
            ),
          },
        ]}
      />,
      {wrapper: ComposerProviders}
    );

    const textbox = getEditor();
    await userEvent.type(textbox, '@ali');
    await userEvent.keyboard('{Enter}');

    const chip = within(textbox).getByTestId('mention-chip');
    expect(chip).toHaveTextContent('@Alice Example');
    expect(chip.closest('[data-mention]')).toHaveAttribute('contenteditable', 'false');
    expect(getEditorValue()).toHaveTextContent('@Alice Example |user:1');
  });

  it('lets a mention swap or remove itself as an undoable edit', async () => {
    render(
      <ControlledComposer
        initialValue="Ask @Alice Example today"
        initialMentions={[
          {id: 'user:1', sourceId: 'members', start: 4, end: 18, text: '@Alice Example'},
        ]}
        sources={[
          {
            ...MEMBER_SOURCE,
            renderMention: (mention, actions) => (
              <span>
                {mention.text}
                <button
                  type="button"
                  onClick={() =>
                    actions.replace({
                      id: 'user:2',
                      sourceId: 'members',
                      text: '@Alex Engineer',
                    })
                  }
                >
                  Swap {mention.text}
                </button>
                <button type="button" onClick={() => actions.remove()}>
                  Remove {mention.text}
                </button>
              </span>
            ),
          },
        ]}
      />,
      {wrapper: ComposerProviders}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Swap @Alice Example'}));
    expect(getEditorValue()).toHaveTextContent('Ask @Alex Engineer today|user:2');

    await userEvent.click(screen.getByRole('button', {name: 'Remove @Alex Engineer'}));
    expect(getEditorValue()).toHaveTextContent('Ask today|');
    expect(getEditor()).toHaveFocus();

    await userEvent.keyboard('{Control>}z{/Control}');
    expect(getEditorValue()).toHaveTextContent('Ask @Alex Engineer today|user:2');
    await userEvent.keyboard('{Control>}z{/Control}');
    expect(getEditorValue()).toHaveTextContent('Ask @Alice Example today|user:1');
  });

  it('leaves typing into a control inside a mention to that control', async () => {
    render(
      <ControlledComposer
        initialValue="Ask @Alice Example"
        initialMentions={[
          {id: 'user:1', sourceId: 'members', start: 4, end: 18, text: '@Alice Example'},
        ]}
        sources={[
          {
            ...MEMBER_SOURCE,
            renderMention: mention => (
              <span>
                {mention.text}
                <input aria-label="Search people" />
              </span>
            ),
          },
        ]}
      />,
      {wrapper: ComposerProviders}
    );

    await userEvent.click(getEditor());
    placeCaret(getEditor(), 'Ask @Alice Example'.length);
    const search = screen.getByRole('textbox', {name: 'Search people'});
    await userEvent.type(search, 'alex{Backspace}{Enter}');

    expect(search).toHaveValue('ale');
    expect(getEditorValue()).toHaveTextContent('Ask @Alice Example|user:1');
  });

  it('inserts line breaks with Enter when suggestions are closed', async () => {
    render(<ControlledComposer />, {wrapper: ComposerProviders});

    await userEvent.type(getEditor(), 'first{Enter}second{Shift>}{Enter}{/Shift}third');

    expect(getEditorValue()).toHaveTextContent(/^first\nsecond\nthird\|$/, {
      normalizeWhitespace: false,
    });
  });

  it('restores multiline values with mentions on separate lines', () => {
    const text = 'First line\n@Alice Example\nlast';
    render(
      <ControlledComposer
        initialValue={text}
        initialMentions={[
          {id: 'user:1', sourceId: 'members', start: 11, end: 25, text: '@Alice Example'},
        ]}
      />,
      {wrapper: ComposerProviders}
    );

    expect(getEditorValue()).toHaveTextContent(`${text}|user:1`, {
      normalizeWhitespace: false,
    });
    expect(getEditor().querySelectorAll('br')).toHaveLength(2);
  });

  it('renders a stale mention range as plain text', () => {
    render(
      <ControlledComposer
        initialValue="Hello @Alice"
        initialMentions={[
          {id: 'user:1', sourceId: 'members', start: 6, end: 20, text: '@Alice Example'},
        ]}
      />,
      {wrapper: ComposerProviders}
    );

    expect(getEditor()).toHaveTextContent('Hello @Alice');
    expect(getEditor().querySelector('[data-mention]')).not.toBeInTheDocument();
  });

  it('applies external value changes', () => {
    const renderComposer = (value: ComposerValue) => (
      <Composer
        aria-label="Comment"
        plugins={[MENTION_PLUGIN]}
        value={value}
        onChange={jest.fn()}
      />
    );
    const {rerender} = render(renderComposer({text: 'Draft', mentions: []}), {
      wrapper: ComposerProviders,
    });

    rerender(
      renderComposer({
        text: 'Hi @Alice Example',
        mentions: [
          {id: 'user:1', sourceId: 'members', start: 3, end: 17, text: '@Alice Example'},
        ],
      })
    );

    expect(getEditor()).toHaveTextContent('Hi @Alice Example');
    expect(getEditor().querySelector('[data-mention]')).toHaveTextContent(
      '@Alice Example'
    );
  });

  it('renders a restored structured mention on the first render', () => {
    const suggestion = {id: 'user:1', label: 'Alice Example'};
    const restoredMention: Mention = {
      id: suggestion.id,
      sourceId: 'members',
      start: 14,
      end: 28,
      text: '@Alice Example',
    };

    render(
      <ControlledComposer
        initialValue="Continue with @Alice Example"
        initialMentions={[restoredMention]}
      />,
      {wrapper: ComposerProviders}
    );

    const textbox = getEditor();
    expect(textbox).toHaveTextContent('Continue with @Alice Example');
    expect(
      within(textbox).getByText('@Alice Example').closest('[data-mention]')
    ).toHaveAttribute('contenteditable', 'false');
    expect(screen.getByRole('status', {name: 'Editor value'})).toHaveTextContent(
      'Continue with @Alice Example|user:1'
    );
  });

  it('groups suggestions from sources sharing a trigger', async () => {
    render(<ControlledComposer sources={[MEMBER_SOURCE, TEAM_SOURCE]} />, {
      wrapper: ComposerProviders,
    });

    const textbox = getEditor();
    await userEvent.type(textbox, '@a');

    expect(
      await screen.findByRole('listbox', {name: 'Members, Teams suggestions'})
    ).toBeVisible();
    expect(
      within(screen.getByRole('group', {name: 'Members'})).getByRole('option', {
        name: 'Alice Example',
      })
    ).toBeVisible();
    expect(screen.getByText('Enter to insert · Esc to close')).toBeVisible();
    const teamOption = within(screen.getByRole('group', {name: 'Teams'})).getByRole(
      'option',
      {name: '#infra-alerts'}
    );
    await userEvent.click(teamOption);

    expect(textbox).toHaveTextContent('#infra-alerts');
    expect(screen.getByRole('status', {name: 'Editor value'})).toHaveTextContent(
      '#infra-alerts |team:3'
    );
  });

  it('shows an empty state when a source has no matches', async () => {
    render(<ControlledComposer initialValue="@missing" />, {wrapper: ComposerProviders});
    await userEvent.click(getEditor());
    placeCaret(getEditor());
    expect(await screen.findByText('No suggestions found')).toBeVisible();
  });

  it('does not send when the pointer leaves visible suggestions', async () => {
    const onKeyDown = jest.fn();
    render(
      <Composer
        aria-label="Comment"
        plugins={[MENTION_PLUGIN]}
        value={{text: '@al', mentions: []}}
        onChange={() => {}}
        onKeyDown={onKeyDown}
      />,
      {wrapper: ComposerProviders}
    );

    const textbox = getEditor();
    await userEvent.click(textbox);
    placeCaret(textbox);
    const option = await screen.findByRole('option', {name: 'Alice Example'});
    await userEvent.hover(option);
    await userEvent.unhover(option);
    expect(textbox).not.toHaveAttribute('aria-activedescendant');
    expect(option).toBeVisible();
    onKeyDown.mockClear();

    await userEvent.keyboard('{Enter}');

    expect(onKeyDown).not.toHaveBeenCalled();
    expect(textbox).toHaveTextContent('@al');
  });

  it('only matches a restrictToStart trigger at the very start of the text', async () => {
    render(<ControlledComposer sources={[COMMAND_SOURCE]} initialValue="hi there " />, {
      wrapper: ComposerProviders,
    });

    const textbox = getEditor();
    await userEvent.click(textbox);
    placeCaret(textbox);
    await userEvent.keyboard('/new');

    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
  });

  it('shows restrictToStart suggestions when the trigger is the first character', async () => {
    render(<ControlledComposer sources={[COMMAND_SOURCE]} />, {
      wrapper: ComposerProviders,
    });

    const textbox = getEditor();
    await userEvent.type(textbox, '/sni');

    expect(await screen.findByRole('option', {name: '/snippet'})).toBeVisible();
  });

  it('runs onSelect to clear the editor instead of inserting text', async () => {
    render(
      <ControlledComposer
        sources={[COMMAND_SOURCE]}
        initialValue="/new @Alice Example"
        initialMentions={[
          {id: 'user:1', sourceId: 'members', text: '@Alice Example', start: 5, end: 19},
        ]}
      />,
      {wrapper: ComposerProviders}
    );

    const textbox = getEditor();
    await userEvent.click(textbox);
    placeCaret(textbox, 4);
    await userEvent.click(await screen.findByRole('option', {name: '/new'}));

    expect(textbox).toHaveTextContent(/^$/);
    expect(screen.getByRole('status', {name: 'Editor value'})).toHaveTextContent(/^\|$/);
    await userEvent.keyboard('Fresh');
    expect(textbox).toHaveTextContent('Fresh');
  });

  it('runs onSelect to insert a snippet at the trigger position', async () => {
    render(<ControlledComposer sources={[COMMAND_SOURCE]} />, {
      wrapper: ComposerProviders,
    });

    const textbox = getEditor();
    await userEvent.type(textbox, '/sni');
    await userEvent.click(await screen.findByRole('option', {name: '/snippet'}));

    expect(textbox).toHaveTextContent('Inserted snippet');
  });

  it('replaces only the selected trigger range with a synchronous action', async () => {
    render(
      <ControlledComposer
        sources={[{...COMMAND_SOURCE, restrictToStart: false}]}
        initialValue="Before /sni after"
      />,
      {wrapper: ComposerProviders}
    );
    const textbox = getEditor();
    await userEvent.click(textbox);
    placeCaret(textbox, 11);
    await userEvent.click(await screen.findByRole('option', {name: '/snippet'}));
    await userEvent.keyboard('here');

    expect(screen.getByRole('status', {name: 'Editor value'})).toHaveTextContent(
      'Before Inserted snippet here after|'
    );
  });

  it('allows repeating a command after clearing the editor', async () => {
    render(<ControlledComposer sources={[COMMAND_SOURCE]} />, {
      wrapper: ComposerProviders,
    });
    const textbox = getEditor();

    await userEvent.type(textbox, '/new');
    await screen.findByRole('option', {name: '/new'});
    await userEvent.keyboard('{Enter}');
    expect(textbox).toHaveTextContent(/^$/);

    await userEvent.keyboard('/new');
    expect(await screen.findByRole('option', {name: '/new'})).toBeVisible();
    await userEvent.keyboard('{Enter}');
    expect(textbox).toHaveTextContent(/^$/);
  });

  it('allows repeating a command after inserting a snippet', async () => {
    render(<ControlledComposer sources={[COMMAND_SOURCE]} />, {
      wrapper: ComposerProviders,
    });
    const textbox = getEditor();

    await userEvent.type(textbox, '/sni');
    await screen.findByRole('option', {name: '/snippet'});
    await userEvent.keyboard('{Enter}');
    expect(textbox).toHaveTextContent('Inserted snippet');

    await userEvent.keyboard('{Control>}a{/Control}/sni');
    expect(await screen.findByRole('option', {name: '/snippet'})).toBeVisible();
    await userEvent.keyboard('{Enter}');
    expect(textbox).toHaveTextContent('Inserted snippet');
  });

  it('excludes restricted sources from a shared trigger after other text', async () => {
    render(
      <ControlledComposer
        sources={[COMMAND_SOURCE, {...MEMBER_SOURCE, trigger: '/'}]}
        initialValue="hello "
      />,
      {wrapper: ComposerProviders}
    );
    await userEvent.click(getEditor());
    placeCaret(getEditor());
    await userEvent.keyboard('/');

    expect(await screen.findByRole('option', {name: 'Alice Example'})).toBeVisible();
    expect(screen.queryByRole('option', {name: '/new'})).not.toBeInTheDocument();
  });

  it('retains mentions and places the caret after an inserted snippet', async () => {
    const text = '/sni @Alice Example';
    render(
      <ControlledComposer
        sources={[COMMAND_SOURCE]}
        initialValue={text}
        initialMentions={[
          {id: 'user:1', sourceId: 'members', text: '@Alice Example', start: 5, end: 19},
        ]}
      />,
      {wrapper: ComposerProviders}
    );
    const textbox = getEditor();
    await userEvent.click(textbox);
    placeCaret(textbox, 4);
    await userEvent.click(await screen.findByRole('option', {name: '/snippet'}));
    await userEvent.keyboard('Here');

    expect(screen.getByRole('status', {name: 'Editor value'})).toHaveTextContent(
      'Inserted snippet Here @Alice Example|user:1'
    );
    expect(
      within(textbox).getByText('@Alice Example').closest('[data-mention]')
    ).toBeInTheDocument();
  });

  it('dismisses suggestions after an action that leaves the editor unchanged', async () => {
    const onSelect = jest.fn();
    render(<ControlledComposer sources={[{...COMMAND_SOURCE, onSelect}]} />, {
      wrapper: ComposerProviders,
    });
    const textbox = getEditor();
    await userEvent.type(textbox, '/new');
    expect(await screen.findByRole('option', {name: '/new'})).toBeVisible();
    await userEvent.keyboard('{Enter}');

    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(textbox).toHaveTextContent('/new');
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
  });

  it('does not trigger onKeyDown when Enter is pressed while popup is loading', async () => {
    const onKeyDown = jest.fn();
    const loadingSource: ComposerSource<PersonSuggestion> = {
      id: 'slow',
      label: 'Slow',
      trigger: '@',
      queryOptions: () => ({
        queryKey: ['test', 'loading'],
        queryFn: () => new Promise<readonly PersonSuggestion[]>(() => {}),
      }),
      getId: () => '',
      getText: () => '',
    };

    render(
      <Composer
        aria-label="Comment"
        plugins={makePlugins([loadingSource])}
        value={{text: '@que', mentions: []}}
        onChange={() => {}}
        onKeyDown={onKeyDown}
      />,
      {wrapper: ComposerProviders}
    );

    const textbox = getEditor();
    await userEvent.click(textbox);
    placeCaret(textbox);

    expect(await screen.findByText('Loading suggestions…')).toBeVisible();
    onKeyDown.mockClear();

    await userEvent.keyboard('{Enter}');
    expect(onKeyDown).not.toHaveBeenCalled();
  });

  it('blocks the IME confirming Enter after composition ends (Safari)', () => {
    const onChange = jest.fn();
    const onKeyDown = jest.fn((event: React.KeyboardEvent) => event.preventDefault());
    render(
      <Composer
        aria-label="Comment"
        plugins={[MENTION_PLUGIN]}
        value={{text: 'Draft', mentions: []}}
        onChange={onChange}
        onKeyDown={onKeyDown}
      />,
      {wrapper: ComposerProviders}
    );

    const textbox = getEditor();
    act(() => textbox.focus());
    placeCaret(textbox);
    composeAtEnd(textbox, '日本語');
    act(() => {
      textbox.dispatchEvent(
        new CompositionEvent('compositionend', {bubbles: true, data: '日本語'})
      );
    });
    onChange.mockClear();

    act(() => {
      textbox.dispatchEvent(
        new KeyboardEvent('keydown', {
          key: 'Enter',
          bubbles: true,
          cancelable: true,
          isComposing: false,
          keyCode: 229,
        })
      );
    });

    expect(onKeyDown).not.toHaveBeenCalled();
    expect(onChange).not.toHaveBeenCalled();

    act(() => {
      textbox.dispatchEvent(
        new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true})
      );
    });

    expect(onKeyDown).toHaveBeenCalledTimes(1);
  });
});

describe('Composer markdown', () => {
  it('formats markdown as it is typed and keeps the source as the value', async () => {
    render(<ControlledComposer markdown />, {wrapper: ComposerProviders});

    await userEvent.type(getEditor(), 'Fix **this** now');

    expect(getEditorValue()).toHaveTextContent('Fix **this** now|');
    expect(
      getEditor().querySelector('.composer-text-bold:not([data-composer-marker])')
    ).toHaveTextContent('this');
    expect(getEditor().querySelectorAll('[data-composer-marker]')).toHaveLength(2);
  });

  it('hides span markers once the caret leaves the span', async () => {
    render(<ControlledComposer markdown />, {wrapper: ComposerProviders});

    await userEvent.type(getEditor(), 'a `b`');
    const markers = () =>
      Array.from(getEditor().querySelectorAll('[data-composer-marker]'));
    expect(markers().every(marker => !marker.hasAttribute('data-hidden'))).toBe(true);

    await userEvent.type(getEditor(), ' c');
    expect(markers()).toHaveLength(2);
    expect(markers().every(marker => marker.hasAttribute('data-hidden'))).toBe(true);
  });

  it('continues and ends lists on a line break', async () => {
    render(<ControlledComposer markdown />, {wrapper: ComposerProviders});

    await userEvent.type(
      getEditor(),
      '1. one{Shift>}{Enter}{/Shift}two{Shift>}{Enter}{Enter}{/Shift}done'
    );

    expect(getEditorValue()).toHaveTextContent(/^1\. one\n2\. two\ndone\|$/, {
      normalizeWhitespace: false,
    });
  });

  it('keeps mentions intact inside formatted text', async () => {
    render(<ControlledComposer markdown />, {wrapper: ComposerProviders});

    await userEvent.type(getEditor(), '**ask @Ali');
    await userEvent.keyboard('{Enter}');
    await userEvent.type(getEditor(), 'now**');

    expect(getEditorValue()).toHaveTextContent('**ask @Alice Example now**|user:1');
    expect(getEditor().querySelector('[data-mention]')).toHaveTextContent(
      '@Alice Example'
    );
  });

  it('leaves markdown as plain text when the prop is off', async () => {
    render(<ControlledComposer />, {wrapper: ComposerProviders});

    await userEvent.type(getEditor(), 'Fix **this**');

    expect(getEditor().querySelector('[data-composer-marker]')).not.toBeInTheDocument();
  });
});
