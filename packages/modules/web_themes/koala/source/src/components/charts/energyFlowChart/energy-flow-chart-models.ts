import { Component } from 'vue';

export interface SvgSize {
  xMin: number;
  xMax: number;
  yMin: number;
  yMax: number;
  circleRadius: number;
  strokeWidth: number;
  textSize: number;
  numRows: number;
  numColumns: number;
}

export interface ComponentClass {
  base: string;
  animationId?: string;
  valueLabelColor?: string;
  animated?: boolean;
  animatedReverse?: boolean;
  powerCategory?: string;
}

export interface ComponentPosition {
  row: number;
  column: number;
}

export interface FlowComponent {
  id: string;
  class: ComponentClass;
  position: ComponentPosition;
  label: string[];
  powerValue?: number;
  soc?: number;
  // pill at the top right of the icon: SoC (battery, vehicle) or current total price (grid)
  extraBadge?: string;
  iconComponent?: Component;
  iconColor?: string;
  showInfo?: boolean;
}
