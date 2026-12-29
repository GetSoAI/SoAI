/* SoAI - Chat feature weather widget day detail [frontend/assets/ts/features/chat/message/messageview/weatherWidgetDayDetail.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import type { ChatMessageRenderHost } from '@features/chat/message/messageview/types.ts';
import type { ToolResultWeatherPayload, WeatherDailyPayload } from '@features/chat/message/messageview/toolResultWeatherPayload.ts';
import { WEATHER_WIND_ICON_OPTIONS } from '@features/chat/message/messageview/weatherWidgetIcons.ts';
import { formatCompass, formatWeatherDegreeValue, formatWeatherDegrees, formatWeatherRatioPercent, formatWeatherTemperatureUnit, formatWholePercent, formatWind, resolveWeatherRangeRatio, type UnitSystem } from '@features/chat/message/messageview/weatherWidgetFormatters.ts';

type WeatherMeterType = 'feels' | 'humidity' | 'wind' | 'clouds' | 'range';

interface WeatherDayReading {
    readonly conditionType: string;
    readonly conditionText: string;
    readonly isDay: boolean;
    readonly temperature: number;
    readonly apparentTemperature: number;
    readonly relativeHumidity: number;
    readonly windSpeed: number;
    readonly windDirection: number;
    readonly cloudCover: number;
}

interface WeatherDayPanel {
    readonly entry: WeatherDailyPayload;
    readonly reading: WeatherDayReading;
    readonly unitSystem: UnitSystem;
    readonly locationHtml: string;
    readonly radioId: string;
    readonly radioGroupName: string;
    readonly isSelected: boolean;
    readonly sceneSlot: number;
    readonly strongestWind: number;
    readonly chartHtml: string;
}

const resolveWeatherDayReading = (payload: ToolResultWeatherPayload, entry: WeatherDailyPayload, isToday: boolean): WeatherDayReading => (isToday ? { conditionType: payload.current.conditionType, conditionText: payload.current.conditionText, isDay: payload.current.isDay, temperature: payload.current.temperature, apparentTemperature: payload.current.apparentTemperature, relativeHumidity: payload.current.relativeHumidity, windSpeed: payload.current.windSpeed, windDirection: payload.current.windDirection, cloudCover: payload.current.cloudCover } : { conditionType: entry.conditionType, conditionText: entry.conditionText, isDay: true, temperature: entry.temperatureMax, apparentTemperature: entry.apparentTemperatureMax, relativeHumidity: entry.relativeHumidityMean, windSpeed: entry.windSpeedMax, windDirection: entry.windDirectionDominant, cloudCover: entry.cloudCoverMean });

const renderWeatherMeter = (host: ChatMessageRenderHost, type: WeatherMeterType, start: number, end: number): string => {
    const style = host.escapeAttribute(`--assistant-weather-meter-start:${formatWeatherRatioPercent(start)};--assistant-weather-meter-end:${formatWeatherRatioPercent(end)}`);
    return `<span class="assistant-weather-widget__meter" data-meter="${type}" aria-hidden="true" style="${style}"></span>`;
};

const renderMetric = (host: ChatMessageRenderHost, label: string, valueHtml: string, meter: string): string => `<span class="assistant-weather-widget__metric"><span>${host.escapeHtml(label)}</span><strong>${valueHtml}</strong>${meter}</span>`;

const renderWind = (host: ChatMessageRenderHost, reading: WeatherDayReading, unitSystem: UnitSystem): string => {
    const compass = formatCompass(reading.windDirection);
    const speed = formatWind(reading.windSpeed, unitSystem);
    if (compass === '') return host.escapeHtml(speed);
    const direction = host.escapeAttribute(`--assistant-weather-wind-direction:${String(Math.round(reading.windDirection + 180))}deg`);
    return `<span class="assistant-weather-widget__wind-direction" aria-hidden="true" style="${direction}">${host.getIconHtml('arrow-up', WEATHER_WIND_ICON_OPTIONS)}</span><span class="assistant-weather-widget__wind-compass">${host.escapeHtml(`${compass} `)}</span>${host.escapeHtml(speed)}`;
};

const renderMetrics = (host: ChatMessageRenderHost, panel: WeatherDayPanel): string => {
    const { entry, reading, unitSystem } = panel;
    const feelsRatio = resolveWeatherRangeRatio(reading.apparentTemperature, Math.min(entry.temperatureMin, reading.apparentTemperature), Math.max(entry.temperatureMax, reading.apparentTemperature));
    const metrics = [renderMetric(host, i18n.t('chat.weather.feelsLike'), host.escapeHtml(formatWeatherDegrees(reading.apparentTemperature, unitSystem)), renderWeatherMeter(host, 'feels', 0, feelsRatio)), renderMetric(host, i18n.t('chat.weather.humidity'), host.escapeHtml(formatWholePercent(reading.relativeHumidity)), renderWeatherMeter(host, 'humidity', 0, resolveWeatherRangeRatio(reading.relativeHumidity, 0, 100))), renderMetric(host, i18n.t('chat.weather.wind'), renderWind(host, reading, unitSystem), renderWeatherMeter(host, 'wind', 0, resolveWeatherRangeRatio(reading.windSpeed, 0, panel.strongestWind))), renderMetric(host, i18n.t('chat.weather.clouds'), host.escapeHtml(formatWholePercent(reading.cloudCover)), renderWeatherMeter(host, 'clouds', 0, resolveWeatherRangeRatio(reading.cloudCover, 0, 100)))];
    return `<div class="assistant-weather-widget__metrics">${metrics.join('')}</div>`;
};

const renderSummary = (host: ChatMessageRenderHost, panel: WeatherDayPanel): string => {
    const { entry, reading, unitSystem } = panel;
    const temperature = host.escapeHtml(formatWeatherDegreeValue(reading.temperature, unitSystem));
    const unit = host.escapeHtml(formatWeatherTemperatureUnit());
    const range = host.escapeHtml(`${formatWeatherDegrees(entry.temperatureMax, unitSystem)} / ${formatWeatherDegrees(entry.temperatureMin, unitSystem)}`);
    return ['<div class="assistant-weather-widget__summary">', `<span class="assistant-weather-widget__location">${panel.locationHtml}</span>`, `<span class="assistant-weather-widget__temperature">${temperature}<span class="assistant-weather-widget__temperature-unit">${unit}</span></span>`, `<span class="assistant-weather-widget__condition"><strong>${host.escapeHtml(reading.conditionText)}</strong><span>${range}</span></span>`, '</div>'].join('');
};

const renderWeatherDayPanel = (host: ChatMessageRenderHost, panel: WeatherDayPanel): string => {
    const radio = `<input class="assistant-weather-widget__day-selector visually-hidden" type="radio" id="${host.escapeAttribute(panel.radioId)}" name="${host.escapeAttribute(panel.radioGroupName)}" data-scene-slot="${String(panel.sceneSlot)}" data-hourly="${panel.chartHtml === '' ? 'false' : 'true'}"${panel.isSelected ? ' checked' : ''}>`;
    return [radio, '<div class="assistant-weather-widget__detail-panel">', renderSummary(host, panel), renderMetrics(host, panel), panel.chartHtml, '</div>'].join('');
};

export { renderWeatherDayPanel, renderWeatherMeter, resolveWeatherDayReading };
export type { WeatherDayReading };
