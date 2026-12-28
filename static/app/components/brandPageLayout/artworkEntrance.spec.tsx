import {EASY_EASE, entranceAnimation} from './artworkEntrance';

describe('entranceAnimation', () => {
  it('ends a fade-in together with its move', () => {
    const {styles} = entranceAnimation(
      {
        from: {x: 100},
        startFrame: 17,
        landFrame: 27,
        landEase: EASY_EASE,
        fadeInFrame: 23,
      },
      value => `${value}%`
    );

    const durations = Array.from(
      styles.matchAll(/animation-\w+ ([\d.]+s) linear/g),
      match => match[1]
    );
    expect(durations).toEqual(['0.4166666666666667s', '0.4166666666666667s']);
  });
});
