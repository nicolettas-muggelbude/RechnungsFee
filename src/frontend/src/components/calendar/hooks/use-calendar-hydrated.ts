import { useSyncExternalStore } from "react";

const subscribe = () => () => {};

/**
 * False while the calendar hydrates server HTML, true after. The server's
 * today can be another day than the browser's, and React keeps mismatched
 * attributes from the server, so days would hold on to the server's fill or
 * today chip. The calendar remounts its grid once this turns true.
 */
export function useCalendarHydrated() {
  return useSyncExternalStore(
    subscribe,
    () => true,
    () => false
  );
}
