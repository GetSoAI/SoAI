/* SoAI - Chat feature weather widget hourly temperature chart [frontend/assets/ts/features/chat/message/messageview/weatherWidgetHourlyChart.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import type { ChatMessageRenderHost } from '@features/chat/message/messageview/types.ts';
import type { WeatherHourlyPayload } from '@features/chat/message/messageview/toolResultWeatherPayload.ts';
import { formatHourLabel, formatWeatherDegrees, formatWeatherRatioPercent, formatWholePercent, formatWind, resolveWeatherRangeRatio, type UnitSystem } from '@features/chat/message/messageview/weatherWidgetFormatters.ts';

type CurvePoint = readonly [number, number];

interface HourlyChartLayout {
    readonly levels: readonly number[];
    readonly anchors: readonly number[];
    readonly nowIndex: number;
    readonly highIndex: number;
    readonly lowIndex: number;
    readonly isDense: boolean;
}

const CURVE_TOP = 0.32;
const CURVE_BOTTOM = 0.64;
const CURVE_SAMPLES_PER_HOUR = 2;
const MIN_BAR_PRECIPITATION_PERCENT = 10;
const DENSE_HOUR_COUNT = 12;
const LABEL_INTERVAL_HOURS = 3;
const MAJOR_LABEL_INTERVAL_HOURS = 6;
const MIN_LABEL_DISTANCE = 2;
const NIGHT_EDGE_SOFTNESS = 0.012;

const interpolateSpline = (before: number, from: number, to: number, after: number, progress: number): number => 0.5 * (2 * from + (to - before) * progress + (2 * before - 5 * from + 4 * to - after) * progress ** 2 + (3 * from - before - 3 * to + after) * progress ** 3);

const sampleCurve = (points: readonly CurvePoint[]): readonly CurvePoint[] =>
    points.flatMap((from, index) => {
        const to = points[index + 1];
        if (to === undefined) return [];
        const before = points[index - 1] ?? from;
        const after = points[index + 2] ?? to;
        const samples: CurvePoint[] = index === 0 ? [from] : [];
        for (let sample = 1; sample <= CURVE_SAMPLES_PER_HOUR; sample += 1) {
            const progress = sample / CURVE_SAMPLES_PER_HOUR;
            samples.push([interpolateSpline(before[0], from[0], to[0], after[0], progress), interpolateSpline(before[1], from[1], to[1], after[1], progress)]);
        }
        return samples;
    });

const renderCurveShapes = (levels: readonly number[]): string => {
    const first = levels[0] ?? CURVE_BOTTOM;
    const last = levels[levels.length - 1] ?? CURVE_BOTTOM;
    const samples = sampleCurve([[0, first], ...levels.map((level, index): CurvePoint => [(index + 0.5) / levels.length, level]), [1, last]]);
    const edge = (sign: '-' | '+'): string[] => samples.map(([position, level]) => `${formatWeatherRatioPercent(position)} calc(${formatWeatherRatioPercent(level)} ${sign} var(--chat-widget-chart-line))`);
    const area = `polygon(${samples.map(([position, level]) => `${formatWeatherRatioPercent(position)} ${formatWeatherRatioPercent(level)}`).join(',')},100% 100%,0 100%)`;
    const stroke = `polygon(${[...edge('-'), ...edge('+').reverse()].join(',')})`;
    return `--assistant-weather-curve-area:${area};--assistant-weather-curve-stroke:${stroke}`;
};

const renderNightStops = (entries: readonly WeatherHourlyPayload[]): string => {
    const tone = (entry: WeatherHourlyPayload | undefined): string => (entry?.isDay === false ? 'var(--assistant-weather-night)' : 'transparent');
    const stops = [`${tone(entries[0])} 0%`];
    entries.forEach((entry, index) => {
        const previous = entries[index - 1];
        if (previous === undefined || previous.isDay === entry.isDay) return;
        const boundary = index / entries.length;
        stops.push(`${tone(previous)} ${formatWeatherRatioPercent(boundary - NIGHT_EDGE_SOFTNESS)}`, `${tone(entry)} ${formatWeatherRatioPercent(boundary + NIGHT_EDGE_SOFTNESS)}`);
    });
    return [...stops, `${tone(entries[entries.length - 1])} 100%`].join(',');
};

const resolveMiddleIndex = (values: readonly number[], wanted: number): number => {
    const matches = values.flatMap((value, index) => (value === wanted ? [index] : []));
    return matches[Math.floor(matches.length / 2)] ?? -1;
};

const resolveChartLayout = (entries: readonly WeatherHourlyPayload[], currentTime: string): HourlyChartLayout => {
    const temperatures = entries.map((entry) => entry.temperature);
    const min = Math.min(...temperatures);
    const max = Math.max(...temperatures);
    const currentHour = currentTime.slice(0, 13);
    const nowIndex = entries.findIndex((entry) => entry.time.slice(0, 13) === currentHour);
    const highIndex = resolveMiddleIndex(temperatures, max);
    const lowIndex = max > min ? resolveMiddleIndex(temperatures, min) : -1;
    const anchors: number[] = [];
    for (const candidate of [nowIndex, highIndex, lowIndex]) {
        if (candidate >= 0 && anchors.every((anchor) => Math.abs(anchor - candidate) >= MIN_LABEL_DISTANCE)) anchors.push(candidate);
    }
    return { levels: temperatures.map((temperature) => CURVE_BOTTOM - resolveWeatherRangeRatio(temperature, min, max) * (CURVE_BOTTOM - CURVE_TOP)), anchors, nowIndex, highIndex, lowIndex, isDense: entries.length > DENSE_HOUR_COUNT };
};

const resolveLabelRank = (layout: HourlyChartLayout, index: number): 'major' | 'minor' | null => {
    const isAnchor = layout.anchors.includes(index);
    if (!layout.isDense || isAnchor) return 'major';
    if (index % LABEL_INTERVAL_HOURS !== 1 || layout.anchors.some((anchor) => Math.abs(anchor - index) < MIN_LABEL_DISTANCE)) return null;
    return index % MAJOR_LABEL_INTERVAL_HOURS === 1 ? 'major' : 'minor';
};

const renderHour = (host: ChatMessageRenderHost, entry: WeatherHourlyPayload, index: number, count: number, layout: HourlyChartLayout, unitSystem: UnitSystem): string => {
    const temperature = host.escapeHtml(formatWeatherDegrees(entry.temperature, unitSystem));
    const time = host.escapeHtml(formatHourLabel(entry.time));
    const precipitation = Math.round(entry.precipitationProbability);
    const labelRank = resolveLabelRank(layout, index);
    const attributes = [labelRank === null ? '' : ` data-label="${labelRank}"`, index === layout.nowIndex ? ' aria-current="time"' : '', index === layout.highIndex ? ' data-extreme="high"' : index === layout.lowIndex ? ' data-extreme="low"' : ''].join('');
    const style = host.escapeAttribute([`--assistant-weather-hour-position:${((index + 0.5) / count).toFixed(3)}`, `--assistant-weather-hour-level:${formatWeatherRatioPercent(layout.levels[index] ?? CURVE_BOTTOM)}`, `--assistant-weather-hour-precipitation:${String(precipitation)}`].join(';'));
    const bar = precipitation >= MIN_BAR_PRECIPITATION_PERCENT ? '<i class="assistant-weather-widget__hour-bar" aria-hidden="true"></i>' : '';
    const label = labelRank === null ? '' : `<span class="assistant-weather-widget__hour-temp" aria-hidden="true">${temperature}</span><span class="assistant-weather-widget__hour-label" aria-hidden="true">${time}</span>`;
    const detail = host.escapeHtml(`${i18n.t('chat.weather.precipitation')} ${formatWholePercent(precipitation)} · ${i18n.t('chat.weather.wind')} ${formatWind(entry.windSpeed, unitSystem)}`);
    const reading = `<span class="assistant-weather-widget__hour-reading"><strong>${temperature}</strong><span>${detail}</span><time datetime="${host.escapeAttribute(entry.time)}">${time}</time></span>`;
    return `<div class="assistant-weather-widget__hour" role="listitem"${attributes} style="${style}">${bar}${label}${reading}</div>`;
};

const renderWeatherHourlyChart = (host: ChatMessageRenderHost, entries: readonly WeatherHourlyPayload[], currentTime: string, unitSystem: UnitSystem): string => {
    if (entries.length === 0) return '';
    const layout = resolveChartLayout(entries, currentTime);
    const style = host.escapeAttribute([`--assistant-weather-hour-count:${String(entries.length)}`, renderCurveShapes(layout.levels), `--assistant-weather-night-stops:${renderNightStops(entries)}`].join(';'));
    const hours = entries.map((entry, index) => renderHour(host, entry, index, entries.length, layout, unitSystem)).join('');
    return `<div class="assistant-weather-widget__chart" style="${style}"><i class="assistant-weather-widget__curve" aria-hidden="true"></i><div class="assistant-weather-widget__hours" role="list" aria-label="${host.escapeAttribute(i18n.t('chat.weather.hourly'))}">${hours}</div></div>`;
};

export { renderWeatherHourlyChart };
