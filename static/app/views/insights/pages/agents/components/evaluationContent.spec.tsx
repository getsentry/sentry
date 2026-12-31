import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {
  EvaluatedContent,
  EvaluationResults,
  EvaluationResultSummary,
} from './evaluationContent';

describe('EvaluatedContent', () => {
  it('renders the text without a Pretty/Raw toggle', async () => {
    render(
      <EvaluatedContent state={[{parts: [{kind: 'text', text: 'I cannot log in.'}]}]} />
    );

    await userEvent.hover(screen.getByText('I cannot log in.'));

    expect(screen.queryByRole('radiogroup')).not.toBeInTheDocument();
  });

  it('renders message text with a placeholder for each image', () => {
    render(
      <EvaluatedContent
        state={[
          {
            role: 'user',
            parts: [{kind: 'text', text: 'Is this image mostly red?'}, {kind: 'image'}],
          },
        ]}
      />
    );

    expect(screen.getByText('Is this image mostly red?')).toBeInTheDocument();
    expect(screen.getByText('Image')).toBeInTheDocument();
  });
});

describe('EvaluationResults', () => {
  it('pairs each question with its answer and type', () => {
    render(
      <EvaluationResults
        questions={[
          {
            key: 'authIssue',
            kind: 'question',
            type: 'noul',
            instructions: 'Is there a login problem?',
          },
        ]}
        answers={[{kind: 'boolean', key: 'authIssue', probability: 0.97}]}
      />
    );

    expect(screen.getAllByText('authIssue')).toHaveLength(1);
    expect(screen.getByText('noul')).toBeInTheDocument();
    expect(screen.getByText('Is there a login problem?')).toBeInTheDocument();
    expect(screen.getByText('Yes')).toBeInTheDocument();
  });

  it('types an answer without a question by its answer', () => {
    render(
      <EvaluationResults
        answers={[{kind: 'choice', key: 'department', choice: 'billing'}]}
      />
    );

    expect(screen.getByText('department')).toBeInTheDocument();
    expect(screen.getByText('choice')).toBeInTheDocument();
  });

  it('shows the allowed answers of an unanswered question', () => {
    render(
      <EvaluationResults
        questions={[
          {
            key: 'department',
            kind: 'question',
            type: 'choice',
            criteria: {billing: 'Charges and refunds', technical: 'Bugs'},
          },
        ]}
      />
    );

    expect(screen.getByText('No answer')).toBeInTheDocument();
    expect(screen.getByText('billing')).toBeInTheDocument();
    expect(screen.getByText('technical')).toBeInTheDocument();
  });

  it('shows choice options that have no description', () => {
    render(
      <EvaluationResults
        questions={[
          {
            key: 'queue',
            kind: 'question',
            type: 'choice',
            instructions: 'Which team should handle this ticket?',
            criteria: {billing: null, tech: null},
          },
        ]}
        answers={[
          {
            kind: 'choice',
            key: 'queue',
            choice: 'billing',
            probabilities: {billing: 0.8, tech: 0.2},
          },
        ]}
      />
    );

    expect(screen.queryByText('Unrecognized')).not.toBeInTheDocument();
    expect(screen.getByText('Which team should handle this ticket?')).toBeInTheDocument();
    // 'billing' appears twice: as the chosen answer and as an option.
    expect(screen.getAllByText('billing')).toHaveLength(2);
    expect(screen.getByText('tech')).toBeInTheDocument();
  });

  it('lays out structured instructions, criteria and legend values', async () => {
    render(
      <EvaluationResults
        questions={[
          {
            key: 'isSpam',
            kind: 'question',
            type: 'noul',
            instructions: {ask: 'Is it spam?'},
            criteria: {true: {signs: ['links']}, false: null},
          },
          {
            key: 'urgency',
            kind: 'question',
            type: 'score',
            instructions: ['How urgent?'],
            criteria: ['low', {name: 'high', reply: 'today'}],
          },
        ]}
        answers={[
          {
            kind: 'score',
            key: 'urgency',
            score: 1,
            legend: {0: 'low', 1: {name: 'high', reply: 'today'}},
            probabilities: {0: 0.1, 1: 0.9},
          },
        ]}
      />
    );

    expect(screen.queryByText('Unrecognized')).not.toBeInTheDocument();
    expect(screen.getByRole('term')).toHaveTextContent('ask');
    expect(screen.getByRole('definition')).toHaveTextContent('Is it spam?');
    expect(screen.getByText('How urgent?')).toBeInTheDocument();
    expect(screen.queryByText('today')).not.toBeInTheDocument();

    await userEvent.hover(screen.getByText('true'));
    expect(await screen.findByText('signs')).toBeInTheDocument();
    expect(screen.getByText('links')).toBeInTheDocument();

    await userEvent.hover(screen.getAllByText('1')[1]!);
    expect(await screen.findByText('reply')).toBeInTheDocument();
    expect(screen.getByText('today')).toBeInTheDocument();
    expect(screen.getAllByText('1')).toHaveLength(2);
  });

  it('shows questions whose instructions and criteria are null', () => {
    render(
      <EvaluationResults
        questions={[
          {
            key: 'isSpam',
            kind: 'question',
            type: 'noul',
            instructions: null,
            criteria: null,
          },
        ]}
        answers={[{kind: 'boolean', key: 'isSpam', probability: 0.9}]}
      />
    );

    expect(screen.getByText('isSpam')).toBeInTheDocument();
    expect(screen.getByText('Yes')).toBeInTheDocument();
    expect(screen.queryByText(/null/)).not.toBeInTheDocument();
  });

  it('shows a boolean answer only once when its options are listed', () => {
    render(
      <EvaluationResults
        questions={[
          {
            key: 'isSpam',
            kind: 'question',
            type: 'noul',
            criteria: {true: 'Unsolicited ads', false: 'A real request'},
          },
        ]}
        answers={[{kind: 'boolean', key: 'isSpam', probability: 0.9}]}
      />
    );

    expect(screen.getByText('true')).toBeInTheDocument();
    expect(screen.getByText('false')).toBeInTheDocument();
    expect(screen.queryByText('Yes')).not.toBeInTheDocument();
  });

  it('shows option descriptions in a tooltip', async () => {
    render(
      <EvaluationResults
        questions={[
          {
            key: 'urgency',
            kind: 'question',
            type: 'score',
            criteria: ['low', 'medium', 'high'],
            descriptions: {2: 'Blocks the customer'},
          },
        ]}
        answers={[{kind: 'score', key: 'urgency', score: 2}]}
      />
    );

    expect(screen.getByText('0 · low')).toBeInTheDocument();
    expect(screen.queryByText('Blocks the customer')).not.toBeInTheDocument();

    await userEvent.hover(screen.getByText('2 · high'));

    expect(await screen.findByText('Blocks the customer')).toBeInTheDocument();
    expect(screen.getAllByText('2 · high')).toHaveLength(2);
  });

  it('names score values after the question criteria', () => {
    render(
      <EvaluationResults
        questions={[
          {
            key: 'urgency',
            kind: 'question',
            type: 'score',
            criteria: ['low', 'medium', 'high'],
          },
        ]}
        answers={[
          {kind: 'score', key: 'urgency', score: 1.6, probabilities: {2: 0.61, 1: 0.39}},
        ]}
      />
    );

    expect(screen.getByText('high')).toBeInTheDocument();
    expect(screen.getByText('1.6')).toBeInTheDocument();
    expect(screen.getByText('1 · medium')).toBeInTheDocument();
    expect(screen.getByText('2 · high')).toBeInTheDocument();
  });

  it('shows the label and description of a probability row in its tooltip', async () => {
    render(
      <EvaluationResults
        questions={[
          {
            key: 'department',
            kind: 'question',
            type: 'choice',
            criteria: {billing: 'Charges and refunds'},
          },
        ]}
        answers={[
          {
            kind: 'choice',
            key: 'department',
            choice: 'billing',
            probabilities: {billing: 0.8, technical: 0.2},
          },
        ]}
      />
    );

    await userEvent.hover(screen.getAllByText('billing')[1]!);

    expect(await screen.findByText('Charges and refunds')).toBeInTheDocument();
    expect(screen.getAllByText('billing')).toHaveLength(3);
  });

  it.each([
    {
      name: 'a boolean, from its probability',
      answer: {kind: 'boolean' as const, key: 'authIssue', probability: 0.1},
      expected: '90%',
    },
    {
      name: 'a score',
      answer: {kind: 'score' as const, key: 'urgency', score: 1, confidence: 0.24},
      expected: '24%',
    },
    {
      name: 'a choice',
      answer: {
        kind: 'choice' as const,
        key: 'department',
        choice: 'billing',
        confidence: 0.5,
      },
      expected: '50%',
    },
  ])('shows the confidence of $name', async ({answer, expected}) => {
    render(<EvaluationResults answers={[answer]} />);

    await userEvent.hover(screen.getByText(expected));

    expect(await screen.findByText('Confidence')).toBeInTheDocument();
  });

  it('prefers the reported confidence of a boolean', () => {
    render(
      <EvaluationResults
        answers={[{kind: 'boolean', key: 'isRefund', probability: 0.92, confidence: 0.8}]}
      />
    );

    expect(screen.getByText('80%')).toBeInTheDocument();
    expect(screen.queryByText('92%')).not.toBeInTheDocument();
  });

  it('shows the selected choices next to all options', () => {
    render(
      <EvaluationResults
        questions={[
          {
            key: 'topics',
            kind: 'question',
            type: 'multi_choice',
            criteria: {billing: 'Charges', bug: null, praise: null},
          },
        ]}
        answers={[
          {
            kind: 'multi_choice',
            key: 'topics',
            choices: ['billing', 'bug'],
            confidence: 0.7,
          },
        ]}
      />
    );

    expect(screen.getByText('billing')).toBeInTheDocument();
    expect(screen.getByText('bug')).toBeInTheDocument();
    expect(screen.getByText('praise')).toBeInTheDocument();
    expect(screen.queryByText('billing, bug')).not.toBeInTheDocument();
    expect(screen.getByText('70%')).toBeInTheDocument();
  });

  it('shows selected choices without a question, and when none apply', () => {
    render(
      <EvaluationResults
        answers={[
          {kind: 'multi_choice', key: 'topics', choices: ['billing', 'bug']},
          {kind: 'multi_choice', key: 'risks', choices: []},
        ]}
      />
    );

    expect(screen.getByText('billing')).toBeInTheDocument();
    expect(screen.getByText('bug')).toBeInTheDocument();
    expect(screen.getByText('None')).toBeInTheDocument();
  });

  it('shows extracted values and those that were not found', () => {
    render(
      <EvaluationResults
        questions={[
          {
            key: 'total',
            kind: 'question',
            type: 'extract_number',
            instructions: 'Amount due',
          },
        ]}
        answers={[
          {
            kind: 'extract',
            key: 'total',
            type: 'extract_number',
            value: 1080,
            confidence: 0.99,
            nullProbability: 0.01,
          },
          {
            kind: 'extract',
            key: 'contacts',
            type: 'multi_extract_text',
            value: ['Dana', 'Priya'],
            nullProbability: undefined,
          },
          {
            kind: 'extract',
            key: 'poNumber',
            type: 'extract_text',
            value: null,
            confidence: 0.42,
            nullProbability: 0.95,
          },
        ]}
      />
    );

    expect(screen.getByText('Amount due')).toBeInTheDocument();
    expect(screen.getByText('1080')).toBeInTheDocument();
    expect(screen.getByText('99%')).toBeInTheDocument();
    expect(screen.getByText('multi_extract_text')).toBeInTheDocument();
    expect(screen.getByText('Dana')).toBeInTheDocument();
    expect(screen.getByText('Priya')).toBeInTheDocument();
    expect(screen.getByText('Not in source')).toBeInTheDocument();
    expect(screen.queryByText('42%')).not.toBeInTheDocument();
  });

  it('shows that an extracted list is empty', () => {
    render(
      <EvaluationResults
        answers={[
          {
            kind: 'extract',
            key: 'contacts',
            type: 'multi_extract_text',
            value: [],
            nullProbability: undefined,
          },
        ]}
      />
    );

    expect(screen.getByText('None')).toBeInTheDocument();
    expect(screen.queryByText('Not in source')).not.toBeInTheDocument();
  });

  it('shows the coordinates of a box', () => {
    render(
      <EvaluationResults
        answers={[
          {
            kind: 'box',
            key: 'signature',
            box: {top: 12, left: 40, bottom: 96, right: 210},
          },
        ]}
      />
    );

    expect(screen.getByText('box')).toBeInTheDocument();
    expect(screen.getByText('top 12, left 40, bottom 96, right 210')).toBeInTheDocument();
  });

  it('shows no confidence when the answer has none', () => {
    render(
      <EvaluationResults
        answers={[{kind: 'choice', key: 'department', choice: 'billing'}]}
      />
    );

    expect(screen.queryByText(/%$/)).not.toBeInTheDocument();
  });

  it('orders score values ascending and choices by probability', () => {
    render(
      <EvaluationResults
        answers={[
          {
            kind: 'score',
            key: 'urgency',
            score: 1.6,
            probabilities: {2: 0.61, 0: 0, 1: 0.39},
          },
          {
            kind: 'choice',
            key: 'department',
            choice: 'billing',
            probabilities: {technical: 0.38, billing: 0.62},
          },
        ]}
      />
    );

    expect(screen.getAllByText(/^\d+%$/).map(node => node.textContent)).toEqual([
      '0%',
      '39%',
      '61%',
      '62%',
      '38%',
    ]);
  });

  it('renders a refusal with a tooltip explaining it', async () => {
    render(
      <EvaluationResults
        questions={[
          {
            key: 'urgency',
            kind: 'question',
            type: 'score',
            instructions: 'How urgent is this ticket?',
          },
        ]}
        answers={[{kind: 'refusal', key: 'urgency'}]}
      />
    );

    expect(screen.getByText('How urgent is this ticket?')).toBeInTheDocument();
    await userEvent.hover(screen.getByText('Refused'));
    expect(await screen.findByText('The model declined to answer.')).toBeInTheDocument();
  });

  it('shows unrecognized questions and answers raw', () => {
    render(
      <EvaluationResults
        questions={[
          {kind: 'invalid', key: 'tone', value: {criteria: 'friendly'}},
          {key: 'custom', kind: 'question', type: 'rating'},
        ]}
        answers={[
          {kind: 'boolean', key: 'tone', probability: 0.8},
          {kind: 'invalid', key: 'custom', value: {stars: 4}},
        ]}
      />
    );

    expect(screen.getAllByText('Unrecognized')).toHaveLength(2);
    expect(screen.getByText(/friendly/)).toBeInTheDocument();
    expect(screen.getByText('Yes')).toBeInTheDocument();
    expect(screen.getByText('rating')).toBeInTheDocument();
    expect(screen.getByText(/stars/)).toBeInTheDocument();
  });
});

describe('EvaluationResultSummary', () => {
  it('renders one tag per known answer', () => {
    render(
      <EvaluationResultSummary
        answers={[
          {kind: 'boolean', key: 'authIssue', probability: 0.97},
          {kind: 'score', key: 'urgency', score: 1.6},
          {kind: 'choice', key: 'department', choice: 'billing'},
          {kind: 'refusal', key: 'escalate'},
          {kind: 'invalid', key: 'custom', value: {}},
        ]}
        questions={[
          {
            key: 'urgency',
            kind: 'question',
            type: 'score',
            criteria: ['low', 'medium', 'high'],
          },
        ]}
      />
    );

    expect(screen.getByText('authIssue: Yes')).toBeInTheDocument();
    expect(screen.getByText('urgency: high (1.6)')).toBeInTheDocument();
    expect(screen.getByText('department: billing')).toBeInTheDocument();
    expect(screen.getByText('escalate: Refused')).toBeInTheDocument();
    expect(screen.queryByText(/custom/)).not.toBeInTheDocument();
  });
});
