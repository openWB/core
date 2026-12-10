import { createRenderer, type Component } from 'vue';
import type { Pinia } from 'pinia';

/** Create an inert host node for tests that exercise setup, injection and lifecycle. */
const createNode = () => ({});
/** Ignore DOM operations while retaining Vue's actual component lifecycle. */
const noop = () => {};
/** Report that inert host nodes have no DOM relatives. */
const noNode = () => null;

const renderer = createRenderer({
  createElement: createNode,
  createText: createNode,
  createComment: createNode,
  insert: noop,
  remove: noop,
  setText: noop,
  setElementText: noop,
  parentNode: noNode,
  nextSibling: noNode,
  patchProp: noop,
});

/** Mount a component with real Vue/Pinia context without a browser or DOM emulator. */
export function mountTestApp(component: Component, pinia: Pinia) {
  const app = renderer.createApp(component);
  app.use(pinia);
  app.mount({});
  return app;
}
