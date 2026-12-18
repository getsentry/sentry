import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {AnimatedIllustration} from './animatedIllustration';
import {ArtworkEntranceProvider} from './artworkEntrance';
import {BrandPageBackground} from './background';

const observers: Array<{
  callback: IntersectionObserverCallback;
  observer: IntersectionObserver;
  target: Element;
}> = [];

function setInView(isIntersecting: boolean) {
  act(() => {
    for (const {callback, observer, target} of observers) {
      callback(
        [
          {
            target,
            isIntersecting,
            intersectionRatio: isIntersecting ? 1 : 0,
            boundingClientRect: new DOMRect(0, 0, 100, 100),
            intersectionRect: new DOMRect(0, 0, 100, 100),
            rootBounds: null,
            time: 0,
          },
        ],
        observer
      );
    }
  });
}

function getCharacter(id: string) {
  const image = screen
    .getByTestId('animated-illustration')
    .querySelector<HTMLImageElement>(`[data-artwork-layer="${id}"] img`);

  if (!image) {
    throw new Error(`Character ${id} is not rendered`);
  }

  return image;
}

/**
 * jsdom runs no CSS animations. Without `AnimationEvent`, React listens for the
 * prefixed event name, so send both.
 */
function endAnimation(element: Element) {
  act(() => {
    for (const type of ['animationend', 'webkitAnimationEnd']) {
      element.dispatchEvent(new Event(type, {bubbles: true}));
    }
  });
}

function finishEntrance() {
  const artwork = screen.getByTestId('animated-illustration');
  endAnimation(screen.getByTestId('artwork-island'));
  for (const layer of artwork.querySelectorAll('[data-artwork-layer]')) {
    endAnimation(layer);
  }
}

