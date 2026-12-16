import type {Column} from 'sentry/utils/discover/fields';

import {
  addEquationRow,
  addMetricRow,
  deleteRow,
  fieldsFromRows,
  getEquationLabels,
  getHiddenAggregates,
  getReferenceMap,
  isRowReferenced,
  moveRow,
  rowsFromFields,
  setEquationExpression,
  setRowAlias,
  setRowField,
  setRowVisible,
  type MetricRow,
  type TraceMetricRow,
} from './rowModel';

const SUM_FOO = 'sum(value,foo,counter,none)';
const SUM_BAR = 'sum(value,bar,counter,none)';
const COUNT_FOO = 'count(value,foo,counter,none)';
const SUM_BAZ_FILTERED = 'sum_if(`release:1.0`,value,baz,counter,none)';

function fn(aggregate: string, alias?: string): Column {
  const [name, args] = aggregate.replace(/\)$/, '').split('(');
  return {
    kind: 'function',
    function: [name as any, ...(args!.split(',') as [string, ...string[]])],
    alias,
  };
}

function eq(expression: string, alias?: string): Column {
  return {kind: 'equation', field: expression, alias};
}

function col(field: string): Column {
  return {kind: 'field', field};
}

function labels(rows: TraceMetricRow[]): string[] {
  return rows.map(row => (row.kind === 'metric' ? row.label : row.kind));
}

function metric(rows: TraceMetricRow[], label: string): MetricRow {
  const row = rows.find(r => r.kind === 'metric' && r.label === label);
  if (row?.kind !== 'metric') {
    throw new Error(`No metric row ${label}`);
  }
  return row;
}

