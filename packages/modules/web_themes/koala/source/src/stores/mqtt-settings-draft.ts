import { computed, reactive, watch } from 'vue';
import type { MqttSettingsTransport, MqttStore } from './mqtt-store';
import type {
  ChargeTemplateConfiguration,
  SystemCommandEvent,
  TopicList,
} from './mqtt-store-model';

/** Deep-copy JSON-compatible MQTT data while preserving undefined. */
const clone = <T>(value: T): T =>
  value === undefined ? value : JSON.parse(JSON.stringify(value));

/** Compare nested MQTT values structurally, independently of object key order. */
function equalValues(left: unknown, right: unknown): boolean {
  if (left === right) return true;
  if (!left || !right || typeof left !== 'object' || typeof right !== 'object')
    return false;
  if (Array.isArray(left) !== Array.isArray(right)) return false;
  const keys = Object.keys(left);
  return (
    keys.length === Object.keys(right).length &&
    keys.every(
      (key) =>
        Object.hasOwn(right, key) &&
        equalValues(
          (left as Record<string, unknown>)[key],
          (right as Record<string, unknown>)[key],
        ),
    )
  );
}

/** Return a cloned value with a dot-separated path replaced; an empty path replaces all. */
function setPath(value: unknown, path: string, replacement: unknown): unknown {
  if (!path) return clone(replacement);
  const result = (clone(value) ?? {}) as Record<string, unknown>;
  const keys = path.split('.');
  let target = result;
  for (const key of keys.slice(0, -1)) {
    target[key] ??= {};
    target = target[key] as Record<string, unknown>;
  }
  target[keys.at(-1)!] = clone(replacement);
  return result;
}

const planKinds = {
  TimeCharging: { path: 'time_charging.plans', field: 'time_charging' },
  Schedule: {
    path: 'chargemode.scheduled_charging.plans',
    field: 'scheduled_charging',
  },
} as const;
type PlanKind = keyof typeof planKinds;

/** Read the matching time-charging or scheduled-charging plan list from a template. */
function getPlans(template: ChargeTemplateConfiguration, kind: PlanKind) {
  return kind === 'TimeCharging'
    ? template.time_charging.plans
    : template.chargemode.scheduled_charging.plans;
}

/**
 * Create an isolated settings overlay whose unedited paths still follow live MQTT.
 * @param source Live store used for subscriptions and confirmed publications.
 * @returns A draft transport, effective-change flag and reset/apply operations.
 */