describe('AnimatedIllustration', () => {
  const OriginalIntersectionObserver = window.IntersectionObserver;

  beforeEach(() => {
    observers.length = 0;
    window.IntersectionObserver = class extends OriginalIntersectionObserver {
      callback: IntersectionObserverCallback;

      constructor(
        callback: IntersectionObserverCallback,
        options?: IntersectionObserverInit
      ) {
        super(callback, options);
        this.callback = callback;
      }

      override observe(target: Element) {
        observers.push({callback: this.callback, observer: this, target});
      }
    };
    jest.spyOn(HTMLImageElement.prototype, 'complete', 'get').mockReturnValue(true);
    jest.spyOn(HTMLImageElement.prototype, 'naturalWidth', 'get').mockReturnValue(300);
  });

  afterEach(() => {
    window.IntersectionObserver = OriginalIntersectionObserver;
    jest.restoreAllMocks();
  });

  it('defers image requests until the artwork becomes visible', async () => {
    render(<AnimatedIllustration />);
    const artwork = screen.getByTestId('animated-illustration');
    expect(artwork.querySelector('img')).toBeNull();

    setInView(true);

    expect(getCharacter('bird')).toBeInTheDocument();
    finishEntrance();
    await waitFor(() =>
      expect(getCharacter('bird')).toHaveStyle({animationPlayState: 'running'})
    );
  });

  it('starts ambient playback with images already in the browser cache', async () => {
    render(<AnimatedIllustration />);
    setInView(true);
    finishEntrance();

    await waitFor(() =>
      expect(getCharacter('bird')).toHaveStyle({animationPlayState: 'running'})
    );
    expect(getCharacter('wizard')).toHaveStyle({animationPlayState: 'paused'});
  });

  it('plays characters on hover and holds their frame when the pointer leaves', async () => {
    render(<AnimatedIllustration />);
    setInView(true);
    finishEntrance();
    await waitFor(() =>
      expect(getCharacter('bird')).toHaveStyle({animationPlayState: 'running'})
    );

    const wizard = getCharacter('wizard');
    await userEvent.hover(wizard);
    expect(wizard).toHaveStyle({animationPlayState: 'running'});

    await userEvent.unhover(wizard);
    expect(wizard).toHaveStyle({animationPlayState: 'paused'});
  });

  it('switches the cat to its reaction frame on hover', async () => {
    render(<AnimatedIllustration />);
    setInView(true);
    finishEntrance();
    const cat = getCharacter('cat');

    await userEvent.hover(cat);
    expect(cat).toHaveStyle({objectPosition: '100% 0%'});

    await userEvent.unhover(cat);
    expect(cat).toHaveStyle({objectPosition: '0% 0%'});
  });

  it('plays both characters when their hover areas overlap', async () => {
    render(<AnimatedIllustration />);
    setInView(true);
    finishEntrance();
    await waitFor(() =>
      expect(getCharacter('bird')).toHaveStyle({animationPlayState: 'running'})
    );

    const wizard = getCharacter('wizard');
    const runner = getCharacter('running-error');
    jest
      .spyOn(wizard, 'getBoundingClientRect')
      .mockReturnValue(new DOMRect(10, 10, 100, 100));
    jest
      .spyOn(runner, 'getBoundingClientRect')
      .mockReturnValue(new DOMRect(60, 60, 100, 100));

    await userEvent.pointer({target: wizard, coords: {clientX: 80, clientY: 80}});
    expect(wizard).toHaveStyle({animationPlayState: 'running'});
    expect(runner).toHaveStyle({animationPlayState: 'running'});

    await userEvent.pointer({target: wizard, coords: {clientX: 20, clientY: 20}});
    expect(wizard).toHaveStyle({animationPlayState: 'running'});
    expect(runner).toHaveStyle({animationPlayState: 'paused'});

    await userEvent.unhover(wizard);
    expect(wizard).toHaveStyle({animationPlayState: 'paused'});
    expect(runner).toHaveStyle({animationPlayState: 'paused'});
  });

  it('pauses offscreen playback and resumes when the artwork returns', async () => {
    render(<AnimatedIllustration />);
    setInView(true);
    finishEntrance();
    await waitFor(() =>
      expect(getCharacter('bird')).toHaveStyle({animationPlayState: 'running'})
    );

    setInView(false);
    expect(getCharacter('bird')).toHaveStyle({animationPlayState: 'paused'});

    setInView(true);
    expect(getCharacter('bird')).toHaveStyle({animationPlayState: 'running'});
  });

  it('pauses background tabs and resumes when the page becomes visible', async () => {
    render(<AnimatedIllustration />);
    setInView(true);
    finishEntrance();
    await waitFor(() =>
      expect(getCharacter('bird')).toHaveStyle({animationPlayState: 'running'})
    );

    const hidden = jest.spyOn(document, 'hidden', 'get');
    hidden.mockReturnValue(true);
    act(() => document.dispatchEvent(new Event('visibilitychange')));
    expect(getCharacter('bird')).toHaveStyle({animationPlayState: 'paused'});

    hidden.mockReturnValue(false);
    act(() => document.dispatchEvent(new Event('visibilitychange')));
    expect(getCharacter('bird')).toHaveStyle({animationPlayState: 'running'});
  });

  it('finishes the entrance when an asset fails to load', async () => {
    jest.spyOn(HTMLImageElement.prototype, 'naturalWidth', 'get').mockReturnValue(0);
    render(<AnimatedIllustration />);
    setInView(true);
    const wizard = getCharacter('wizard');

    act(() => {
      for (const image of screen
        .getByTestId('animated-illustration')
        .querySelectorAll('img')) {
        image.dispatchEvent(new Event(image === wizard ? 'error' : 'load'));
      }
    });
    finishEntrance();

    await waitFor(() =>
      expect(getCharacter('bird')).toHaveStyle({animationPlayState: 'running'})
    );
    await waitFor(() =>
      expect(wizard.closest('[data-artwork-layer]')).toHaveStyle({opacity: 0})
    );
  });

  it('waits for the island to land before characters react', async () => {
    render(<AnimatedIllustration />);
    setInView(true);
    const wizard = getCharacter('wizard');
    await waitFor(() =>
      expect(screen.getByTestId('artwork-island')).toHaveStyle({
        animationPlayState: 'running',
      })
    );

    await userEvent.hover(wizard);
    expect(wizard).toHaveStyle({animationPlayState: 'paused'});
    await userEvent.unhover(wizard);

    endAnimation(screen.getByTestId('artwork-island'));
    await userEvent.hover(wizard);
    expect(wizard).toHaveStyle({animationPlayState: 'running'});
  });

  it('plays a hidden effect in step with its character, then lets it take hover', async () => {
    render(<AnimatedIllustration />);
    setInView(true);
    endAnimation(screen.getByTestId('artwork-island'));

    const wizard = getCharacter('wizard');
    const blast = getCharacter('wizard-blast');
    expect(blast).not.toHaveAttribute('data-artwork-hit');

    await userEvent.hover(wizard);
    expect(wizard).toHaveStyle({animationPlayState: 'running'});
    expect(blast).toHaveStyle({animationPlayState: 'running'});
    await userEvent.unhover(wizard);
    expect(blast).toHaveStyle({animationPlayState: 'paused'});

    endAnimation(blast.closest('[data-artwork-layer]')!);
    expect(blast).toHaveAttribute('data-artwork-hit', 'wizard');
  });

  it('holds the island and background until every image loads, then starts both', async () => {
    jest.spyOn(HTMLImageElement.prototype, 'complete', 'get').mockReturnValue(false);
    render(
      <ArtworkEntranceProvider>
        <BrandPageBackground />
        <AnimatedIllustration />
      </ArtworkEntranceProvider>
    );
    setInView(true);
    const island = screen.getByTestId('artwork-island');
    const nebula = screen.getByTestId('brand-art-nebula');
    expect(island).toHaveStyle({animationPlayState: 'paused'});
    expect(nebula).toHaveStyle({animationPlayState: 'paused'});

    act(() => {
      for (const image of screen
        .getByTestId('animated-illustration')
        .querySelectorAll('img')) {
        image.dispatchEvent(new Event('load'));
      }
    });

    await waitFor(() => expect(island).toHaveStyle({animationPlayState: 'running'}));
    expect(nebula).toHaveStyle({animationPlayState: 'running'});
  });

  it('defers the background tiles until the background is visible', () => {
    render(<BrandPageBackground />);
    expect(screen.queryByTestId('brand-art-nebula')).not.toBeInTheDocument();

    setInView(true);

    expect(screen.getByTestId('brand-art-nebula')).toBeInTheDocument();
    expect(screen.getByTestId('brand-art-stars')).toBeInTheDocument();
  });

  it('pauses SVG star twinkles outside the viewport and in background tabs', () => {
    render(<BrandPageBackground />);
    setInView(true);
    const star = screen
      .getByTestId('brand-art-background')
      .querySelector('[data-twinkle]');
    expect(star).toHaveStyle({animationPlayState: 'running'});

    setInView(false);
    expect(star).toHaveStyle({animationPlayState: 'paused'});

    setInView(true);
    expect(star).toHaveStyle({animationPlayState: 'running'});

    const hidden = jest.spyOn(document, 'hidden', 'get');
    hidden.mockReturnValue(true);
    act(() => document.dispatchEvent(new Event('visibilitychange')));
    expect(star).toHaveStyle({animationPlayState: 'paused'});

    hidden.mockReturnValue(false);
    act(() => document.dispatchEvent(new Event('visibilitychange')));
    expect(star).toHaveStyle({animationPlayState: 'running'});
  });
});
