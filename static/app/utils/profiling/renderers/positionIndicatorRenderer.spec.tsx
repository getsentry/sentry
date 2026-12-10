import {mat3, vec2} from 'gl-matrix';
import {ThemeFixture} from 'sentry-fixture/theme';

import {makeLightFlamegraphTheme} from 'sentry/utils/profiling/flamegraph/flamegraphTheme';
import {Rect} from 'sentry/utils/profiling/speedscope';

import {PositionIndicatorRenderer} from './positionIndicatorRenderer';

const theme = makeLightFlamegraphTheme(ThemeFixture());

describe('PositionIndicatorRenderer', () => {
  it('draws nothing if view is not zoomed', () => {
    const configView = new Rect(0, 0, 100, 100);
    const configSpace = new Rect(0, 0, 100, 100);

    const context: Partial<CanvasRenderingContext2D> = {
      beginPath: jest.fn(),
      rect: jest.fn(),
      fill: jest.fn(),
      strokeRect: jest.fn(),
      fillStyle: undefined,
      strokeStyle: undefined,
      lineWidth: undefined,
    };

    const canvas: Partial<HTMLCanvasElement> = {
      getContext: jest.fn().mockReturnValue(context),
    };

    const renderer = new PositionIndicatorRenderer(canvas as HTMLCanvasElement, theme);
    renderer.draw(configView, configSpace, mat3.create());

    expect(context.beginPath).not.toHaveBeenCalled();
  });

  it('draws if view is not zoomed', () => {
    const configView = new Rect(40, 40, 20, 100);
    const configSpace = new Rect(0, 0, 100, 100);

    const rect = jest.fn<void, Parameters<CanvasRenderingContext2D['rect']>>();
    const context: Partial<CanvasRenderingContext2D> = {
      beginPath: jest.fn(),
      rect,
      fill: jest.fn(),
      strokeRect: jest.fn(),
      fillStyle: undefined,
      strokeStyle: undefined,
      lineWidth: undefined,
    };

    const canvas: Partial<HTMLCanvasElement> = {
      getContext: jest.fn().mockReturnValue(context),
    };

    const renderer = new PositionIndicatorRenderer(canvas as HTMLCanvasElement, theme);
    renderer.draw(
      configView,
      configSpace,
      mat3.fromScaling(mat3.create(), vec2.fromValues(2, 2))
    );

    expect(context.beginPath).toHaveBeenCalled();
    expect(rect.mock.calls[0]).toEqual([0, 0, 200, 200]);
    // We offset x by width of the border be
    expect(rect.mock.calls[1]).toEqual([
      80 - theme.SIZES.MINIMAP_POSITION_OVERLAY_BORDER_WIDTH,
      80,
      40 + theme.SIZES.MINIMAP_POSITION_OVERLAY_BORDER_WIDTH,
      200,
    ]);
  });
});
