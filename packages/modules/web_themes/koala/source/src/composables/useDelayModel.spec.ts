import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createPinia, disposePinia } from 'pinia';
import {
  defineComponent,
  h,
  nextTick,
  provide,
  reactive,
  readonly,
  ref,
  shallowReactive,
  toRaw,
} from 'vue';
import { immediateModelUpdatesKey, useDelayModel } from './useDelayModel';
import { mountTestApp } from '../test-utils/mount-test-app';

const cleanups: (() => void)[] = [];

/** Mount the real buffered model with its parent props and optional draft update mode. */
function fixture<T>(value: T, immediate = false) {
  const pinia = createPinia();
  const props = shallowReactive({ modelValue: value });
  const emit = vi.fn<(event: 'update:model-value', value: T) => void>();
  let model!: ReturnType<typeof useDelayModel<T>>;
  const child = defineComponent({
    /** Exercise initialization, prop watching and unmounting in Vue's actual lifecycle. */
    setup() {
      model = useDelayModel(props, emit);
      return () => null;
    },
  });
  const app = mountTestApp(
    defineComponent({
      /** Supply the same immediate-update injection used by dashboard draft dialogs. */
      setup() {
        provide(immediateModelUpdatesKey, ref(immediate));
        return () => h(child);
      },
    }),
    pinia,
  );
  cleanups.push(() => {
    app.unmount();
    disposePinia(pinia);
  });
  return { props, emit, model, app };
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  cleanups.splice(0).forEach((cleanup) => cleanup());
  vi.useRealTimers();
});

describe('buffered model cloning', () => {
  it('initializes nested reactive/readonly proxies without sharing editable values', () => {
    const settings = reactive({ limit: 16 });
    const row = readonly(reactive({ target: 20 }));
    const value = reactive({ settings, rows: [row] });
    expect(toRaw(value).settings).toBe(settings);
    const f = fixture(value);
    f.model.delayedValue.value.settings.limit = 24;
    f.model.delayedValue.value.rows.push({ target: 30 });
    expect(settings.limit).toBe(16);
    expect(value.rows).toHaveLength(1);
    expect(f.emit).not.toHaveBeenCalled();
  });

  it('clones proxy-valued replacements and immediate emissions independently', () => {
    const f = fixture({ settings: reactive({ limit: 16 }) }, true);
    const replacement = { settings: readonly(reactive({ limit: 24 })) };
    f.model.delayedValue.value = replacement;
    const emitted = f.emit.mock.calls[0][1];
    expect(emitted.settings.limit).toBe(24);
    expect(() => structuredClone(emitted)).not.toThrow();
    f.model.delayedValue.value.settings.limit = 30;
    expect(replacement.settings.limit).toBe(24);
    expect(emitted.settings.limit).toBe(24);
    emitted.settings.limit = 32;
    expect(f.model.delayedValue.value.settings.limit).toBe(30);
  });

  it('clones nested proxies from parent updates and debounced emissions', async () => {
    const f = fixture({ settings: reactive({ limit: 16 }) });
    f.props.modelValue = { settings: reactive({ limit: 20 }) };
    await nextTick();
    expect(f.model.delayedValue.value.settings.limit).toBe(20);
    f.model.delayedValue.value.settings.limit = 24;
    await nextTick();
    await vi.advanceTimersByTimeAsync(1999);
    expect(f.emit).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    const emitted = f.emit.mock.calls[0][1];
    expect(emitted.settings.limit).toBe(24);
    expect(f.props.modelValue.settings.limit).toBe(20);
    emitted.settings.limit = 32;
    expect(f.model.delayedValue.value.settings.limit).toBe(24);
  });

  it('preserves cycles, shared references and structured-cloneable container values', () => {
    const leaf = reactive({ limit: 16 });
    const value = reactive({
      first: leaf,
      second: leaf,
      map: new Map([['leaf', leaf]]),
      set: new Set([leaf]),
      date: new Date('2026-12-08T12:00:00Z'),
      bytes: new Uint8Array([1, 2]),
      self: null as unknown,
    });
    value.self = value;
    const f = fixture(value);
    const cloned = f.model.delayedValue.value;
    expect(cloned.self).toBe(cloned);
    expect(cloned.first).toBe(cloned.second);
    expect(cloned.map.get('leaf')).toBe(cloned.first);
    expect([...cloned.set][0]).toBe(cloned.first);
    expect(cloned.date.getTime()).toBe(value.date.getTime());
    expect(cloned.date).not.toBe(value.date);
    cloned.bytes[0] = 9;
    cloned.first.limit = 24;
    expect(value.bytes[0]).toBe(1);
    expect(leaf.limit).toBe(16);
  });
});
