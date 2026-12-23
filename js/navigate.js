// @ts-check
// Moving to another screen. A file of its own because the shell (app.js) sets it up and every page uses it.
/** @type {(hash: string, force?: boolean) => void} */
export let navigateTo = (hash) => { location.hash = hash; };
/** The router replaces the default, so that "go to the screen you are on" draws it again. */
export function setNavigator(/** @type {typeof navigateTo} */ fn) { navigateTo = fn; }