describe('rowModel', () => {
  describe('rowsFromFields', () => {
    it('gives visible aggregates labels in order and keeps columns', () => {
      const rows = rowsFromFields([col('transaction'), fn(SUM_FOO), fn(SUM_BAR)]);

      expect(labels(rows)).toEqual(['column', 'A', 'B']);
      expect(rows.every(row => row.id)).toBe(true);
    });

    it('makes a hidden row above the equation for an aggregate only it uses', () => {
      const rows = rowsFromFields([fn(SUM_FOO), eq(`${SUM_FOO} / ${SUM_BAR}`)]);

      expect(labels(rows)).toEqual(['A', 'B', 'equation']);
      expect(metric(rows, 'B').visible).toBe(false);
      expect(rows[2]).toMatchObject({kind: 'equation', expression: 'A / B'});
    });

    it('does not make hidden rows for aggregates a later field provides', () => {
      const rows = rowsFromFields([
        eq(`${SUM_FOO} + ${SUM_BAR}`),
        fn(SUM_FOO),
        fn(SUM_BAR),
      ]);

      expect(labels(rows)).toEqual(['equation', 'A', 'B']);
      expect(rows[0]).toMatchObject({expression: 'A + B'});
      expect(getHiddenAggregates(rows)).toEqual([]);
    });

    it('points every use of a shared aggregate at the first row', () => {
      const rows = rowsFromFields([
        fn(SUM_FOO),
        fn(SUM_FOO),
        eq(`${SUM_FOO} + ${SUM_FOO}`),
      ]);

      expect(rows[2]).toMatchObject({expression: 'A + A'});
    });

    it('keeps labels that match no row as typed', () => {
      let rows = rowsFromFields([fn(SUM_FOO), eq('')]);
      rows = setEquationExpression(rows, rows[1]!.id, 'A + C');

      expect(fieldsFromRows(rows)[1]).toEqual(eq(`${SUM_FOO} + C`));
      expect(rowsFromFields(fieldsFromRows(rows))[1]).toMatchObject({
        expression: 'A + C',
      });
    });

    it('leaves functions without a metric as text', () => {
      const rows = rowsFromFields([eq('performance_score() * 100')]);

      expect(rows).toHaveLength(1);
      expect(rows[0]).toMatchObject({expression: 'performance_score() * 100'});
    });

    it('keeps conditional aggregates intact', () => {
      const rows = rowsFromFields([eq(`${SUM_BAZ_FILTERED} * 2`)]);

      expect(getHiddenAggregates(rows)).toEqual([SUM_BAZ_FILTERED]);
    });
  });

  describe('fieldsFromRows', () => {
    it('round-trips the saved shape', () => {
      const fields = [
        col('transaction'),
        fn(SUM_FOO, 'Foo'),
        eq(`${SUM_FOO} / ${SUM_BAR}`, 'Ratio'),
      ];

      expect(fieldsFromRows(rowsFromFields(fields))).toEqual(fields);
    });

    it('leaves hidden rows out', () => {
      const rows = setRowVisible(
        rowsFromFields([fn(SUM_FOO), eq(`${SUM_FOO} * 2`)]),
        metric(rowsFromFields([fn(SUM_FOO)]), 'A').id,
        false
      );
      // The id above came from a different model, so nothing was hidden.
      expect(fieldsFromRows(rows)).toHaveLength(2);

      const hidden = setRowVisible(rows, metric(rows, 'A').id, false);
      expect(fieldsFromRows(hidden)).toEqual([eq(`${SUM_FOO} * 2`)]);
    });
  });

  describe('editing', () => {
    it('keeps labels and the equation when rows are reordered', () => {
      const rows = rowsFromFields([
        fn(SUM_FOO),
        fn(SUM_BAR),
        eq(`${SUM_FOO} + ${SUM_BAR}`),
      ]);

      const moved = moveRow(rows, 1, 0);

      expect(labels(moved)).toEqual(['B', 'A', 'equation']);
      expect(moved[2]).toMatchObject({expression: 'A + B'});
      expect(fieldsFromRows(moved)).toEqual([
        fn(SUM_BAR),
        fn(SUM_FOO),
        eq(`${SUM_FOO} + ${SUM_BAR}`),
      ]);
    });

    it('keeps a hidden row in place with its label', () => {
      const rows = rowsFromFields([
        fn(SUM_FOO),
        fn(SUM_BAR),
        eq(`${SUM_FOO} + ${SUM_BAR}`),
      ]);

      const hidden = setRowVisible(rows, metric(rows, 'A').id, false);

      expect(labels(hidden)).toEqual(['A', 'B', 'equation']);
      expect(metric(hidden, 'A').visible).toBe(false);
      expect(fieldsFromRows(hidden)).toEqual([
        fn(SUM_BAR),
        eq(`${SUM_FOO} + ${SUM_BAR}`),
      ]);

      const shown = setRowVisible(hidden, metric(hidden, 'A').id, true);
      expect(fieldsFromRows(shown)).toEqual(fieldsFromRows(rows));
    });

    it('does not touch the equation when a row changes aggregate', () => {
      let rows = rowsFromFields([fn(SUM_FOO), fn(SUM_FOO), eq('')]);
      rows = setEquationExpression(rows, rows[2]!.id, 'A + B');

      const edited = setRowField(rows, metric(rows, 'B').id, fn(COUNT_FOO));

      expect(edited[2]).toMatchObject({expression: 'A + B'});
      expect(fieldsFromRows(edited)).toEqual([
        fn(SUM_FOO),
        fn(COUNT_FOO),
        eq(`${SUM_FOO} + ${COUNT_FOO}`),
      ]);
    });

    it('keeps text that names no row when the equation is saved', () => {
      let rows = rowsFromFields([fn(SUM_FOO), eq('')]);
      rows = setEquationExpression(rows, rows[1]!.id, 'A + typo');

      const fields = fieldsFromRows(rows);

      expect(fields).toEqual([fn(SUM_FOO), eq(`${SUM_FOO} + typo`)]);
    });

    it('gives a column a label when it becomes an aggregate', () => {
      const rows = rowsFromFields([col('transaction'), fn(SUM_FOO)]);

      const edited = setRowField(rows, rows[0]!.id, fn(SUM_BAR));

      expect(labels(edited)).toEqual(['B', 'A']);
      expect(edited[0]!.id).toBe(rows[0]!.id);
    });

    it('drops hidden rows an equation no longer names', () => {
      const rows = rowsFromFields([fn(SUM_FOO), eq(`${SUM_FOO} / ${SUM_BAR}`)]);
      expect(labels(rows)).toEqual(['A', 'B', 'equation']);

      const edited = setEquationExpression(rows, rows[2]!.id, 'A * 2');
      expect(labels(edited)).toEqual(['A', 'equation']);

      const deleted = deleteRow(rows, rows[2]!.id);
      expect(labels(deleted)).toEqual(['A']);
    });

    it("resolves the equation with a hidden row's new aggregate", () => {
      const rows = rowsFromFields([fn(SUM_FOO), eq(`${SUM_BAR} * 2`)]);

      const edited = setRowField(rows, metric(rows, 'B').id, fn(COUNT_FOO));

      expect(metric(edited, 'B')).toMatchObject({visible: false});
      expect(fieldsFromRows(edited)).toEqual([fn(SUM_FOO), eq(`${COUNT_FOO} * 2`)]);
    });

    it("resolves the equation with a row's filtered aggregate", () => {
      const rows = rowsFromFields([
        fn(SUM_FOO),
        fn(SUM_BAR),
        eq(`${SUM_FOO} / ${SUM_BAR}`),
      ]);

      const filtered = setRowField(rows, metric(rows, 'A').id, fn(SUM_BAZ_FILTERED));

      expect(fieldsFromRows(filtered)).toEqual([
        fn(SUM_BAZ_FILTERED),
        fn(SUM_BAR),
        eq(`${SUM_BAZ_FILTERED} / ${SUM_BAR}`),
      ]);
    });

    it('keeps a hidden row two equations share until both are gone', () => {
      const rows = rowsFromFields([
        fn(SUM_FOO),
        eq(`${SUM_BAR} * 2`),
        eq(`${SUM_BAR} + ${SUM_FOO}`),
      ]);
      expect(labels(rows)).toEqual(['A', 'B', 'equation', 'equation']);

      const oneLeft = deleteRow(rows, rows[2]!.id);
      expect(labels(oneLeft)).toEqual(['A', 'B', 'equation']);
      expect(oneLeft[2]).toMatchObject({expression: 'B + A'});

      const noneLeft = deleteRow(oneLeft, oneLeft[2]!.id);
      expect(labels(noneLeft)).toEqual(['A']);
    });

    it('keeps the alias and label of a row through hide and show', () => {
      let rows = rowsFromFields([fn(SUM_FOO, 'Foo'), fn(SUM_BAR), eq(`${SUM_FOO} * 2`)]);
      const id = metric(rows, 'A').id;

      rows = setRowVisible(rows, id, false);
      rows = moveRow(rows, 1, 2);
      rows = setRowVisible(rows, id, true);

      expect(labels(rows)).toEqual(['A', 'equation', 'B']);
      expect(fieldsFromRows(rows)).toEqual([
        fn(SUM_FOO, 'Foo'),
        eq(`${SUM_FOO} * 2`),
        fn(SUM_BAR),
      ]);
    });

    it('leaves the equation alone when a duplicate of a referenced row is hidden', () => {
      const rows = rowsFromFields([
        fn(SUM_FOO),
        fn(SUM_FOO),
        eq(`${SUM_FOO} + ${SUM_FOO}`),
      ]);

      const hidden = setRowVisible(rows, metric(rows, 'B').id, false);

      expect(hidden[2]).toMatchObject({expression: 'A + A'});
      expect(fieldsFromRows(hidden)).toEqual([
        fn(SUM_FOO),
        eq(`${SUM_FOO} + ${SUM_FOO}`),
      ]);
    });

    it('reports which rows an equation names', () => {
      const rows = rowsFromFields([fn(SUM_FOO), fn(SUM_BAR), eq(`${SUM_FOO} * 2`)]);

      expect(isRowReferenced(rows, metric(rows, 'A').id)).toBe(true);
      expect(isRowReferenced(rows, metric(rows, 'B').id)).toBe(false);
    });

    it('adds rows with the next free label', () => {
      let rows = rowsFromFields([fn(SUM_FOO), fn(SUM_BAR)]);
      rows = deleteRow(rows, metric(rows, 'A').id);

      rows = addMetricRow(rows, fn(COUNT_FOO));
      rows = addEquationRow(rows);

      expect(labels(rows)).toEqual(['B', 'A', 'equation']);
      expect(getEquationLabels(rows).get(rows[2]!.id)).toBe('ƒ1');
    });

    it('sets aliases on metric and equation rows', () => {
      let rows = rowsFromFields([fn(SUM_FOO), eq(`${SUM_FOO} * 2`)]);

      rows = setRowAlias(rows, rows[0]!.id, 'Foo');
      rows = setRowAlias(rows, rows[1]!.id, 'Double');

      expect(fieldsFromRows(rows)).toEqual([
        fn(SUM_FOO, 'Foo'),
        eq(`${SUM_FOO} * 2`, 'Double'),
      ]);
    });

    it('builds the reference map from every metric row', () => {
      const rows = rowsFromFields([fn(SUM_FOO), eq(`${SUM_FOO} / ${SUM_BAR}`)]);

      expect(getReferenceMap(rows)).toEqual({A: SUM_FOO, B: SUM_BAR});
    });
  });

  describe('reconciling with outside changes', () => {
    it('keeps ids and labels when the state fields still match', () => {
      const rows = rowsFromFields([
        fn(SUM_FOO),
        fn(SUM_BAR),
        eq(`${SUM_FOO} + ${SUM_BAR}`),
      ]);
      const moved = moveRow(rows, 1, 0);

      const next = rowsFromFields(fieldsFromRows(moved), moved);

      expect(next.map(row => row.id)).toEqual(moved.map(row => row.id));
      expect(labels(next)).toEqual(['B', 'A', 'equation']);
      expect(next[2]).toMatchObject({expression: 'A + B'});
    });

    it('keeps labels when a y-axis cap drops trailing rows', () => {
      const rows = rowsFromFields([fn(SUM_FOO), fn(SUM_BAR), fn(COUNT_FOO)]);
      const trimmed = rowsFromFields([fn(SUM_FOO), fn(SUM_BAR)], rows);

      expect(trimmed.map(row => row.id)).toEqual(rows.slice(0, 2).map(row => row.id));
      expect(labels(trimmed)).toEqual(['A', 'B']);
    });

    it('keeps a hidden row where it was when fields change elsewhere', () => {
      const rows = rowsFromFields([
        fn(SUM_FOO),
        fn(SUM_BAR),
        eq(`${SUM_FOO} + ${SUM_BAR}`),
      ]);
      const hidden = setRowVisible(rows, metric(rows, 'A').id, false);

      // Something outside the list appended a row to the saved fields.
      const next = rowsFromFields([...fieldsFromRows(hidden), fn(COUNT_FOO)], hidden);

      expect(labels(next)).toEqual(['A', 'B', 'equation', 'C']);
      expect(metric(next, 'A')).toMatchObject({id: metric(rows, 'A').id, visible: false});
      expect(next[2]).toMatchObject({expression: 'A + B'});
    });

    it('keeps the other rows when one is deleted outside the model', () => {
      const rows = rowsFromFields([
        fn(SUM_FOO),
        fn(SUM_BAR),
        fn(COUNT_FOO),
        eq(`${SUM_FOO} * 2`),
      ]);

      // DELETE_AGGREGATE removed B from the saved fields.
      const next = rowsFromFields(
        [fn(SUM_FOO), fn(COUNT_FOO), eq(`${SUM_FOO} * 2`)],
        rows
      );

      expect(labels(next)).toEqual(['A', 'C', 'equation']);
      expect(next.map(row => row.id)).toEqual([rows[0]!.id, rows[2]!.id, rows[3]!.id]);
      expect(next[2]).toMatchObject({expression: 'A * 2'});
    });

    it('keeps labels when the saved fields are reordered outside the model', () => {
      const rows = rowsFromFields([
        fn(SUM_FOO),
        fn(SUM_BAR),
        eq(`${SUM_FOO} - ${SUM_BAR}`),
      ]);

      const next = rowsFromFields(
        [fn(SUM_BAR), eq(`${SUM_FOO} - ${SUM_BAR}`), fn(SUM_FOO)],
        rows
      );

      expect(labels(next)).toEqual(['B', 'equation', 'A']);
      expect(next[1]).toMatchObject({expression: 'A - B'});
    });

    it('keeps a hidden row that shares its aggregate with a visible row', () => {
      let rows = rowsFromFields([fn(SUM_FOO), fn(SUM_FOO), eq('')]);
      rows = setEquationExpression(rows, rows[2]!.id, 'A / B');
      const hidden = setRowVisible(rows, metric(rows, 'A').id, false);

      // A display type switch round-trips the saved shape.
      const next = rowsFromFields(fieldsFromRows(hidden), hidden);

      expect(labels(next)).toEqual(['A', 'B', 'equation']);
      expect(metric(next, 'A')).toMatchObject({id: metric(rows, 'A').id, visible: false});
      expect(metric(next, 'B')).toMatchObject({id: metric(rows, 'B').id, visible: true});
      expect(next[2]).toMatchObject({expression: 'A / B'});
    });

    it('does not let a new visible field claim a hidden row', () => {
      let rows = rowsFromFields([fn(SUM_FOO), fn(SUM_FOO), eq('')]);
      rows = setEquationExpression(rows, rows[2]!.id, 'A / B');
      const hidden = setRowVisible(rows, metric(rows, 'A').id, false);

      // Something outside the list added another sum(foo).
      const next = rowsFromFields([...fieldsFromRows(hidden), fn(SUM_FOO)], hidden);

      expect(labels(next)).toEqual(['A', 'B', 'equation', 'C']);
      expect(metric(next, 'A').visible).toBe(false);
      expect(next[2]).toMatchObject({expression: 'A / B'});
    });

    it('pairs equations by text when one is removed outside the model', () => {
      let rows = rowsFromFields([fn(SUM_FOO), fn(SUM_FOO), eq(''), eq('')]);
      rows = setEquationExpression(rows, rows[2]!.id, 'A * 2');
      rows = setEquationExpression(rows, rows[3]!.id, 'A + B');

      // The first equation was deleted outside the list.
      const next = rowsFromFields(
        fieldsFromRows(rows).filter((_, index) => index !== 2),
        rows
      );

      expect(next[2]).toMatchObject({id: rows[3]!.id, expression: 'A + B'});
    });

    it('keeps an unchanged equation paired when one is added before it outside the model', () => {
      let rows = rowsFromFields([fn(SUM_FOO), fn(SUM_FOO), eq('')]);
      rows = setEquationExpression(rows, rows[2]!.id, 'A + B');

      const next = rowsFromFields(
        [fn(SUM_FOO), fn(SUM_FOO), eq(`${SUM_FOO} * 2`), eq(`${SUM_FOO} + ${SUM_FOO}`)],
        rows
      );

      expect(next[2]).toMatchObject({expression: 'A * 2'});
      expect(next[3]).toMatchObject({id: rows[2]!.id, expression: 'A + B'});
    });

    it('hides a named row whose field was removed outside the model', () => {
      const rows = rowsFromFields([
        fn(SUM_FOO),
        fn(SUM_BAR),
        eq(`${SUM_FOO} + ${SUM_BAR}`),
      ]);

      // A y-axis cap dropped A's field but the equation still names it.
      const next = rowsFromFields([fn(SUM_BAR), eq(`${SUM_FOO} + ${SUM_BAR}`)], rows);

      expect(labels(next)).toEqual(['A', 'B', 'equation']);
      expect(metric(next, 'A')).toMatchObject({id: metric(rows, 'A').id, visible: false});
      expect(next[2]).toMatchObject({expression: 'A + B'});
      expect(fieldsFromRows(next)).toEqual([fn(SUM_BAR), eq(`${SUM_FOO} + ${SUM_BAR}`)]);
    });

    it('gives new labels to rows it cannot match', () => {
      const rows = rowsFromFields([fn(SUM_FOO)]);

      const next = rowsFromFields([fn(SUM_BAR), fn(SUM_FOO)], rows);

      expect(labels(next)).toEqual(['B', 'A']);
      expect(metric(next, 'A').id).toBe(rows[0]!.id);
    });
  });
});