export function createMqttSettingsDraft(source: MqttStore) {
  const edits = reactive(new Map<string, Map<string, unknown>>());
  const pending = reactive(new Map<string, unknown>());
  let nextPlanId = -1;

  /** Overlay edited paths and the selected vehicle's templates onto current live topics. */
  const topics = computed<TopicList>(() => {
    const result = { ...source.topics };
    for (const [topic, id] of pending) {
      const point = topic.match(
        /^openWB\/chargepoint\/(\d+)\/config\/ev$/,
      )?.[1];
      if (!point) continue;
      const info = source.topics[
        `openWB/chargepoint/${point}/get/connected_vehicle/info`
      ] as { id: number } | undefined;
      if (info?.id === id) continue;
      const templateId = source.getValue(
        `openWB/vehicle/${id}/charge_template`,
      );
      result[`openWB/chargepoint/${point}/set/charge_template`] =
        templateId === undefined
          ? undefined
          : source.getValue(
              `openWB/vehicle/template/charge_template/${templateId}`,
            );
      result[`openWB/chargepoint/${point}/get/connected_vehicle/config`] = {
        ...(source.topics[
          `openWB/chargepoint/${point}/get/connected_vehicle/config`
        ] as object),
        charge_template: templateId,
        ev_template: source.getValue(`openWB/vehicle/${id}/ev_template`),
      };
    }
    for (const [topic, paths] of edits) {
      let value = result[topic];
      for (const [path, replacement] of paths)
        value = setPath(value, path, replacement);
      result[topic] = value;
    }
    return result;
  });

  /** Compare staged publications and vehicle assignments against current live values. */
  const hasChanges = computed(() =>
    [...pending].some(([topic, payload]) => {
      const point = topic.match(
        /^openWB\/chargepoint\/(\d+)\/config\/ev$/,
      )?.[1];
      if (point) {
        const info = source.topics[
          `openWB/chargepoint/${point}/get/connected_vehicle/info`
        ] as { id: number } | undefined;
        return info?.id !== payload;
      }
      return !equalValues(
        source.topics[topic],
        payload === undefined ? topics.value[topic] : payload,
      );
    }),
  );

  /**
   * Stage a topic-path replacement, superseding edits below that path.
   * @param topic Existing topic to edit.
   * @param payload Replacement value, cloned before storage.
   * @param path Dot-separated object path; empty replaces the whole topic.
   * @param publish Whether to queue the topic for publication when applied.
   */
  function edit(topic: string, payload: unknown, path = '', publish = false) {
    if (!(topic in topics.value)) return;
    const paths = edits.get(topic) ?? new Map<string, unknown>();
    // Editing a whole object supersedes earlier edits to its children.
    for (const key of paths.keys()) {
      if (!path || key === path || key.startsWith(`${path}.`))
        paths.delete(key);
    }
    paths.set(path, clone(payload));
    edits.set(topic, paths);
    if (publish) pending.set(topic, undefined);
  }

  /** Clear the previous charge-template draft when staging a vehicle assignment. */
  function selectVehicle(topic: string) {
    const point = topic.match(/^openWB\/chargepoint\/(\d+)\/config\/ev$/)?.[1];
    if (!point) return;
    const templateTopic = `openWB/chargepoint/${point}/set/charge_template`;
    edits.delete(templateTopic);
    pending.delete(templateTopic);
  }

  /**
   * Stage plan additions/removals locally, assigning negative IDs to new plans.
   * @throws If the command is not a supported charging-plan operation.
   */
  function command(event: SystemCommandEvent) {
    const match = event.command.match(
      /^(add|remove)ChargeTemplate(TimeCharging|Schedule)Plan$/,
    );
    if (!match)
      throw new Error(
        'Dieser Befehl kann nicht als Entwurf bearbeitet werden.',
      );
    const kind = match[2] as PlanKind;
    const data = event.data as { chargepoint: number; plan?: number };
    const topic = `openWB/chargepoint/${data.chargepoint}/set/charge_template`;
    const template = topics.value[topic] as ChargeTemplateConfiguration;
    if (!template) return;
    const plans = clone(getPlans(template, kind));
    if (match[1] === 'remove') {
      edit(
        topic,
        plans.filter((plan) => plan.id !== data.plan),
        planKinds[kind].path,
        true,
      );
      return;
    }
    const date = new Date().toLocaleDateString('sv-SE');
    const common = {
      id: nextPlanId--,
      active: true,
      dc_current: 145,
      frequency: {
        selected: 'daily',
        once: kind === 'TimeCharging' ? [date, date] : date,
        weekly: Array(7).fill(false),
      },
    };
    const plan =
      kind === 'TimeCharging'
        ? {
            ...common,
            name: 'neuer Zeitladen-Plan',
            current: 16,
            time: ['06:00', '07:00'],
            limit: { selected: 'none', amount: 50000, soc: 50 },
            min_bat_soc: null,
            phases_to_use: 1,
          }
        : {
            ...common,
            name: 'neuer Zielladen-Plan',
            current: 14,
            time: '07:00',
            limit: {
              selected: 'amount',
              amount: 1000,
              soc_limit: 90,
              soc_scheduled: 80,
            },
            bidi_charging_enabled: false,
            bidi_power: 10000,
            et_active: false,
            phases_to_use: 0,
            phases_to_use_pv: 0,
          };
    edit(topic, [...plans, plan], planKinds[kind].path, true);
  }

  const transport: MqttSettingsTransport = {
    topics,
    /** Ensure the live source supplies a topic without opening another MQTT client. */
    subscribe(topic, defaultValue) {
      if (!source.subscriptions[topic]) source.subscribe(topic, defaultValue);
    },
    /** Forward field updates into the draft overlay instead of changing live topics. */
    updateTopic(topic, payload, path, publish) {
      edit(topic, payload, path, publish);
    },
    /** Queue a cloned payload locally; success here does not mean broker acceptance. */
    async publish(topic, payload) {
      pending.set(topic, clone(payload));
      if (topic.endsWith('/config/ev')) selectVehicle(topic);
      return true;
    },
    command,
  };

  /** Discard staged edits and publications and restart temporary plan-ID allocation. */
  function reset() {
    pending.clear();
    edits.clear();
    nextPlanId = -1;
  }

  /**
   * Wait for a reactive backend value to satisfy a condition.
   * @param read Reactive value reader.
   * @param accept Predicate indicating that the expected response has arrived.
   * @returns The accepted value, immediately if it already matches.
   * @throws If no matching response arrives within ten seconds.
   */
  function waitFor<T>(
    read: () => T,
    accept: (value: T) => boolean,
  ): Promise<T> {
    if (accept(read())) return Promise.resolve(read());
    return new Promise((resolve, reject) => {
      const stop = watch(
        read,
        (value) => {
          if (accept(value)) {
            clearTimeout(timer);
            stop();
            resolve(value);
          }
        },
        { deep: true },
      );
      const timer = setTimeout(() => {
        stop();
        reject(
          new Error(
            'Die Rückmeldung der openWB ist ausgeblieben. Bitte erneut versuchen.',
          ),
        );
      }, 10000);
    });
  }

  /** Publish through the live source and update its local value only after success. */
  async function publish(topic: string, value: unknown) {
    const original = clone(source.topics[topic]);
    if (!(await source.sendTopicToBroker(topic, value, original)))
      throw new Error(
        'Die Änderungen konnten nicht vollständig übernommen werden.',
      );
    source.updateTopic(topic, clone(value), undefined, false);
  }

  /**
   * Apply queued vehicle assignments, allocate backend plan IDs, then publish edits.
   * Remove unchanged/completed entries so only outstanding changes are retried.
   * @throws If publication fails or an expected backend response times out.
   */
  async function apply() {
    // A vehicle assignment must reach the backend before applying its settings.
    for (const [topic, value] of pending) {
      const point = topic.match(
        /^openWB\/chargepoint\/(\d+)\/config\/ev$/,
      )?.[1];
      if (!point) continue;
      const infoTopic = `openWB/chargepoint/${point}/get/connected_vehicle/info`;
      const templateTopic = `openWB/chargepoint/${point}/set/charge_template`;
      source.getValue(infoTopic);
      const info = source.topics[infoTopic] as { id: number } | undefined;
      if (equalValues(info?.id, value)) {
        pending.delete(topic);
        edits.delete(topic);
        continue;
      }
      source.getValue(templateTopic);
      const selectedTemplate = await waitFor(
        () =>
          topics.value[templateTopic] as
            ChargeTemplateConfiguration | undefined,
        (template) => template !== undefined,
      );
      await publish(topic, value);
      await waitFor(
        () => source.topics[infoTopic] as { id: number } | undefined,
        (info) => info?.id === value,
      );
      await waitFor(
        () =>
          source.topics[templateTopic] as
            ChargeTemplateConfiguration | undefined,
        (template) => template?.id === selectedTemplate!.id,
      );
      pending.delete(topic);
    }
    for (const [topic, payload] of pending) {
      let value = clone(payload === undefined ? topics.value[topic] : payload);
      if (equalValues(source.topics[topic], value)) {
        pending.delete(topic);
        edits.delete(topic);
        continue;
      }
      if (topic.endsWith('/set/charge_template')) {
        const template = value as ChargeTemplateConfiguration;
        // Let the existing backend commands allocate globally unique plan IDs.
        // No command is sent when the user discards the draft.
        for (const kind of Object.keys(planKinds) as PlanKind[]) {
          for (const plan of getPlans(template, kind)) {
            if (plan.id >= 0) continue;
            const previous = new Set(
              getPlans(
                source.topics[topic] as ChargeTemplateConfiguration,
                kind,
              ).map((p) => p.id),
            );
            source.sendSystemCommand(`addChargeTemplate${kind}Plan`, {
              template: template.id,
              chargepoint: Number(topic.split('/')[2]),
              changed_in_theme: true,
            });
            const updated = await waitFor(
              () => source.topics[topic] as ChargeTemplateConfiguration,
              (current) =>
                getPlans(current, kind).some((p) => !previous.has(p.id)),
            );
            plan.id = getPlans(updated, kind).find(
              (p) => !previous.has(p.id),
            )!.id;
            // Preserve the allocated ID if a later publish fails and is retried.
            edit(
              topic,
              clone(getPlans(template, kind)),
              planKinds[kind].path,
              true,
            );
          }
        }
        value = template;
      }
      await publish(topic, value);
      pending.delete(topic);
      edits.delete(topic);
    }
    reset();
  }

  return { transport, reset, apply, hasChanges };
}
