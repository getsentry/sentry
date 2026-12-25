import {ThemeFixture} from 'sentry-fixture/theme';

import {
  CLOCK_DRIFT_ICON_GAP_PX,
  CLOCK_DRIFT_ICON_SIZE_PX,
} from 'sentry/views/performance/traceDetails/traceModels/clockDriftCorrection';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import type {BaseNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/baseNode';

import {TraceScheduler} from './traceScheduler';
import {TraceTimeCompression} from './traceTimeCompression';
import {TraceView} from './traceView';
import {VirtualizedViewManager} from './virtualizedViewManager';

describe('VirtualizedViewManger', () => {
  it('initializes space', () => {
    const manager = new VirtualizedViewManager(
      {list: {width: 0.5}, span_list: {width: 0.5}},
      new TraceScheduler(),
      new TraceView(),
      ThemeFixture()
    );

    manager.view.setTraceSpace([10_000, 0, 1000, 1]);

    expect(manager.view.trace_space.serialize()).toEqual([0, 0, 1000, 1]);
    expect(manager.view.trace_view.serialize()).toEqual([0, 0, 1000, 1]);
  });

  it('initializes physical space', () => {
    const manager = new VirtualizedViewManager(
      {list: {width: 0.5}, span_list: {width: 0.5}},
      new TraceScheduler(),
      new TraceView(),
      ThemeFixture()
    );

    manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 500, 1]);

    expect(manager.view.trace_container_physical_space.serialize()).toEqual([
      0, 0, 1000, 1,
    ]);
    expect(manager.view.trace_physical_space.serialize()).toEqual([0, 0, 500, 1]);
  });

  it('recomputes time compression before redrawing during divider resize', () => {
    const scheduler = new TraceScheduler();
    const manager = new VirtualizedViewManager(
      {list: {width: 0.5}, span_list: {width: 0.5}},
      scheduler,
      new TraceView(),
      ThemeFixture()
    );

    manager.view.setTraceSpace([0, 0, 1000, 1]);
    manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 500, 1]);
    manager.divider = document.createElement('div');
    manager.dividerStartVec = [0, 0];
    manager.previousDividerClientVec = [0, 0];

    const recomputeSpy = jest.spyOn(manager, 'recomputeTimeCompression');
    const dispatchSpy = jest.spyOn(scheduler, 'dispatch');

    manager.onDividerMouseMove(new MouseEvent('mousemove', {clientX: 100, clientY: 0}));

    expect(manager.view.trace_physical_space.width).toBe(400);
    expect(recomputeSpy).toHaveBeenCalledTimes(1);
    expect(recomputeSpy.mock.invocationCallOrder[0]).toBeLessThan(
      dispatchSpy.mock.invocationCallOrder[0]!
    );
  });

  it.each([
    {name: 'minimum timeline width', moveX: 850, releaseX: 850, listWidth: 0.9},
    {name: 'maximum timeline width', moveX: -850, releaseX: -850, listWidth: 0.1},
    {name: 'unclamped release', moveX: 250, releaseX: 250, listWidth: 0.625},
    {name: 'new mouse-up position', moveX: 250, releaseX: 400, listWidth: 0.7},
    {name: 'rejected final mouse move', moveX: 950, releaseX: 950, listWidth: 0.9},
    {name: 'click without movement', moveX: null, releaseX: 0, listWidth: 0.5},
  ])(
    'finalizes $name before notifying resize-end listeners',
    ({moveX, releaseX, listWidth}) => {
      const scheduler = new TraceScheduler();
      const manager = new VirtualizedViewManager(
        {list: {width: 0.5}, span_list: {width: 0.5}},
        scheduler,
        new TraceView(),
        ThemeFixture()
      );
      manager.scrollbar_width = 16;
      manager.container = document.createElement('div');
      manager.divider = document.createElement('div');
      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 2000, 1], [0, 0, 992, 1]);
      manager.view.setTraceView({x: 200, width: 400});
      manager.draw();
      scheduler.on('divider resize', view => manager.draw(view));
      const onResizeEnd = jest.fn(() => {
        expect(
          Number(manager.container!.style.getPropertyValue('--list-column-width'))
        ).toBeCloseTo(listWidth);
        expect(
          Number(manager.container!.style.getPropertyValue('--span-column-width'))
        ).toBeCloseTo(1 - listWidth);
        expect(manager.view.trace_physical_space.width).toBeCloseTo(
          (2000 - 16) * (1 - listWidth)
        );
        expect(manager.transformXFromTimestamp(400)).toBeCloseTo(
          manager.view.trace_physical_space.width / 2
        );
        expect(manager.view.trace_view.serialize()).toEqual([200, 0, 400, 1]);
      });
      scheduler.on('divider resize end', onResizeEnd);

      manager.onDividerMouseDown(new MouseEvent('mousedown', {clientX: 0}));
      if (moveX !== null) {
        manager.onDividerMouseMove(new MouseEvent('mousemove', {clientX: moveX}));
      }
      manager.onDividerMouseUp(new MouseEvent('mouseup', {clientX: releaseX}));
      expect(onResizeEnd).toHaveBeenCalledTimes(1);
      expect(onResizeEnd).toHaveBeenCalledWith(listWidth);
      expect(manager.time_compression.enabled).toBe(false);

      const finalWidth = manager.view.trace_physical_space.width;
      manager.onDividerMouseMove(new MouseEvent('mousemove', {clientX: 0}));
      expect(manager.view.trace_physical_space.width).toBe(finalWidth);
    }
  );

  it('uses explicit time compression options over previously stored options', () => {
    const manager = new VirtualizedViewManager(
      {list: {width: 0.5}, span_list: {width: 0.5}},
      new TraceScheduler(),
      new TraceView(),
      ThemeFixture()
    );

    manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 500, 1]);
    manager.timeCompressionOptions = {
      enabled: true,
      traceSpace: [0, 1000],
      nodes: [{type: 'span', space: [100, 10]} as BaseNode],
      indicators: [],
    };

    manager.recomputeTimeCompression({
      enabled: true,
      traceSpace: [10_000, 2000],
      nodes: [{type: 'span', space: [10_500, 10]} as BaseNode],
      indicators: [],
    });

    expect(manager.time_compression.start).toBe(10_000);
    expect(manager.time_compression.duration).toBe(2000);
  });

  it('re-dispatches the container content box when scrollbar width changes', () => {
    const scheduler = new TraceScheduler();
    const manager = new VirtualizedViewManager(
      {list: {width: 0.5}, span_list: {width: 0.5}},
      scheduler,
      new TraceView(),
      ThemeFixture()
    );

    manager.view.setTracePhysicalSpace([0, 0, 500, 200], [0, 0, 250, 200]);

    const container = document.createElement('div');
    container.style.paddingTop = '38px';
    container.style.paddingLeft = '10px';
    container.style.paddingRight = '10px';
    manager.container = container;

    jest
      .spyOn(container, 'getBoundingClientRect')
      .mockReturnValue({
        x: 0,
        y: 0,
        top: 0,
        left: 0,
        bottom: 238,
        right: 520,
        width: 520,
        height: 238,
        toJSON: () => ({}),
      });

    let dispatchedContainerPhysicalSpace: [number, number, number, number] | null = null;
    scheduler.on('set container physical space', containerPhysicalSpace => {
      dispatchedContainerPhysicalSpace = containerPhysicalSpace;
    });

    manager.onScrollbarWidthChange(14);

    // 520 - 10 (paddingLeft) - 10 (paddingRight) = 500
    // 238 - 38 (paddingTop) = 200
    expect(dispatchedContainerPhysicalSpace).toEqual([0, 0, 500, 200]);
  });

  describe('computeSpanCSSMatrixTransform', () => {
    it('enforces min scaling', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

      expect(manager.computeSpanCSSMatrixTransform([0, 0.1])).toEqual([
        0.001, 0, 0, 1, 0, 0,
      ]);
    });
    it('computes width scaling correctly', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 100, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

      expect(manager.computeSpanCSSMatrixTransform([0, 100])).toEqual([1, 0, 0, 1, 0, 0]);
    });

    it('computes x position correctly', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

      expect(manager.computeSpanCSSMatrixTransform([50, 1000])).toEqual([
        1, 0, 0, 1, 50, 0,
      ]);
    });

    it('computes span x position correctly', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

      expect(manager.computeSpanCSSMatrixTransform([50, 1000])).toEqual([
        1, 0, 0, 1, 50, 0,
      ]);
    });

    describe('when start is not 0', () => {
      it('computes width scaling correctly', () => {
        const manager = new VirtualizedViewManager(
          {list: {width: 0}, span_list: {width: 1}},
          new TraceScheduler(),
          new TraceView(),
          ThemeFixture()
        );

        manager.view.setTraceSpace([100, 0, 100, 1]);
        manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

        expect(manager.computeSpanCSSMatrixTransform([100, 100])).toEqual([
          1, 0, 0, 1, 0, 0,
        ]);
      });
      it('computes x position correctly when view is offset', () => {
        const manager = new VirtualizedViewManager(
          {list: {width: 0}, span_list: {width: 1}},
          new TraceScheduler(),
          new TraceView(),
          ThemeFixture()
        );

        manager.view.setTraceSpace([100, 0, 100, 1]);
        manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

        expect(manager.computeSpanCSSMatrixTransform([100, 100])).toEqual([
          1, 0, 0, 1, 0, 0,
        ]);
      });
    });
  });

  describe('transformXFromTimestamp', () => {
    it('computes x position correctly', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

      expect(manager.transformXFromTimestamp(50)).toBe(50);
    });

    it('computes x position correctly when view is offset', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([50, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

      manager.view.trace_view.x = 50;

      expect(manager.transformXFromTimestamp(-50)).toBe(-150);
    });

    it('when view is offset and scaled', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([100, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      manager.view.setTraceView({width: 500, x: 500});

      expect(Math.round(manager.transformXFromTimestamp(100))).toBe(-1000);
    });
  });

  describe('trace issue icon placement', () => {
    it('does not treat icons away from the physical right edge as end-clamped in a zoomed view', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      manager.view.setTraceView({width: 100, x: 100});
      manager.recomputeSpanToPXMatrix();

      expect(manager.computeTraceIconPlacement(109.5, 18, [100, 100]).edge).toBeNull();
    });

    it('uses current view geometry before the span matrix has been recomputed', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 500, 1]);
      manager.view.setTraceView({width: 100, x: 100});

      const placement = manager.computeTraceIconPlacement(199.5, 18, [100, 100]);

      expect(placement.edge).toBe('end');
      expect(placement.anchorTimestamp).toBe(200);
      expect(placement.bounds).toEqual([196.4, 200]);
    });

    it('anchors end-clamped icons to the visible trace end in a zoomed view', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      manager.view.setTraceView({width: 100, x: 100});
      manager.recomputeSpanToPXMatrix();

      const placement = manager.computeTraceIconPlacement(199.5, 18, [100, 100]);

      expect(placement.edge).toBe('end');
      expect(placement.anchorTimestamp).toBe(200);
    });

    it('moves span issue icons with the view', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

      const error = {
        event_id: 'error',
        issue_id: 1,
        level: 'error',
        start_timestamp: 0.15,
      };
      const node = {
        value: {errors: [error], occurrences: []},
        errors: new Set([error]),
        occurrences: new Set(),
        space: [100, 100],
        clockDriftOffsetMs: 0,
      } as unknown as BaseNode;

      // As placed by its row while the view was zoomed in left of the span
      const icon = document.createElement('div');
      icon.className = 'TraceIcon TraceIconEnd';
      icon.style.left = '0%';
      const bar = document.createElement('div');
      bar.appendChild(icon);

      manager.registerColumnRef('list', document.createElement('div'), 0, node);
      manager.registerSpanBarRef(bar, node.space, 'red', 0);
      manager.draw();

      expect(icon).toHaveStyle({left: '50%'});
      expect(icon).not.toHaveClass('TraceIconEnd');
    });
  });

  describe('span text placement', () => {
    function makeNode(clockDriftOffsetMs = 0): BaseNode {
      return {
        errors: new Set(),
        occurrences: new Set(),
        clockDriftOffsetMs,
        isClockDriftCorrectionRoot: clockDriftOffsetMs !== 0,
      } as unknown as BaseNode;
    }

    function makeManager() {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      manager.recomputeSpanToPXMatrix();
      return manager;
    }

    const shifted = makeNode(100);

    it('makes room for the clock drift icon when placing the text left of the span', () => {
      const manager = makeManager();
      // The span is in the right half, so the text is placed left of it
      const span: [number, number] = [800, 100];

      const [insideWithout, withoutIcon] = manager.computeSpanTextPlacement(
        makeNode(),
        span,
        '100.00ms'
      );
      const [insideWith, withIcon] = manager.computeSpanTextPlacement(
        // Shifted far enough that the text does not have to avoid the ghost
        makeNode(400),
        span,
        '100.00ms'
      );

      expect(insideWithout).toBe(0);
      expect(insideWith).toBe(0);
      expect(withoutIcon! - withIcon!).toBe(
        CLOCK_DRIFT_ICON_SIZE_PX + CLOCK_DRIFT_ICON_GAP_PX
      );
    });

    it('keeps the text in place when placing it right of the span', () => {
      const manager = makeManager();
      // The span is in the left half, so the text is placed right of it, starting with the icon
      const span: [number, number] = [100, 100];

      expect(manager.computeSpanTextPlacement(shifted, span, '100.00ms')).toEqual(
        manager.computeSpanTextPlacement(makeNode(), span, '100.00ms')
      );
    });

    describe('next to a collapsed gap', () => {
      const span: [number, number] = [0, 10];
      // The span is followed by a gap and then by activity until the end of the trace
      const nodes = [
        {...shifted, type: 'span', space: span},
        {type: 'span', space: [400, 600]},
      ] as BaseNode[];

      function drawGapMarker(manager: VirtualizedViewManager) {
        manager.recomputeSpanToPXMatrix();
        const ref = document.createElement('div');
        Object.defineProperty(ref, 'offsetWidth', {value: 56});
        manager.collapsed_gap_markers[0] = {gap: manager.time_compression.gaps[0]!, ref};
        manager.drawCollapsedGapMarkers();
      }

      it('keeps room for the duration label before the gap', () => {
        const manager = makeManager();
        jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(50);
        manager.recomputeTimeCompression({
          enabled: true,
          traceSpace: [0, 1000],
          nodes,
          indicators: [],
        });
        drawGapMarker(manager);

        const [inside, textTransform] = manager.computeSpanTextPlacement(
          shifted,
          span,
          '100.00ms'
        );

        expect(inside).toBe(0);
        expect(textTransform).toBe(manager.transformXFromTimestamp(10) + 3);
        expect(
          manager.spanTextOverlapsCollapsedGap(
            textTransform,
            50 + CLOCK_DRIFT_ICON_SIZE_PX + CLOCK_DRIFT_ICON_GAP_PX
          )
        ).toBe(false);
      });

      it('does not move the duration label out of the view to avoid the gap marker', () => {
        const manager = makeManager();
        jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(50);
        // Without the label buffer of the manager, the marker leaves no room for the label
        manager.time_compression = TraceTimeCompression.FromVisibleItems({
          enabled: true,
          traceSpace: [0, 1000],
          physicalWidth: 1000,
          nodes,
          indicators: [],
        });
        drawGapMarker(manager);

        const [inside, textTransform] = manager.computeSpanTextPlacement(
          shifted,
          span,
          '100.00ms'
        );

        expect(inside).toBe(0);
        expect(textTransform).toBe(manager.transformXFromTimestamp(10) + 3);
      });
    });
  });

  describe('clock drift ghost', () => {
    function makeManager() {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );
      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      manager.recomputeSpanToPXMatrix();
      return manager;
    }

    function drawGhost(
      space: [number, number],
      offsetMs: number,
      manager = makeManager()
    ) {
      const ghost = {
        ghostRef: document.createElement('div'),
        connectorRef: document.createElement('div'),
        hintRef: document.createElement('div'),
        index: 0,
        offsetMs,
        space,
      };
      manager.registerClockDriftGhost(ghost);
      return ghost;
    }

    function makeShiftedNode(manager: VirtualizedViewManager) {
      const node = {
        errors: new Set(),
        occurrences: new Set(),
        clockDriftOffsetMs: 700,
        isClockDriftCorrectionRoot: true,
        makeBarTextColor: () => '',
      } as unknown as BaseNode;
      manager.columns.list.column_nodes[0] = node;
      return node;
    }

    it('connects the recorded position to the start of a span shifted later', () => {
      const {ghostRef, connectorRef} = drawGhost([400, 50], 300);

      expect(ghostRef).toHaveStyle({display: ''});
      expect(ghostRef).toHaveStyle({transform: 'translateX(100px)'});
      expect(ghostRef).toHaveStyle({width: '50px'});
      expect(connectorRef).toHaveStyle({display: ''});
      expect(connectorRef.dataset.direction).toBe('right');
      expect(connectorRef.dataset.fade).toBe('none');
      expect(connectorRef.dataset.targetClipped).toBe('false');
      expect(connectorRef).toHaveStyle({transform: 'translateX(150px)'});
      expect(connectorRef).toHaveStyle({width: '250px'});
    });

    it('connects the recorded position to the end of a span shifted earlier', () => {
      const {ghostRef, connectorRef} = drawGhost([100, 50], -300);

      expect(ghostRef).toHaveStyle({transform: 'translateX(400px)'});
      expect(connectorRef.dataset.direction).toBe('left');
      expect(connectorRef).toHaveStyle({transform: 'translateX(150px)'});
      expect(connectorRef).toHaveStyle({width: '250px'});
    });

    it('only shows the recorded position if it is too close for a connector', () => {
      const {ghostRef, connectorRef} = drawGhost([400, 50], 55);

      expect(ghostRef).toHaveStyle({display: ''});
      expect(connectorRef).toHaveStyle({display: 'none'});
    });

    it('fades in from the left edge if the span was recorded before the trace', () => {
      const {ghostRef, connectorRef, hintRef} = drawGhost([400, 50], 2000);

      expect(ghostRef).toHaveStyle({display: 'none'});
      expect(connectorRef).toHaveStyle({display: ''});
      expect(connectorRef.dataset.direction).toBe('right');
      expect(connectorRef.dataset.fade).toBe('left');
      expect(connectorRef).toHaveStyle({transform: 'translateX(4px)'});
      expect(connectorRef).toHaveStyle({width: '396px'});
      // The faded end explains that the recorded position is out of reach
      expect(hintRef).toHaveStyle({display: ''});
      expect(hintRef).toHaveStyle({transform: 'translateX(4px)'});
      expect(hintRef).toHaveStyle({width: '32px'});
    });

    it('fades in from the right edge if the span was recorded after the trace', () => {
      const {ghostRef, connectorRef, hintRef} = drawGhost([100, 50], -5000);

      expect(ghostRef).toHaveStyle({display: 'none'});
      expect(connectorRef.dataset.direction).toBe('left');
      expect(connectorRef.dataset.fade).toBe('right');
      expect(connectorRef).toHaveStyle({transform: 'translateX(150px)'});
      expect(connectorRef).toHaveStyle({width: `${1000 - 4 - 150}px`});
      expect(hintRef).toHaveStyle({display: ''});
      expect(hintRef).toHaveStyle({transform: `translateX(${1000 - 4 - 32}px)`});
    });

    it('does not explain the faded end if zooming out shows the recorded position', () => {
      const manager = makeManager();
      manager.view.setTraceView({x: 500, width: 500});
      manager.recomputeSpanToPXMatrix();

      // Recorded at 300, inside the trace but left of the view
      const {connectorRef, hintRef} = drawGhost([700, 50], 400, manager);

      expect(connectorRef.dataset.fade).toBe('left');
      expect(hintRef).toHaveStyle({display: 'none'});
    });

    it('hides the connector if a span shifted later was recorded past the right edge', () => {
      // The span and where it was recorded are both later than the view
      const {ghostRef, connectorRef} = drawGhost([1500, 50], 300);

      expect(ghostRef).toHaveStyle({display: 'none'});
      expect(connectorRef).toHaveStyle({display: 'none'});
    });

    it('hides the connector if a span shifted earlier was recorded past the left edge', () => {
      // The span and where it was recorded are both earlier than the view
      const {ghostRef, connectorRef} = drawGhost([-1500, 50], -300);

      expect(ghostRef).toHaveStyle({display: 'none'});
      expect(connectorRef).toHaveStyle({display: 'none'});
    });

    it('fades out the span end without an arrowhead if the span is out of view', () => {
      const {ghostRef, connectorRef} = drawGhost([1500, 50], 1000);

      expect(ghostRef).toHaveStyle({display: ''});
      expect(connectorRef.dataset.direction).toBe('right');
      // The arrowhead would sit next to the arrow that scrolls to the span
      expect(connectorRef.dataset.fade).toBe('right');
      expect(connectorRef.dataset.targetClipped).toBe('true');
      expect(connectorRef).toHaveStyle({transform: 'translateX(550px)'});
      expect(connectorRef).toHaveStyle({width: `${1000 - 4 - 550}px`});
    });

    it('ends the connector before the duration label of the span', () => {
      const manager = makeManager();
      const space: [number, number] = [800, 100];
      const node = makeShiftedNode(manager);
      manager.registerSpanBarTextRef(document.createElement('div'), '100.00ms', space, 0);

      // The span is in the right half, so its duration label sits left of it
      const [inside, textX] = manager.computeSpanTextPlacement(node, space, '100.00ms');
      expect(inside).toBe(0);

      const {connectorRef} = drawGhost(space, 700, manager);

      expect(connectorRef).toHaveStyle({transform: 'translateX(200px)'});
      expect(connectorRef).toHaveStyle({width: `${textX! - 4 - 200}px`});
    });

    it('ends the connector before a duration label registered after the ghost', () => {
      const manager = makeManager();
      const space: [number, number] = [800, 100];
      const node = makeShiftedNode(manager);

      // A row registers its ghost before its duration label
      const {connectorRef} = drawGhost(space, 700, manager);
      manager.registerSpanBarTextRef(document.createElement('div'), '100.00ms', space, 0);

      const [, textX] = manager.computeSpanTextPlacement(node, space, '100.00ms');
      expect(connectorRef).toHaveStyle({width: `${textX! - 4 - 200}px`});
    });

    describe('duration label', () => {
      function placeLabel(space: [number, number], offsetMs: number) {
        const manager = makeManager();
        jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(50);
        const node = makeShiftedNode(manager);
        node.clockDriftOffsetMs = offsetMs;
        node.isClockDriftCorrectionRoot = false;
        return manager.computeSpanTextPlacement(node, space, '100.00ms');
      }

      it('moves left of a span shifted earlier if the ghost is right of it', () => {
        expect(placeLabel([300, 40], -50)).toEqual([0, 300 - 3 - 50]);
      });

      it('moves right of a span shifted later if the ghost is left of it', () => {
        expect(placeLabel([700, 40], 50)).toEqual([0, 740 + 3]);
      });

      it('moves away from a ghost that overlaps the span', () => {
        expect(placeLabel([300, 40], -1)).toEqual([0, 300 - 3 - 50]);
      });

      it('stays in place if the ghost is far enough away', () => {
        expect(placeLabel([300, 40], -200)).toEqual([0, 340 + 3]);
      });

      it('stays in place if there is no room on the other side', () => {
        expect(placeLabel([10, 40], -50)).toEqual([0, 50 + 3]);
      });
    });

    it('keeps the ghost of the newly selected row when the previous row unregisters', () => {
      const manager = makeManager();
      const previous = drawGhost([400, 50], 300, manager);
      const current = drawGhost([400, 50], 300, manager);

      manager.unregisterClockDriftGhost(previous);

      expect(manager.clock_drift_ghost).toBe(current);
    });
  });

  describe('isTimestampInsideCollapsedGap', () => {
    it('only treats timestamps inside collapsed gaps as hidden timeline intervals', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.setTimeCompression({
        enabled: true,
        gaps: [
          {
            start: 100,
            end: 900,
            duration: 800,
            retainedDuration: 28,
            compressedStart: 100,
            compressedEnd: 128,
          },
        ],
      } as TraceTimeCompression);

      expect(manager.isTimestampInsideCollapsedGap(99)).toBe(false);
      expect(manager.isTimestampInsideCollapsedGap(100)).toBe(false);
      expect(manager.isTimestampInsideCollapsedGap(500)).toBe(true);
      expect(manager.isTimestampInsideCollapsedGap(900)).toBe(false);
      expect(manager.isTimestampInsideCollapsedGap(901)).toBe(false);
    });
  });

  describe('drawCollapsedGapMarkers', () => {
    it('centers markers using the actual compressed gap width', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 100, 1], [0, 0, 100, 1]);
      manager.time_compression = TraceTimeCompression.FromVisibleItems({
        enabled: true,
        traceSpace: [0, 1000],
        physicalWidth: 100,
        nodes: [
          {type: 'span', space: [100, 0]},
          {type: 'span', space: [900, 0]},
        ] as any,
        indicators: [],
      });
      manager.recomputeSpanToPXMatrix();

      const gap = manager.time_compression.gaps[0]!;
      const markerRef = document.createElement('div');
      Object.defineProperty(markerRef, 'offsetWidth', {value: 40});
      manager.collapsed_gap_markers[0] = {gap, ref: markerRef};

      manager.drawCollapsedGapMarkers();

      const placement = manager.transformXFromTimestamp(gap.start);
      const actualGapWidth =
        manager.transformXFromTimestamp(gap.end) -
        manager.transformXFromTimestamp(gap.start);
      const markerLeft = Number.parseFloat(
        markerRef.style.transform.replace('translateX(', '')
      );

      expect(markerLeft).toBeCloseTo(placement + actualGapWidth / 2 - 20);
    });

    it('treats nearby timeline labels as overlapping collapsed gap markers', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      manager.time_compression = TraceTimeCompression.FromVisibleItems({
        enabled: true,
        traceSpace: [0, 1000],
        physicalWidth: 1000,
        nodes: [
          {type: 'span', space: [100, 0]},
          {type: 'span', space: [900, 0]},
        ] as any,
        indicators: [],
      });
      manager.recomputeSpanToPXMatrix();

      const gap = manager.time_compression.gaps[0]!;
      const markerRef = document.createElement('div');
      Object.defineProperty(markerRef, 'offsetWidth', {value: 40});
      manager.collapsed_gap_markers[0] = {gap, ref: markerRef};
      manager.drawCollapsedGapMarkers();

      const indicatorRef = document.createElement('div');
      const labelRef = document.createElement('div');
      Object.defineProperty(labelRef, 'offsetWidth', {value: 30});
      indicatorRef.appendChild(labelRef);

      const markerLeft = Number.parseFloat(
        markerRef.style.transform.replace('translateX(', '')
      );
      const indicatorPlacement = markerLeft + markerRef.offsetWidth + 4;

      expect(
        manager.timelineIndicatorOverlapsCollapsedGapMarker(
          indicatorRef,
          indicatorPlacement
        )
      ).toBe(true);
    });
  });

  describe('vertical indicator labels', () => {
    function setupIndicator(start: number) {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

      const indicatorRef = document.createElement('div');
      const labelRef = document.createElement('div');
      manager.indicators[0] = {
        ref: indicatorRef,
        indicator: {start} as TraceTree['indicators'][0],
      };
      manager.vertical_indicator_labels[0] = labelRef;

      return {manager, indicatorRef, labelRef};
    }

    it('keeps the line and label visible when the indicator is at the right edge', () => {
      const {manager, indicatorRef, labelRef} = setupIndicator(1000);
      // Simulate a prior draw pass having culled the line and label to opacity 0.
      indicatorRef.style.opacity = '0';
      labelRef.style.opacity = '0';

      manager.draw();

      expect(labelRef).toHaveStyle({opacity: '1'});
      expect(indicatorRef).toHaveStyle({opacity: '1'});
    });

    it('keeps the line and label visible when the indicator is at the left edge', () => {
      const {manager, indicatorRef, labelRef} = setupIndicator(0);
      indicatorRef.style.opacity = '0';
      labelRef.style.opacity = '0';

      manager.draw();

      expect(labelRef).toHaveStyle({opacity: '1'});
      expect(indicatorRef).toHaveStyle({opacity: '1'});
    });
  });

  describe('onZoomIntoSpace', () => {
    it.each([
      {
        start: 500,
        duration: 1,
        physicalWidth: 1000,
        padding: true,
        x: 499.926,
        width: 1.148,
      },
      {
        start: 500,
        duration: 0.2,
        physicalWidth: 1000,
        padding: true,
        x: 499.526,
        width: 1.148,
      },
      {
        start: 500,
        duration: 0,
        physicalWidth: 1000,
        padding: true,
        x: 499.426,
        width: 1.148,
      },
      {start: 0, duration: 1, physicalWidth: 1000, padding: true, x: 0, width: 1.148},
      {
        start: 999,
        duration: 1,
        physicalWidth: 1000,
        padding: true,
        x: 998.852,
        width: 1.148,
      },
      {start: 500, duration: 1, physicalWidth: 300, padding: true, x: 500, width: 1},
      {start: 500, duration: 1, physicalWidth: 1000, padding: false, x: 500, width: 1},
    ])(
      'preserves zoom bounds and repeated targets for %o',
      ({start, duration, physicalWidth, padding, x, width}) => {
        const scheduler = new TraceScheduler();
        const manager = new VirtualizedViewManager(
          {list: {width: 0.5}, span_list: {width: 0.5}},
          scheduler,
          new TraceView(),
          ThemeFixture()
        );
        const origin = 10_000;
        manager.view.setTraceSpace([origin, 0, 1000, 1]);
        manager.view.setTracePhysicalSpace(
          [0, 0, physicalWidth, 1],
          [0, 0, physicalWidth, 1]
        );
        manager.setTimeCompression(
          TraceTimeCompression.FromVisibleItems({
            enabled: true,
            traceSpace: [origin, 1000],
            physicalWidth,
            nodes: [
              {type: 'transaction', space: [origin, 100]} as unknown as BaseNode,
              {type: 'span', space: [origin + 500, 100]} as unknown as BaseNode,
              {type: 'span', space: [origin + 900, 100]} as unknown as BaseNode,
            ],
            indicators: [],
          })
        );
        manager.recomputeSpanToPXMatrix();
        scheduler.on('set trace view', view => {
          manager.view.setTraceView(view);
          manager.recomputeSpanToPXMatrix();
        });
        const animationFrameSpy = jest
          .spyOn(window, 'requestAnimationFrame')
          .mockImplementation(callback => {
            callback(performance.now() + 1000);
            return 0;
          });

        manager.onZoomIntoSpace([origin + start, duration], {padding});
        const firstView = manager.view.trace_view.serialize();
        manager.onZoomIntoSpace([origin + start, duration], {padding});
        animationFrameSpy.mockRestore();

        expect(manager.view.trace_view.x).toBeCloseTo(x);
        expect(manager.view.trace_view.width).toBeCloseTo(width);
        expect(manager.view.trace_view.serialize()).toEqual(firstView);
      }
    );
  });

  describe('horizontal scrolling', () => {
    it('zooms to a fake span from the trace start to the vital timestamp', () => {
      const scheduler = new TraceScheduler();
      const manager = new VirtualizedViewManager(
        {list: {width: 0.5}, span_list: {width: 0.5}},
        scheduler,
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([10_000, 0, 20_000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      scheduler.on('set trace view', view => manager.view.setTraceView(view));
      const animationFrameSpy = jest
        .spyOn(window, 'requestAnimationFrame')
        .mockImplementation(callback => {
          callback(performance.now() + 1000);
          return 0;
        });

      manager.onZoomToVital(26_000, 'lcp');
      animationFrameSpy.mockRestore();

      expect(manager.view.trace_view.x).toBe(0);
      expect(manager.view.trace_view.width).toBe(16_800);
    });

    it('does not zoom again when already at the vital target', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0.5}, span_list: {width: 0.5}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([10_000, 0, 20_000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      const animationFrameSpy = jest
        .spyOn(window, 'requestAnimationFrame')
        .mockImplementation(callback => {
          callback(performance.now() + 1000);
          return 0;
        });
      const zoomSpy = jest.spyOn(manager, 'onZoomIntoSpace');

      manager.onZoomToVital(26_000, 'lcp');
      manager.onZoomToVital(26_000, 'lcp');
      animationFrameSpy.mockRestore();

      expect(zoomSpy).toHaveBeenCalledTimes(1);
      expect(zoomSpy).toHaveBeenCalledWith([10_000, 16_800], {padding: false});
    });

    it('uses compressed viewport width when the real viewport is at max zoom', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0.5}, span_list: {width: 0.5}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      manager.time_compression = TraceTimeCompression.FromVisibleItems({
        enabled: true,
        traceSpace: [0, 1000],
        physicalWidth: 1000,
        nodes: [
          {type: 'span', space: [0, 10]},
          {type: 'span', space: [990, 10]},
        ] as any,
        indicators: [],
      });
      manager.view.setTraceView({x: 500, width: manager.view.MAX_ZOOM_PRECISION_MS});

      const compressedView = manager.getCompressedView();
      expect(compressedView.width).toBeCloseTo(
        compressedView.right - compressedView.left
      );
      expect(compressedView.width).toBeLessThan(manager.view.MAX_ZOOM_PRECISION_MS);

      const realTimestampAtRightEdge =
        manager.getConfigSpaceCursor({
          x: manager.view.trace_physical_space.width,
          y: 0,
        })[0] + manager.view.to_origin;
      expect(realTimestampAtRightEdge).toBeCloseTo(501);
    });

    describe('onWheel (timeline/span durations)', () => {
      it.each([{deltaX: -100}, {shiftKey: true, deltaY: -100}])(
        'preserves compressed zoom at a boundary with %j',
        wheelOptions => {
          const scheduler = new TraceScheduler();
          const manager = new VirtualizedViewManager(
            {list: {width: 0.5}, span_list: {width: 0.5}},
            scheduler,
            new TraceView(),
            ThemeFixture()
          );
          manager.view.setTraceSpace([0, 0, 1000, 1]);
          manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
          manager.time_compression = TraceTimeCompression.FromVisibleItems({
            enabled: true,
            traceSpace: [0, 1000],
            physicalWidth: 1000,
            nodes: [
              {type: 'span', space: [0, 100]} as BaseNode,
              {type: 'span', space: [900, 100]} as BaseNode,
            ],
            indicators: [],
          });
          manager.view.setTraceView({x: 0, width: 500});
          scheduler.on('set trace view', view => manager.view.setTraceView(view));
          const compressedWidth = manager.getCompressedView().width;

          manager.onWheel(new WheelEvent('wheel', wheelOptions));

          expect(manager.view.trace_view.x).toBeCloseTo(0);
          expect(manager.view.trace_view.width).toBeCloseTo(500);
          expect(manager.getCompressedView().width).toBeCloseTo(compressedWidth);
        }
      );

      it('keeps the cursor anchored when zooming a compressed timeline', () => {
        const scheduler = new TraceScheduler();
        const manager = new VirtualizedViewManager(
          {list: {width: 0.5}, span_list: {width: 0.5}},
          scheduler,
          new TraceView(),
          ThemeFixture()
        );

        manager.view.setTraceSpace([0, 0, 1000, 1]);
        manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
        manager.time_compression = TraceTimeCompression.FromVisibleItems({
          enabled: true,
          traceSpace: [0, 1000],
          physicalWidth: 1000,
          nodes: [
            {type: 'transaction', space: [0, 100]},
            {type: 'span', space: [500, 100]},
          ] as any,
          indicators: [],
        });

        const cursorX = 165;
        const cursorTimestamp =
          manager.getConfigSpaceCursor({x: cursorX, y: 0})[0] + manager.view.to_origin;
        const wheelEvent = new WheelEvent('wheel', {
          ctrlKey: true,
          deltaY: -10,
          bubbles: true,
          cancelable: true,
        });
        Object.defineProperty(wheelEvent, 'offsetX', {value: cursorX});

        let dispatchedView: {width?: number; x?: number} | null = null;
        scheduler.on('set trace view', (view: {width?: number; x?: number}) => {
          dispatchedView = view;
        });

        manager.onWheel(wheelEvent);
        expect(dispatchedView).not.toBeNull();

        manager.view.setTraceView(dispatchedView!);
        const compressedView = manager.getCompressedView();
        const remappedCursorX =
          ((manager.time_compression.toCompressedOffset(cursorTimestamp) -
            compressedView.left) /
            compressedView.width) *
          manager.view.trace_physical_space.width;

        expect(remappedCursorX).toBeCloseTo(cursorX);
      });

      it('scrolls horizontally with shift + vertical wheel', () => {
        const scheduler = new TraceScheduler();
        const manager = new VirtualizedViewManager(
          {list: {width: 0.5}, span_list: {width: 0.5}},
          scheduler,
          new TraceView(),
          ThemeFixture()
        );

        manager.view.setTraceSpace([0, 0, 1000, 1]);
        manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 500, 1]);

        const initialX = manager.view.trace_view.x;

        // Simulate shift + vertical mouse wheel scroll (browser converts to horizontal)
        const wheelEvent = new WheelEvent('wheel', {
          deltaX: 50, // Browser converts shift+vertical to horizontal
          deltaY: 0,
          shiftKey: true,
          bubbles: true,
          cancelable: true,
        });

        let dispatchedView: {width?: number; x?: number} | null = null;
        scheduler.on('set trace view', (view: {width?: number; x?: number}) => {
          dispatchedView = view;
        });

        manager.onWheel(wheelEvent);

        expect(dispatchedView).not.toBeNull();
        expect(dispatchedView!.x).toBeGreaterThan(initialX);
      });

      it('scrolls horizontally with trackpad horizontal swipe', () => {
        const scheduler = new TraceScheduler();
        const manager = new VirtualizedViewManager(
          {list: {width: 0.5}, span_list: {width: 0.5}},
          scheduler,
          new TraceView(),
          ThemeFixture()
        );

        manager.view.setTraceSpace([0, 0, 1000, 1]);
        manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 500, 1]);

        const initialX = manager.view.trace_view.x;

        // Simulate trackpad horizontal swipe
        const wheelEvent = new WheelEvent('wheel', {
          deltaX: 50,
          deltaY: 0,
          shiftKey: false,
          bubbles: true,
          cancelable: true,
        });

        let dispatchedView: {width?: number; x?: number} | null = null;
        scheduler.on('set trace view', (view: {width?: number; x?: number}) => {
          dispatchedView = view;
        });

        manager.onWheel(wheelEvent);

        expect(dispatchedView).not.toBeNull();
        expect(dispatchedView!.x).toBeGreaterThan(initialX);
      });

      it('does not scroll horizontally with vertical wheel (no shift)', () => {
        const scheduler = new TraceScheduler();
        const manager = new VirtualizedViewManager(
          {list: {width: 0.5}, span_list: {width: 0.5}},
          scheduler,
          new TraceView(),
          ThemeFixture()
        );

        manager.view.setTraceSpace([0, 0, 1000, 1]);
        manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 500, 1]);

        // Simulate vertical mouse wheel scroll without shift
        const wheelEvent = new WheelEvent('wheel', {
          deltaX: 0,
          deltaY: 50,
          shiftKey: false,
          bubbles: true,
          cancelable: true,
        });

        let dispatchedView: {width?: number; x?: number} | null = null;
        scheduler.on('set trace view', (view: {width?: number; x?: number}) => {
          dispatchedView = view;
        });

        manager.onWheel(wheelEvent);

        // Should not dispatch for vertical-only scroll without shift
        expect(dispatchedView).not.toBeNull();
        expect(dispatchedView!.x).toBe(0);
      });
    });

    describe('onSyncedScrollbarScroll (span names list)', () => {
      it('scrolls horizontally with shift + vertical wheel', () => {
        const manager = new VirtualizedViewManager(
          {list: {width: 0.5}, span_list: {width: 0.5}},
          new TraceScheduler(),
          new TraceView(),
          ThemeFixture()
        );

        manager.view.setTraceSpace([0, 0, 1000, 1]);
        manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 500, 1]);

        // Set up scrollable content (span names wider than container)
        manager.row_measurer.cache.set({id: 'test-node'} as any, 800);
        manager.row_measurer.max = 800;

        const initialTranslate = manager.columns.list.translate[0];

        // Simulate shift + vertical mouse wheel scroll (browser converts to horizontal)
        const wheelEvent = new WheelEvent('wheel', {
          deltaX: 50, // Browser converts shift+vertical to horizontal
          deltaY: 0,
          shiftKey: true,
          bubbles: true,
          cancelable: true,
        });

        manager.onSyncedScrollbarScroll(wheelEvent);

        // Should update the translate value to scroll left
        expect(manager.columns.list.translate[0]).toBeLessThan(initialTranslate);
      });

      it('scrolls horizontally with trackpad horizontal swipe', () => {
        const manager = new VirtualizedViewManager(
          {list: {width: 0.5}, span_list: {width: 0.5}},
          new TraceScheduler(),
          new TraceView(),
          ThemeFixture()
        );

        manager.view.setTraceSpace([0, 0, 1000, 1]);
        manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 500, 1]);

        // Set up scrollable content
        manager.row_measurer.cache.set({id: 'test-node'} as any, 800);
        manager.row_measurer.max = 800;

        const initialTranslate = manager.columns.list.translate[0];

        // Simulate trackpad horizontal swipe
        const wheelEvent = new WheelEvent('wheel', {
          deltaX: 50,
          deltaY: 0,
          shiftKey: false,
          bubbles: true,
          cancelable: true,
        });

        manager.onSyncedScrollbarScroll(wheelEvent);

        expect(manager.columns.list.translate[0]).toBeLessThan(initialTranslate);
      });

      it('does not scroll when content fits within container', () => {
        const manager = new VirtualizedViewManager(
          {list: {width: 0.5}, span_list: {width: 0.5}},
          new TraceScheduler(),
          new TraceView(),
          ThemeFixture()
        );

        manager.view.setTraceSpace([0, 0, 1000, 1]);
        manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 500, 1]);

        // Content fits within container (no overflow)
        manager.row_measurer.cache.set({id: 'test-node'} as any, 200);
        manager.row_measurer.max = 200;

        const initialTranslate = manager.columns.list.translate[0];

        const wheelEvent = new WheelEvent('wheel', {
          deltaX: 50,
          deltaY: 0,
          shiftKey: true,
          bubbles: true,
          cancelable: true,
        });

        manager.onSyncedScrollbarScroll(wheelEvent);

        // Should not scroll when there's no overflow
        expect(manager.columns.list.translate[0]).toBe(initialTranslate);
      });
    });
  });

  describe('computeSpanTextPlacement', () => {
    it('uses ceil(text_width) when placing text outside on the left', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

      jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(10.2);

      const node = {errors: new Set(), occurrences: new Set()} as any;
      const [inside, textTransform] = manager.computeSpanTextPlacement(
        node,
        [800, 50],
        '32.34ms'
      );

      expect(inside).toBe(0);
      expect(textTransform).toBe(786);
    });

    it('keeps right-outside placement behavior unchanged', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

      jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(10.2);

      const node = {errors: new Set(), occurrences: new Set()} as any;
      const [inside, textTransform] = manager.computeSpanTextPlacement(
        node,
        [100, 50],
        '32.34ms'
      );

      expect(inside).toBe(0);
      expect(textTransform).toBe(153);
    });

    it('keeps grouped issue pill bounds centered when it does not cross the view edge', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

      jest.spyOn(manager.text_measurer, 'measure').mockImplementation(text => {
        if (text === '2') {
          return 6.5;
        }
        return 38;
      });

      const childErrorA = {
        event_id: 'child-error-a',
        issue_id: 1,
        level: 'warning',
        start_timestamp: 0.1005,
      };
      const childErrorB = {
        event_id: 'child-error-b',
        issue_id: 2,
        level: 'warning',
        start_timestamp: 0.1005,
      };
      const childErrorC = {
        event_id: 'child-error-c',
        issue_id: 3,
        level: 'warning',
        start_timestamp: 0.1005,
      };
      const node = {
        value: {errors: [], occurrences: []},
        errors: new Set([childErrorA, childErrorB, childErrorC]),
        occurrences: new Set(),
      } as any;

      const [inside, textTransform] = manager.computeSpanTextPlacement(
        node,
        [100, 1],
        '1.00ms'
      );

      expect(inside).toBe(0);
      expect(textTransform).toBe(119.5);
    });

    it('keeps direct issue icon bounds centered when it does not cross the view edge', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(38);

      const directError = {
        event_id: 'direct-error',
        issue_id: 1,
        level: 'warning',
        start_timestamp: 0.1005,
      };
      const node = {
        value: {errors: [directError], occurrences: []},
        errors: new Set([directError]),
        occurrences: new Set(),
      } as any;

      const [inside, textTransform] = manager.computeSpanTextPlacement(
        node,
        [100, 1],
        '1.00ms'
      );

      expect(inside).toBe(0);
      expect(textTransform).toBe(112.5);
    });

    it('uses the physical viewport edge for issue icon bounds in a zoomed view', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      manager.view.setTraceView({width: 100, x: 100});
      manager.recomputeSpanToPXMatrix();
      jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(38);

      const directError = {
        event_id: 'direct-error',
        issue_id: 1,
        level: 'warning',
        start_timestamp: 0.1095,
      };
      const node = {
        value: {errors: [directError], occurrences: []},
        errors: new Set([directError]),
        occurrences: new Set(),
      } as any;

      const [inside, textTransform] = manager.computeSpanTextPlacement(
        node,
        [109, 1],
        '1.00ms'
      );

      expect(inside).toBe(0);
      expect(textTransform).toBeCloseTo(107);
    });

    it('places right-outside text after a view-edge anchored direct issue icon', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(38);

      const directError = {
        event_id: 'direct-error',
        issue_id: 1,
        level: 'warning',
        start_timestamp: 0.0005,
      };
      const node = {
        value: {errors: [directError], occurrences: []},
        errors: new Set([directError]),
        occurrences: new Set(),
      } as any;

      const [inside, textTransform] = manager.computeSpanTextPlacement(
        node,
        [0, 1],
        '1.00ms'
      );

      expect(inside).toBe(0);
      expect(textTransform).toBe(21);
    });

    it('places right-outside text after a view-edge anchored grouped issue pill', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

      jest.spyOn(manager.text_measurer, 'measure').mockImplementation(text => {
        if (text === '1') {
          return 6.5;
        }
        return 38;
      });

      const childErrorA = {
        event_id: 'child-error-a',
        issue_id: 1,
        level: 'warning',
        start_timestamp: 0.0005,
      };
      const childErrorB = {
        event_id: 'child-error-b',
        issue_id: 2,
        level: 'warning',
        start_timestamp: 0.0005,
      };
      const node = {
        value: {errors: [], occurrences: []},
        errors: new Set([childErrorA, childErrorB]),
        occurrences: new Set(),
      } as any;

      const [inside, textTransform] = manager.computeSpanTextPlacement(
        node,
        [0, 1],
        '1.00ms'
      );

      expect(inside).toBe(0);
      expect(textTransform).toBe(35);
    });

    it('uses ceil(text_width) when placing text inside on the right', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 200, 1], [0, 0, 200, 1]);
      manager.view.setTraceView({width: 100, x: 950});

      const measuredWidth = 200.2;
      jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(measuredWidth);

      const node = {errors: new Set(), occurrences: new Set()} as any;
      const [inside, textTransform] = manager.computeSpanTextPlacement(
        node,
        [900, 50],
        '32.34ms'
      );

      expect(inside).toBe(1);
      expect(textTransform).toBe(
        manager.transformXFromTimestamp(950) - 3 - Math.ceil(measuredWidth)
      );
    });

    it('uses ceil(text_width) for window-right placement when span covers the view', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      manager.view.setTraceView({width: 100, x: 100});

      const measuredWidth = 10.2;
      jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(measuredWidth);

      const node = {errors: new Set(), occurrences: new Set()} as any;
      const [inside, textTransform] = manager.computeSpanTextPlacement(
        node,
        [50, 200],
        '32.34ms'
      );

      expect(inside).toBe(1);
      expect(textTransform).toBe(
        manager.transformXFromTimestamp(200) - 3 - Math.ceil(measuredWidth)
      );
    });

    it('uses ceil(text_width) for right-window-edge anchoring inside a partial span', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      manager.view.setTraceView({width: 100, x: 100});

      const measuredWidth = 10.2;
      jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(measuredWidth);

      const node = {errors: new Set(), occurrences: new Set()} as any;
      const [inside, textTransform] = manager.computeSpanTextPlacement(
        node,
        [150, 100],
        '32.34ms'
      );

      expect(inside).toBe(1);
      expect(textTransform).toBe(
        manager.transformXFromTimestamp(200) - 3 - Math.ceil(measuredWidth)
      );
    });

    it('uses ceil(text_width) for near-right-edge fit checks before inside-right placement', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 100, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 100, 1], [0, 0, 100, 1]);

      const measuredWidth = 50.3;
      jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(measuredWidth);

      const node = {errors: new Set(), occurrences: new Set()} as any;
      const [inside, textTransform] = manager.computeSpanTextPlacement(
        node,
        [40, 50.5],
        '32.34ms'
      );

      expect(inside).toBe(0);
      expect(textTransform).toBe(
        manager.transformXFromTimestamp(40) - 3 - Math.ceil(measuredWidth)
      );
    });

    it('uses ceil(text_width) for full-span fit checks before placing text inside', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 100, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 100, 1], [0, 0, 100, 1]);

      const measuredWidth = 50.3;
      jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(measuredWidth);

      const node = {errors: new Set(), occurrences: new Set()} as any;
      const [inside, textTransform] = manager.computeSpanTextPlacement(
        node,
        [49.6, 50.5],
        '32.34ms'
      );

      expect(inside).toBe(0);
      expect(textTransform).toBe(manager.transformXFromTimestamp(100.1) + 3);
    });

    it('moves duration text away from collapsed gap markers', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);
      manager.time_compression = TraceTimeCompression.FromVisibleItems({
        enabled: true,
        traceSpace: [0, 1000],
        physicalWidth: 1000,
        nodes: [
          {type: 'span', space: [0, 100]},
          {type: 'span', space: [500, 100]},
        ] as any,
        indicators: [],
      });
      manager.recomputeSpanToPXMatrix();

      const measuredWidth = 50;
      jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(measuredWidth);

      const node = {errors: new Set(), occurrences: new Set()} as any;
      const [inside, textTransform] = manager.computeSpanTextPlacement(
        node,
        [0, 100],
        '32.34ms'
      );

      expect(manager.spanTextOverlapsCollapsedGap(textTransform, measuredWidth)).toBe(
        false
      );
      expect(inside).toBe(0);
      expect(textTransform).toBe(manager.transformXFromTimestamp(100) + 3);
    });

    it('keeps duration text clear of the right side of collapsed gap markers', () => {
      const manager = new VirtualizedViewManager(
        {list: {width: 0}, span_list: {width: 1}},
        new TraceScheduler(),
        new TraceView(),
        ThemeFixture()
      );

      manager.view.setTraceSpace([0, 0, 1000, 1]);
      manager.view.setTracePhysicalSpace([0, 0, 1000, 1], [0, 0, 1000, 1]);

      const gap = {
        start: 500,
        end: 600,
        duration: 100,
        retainedDuration: 28,
        compressedStart: 500,
        compressedEnd: 528,
      };
      const removedDuration = gap.duration - gap.retainedDuration;
      manager.time_compression = {
        enabled: true,
        gaps: [gap],
        start: 0,
        duration: 1000,
        compressedDuration: 1000 - removedDuration,
        toCompressedOffset(timestamp: number) {
          if (timestamp < gap.start) {
            return timestamp;
          }
          if (timestamp <= gap.end) {
            const progress = (timestamp - gap.start) / gap.duration;
            return gap.compressedStart + progress * gap.retainedDuration;
          }
          return timestamp - removedDuration;
        },
        toRealTimestamp(compressedOffset: number) {
          if (compressedOffset < gap.compressedStart) {
            return compressedOffset;
          }
          if (compressedOffset <= gap.compressedEnd) {
            const progress =
              (compressedOffset - gap.compressedStart) / gap.retainedDuration;
            return gap.start + progress * gap.duration;
          }
          return compressedOffset + removedDuration;
        },
      };
      manager.recomputeSpanToPXMatrix();

      const markerRef = document.createElement('div');
      Object.defineProperty(markerRef, 'offsetWidth', {value: 40});
      manager.collapsed_gap_markers[0] = {gap, ref: markerRef};
      manager.drawCollapsedGapMarkers();

      const measuredWidth = 6;
      jest.spyOn(manager.text_measurer, 'measure').mockReturnValue(measuredWidth);

      const node = {errors: new Set(), occurrences: new Set()} as any;
      const spanSpace: [number, number] = [617, 5];
      const leftOutsideTransform =
        manager.transformXFromTimestamp(spanSpace[0]) - 3 - measuredWidth;

      expect(
        manager.spanTextOverlapsCollapsedGap(leftOutsideTransform, measuredWidth)
      ).toBe(true);

      const [inside, textTransform] = manager.computeSpanTextPlacement(
        node,
        spanSpace,
        '5ms'
      );

      expect(inside).toBe(0);
      expect(textTransform).toBe(manager.transformXFromTimestamp(622) + 3);
    });
  });
});
