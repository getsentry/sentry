/** The brightest stars of whispy-nebula-tile-2.svg twinkle; the rest are drawn in stars-tile.svg. */
export const STAR_TILE_WIDTH = 2424;
export const STAR_TILE_HEIGHT = 1805;

export const TWINKLE_STARS = [
  {x: 396.09, y: 684.92, radius: 6.36, opacity: 0.78},
  {x: 153.99, y: 688.82, radius: 6.45, opacity: 0.72},
  {x: 1333.99, y: 91.31, radius: 6.49, opacity: 0.89},
  {x: 46.99, y: 973.65, radius: 6.5, opacity: 0.62},
  {x: 1073.16, y: 1552.6, radius: 6.37, opacity: 0.59},
  {x: 979.72, y: 928.85, radius: 6.34, opacity: 0.79},
  {x: 1338.66, y: 168.24, radius: 6.4, opacity: 0.93},
] as const;

export const SPARKLES = [
  {x: 1415.78, y: 1763.11, scale: 1.04},
  {x: 388.31, y: 969.05, scale: 0.94},
  {x: 1333.69, y: 977.42, scale: 1.02},
  {x: 794.25, y: 365.43, scale: 1.19},
  {x: 1380.29, y: 442.9, scale: 1.24},
  {x: 142.31, y: 1324.62, scale: 1.19},
  {x: 1941.94, y: 705.99, scale: 1.16},
  {x: 1963.83, y: 1731.91, scale: 1.05},
  {x: 126.77, y: 906.45, scale: 1.11},
  {x: 2078.58, y: 1547.98, scale: 1.01},
] as const;

/**
 * The illustrator's star comp fires one quick cross-shaped burst at each spot
 * in turn, `at` seconds into a 6 second cycle. Spots are mapped from the comp
 * onto this tile.
 */
export const BURST_CYCLE = 6;

export const BURSTS = [
  {x: 380.2, y: 519.7, at: 0},
  {x: 80, y: 175.1, at: 0.2},
  {x: 1260.5, y: 424, at: 0.4},
  {x: 2060.9, y: 328.3, at: 0.6},
  {x: 58, y: 864.2, at: 0.8},
  {x: 2282.9, y: 902.5, at: 1},
  {x: 2042.8, y: 672.8, at: 1.3},
  {x: 2323, y: 1725.6, at: 1.5},
  {x: 1742.7, y: 1419.3, at: 1.7},
  {x: 1120.5, y: 1649, at: 1.9},
  {x: 1040.4, y: 1055.6, at: 2.1},
  {x: 540.2, y: 1247, at: 2.3},
  {x: 380.2, y: 519.7, at: 2.5},
  {x: 529.7, y: 390.5, at: 2.7},
  {x: 1170.5, y: 897.7, at: 2.9},
  {x: 2195.4, y: 629.7, at: 3.1},
  {x: 327.6, y: 1165.7, at: 3.3},
  {x: 2057.8, y: 1462.4, at: 3.5},
  {x: 1997.8, y: 888.1, at: 3.8},
  {x: 2232.9, y: 1673.9, at: 4},
  {x: 1112.5, y: 1677.7, at: 4.2},
  {x: 1120.5, y: 1304.5, at: 4.4},
  {x: 1220, y: 883.4, at: 4.6},
  {x: 495.2, y: 1505.4, at: 4.8},
] as const;

/**
 * Dots from the same comp that ping to several times their size, at `pings`
 * seconds into each `cycle`.
 */
export const PING_DOTS = [
  {x: 1609.4, y: 149, radius: 3.16, peak: 2.44, cycle: 5.1, pings: [0.8, 2.3, 3.7]},
  {x: 1834.8, y: 486.5, radius: 1.29, peak: 3.96, cycle: 3, pings: [1.4]},
] as const;

/** Four-point star, centered on SPARKLE_ORIGIN. */
export const SPARKLE_PATH =
  'M505.078 832.483L506.031 825.705L500.293 830.029C500.015 830.239 499.619 830.183 499.409 829.905C499.199 829.626 499.255 829.23 499.534 829.02L505.27 824.697L498.494 823.745C498.148 823.696 497.908 823.376 497.956 823.031C498.005 822.685 498.324 822.445 498.67 822.493L505.447 823.446L501.123 817.708C500.914 817.43 500.969 817.034 501.248 816.824C501.526 816.614 501.922 816.67 502.132 816.948L506.455 822.685L507.408 815.909C507.456 815.563 507.776 815.323 508.121 815.371C508.466 815.42 508.708 815.739 508.659 816.084L507.707 822.861L513.443 818.538C513.722 818.328 514.118 818.384 514.328 818.663C514.538 818.941 514.482 819.337 514.204 819.547L508.467 823.87L515.244 824.823C515.589 824.871 515.83 825.191 515.781 825.536C515.733 825.881 515.413 826.122 515.068 826.074L508.291 825.122L512.614 830.858C512.824 831.137 512.769 831.533 512.49 831.743C512.211 831.953 511.815 831.897 511.605 831.619L507.282 825.881L506.33 832.659C506.281 833.004 505.961 833.245 505.616 833.196C505.271 833.147 505.03 832.828 505.078 832.483Z';
export const SPARKLE_ORIGIN = {x: 506.87, y: 824.28};
