import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createPinia, disposePinia, setActivePinia, type Pinia } from 'pinia';
import { computed, defineComponent, h, provide, type App } from 'vue';
import {
  settingsMqttStoreKey,
  useMqttStore,
  type MqttStore,
} from './mqtt-store';
import { mountTestApp } from '../test-utils/mount-test-app';

vi.mock('quasar', () => ({
  /** Initialize real MQTT stores without authentication cookies or a browser UI. */
  useQuasar: () => ({ cookies: { has: () => false } }),
}));

describe('MQTT store resolution', () => {
  let pinia: Pinia;
  const apps: App[] = [];
  const pinias: Pinia[] = [];

  beforeEach(() => {
    vi.stubGlobal('location', {
      protocol: 'http:',
      hostname: 'localhost',
      port: '',
    });
    pinia = createPinia();
    pinias.push(pinia);
    setActivePinia(pinia);
  });
  afterEach(() => {
    apps.splice(0).forEach((app) => app.unmount());
    pinias.splice(0).forEach(disposePinia);
    setActivePinia(undefined);
    vi.unstubAllGlobals();
  });

  it('falls back to the active live store outside a component', () => {
    const live = useMqttStore(pinia);
    expect(useMqttStore()).toBe(live);
    expect(useMqttStore(null)).toBe(live);
  });

  it('falls back to the app live store in a component without a settings provider', () => {
    const live = useMqttStore(pinia);
    let resolved!: MqttStore;
    apps.push(
      mountTestApp(
        defineComponent({
          /** Resolve a store exactly as an ordinary non-dialog component does. */
          setup() {
            resolved = useMqttStore();
            return () => null;
          },
        }),
        pinia,
      ),
    );
    expect(resolved).toBe(live);
  });

  it.each(['store', 'ref'] as const)(
    'uses an injected %s for descendants and bypasses it for an explicit Pinia',
    (kind) => {
      const live = useMqttStore(pinia);
      const settingsPinia = createPinia();
      pinias.push(settingsPinia);
      const settings = useMqttStore(settingsPinia);
      setActivePinia(pinia);
      let resolved!: MqttStore;
      let explicit!: MqttStore;
      const child = defineComponent({
        /** Read the inherited settings store while explicitly requesting live data too. */
        setup() {
          resolved = useMqttStore();
          explicit = useMqttStore(pinia);
          return () => null;
        },
      });
      apps.push(
        mountTestApp(
          defineComponent({
            /** Provide either a store or the computed store ref used by settings dialogs. */
            setup() {
              provide(
                settingsMqttStoreKey,
                kind === 'store' ? settings : computed(() => settings),
              );
              return () => h(child);
            },
          }),
          pinia,
        ),
      );
      expect(resolved).toBe(settings);
      expect(explicit).toBe(live);
      expect(useMqttStore()).toBe(live);
    },
  );

  it('retains Pinia definition metadata added during live-store creation', () => {
    useMqttStore(pinia);
    expect(useMqttStore.$id).toBe('mqtt');
    // Pinia adds this property lazily for HMR; it is absent from the public type.
    const definition = useMqttStore as typeof useMqttStore & { _pinia?: Pinia };
    expect(definition._pinia).toBe(pinia);
    expect(Object.getOwnPropertyDescriptor(definition, '_pinia')?.value).toBe(
      pinia,
    );
  });
});
