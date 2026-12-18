export interface ThemeConfiguration {
  hide_standard_vehicle: boolean;
  history_chart_range: number;
  chargePoint_card_view_breakpoint: number;
  vehicle_card_view_breakpoint: number;
  chargePoint_table_search_input_field: boolean;
  vehicle_table_search_input_field: boolean;
  top_carousel_slide_order: Array<string>;
  show_price_badge?: boolean;
}

export interface TopicObject {
  [key: string]: unknown;
}

export interface TopicList {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  [key: string]: any;
}

export interface TopicCount {
  [key: string]: number;
}

export interface SystemCommandEvent {
  command: string;
  data: unknown;
}

export interface Hierarchy {
  id: number;
  type: string;
  children: Hierarchy[];
}
export interface ChartData {
  [key: string]: number[];
}

export interface ChargePointConnectedVehicleConfig {
  average_consumption: number;
  bidi: boolean;
  charge_template: number;
  chargemode: string;
  charging_type: string;
  current_plan: number | null;
  dc_max_current: number;
  ev_template: number;
  priority: boolean;
  time_charging_in_use: boolean;
}

export interface ChargePointConnectedVehicleSoc {
  fault_str: string;
  fault_state: string;
  range_charged: number;
  range_unit: string;
  range?: number;
  soc: number;
  time_stamp: Date;
}

export interface ChargePointConnectedVehicleInfo {
  id: number;
  name: string;
}
export interface ChargeTemplateConfiguration {
  id: number;
  name: string;
  prio: boolean;
  load_default: boolean;
  time_charging: {
    active: boolean;
    plans: TimeChargingPlan[];
  };
  chargemode: {
    selected: string;
    eco_charging: {
      current: number;
      dc_current: number;
      limit: {
        selected: string;
        amount: number;
        soc: number;
      };
      max_price: number;
      phases_to_use: number;
    };
    pv_charging: {
      dc_min_current: number;
      dc_min_soc_current: number;
      limit: {
        selected: string;
        amount: number;
        soc: number;
      };
      min_current: number;
      min_soc_current: number;
      min_soc: number;
      phases_to_use: number;
      phases_to_use_min_soc: number;
    };
    scheduled_charging: {
      plans: ScheduledChargingPlan[];
    };
    instant_charging: {
      current: number;
      dc_current: number;
      limit: {
        selected: string;
        amount: number;
        soc: number;
      };
      phases_to_use: number;
    };
  };
}
export interface ValueObject {
  textValue: string;
  value?: number;
  unit: string;
  scaledValue: number;
  scaledUnit: string;
}

export interface Vehicle {
  id: number;
  name: string;
}
export interface VehicleInfo {
  manufacturer: string;
  model: string;
}

export interface Consumer {
  id: number;
  name: string;
}
export interface ConsumerInfo {
  manufacturer: string | null;
  model: string | null;
}
export interface ConsumerModule {
  name: string;
  info: ConsumerInfo;
  type: string;
  id: number;
  vendor: string;
  color?: string | null;
}
export type ConsumerUsageType =
  | 'meter_only'
  | 'self_controlled'
  | 'suspendable_tunable'
  | 'suspendable_onoff'
  | 'continuous';
export type ConsumerResetTrigger = 'once' | 'daily' | 'weekly';
export interface ScheduledChargingPlan {
  id: number;
  name: string;
  active: boolean;
  bidi_charging_enabled: boolean;
  bidi_power: number;
  et_active: boolean;
  current: number;
  dc_current: number;
  time: string;
  phases_to_use: number;
  phases_to_use_pv: number;
  frequency: {
    selected: string;
    once?: string;
    weekly: boolean[];
  };
  limit: {
    selected: string;
    amount?: number;
    soc_limit?: number;
    soc_scheduled?: number;
  };
}

export interface TimeChargingPlan {
  id: number;
  name: string;
  active: boolean;
  frequency: {
    selected: 'weekly' | 'daily' | 'once';
    once: [string, string];
    weekly: [boolean, boolean, boolean, boolean, boolean, boolean, boolean];
  };
  time: [string, string];
  current: number;
  dc_current: number;
  limit: {
    selected: 'none' | 'soc' | 'amount';
    amount: number;
    soc: number;
  };
  phases_to_use: number;
}

export interface VehicleActivePlan {
  id: number | undefined;
  type: string;
  plan?: ScheduledChargingPlan | TimeChargingPlan;
}

export interface VehicleChargeTarget {
  time?: string;
  limit_mode?: string;
  limit?: number;
}

export interface CalculatedSocState {
  last_imported?: number;
  manual_soc?: number | null;
}

export interface GraphDataPoint {
  timestamp: number;
  time: string;
  grid: number;
  'house-power': number;
  'charging-all': number;
  'consumer-all': number;
  'pv-all': number;
  'bat-all-power': number;
  'bat-all-soc': number;
  [key: `cp${number}-power`]: number;
  [key: `consumer${number}-power`]: number;
  [key: `ev${number}-soc`]: number | null;
}

export interface ComponentConfiguration {
  name: string;
  info: {
    manufacturer: string;
    model: string;
  };
  type: string;
  id: number;
  configuration: object;
  color: string;
}

export interface RangeValue {
  min: number;
  max: number;
}
