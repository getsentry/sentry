// Built-ins used by the app that are missing from some supported browsers.
// Loaded on demand by sentry/loadPolyfills; keep its feature detection in sync
// when adding entries here.
import 'core-js/modules/es.promise.with-resolvers';
import 'core-js/modules/es.object.group-by';
import 'core-js/modules/es.map.group-by';
import 'core-js/modules/web.url.parse';
import 'core-js/modules/es.regexp.escape';
// JSON.rawJSON only has an effect through core-js's JSON.stringify.
import 'core-js/modules/es.json.raw-json';
import 'core-js/modules/es.json.is-raw-json';
import 'core-js/modules/es.json.stringify';
import 'core-js/modules/es.iterator.constructor';
import 'core-js/modules/es.iterator.drop';
import 'core-js/modules/es.iterator.every';
import 'core-js/modules/es.iterator.filter';
import 'core-js/modules/es.iterator.find';
import 'core-js/modules/es.iterator.flat-map';
import 'core-js/modules/es.iterator.for-each';
import 'core-js/modules/es.iterator.from';
import 'core-js/modules/es.iterator.map';
import 'core-js/modules/es.iterator.reduce';
import 'core-js/modules/es.iterator.some';
import 'core-js/modules/es.iterator.take';
import 'core-js/modules/es.iterator.to-array';
