import {
  fireEvent,
  render,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {EquationBuilder} from 'sentry/views/explore/metrics/equationBuilder';

describe('EquationBuilder', () => {
  it('takes an equation and represents the equation using the provided reference map', async () => {
    const expression = 'count(metricA) + sum(metricB)';
    const referenceMap = {A: 'count(metricA)', F: 'sum(metricB)'};

    render(
      <EquationBuilder
        expression={expression}
        referenceMap={referenceMap}
        handleExpressionChange={() => {}}
      />
    );

    const tokens = await screen.findAllByRole('row');

    // tokens are flanked by empty text nodes for cursor movement,
    // and '+' is encoded as 'op:0'
    expect(tokens.map(token => token.getAttribute('aria-label'))).toEqual([
      '',
      'A',
      '',
      'op:0',
      '',
      'F',
      '',
    ]);
  });

  it('calls the handleExpressionChange callback when the builder is blurred', async () => {
    const expression = '';

    const handleExpressionChange = jest.fn();

    render(
      <EquationBuilder
        expression={expression}
        referenceMap={{A: 'count(value,metricA,distribution,none)'}}
        handleExpressionChange={handleExpressionChange}
      />
    );

    // Typing the reference de-references it into the metric call
    await userEvent.type(
      await screen.findByRole('combobox', {name: 'Add a term'}),
      'A * 2'
    );
    await userEvent.click(document.body);

    expect(handleExpressionChange).toHaveBeenCalledTimes(1);
    expect(handleExpressionChange).toHaveBeenCalledWith(
      expect.objectContaining({text: 'count(value,metricA,distribution,none) * 2'}),
      'A * 2'
    );
  });

  it('does not call the handleExpressionChange callback when the builder is still focused', async () => {
    const handleExpressionChange = jest.fn();

    render(
      <EquationBuilder
        expression=""
        referenceMap={{
          A: 'count(value,metricA,distribution,none)',
          B: 'sum(value,metricB,distribution,none)',
        }}
        handleExpressionChange={handleExpressionChange}
      />
    );

    await userEvent.type(
      await screen.findByRole('combobox', {name: 'Add a term'}),
      'A + B '
    );

    expect(handleExpressionChange).not.toHaveBeenCalled();
  });

  it('does not call the handleExpressionChange callback when Backspace deletes a token', async () => {
    const handleExpressionChange = jest.fn();

    render(
      <EquationBuilder
        expression="count(value,metricA,distribution,none) + sum(value,metricB,distribution,none)"
        referenceMap={{
          A: 'count(value,metricA,distribution,none)',
          B: 'sum(value,metricB,distribution,none)',
        }}
        handleExpressionChange={handleExpressionChange}
      />
    );

    const inputs = await screen.findAllByRole('combobox', {name: 'Add a term'});
    await userEvent.click(inputs[inputs.length - 1]!);
    await userEvent.keyboard('{Backspace}{Backspace}');

    expect(handleExpressionChange).not.toHaveBeenCalled();
  });

  it('calls the handleExpressionChange callback with an invalid expression when the builder is blurred', async () => {
    const handleExpressionChange = jest.fn();

    render(
      <EquationBuilder
        expression=""
        referenceMap={{A: 'count(value,metricA,distribution,none)'}}
        handleExpressionChange={handleExpressionChange}
      />
    );

    await userEvent.type(
      await screen.findByRole('combobox', {name: 'Add a term'}),
      'A + '
    );
    await userEvent.click(document.body);

    expect(handleExpressionChange).toHaveBeenCalledWith(
      expect.objectContaining({text: 'count(value,metricA,distribution,none) +'}),
      'A +'
    );
  });

  it('calls the handleExpressionChange callback when a menu option is selected and the builder is blurred', async () => {
    const handleExpressionChange = jest.fn();

    render(
      <EquationBuilder
        expression=""
        referenceMap={{
          A: 'count(value,metricA,distribution,none)',
          B: 'sum(value,metricB,distribution,none)',
        }}
        handleExpressionChange={handleExpressionChange}
      />
    );

    await userEvent.type(
      await screen.findByRole('combobox', {name: 'Add a term'}),
      'A + '
    );
    await userEvent.click(await screen.findByRole('option', {name: 'B'}));
    await userEvent.click(document.body);

    expect(handleExpressionChange).toHaveBeenCalledTimes(1);
    expect(handleExpressionChange).toHaveBeenCalledWith(
      expect.objectContaining({
        text: 'count(value,metricA,distribution,none) + sum(value,metricB,distribution,none)',
      }),
      'A + B'
    );
  });

  it('calls the handleExpressionChange callback when the builder is edited without focus', async () => {
    const handleExpressionChange = jest.fn();

    render(
      <EquationBuilder
        expression="count(value,metricA,distribution,none) + sum(value,metricB,distribution,none)"
        referenceMap={{
          A: 'count(value,metricA,distribution,none)',
          B: 'sum(value,metricB,distribution,none)',
        }}
        handleExpressionChange={handleExpressionChange}
      />
    );

    fireEvent.click(await screen.findByRole('button', {name: 'Remove reference B'}));

    await waitFor(() =>
      expect(handleExpressionChange).toHaveBeenCalledWith(
        expect.objectContaining({text: 'count(value,metricA,distribution,none) +'}),
        'A +'
      )
    );
  });

  it('calls the handleExpressionChange callback when a deleted token takes focus with it', async () => {
    const handleExpressionChange = jest.fn();

    render(
      <EquationBuilder
        expression="count(value,metricA,distribution,none) * 2"
        referenceMap={{A: 'count(value,metricA,distribution,none)'}}
        handleExpressionChange={handleExpressionChange}
      />
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Remove literal 2'}));

    await waitFor(() =>
      expect(handleExpressionChange).toHaveBeenCalledWith(
        expect.objectContaining({text: 'count(value,metricA,distribution,none) *'}),
        'A *'
      )
    );
  });

  it('calls the handleExpressionChange callback when Enter is pressed with the menu open', async () => {
    const handleExpressionChange = jest.fn();

    render(
      <EquationBuilder
        expression=""
        referenceMap={{
          A: 'count(value,metricA,distribution,none)',
          B: 'sum(value,metricB,distribution,none)',
        }}
        handleExpressionChange={handleExpressionChange}
      />
    );

    await userEvent.type(
      await screen.findByRole('combobox', {name: 'Add a term'}),
      'A + B {Enter}'
    );

    expect(handleExpressionChange).toHaveBeenCalledTimes(1);
    expect(handleExpressionChange).toHaveBeenCalledWith(
      expect.objectContaining({
        text: 'count(value,metricA,distribution,none) + sum(value,metricB,distribution,none)',
      }),
      'A + B'
    );
  });

  it('calls the handleExpressionChange callback when Enter is pressed with the menu closed', async () => {
    const handleExpressionChange = jest.fn();

    render(
      <EquationBuilder
        expression=""
        referenceMap={{
          A: 'count(value,metricA,distribution,none)',
          B: 'sum(value,metricB,distribution,none)',
        }}
        handleExpressionChange={handleExpressionChange}
      />
    );

    await userEvent.type(
      await screen.findByRole('combobox', {name: 'Add a term'}),
      'A + B {Escape}{Enter}'
    );

    expect(handleExpressionChange).toHaveBeenCalledTimes(1);
    expect(handleExpressionChange).toHaveBeenCalledWith(
      expect.objectContaining({
        text: 'count(value,metricA,distribution,none) + sum(value,metricB,distribution,none)',
      }),
      'A + B'
    );
  });

  it('does not call the handleExpressionChange callback when Enter selects a menu option', async () => {
    const handleExpressionChange = jest.fn();

    render(
      <EquationBuilder
        expression=""
        referenceMap={{
          A: 'count(value,metricA,distribution,none)',
          B: 'sum(value,metricB,distribution,none)',
        }}
        handleExpressionChange={handleExpressionChange}
      />
    );

    await userEvent.type(
      await screen.findByRole('combobox', {name: 'Add a term'}),
      'A + {ArrowDown}{Enter}'
    );

    expect(handleExpressionChange).not.toHaveBeenCalled();
  });

  it('allows the expression to be cleared', async () => {
    const expression = 'count(value,metricA,distribution,none)';
    const handleExpressionChange = jest.fn();

    render(
      <EquationBuilder
        expression={expression}
        referenceMap={{A: 'count(value,metricA,distribution,none)'}}
        handleExpressionChange={handleExpressionChange}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Remove reference A'}));
    await userEvent.click(document.body);

    expect(handleExpressionChange).toHaveBeenCalledWith(
      expect.objectContaining({text: ''}),
      ''
    );
  });

  it('submits an empty expression when the user types a bunch of spaces', async () => {
    const handleExpressionChange = jest.fn();

    render(
      <EquationBuilder
        expression=""
        referenceMap={{A: 'count(value,metricA,distribution,none)'}}
        handleExpressionChange={handleExpressionChange}
      />
    );

    // Type a bunch of spaces and then enter to submit the expression
    await userEvent.type(
      screen.getByRole('combobox', {name: 'Add a term'}),
      '    {enter}'
    );
    await userEvent.click(document.body);

    expect(handleExpressionChange).toHaveBeenCalledWith(
      expect.objectContaining({text: ''}),
      ''
    );
  });
});
