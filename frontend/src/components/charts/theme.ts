/**
 * Colours, number formats and sizes shared by the charts.
 *
 * InvenTree ships no chart library to plugins, so the charts are drawn here.
 * The series colours are a fixed, ordered set that stays apart for people with
 * colour-blindness, on the light and on the dark background (checked with a
 * palette validator, not by eye). Text is never drawn in a series colour.
 */
import { useComputedColorScheme } from '@mantine/core';
import { type RefObject, useEffect, useRef, useState } from 'react';

export type ChartTheme = {
  /** Text on the chart: values and labels. */
  ink: string;
  /** Quieter text: axis ticks and captions. */
  inkSoft: string;
  /** Hairline grid. */
  grid: string;
  /** The baseline. */
  axis: string;
  /** Series colours, always used in this order. */
  series: string[];
  /** Text drawn inside a block of each series colour. */
  seriesInk: string[];
  /** "Other": the parts that are folded together. */
  other: string;
  otherInk: string;
};

const LIGHT: ChartTheme = {
  ink: '#191919',
  inkSoft: '#666666',
  grid: '#e7e7e7',
  axis: '#c2c2c2',
  series: ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17'],
  seriesInk: ['#ffffff', '#ffffff', '#ffffff', '#0b0b0b', '#ffffff', '#ffffff'],
  other: '#c2c2c2',
  otherInk: '#0b0b0b'
};

const DARK: ChartTheme = {
  ink: '#efefef',
  inkSoft: '#9c9c9c',
  grid: '#363636',
  axis: '#555555',
  series: ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23'],
  seriesInk: ['#ffffff', '#ffffff', '#ffffff', '#ffffff', '#ffffff', '#ffffff'],
  other: '#5a5a5a',
  otherInk: '#ffffff'
};

/** The page background, which separates marks that touch. */
export const SURFACE = 'var(--mantine-color-body)';

export function useChartTheme(): ChartTheme {
  return useComputedColorScheme('light') === 'dark' ? DARK : LIGHT;
}

const FULL = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const COMPACT = new Intl.NumberFormat(undefined, {
  notation: 'compact',
  maximumFractionDigits: 1
});

/** A number written out: 1,284.5 */
export function full(value: number): string {
  return FULL.format(value);
}

/** A number that has to fit a tight spot: 12.9K from ten thousand up. */
export function compact(value: number): string {
  return Math.abs(value) >= 10000 ? COMPACT.format(value) : FULL.format(value);
}

/**
 * One way of writing numbers for a whole axis or a whole set of bars: short
 * (12.9K) when the largest reaches ten thousand, written out otherwise.
 */
export function scaleFormat(largest: number): (value: number) => string {
  return largest >= 10000 ? (value) => COMPACT.format(value) : full;
}

/** A part of a whole as a percentage, or '' when there is no whole. */
export function share(value: number, total: number): string {
  if (!(total > 0)) {
    return '';
  }
  const percent = (value / total) * 100;
  if (percent > 0 && percent < 0.1) {
    return '<0.1%';
  }
  return percent >= 10 || percent === 0
    ? `${Math.round(percent)}%`
    : `${percent.toFixed(1)}%`;
}

/** Round axis steps from zero to just above the largest value. */
export function niceTicks(largest: number, whole: boolean, target = 4) {
  if (!(largest > 0)) {
    return [0, 1];
  }
  const rough = largest / target;
  const power = 10 ** Math.floor(Math.log10(rough));
  let step =
    [1, 2, 5, 10].map((m) => m * power).find((s) => s >= rough) ?? 10 * power;
  if (whole) {
    step = Math.max(1, Math.round(step));
  }
  const ticks: number[] = [];
  for (let index = 0; index * step < largest + step; index++) {
    ticks.push(Number((index * step).toPrecision(12)));
    if (index * step >= largest) {
      break;
    }
  }
  return ticks;
}

/** The width of an element, kept up to date as the page is resized. */
export function useWidth<T extends HTMLElement>(): [
  RefObject<T | null>,
  number
] {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const node = ref.current;
    if (!node) {
      return;
    }
    setWidth(node.getBoundingClientRect().width);
    const observer = new ResizeObserver((entries) => {
      setWidth(entries[0].contentRect.width);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}
