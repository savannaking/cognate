import "server-only";
import { AsyncLocalStorage } from "node:async_hooks";
import { sendWith } from "./api";

const current = new AsyncLocalStorage<Record<string, string>>();
sendWith(() => current.getStore());

/** Do one thing the person asked for, however many calls to dna-api it takes, as one change that
 *  can be undone. `label` says what was done, as it will be listed: "Deleted Tess Tester". */
export function change<T>(label: string, work: () => Promise<T>): Promise<T> {
  return current.run({ "x-change-id": crypto.randomUUID(), "x-change-label": encodeURIComponent(label.toWellFormed()) }, work);
}
