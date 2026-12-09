import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {ArithmeticBuilder} from 'sentry/components/arithmeticBuilder';
import {FieldKind, getFieldDefinition} from 'sentry/utils/fields';

const aggregations = ['avg', 'sum', 'count', 'count_unique'];

const functionArguments = [
  {name: 'span.duration', kind: FieldKind.MEASUREMENT},
  {name: 'span.self_time', kind: FieldKind.MEASUREMENT},
  {name: 'span.op', kind: FieldKind.TAG},
  {name: 'span.description', kind: FieldKind.TAG},
];

const getSpanFieldDefinition = (key: string) => {
  const argument = functionArguments.find(
    functionArgument => functionArgument.name === key
  );
  return getFieldDefinition(key, 'span', argument?.kind);
};

function ArithmeticBuilderWrapper({
  expression,
  references,
  menuPresentation,
}: {
  expression: string;
  menuPresentation?: 'floating' | 'panel';
  references?: Set<string>;
}) {
  return (
    <ArithmeticBuilder
      aggregations={aggregations}
      functionArguments={functionArguments}
      getFieldDefinition={getSpanFieldDefinition}
      expression={expression}
      references={references}
      menuPresentation={menuPresentation}
    />
  );
}

function getTokenRows() {
  const tokenGrid = screen.getByRole('grid', {name: 'Enter an equation'});
  return within(tokenGrid)
    .getAllByRole('row')
    .filter(row => row.closest('[role="grid"]') === tokenGrid);
}

