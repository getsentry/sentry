import type {UIMatch} from 'react-router';
import type {Location} from 'history';

import {getRouteStringFromRoutes} from 'sentry/utils/getRouteStringFromRoutes';

// Route segments are plain ASCII identifiers, so these two stand in for the
// lodash functions of the same name without their Unicode tables.
const capitalize = (word: string) =>
  word.charAt(0).toUpperCase() + word.slice(1).toLowerCase();

const snakeCase = (word: string) =>
  (word.match(/[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+/g) ?? []).join('_').toLowerCase();

/**
 * This converts parameters in a route to be the upper version of it with a slight adjustment with IDs
 * some_word becomes SomeWord
 * And :projectId becomes :ProjectId
 */
const camelCaseRouteParameter = (word: string) => {
  const tokens = word.match(/:(\w+)/);
  if (tokens) {
    const idToken = tokens[1]!;
    // only capitalize the first letter of the id
    // to keep 'Id' instead of 'id'
    return `:${idToken.charAt(0).toUpperCase()}${idToken.slice(1)}`;
  }
  return capitalize(word);
};

/**
 * @param matches Matches from React Router
 * @returns A string representing the route path
 * Ex: /organizations/:orgid/alerts/new/:alerttype/ ->
 * Organizations :orgid Alerts New :alerttype
 */
export function getEventPath(matches: UIMatch[]) {
  const routeString = getRouteStringFromRoutes({matches});
  return routeString
    .split('/')
    .map(camelCaseRouteParameter)
    .filter(s => !!s)
    .join(' ');
}

/**
 * @param location Location from React Router
 * @returns A string representing the route path
 */
export function getUrlFromLocation(location: Location) {
  const previousUrlObj = new URL(window.location.origin + location.pathname);
  previousUrlObj.search = location.search;
  previousUrlObj.hash = location.hash;
  return previousUrlObj.toString();
}

/**
 * @param string representing the route path in Amplitude format
 * @return Reload representation of the route path
 * Ex: Organizations :OrgId Alerts New :AlertType ->
 * organizations.:org_id.alerts.new.:alert_type
 */
export function convertToReloadPath(routeString: string) {
  return routeString
    .split(' ')
    .map(tok => tok.replace(/[\w ]+/g, snakeCase))
    .join('.');
}
