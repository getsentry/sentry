import {TraceView} from './traceView';

describe('TraceView', () => {
  it('does not allow setting trace view width to 0', () => {
    const view = new TraceView();

    view.setTraceView({width: 0});
    expect(view.trace_view.width).toBeGreaterThan(0);
  });

  describe('updateTraceSpace', () => {
    function makeView() {
      const view = new TraceView();
      view.setTraceSpace([1000, 0, 1000, 1]);
      return view;
    }

    it('keeps showing the entire trace if not zoomed in', () => {
      const view = makeView();

      expect(view.updateTraceSpace([500, 0, 2000, 1])).toBe(false);
      expect(view.trace_view.serialize()).toEqual([0, 0, 2000, 1]);
    });

    it('keeps the same time range in view if zoomed in', () => {
      const view = makeView();
      view.setTraceView({x: 200, width: 100});

      expect(view.updateTraceSpace([500, 0, 2000, 1])).toBe(true);
      // Still 1200 to 1300, now relative to 500
      expect(view.trace_view.serialize()).toEqual([700, 0, 100, 1]);
    });

    it('moves to the closest range if the trace no longer covers the one in view', () => {
      const view = makeView();
      view.setTraceView({x: 800, width: 100});

      view.updateTraceSpace([1000, 0, 500, 1]);
      expect(view.trace_view.serialize()).toEqual([400, 0, 100, 1]);
    });

    it('shows the entire trace if it is now shorter than the range in view', () => {
      const view = makeView();
      view.setTraceView({x: 200, width: 600});

      view.updateTraceSpace([1000, 0, 500, 1]);
      expect(view.trace_view.serialize()).toEqual([0, 0, 500, 1]);
    });
  });

  describe('getConfigSpaceCursor', () => {
    it('returns the correct x position', () => {
      const view = new TraceView();

      view.setTraceSpace([0, 0, 100, 1]);
      view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

      expect(view.getConfigSpaceCursor({x: 500, y: 0})).toEqual([50, 0]);
    });

    it('returns the correct x position when view scaled', () => {
      const view = new TraceView();

      view.setTraceSpace([0, 0, 100, 1]);
      view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      view.setTraceView({x: 50, width: 50});

      expect(view.getConfigSpaceCursor({x: 500, y: 0})).toEqual([75, 0]);
    });

    it('returns the correct x position when view is offset', () => {
      const view = new TraceView();

      view.setTraceSpace([0, 0, 100, 1]);
      view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      view.setTraceView({x: 50, width: 50});

      // Half of the right quadrant
      expect(view.getConfigSpaceCursor({x: 500, y: 0})).toEqual([75, 0]);
    });
  });
});
