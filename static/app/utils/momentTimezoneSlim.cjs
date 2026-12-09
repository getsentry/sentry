// Aliased to `moment-timezone` by rsbuild.config.ts. The package's own entry
// loads zone data for 1883-2499 (~720KB); this loads the data-less core with
// rules for 2008-2040. Regenerate the data with
// scripts/generateMomentTimezoneData.ts when moment-timezone is upgraded.
/* eslint-disable no-undef */
const moment = require('moment-timezone/moment-timezone');

moment.tz.load(require('./momentTimezoneData.json'));

module.exports = moment;