describe('ArithmeticBuilder', () => {
  it('navigates between tokens with arrow keys', async () => {
    const expression = '( sum(span.duration) + count(span.self_time) )';
    render(<ArithmeticBuilderWrapper expression={expression} />);

    expect(getTokenRows()).toHaveLength(11);

    // the combobox inside the free text tokens will get the focus
    const freeTextTokens = screen.queryAllByRole('combobox', {name: 'Add a term'});
    expect(freeTextTokens).toHaveLength(6);

    // the delete button inside the parenthesis and operation tokens will get the focus
    const openParenToken = screen.queryByRole('gridcell', {name: 'Delete left'});
    const closeParenToken = screen.queryByRole('gridcell', {name: 'Delete right'});
    const addOpToken = screen.queryByRole('gridcell', {name: 'Delete +'});

    // the combobox inside the function tokens will get the focus
    const functionTokens = screen.queryAllByRole('combobox', {
      name: 'Select an attribute',
    });
    expect(functionTokens).toHaveLength(2);

    const tokens = [
      freeTextTokens[0]!,
      openParenToken,
      freeTextTokens[1]!,
      functionTokens[0]!,
      freeTextTokens[2]!,
      addOpToken,
      freeTextTokens[3]!,
      functionTokens[1]!,
      freeTextTokens[4]!,
      closeParenToken,
      freeTextTokens[5]!,
    ];

    let i = tokens.length - 1;
    const focus = () => expect(tokens[i]).toHaveFocus();

    await userEvent.click(tokens[i]!);
    await waitFor(focus);

    // shift focus all the way to the left
    while (i > 0) {
      i -= 1;
      await userEvent.keyboard('{ArrowLeft}');
      await waitFor(focus);
    }

    // then shift focus all the way to the left
    while (i < tokens.length - 1) {
      i += 1;
      await userEvent.keyboard('{ArrowRight}');
      await waitFor(focus);
    }

    await waitFor(() => expect(screen.queryAllByRole('row')).toHaveLength(1));
  }, 20_000);

  it('navigates between tokens with arrow keys with multi param functions', async () => {
    const expression = 'count_if(span.op,equals,db)';
    render(<ArithmeticBuilderWrapper expression={expression} />);

    expect(getTokenRows()).toHaveLength(3);

    // the combobox inside the free text tokens will get the focus
    const freeTextTokens = screen.queryAllByRole('combobox', {name: 'Add a term'});
    expect(freeTextTokens).toHaveLength(2);

    // the combobox inside the function tokens will get the focus
    const functionTokens = screen.queryAllByRole('combobox', {
      name: 'Select an attribute',
    });
    expect(functionTokens).toHaveLength(1);

    const tokens = [freeTextTokens[0]!, functionTokens[0]!, freeTextTokens[1]!];

    const secondArgToken = screen.queryAllByRole('combobox', {name: 'Select an option'});
    const thirdArgToken = screen.queryAllByRole('textbox', {name: 'Add a value'});
    const argTokens = [functionTokens[0]!, secondArgToken[0]!, thirdArgToken[0]!];

    const focus = (i: number) => expect(tokens[i]).toHaveFocus();
    const argFocus = (i: number) => expect(argTokens[i]).toHaveFocus();
    await userEvent.click(tokens[2]!);

    await waitFor(() => focus(2));

    await userEvent.keyboard('{ArrowLeft}');
    await waitFor(() => focus(1));

    await userEvent.keyboard('{ArrowLeft}');
    await waitFor(() => focus(0));

    // Shifts focus to argument tokens
    await userEvent.keyboard('{ArrowRight}');
    await waitFor(() => argFocus(0));

    await userEvent.keyboard('{ArrowRight}');
    await waitFor(() => argFocus(1));

    await userEvent.keyboard('{ArrowRight}');
    await waitFor(() => argFocus(2));

    // Back to free text
    await userEvent.keyboard('{ArrowRight}');
    await waitFor(() => focus(2));

    await waitFor(() => expect(screen.queryAllByRole('row')).toHaveLength(1));
  }, 20_000);

  it('can delete tokens with backspace', async () => {
    const expression = '( sum(span.duration) + count_if(span.op,equals,db))';
    render(<ArithmeticBuilderWrapper expression={expression} />);

    expect(getTokenRows()).toHaveLength(11);

    // the combobox inside the free text tokens will get the focus
    const freeTextTokens = screen.queryAllByRole('combobox', {name: 'Add a term'});
    expect(freeTextTokens).toHaveLength(6);

    // the delete button inside the parenthesis and operation tokens will get the focus
    const openParenToken = screen.queryByRole('gridcell', {name: 'Delete left'});
    const closeParenToken = screen.queryByRole('gridcell', {name: 'Delete right'});
    const addOpToken = screen.queryByRole('gridcell', {name: 'Delete +'});

    const sumToken = screen.getByRole('button', {
      name: 'Remove function sum(span.duration)',
    });
    const countIfToken = screen.getByRole('button', {
      name: 'Remove function count_if(span.op,equals,db)',
    });

    const tokens = [
      freeTextTokens[0]!,
      openParenToken,
      freeTextTokens[1]!,
      sumToken,
      freeTextTokens[2]!,
      addOpToken,
      freeTextTokens[3]!,
      countIfToken,
      freeTextTokens[4]!,
      closeParenToken,
      freeTextTokens[5]!,
    ];

    let i = tokens.length - 1;
    const focus = () => expect(tokens[i]).toHaveFocus();
    const presence = () => expect(tokens[i]).toBeInTheDocument();
    const deletion = () => expect(tokens[i]).not.toBeInTheDocument();

    await userEvent.click(tokens[i]!);
    await waitFor(focus);

    while (i > 0) {
      i -= 1;
      await waitFor(presence);
      await userEvent.keyboard('{Backspace}');
      await waitFor(focus);
      await userEvent.keyboard('{Backspace}');
      await waitFor(deletion);

      i -= 1;
      await waitFor(focus);
    }

    expect(screen.getAllByRole('row')).toHaveLength(1);
  });

  it('selects a reference without opening its menu when pressing Backspace after it', async () => {
    render(
      <ArithmeticBuilderWrapper expression="A + B" references={new Set(['A', 'B'])} />
    );

    await userEvent.click(screen.getAllByRole('combobox', {name: 'Add a term'}).at(-1)!);
    await userEvent.keyboard('{Escape}{Backspace}');

    expect(screen.getByRole('button', {name: 'Remove reference B'})).toHaveFocus();
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'B'})).toBeInTheDocument();
  });

  it('deletes a reference when pressing Backspace twice after it', async () => {
    render(
      <ArithmeticBuilderWrapper expression="A + B" references={new Set(['A', 'B'])} />
    );

    await userEvent.click(screen.getAllByRole('combobox', {name: 'Add a term'}).at(-1)!);
    await userEvent.keyboard('{Backspace}{Backspace}');

    expect(screen.queryByRole('row', {name: 'B'})).not.toBeInTheDocument();
    expect(screen.getAllByRole('combobox', {name: 'Add a term'}).at(-1)).toHaveFocus();
  });

  it('selects a function without opening its menu when pressing Backspace after it', async () => {
    render(<ArithmeticBuilderWrapper expression="sum(span.duration)" />);

    await userEvent.click(screen.getAllByRole('combobox', {name: 'Add a term'}).at(-1)!);
    await userEvent.keyboard('{Escape}{Backspace}');

    expect(
      screen.getByRole('button', {name: 'Remove function sum(span.duration)'})
    ).toHaveFocus();
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'sum(span.duration)'})).toBeInTheDocument();
  });

  it('deletes a function when pressing Backspace twice after it', async () => {
    render(<ArithmeticBuilderWrapper expression="sum(span.duration)" />);

    await userEvent.click(screen.getAllByRole('combobox', {name: 'Add a term'}).at(-1)!);
    await userEvent.keyboard('{Backspace}{Backspace}');

    expect(
      screen.queryByRole('row', {name: 'sum(span.duration)'})
    ).not.toBeInTheDocument();
    expect(screen.getByRole('combobox', {name: 'Add a term'})).toHaveFocus();
  });

  it('moves to the term before a selected reference when pressing ArrowLeft', async () => {
    render(
      <ArithmeticBuilderWrapper expression="A + B" references={new Set(['A', 'B'])} />
    );

    const terms = screen.getAllByRole('combobox', {name: 'Add a term'});
    await userEvent.click(terms.at(-1)!);
    await userEvent.keyboard('{Escape}{Backspace}{ArrowLeft}');

    expect(terms.at(-2)).toHaveFocus();
  });

  it('moves to the term after a selected reference when pressing ArrowRight', async () => {
    render(
      <ArithmeticBuilderWrapper expression="A + B" references={new Set(['A', 'B'])} />
    );

    const terms = screen.getAllByRole('combobox', {name: 'Add a term'});
    await userEvent.click(terms.at(-1)!);
    await userEvent.keyboard('{Escape}{Backspace}{ArrowRight}');

    expect(terms.at(-1)).toHaveFocus();
  });

  it('opens the reference input when pressing ArrowLeft after a reference', async () => {
    render(
      <ArithmeticBuilderWrapper expression="A + B" references={new Set(['A', 'B'])} />
    );

    await userEvent.click(screen.getAllByRole('combobox', {name: 'Add a term'}).at(-1)!);
    await userEvent.keyboard('{ArrowLeft}');

    expect(
      screen.getAllByRole('combobox', {name: 'Select a reference'}).at(-1)
    ).toHaveFocus();
  });

  it('can delete tokens with delete', async () => {
    const expression = '( sum(span.duration) + count_if(span.op,equals,db) )';
    render(<ArithmeticBuilderWrapper expression={expression} />);

    await waitFor(() => {
      expect(getTokenRows()).toHaveLength(11);
    });

    // the combobox inside the free text tokens will get the focus
    const freeTextTokens = screen.getAllByRole('combobox', {name: 'Add a term'});
    expect(freeTextTokens).toHaveLength(6);

    const firstFreeText = () =>
      screen.getAllByRole('combobox', {name: 'Add a term'}).at(0)!;

    // Because we're deleting tokens from the start, we cannot get them
    // up front as they will change as we delete. We have to get the
    // element once we reach that position.
    const tokens: Array<{
      focus: () => HTMLElement | null;
      gone: () => HTMLElement | null;
    }> = [
      {focus: firstFreeText, gone: firstFreeText},
      {
        focus: () => screen.queryByRole('gridcell', {name: 'Delete left'}),
        gone: () => screen.queryByRole('gridcell', {name: 'Delete left'}),
      },
      {focus: firstFreeText, gone: firstFreeText},
      {
        focus: () => screen.queryByPlaceholderText('span.duration'),
        gone: () => screen.queryByRole('row', {name: 'sum(span.duration)'}),
      },
      {focus: firstFreeText, gone: firstFreeText},
      {
        focus: () => screen.queryByRole('gridcell', {name: 'Delete +'}),
        gone: () => screen.queryByRole('gridcell', {name: 'Delete +'}),
      },
      {focus: firstFreeText, gone: firstFreeText},
      {
        focus: () => screen.queryByPlaceholderText('span.op'),
        gone: () => screen.queryByRole('row', {name: 'count_if(span.op,equals,db)'}),
      },
      {focus: firstFreeText, gone: firstFreeText},
      {
        focus: () => screen.queryByRole('gridcell', {name: 'Delete right'}),
        gone: () => screen.queryByRole('gridcell', {name: 'Delete right'}),
      },
      {focus: firstFreeText, gone: firstFreeText},
    ];

    let i = 0;
    const focus = () => expect(tokens[i]!.focus()).toHaveFocus();
    const focus0 = () => expect(tokens[0]!.focus()).toHaveFocus();
    const deletion = () => expect(tokens[i]!.gone()).not.toBeInTheDocument();

    await userEvent.click(tokens[i]!.focus()!);
    await waitFor(focus);

    while (i < tokens.length - 1) {
      i += 1;

      await waitFor(focus0);
      await userEvent.keyboard('{Delete}');
      await waitFor(focus);
      await userEvent.keyboard('{Delete}');
      await waitFor(deletion);

      i += 1;
    }

    expect(screen.getAllByRole('row')).toHaveLength(1);
  });

  it('deleting a function keeps the following function arguments', async () => {
    const expression = 'sum(span.duration) + count_if(span.op,equals,db)';
    render(<ArithmeticBuilderWrapper expression={expression} />);

    const sumRow = await screen.findByRole('row', {name: 'sum(span.duration)'});
    await userEvent.click(
      within(sumRow).getByRole('button', {name: 'Remove function sum(span.duration)'})
    );

    expect(
      screen.queryByRole('row', {name: 'sum(span.duration)'})
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole('row', {name: 'count_if(span.op,equals,db)'})
    ).toBeInTheDocument();
  });

  it('deleting a middle literal does not shift remaining literal values', async () => {
    const expression = 'A + 1 + 2 + 3';
    render(
      <ArithmeticBuilderWrapper expression={expression} references={new Set(['A'])} />
    );

    // Find the delete button for literal "1"
    const deleteButton = screen.getByRole('button', {name: 'Remove literal 1'});
    await userEvent.click(deleteButton);

    // After deleting "1", the remaining literals should show "2" and "3"
    expect(screen.getByDisplayValue('2')).toBeInTheDocument();
    expect(screen.getByDisplayValue('3')).toBeInTheDocument();
    expect(screen.queryByDisplayValue('1')).not.toBeInTheDocument();
  });

  it('throws when provided invalid references', () => {
    expect(() => {
      render(
        <ArithmeticBuilderWrapper expression="A + B" references={new Set(['!invalid'])} />
      );
    }).toThrow('Invalid reference: !invalid');
  });

  it('keeps suggestions in the same panel as the input', async () => {
    render(<ArithmeticBuilderWrapper expression="" menuPresentation="panel" />);

    const panel = screen.getByTestId('arithmetic-builder-panel');
    await userEvent.click(screen.getByTestId('arithmetic-builder-input'));

    const listbox = await screen.findByRole('listbox');
    expect(panel).toContainElement(listbox);
    expect(panel).toContainElement(screen.getByTestId('arithmetic-builder-input'));
  });

  it('closes equation suggestions when focusing another token in panel mode', async () => {
    render(
      <ArithmeticBuilderWrapper
        expression="avg(span.duration)"
        menuPresentation="panel"
      />
    );

    const trailingInput = screen.getAllByRole('combobox', {name: 'Add a term'}).at(-1)!;
    await userEvent.click(trailingInput);
    expect(await screen.findByRole('listbox')).toBeInTheDocument();

    await userEvent.click(
      screen.getByRole('combobox', {name: 'Select an attribute', hidden: true})
    );

    expect(screen.getAllByRole('listbox')).toHaveLength(1);
  });

  it.each(['padding', 'gap'])(
    'preserves equation editing when clicking panel %s',
    async target => {
      render(<ArithmeticBuilderWrapper expression="" menuPresentation="panel" />);

      const input = screen.getByTestId('arithmetic-builder-input');
      await userEvent.click(input);
      await userEvent.type(input, 'avg');
      const option = await screen.findByRole('option', {name: 'avg'});

      const panel = screen.getByTestId('arithmetic-builder-panel');
      const chrome =
        target === 'gap' ? panel.querySelector('[data-query-builder-menu]')! : panel;
      await userEvent.click(chrome);

      expect(input).toHaveFocus();
      expect(input).toHaveValue('avg');
      expect(option).toBeInTheDocument();

      await userEvent.click(option);
      expect(
        await screen.findByRole('row', {name: 'avg(span.duration)'})
      ).toBeInTheDocument();
    }
  );
});
