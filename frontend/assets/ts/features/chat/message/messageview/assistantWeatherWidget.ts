/* SoAI - Chat feature assistant weather widget [frontend/assets/ts/features/chat/message/messageview/assistantWeatherWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import type { ChatMessageRenderHost, MessageSegment } from '@features/chat/message/messageview/types.ts';
import { resolveToolResultWeatherPayload, type ToolResultWeatherPayload, type WeatherDailyPayload } from '@features/chat/message/messageview/toolResultWeatherPayload.ts';
import { renderAssistantActivityWidgetFooter } from '@features/chat/message/messageview/assistantActivityWidgetFooter.ts';
import { WEATHER_HEADER_ICON_OPTIONS } from '@features/chat/message/messageview/weatherWidgetIcons.ts';
import { renderWeatherDayPanel, renderWeatherMeter, resolveWeatherDayReading, type WeatherDayReading } from '@features/chat/message/messageview/weatherWidgetDayDetail.ts';
import { renderWeatherHourlyChart } from '@features/chat/message/messageview/weatherWidgetHourlyChart.ts';
import { composeWeatherScene, renderWeatherScene, resolveWeatherBoltShapes, type WeatherScene } from '@features/chat/message/messageview/weatherWidgetScene.ts';
import { formatDailyRange, formatDayLabel, formatWeatherDegrees, formatWeatherForecastDayCount, formatWeatherMeasurementUnitsLabel, formatWholePercent, resolveLocalIsoDate, resolveWeatherRangeRatio, resolveWindKilometersPerHour, type UnitSystem } from '@features/chat/message/messageview/weatherWidgetFormatters.ts';
import { normalizeToolLeafName } from '@features/chat/toolactivity/toolLeafName.ts';

const WEATHER_TOOL_NAME = 'weather';

const renderWeatherScope = (host: ChatMessageRenderHost, payload: ToolResultWeatherPayload): string => {
    const days = formatWeatherForecastDayCount(payload.daily.length);
    const unitSystem = formatWeatherMeasurementUnitsLabel();
    return [days, unitSystem].map((value) => host.escapeHtml(value)).join(' &middot; ');
};

const renderWeatherHeader = (host: ChatMessageRenderHost, payload: ToolResultWeatherPayload): string => {
    const headerIcon = host.getIconHtml('weather-cloud', WEATHER_HEADER_ICON_OPTIONS);
    const label = host.escapeHtml(i18n.t('chat.weather.label'));
    const dailyRangeText = formatDailyRange(payload.daily);
    const dailyRange = dailyRangeText ? `<span class="assistant-activity-widget__subtitle">${host.escapeHtml(dailyRangeText)}</span>` : '';
    const scope = renderWeatherScope(host, payload);
    return ['<header class="assistant-weather-widget__header">', '<span class="assistant-weather-widget__title">', `<span class="assistant-weather-widget__title-icon">${headerIcon}</span>`, `<span class="assistant-weather-widget__label">${label}</span>`, dailyRange, '</span>', `<span class="assistant-weather-widget__scope">${scope}</span>`, '</header>'].join('');
};

interface WeatherForecastDay {
    readonly entry: WeatherDailyPayload;
    readonly reading: WeatherDayReading;
    readonly scene: WeatherScene;
    readonly sceneSlot: number;
    readonly radioId: string;
    readonly isToday: boolean;
}

const MIN_DAY_PRECIPITATION_PERCENT = 20;

const renderForecastDay = (host: ChatMessageRenderHost, day: WeatherForecastDay, unitSystem: UnitSystem, coldest: number, warmest: number): string => {
    const precipitationChance = Math.round(day.entry.precipitationProbability);
    const precipitation = precipitationChance >= MIN_DAY_PRECIPITATION_PERCENT ? `<span class="assistant-weather-widget__day-precip" aria-label="${host.escapeAttribute(i18n.t('chat.weather.precipitation'))}">${host.escapeHtml(formatWholePercent(precipitationChance))}</span>` : '';
    const range = renderWeatherMeter(host, 'range', resolveWeatherRangeRatio(day.entry.temperatureMin, coldest, warmest), resolveWeatherRangeRatio(day.entry.temperatureMax, coldest, warmest));
    return [`<label class="assistant-weather-widget__day" for="${host.escapeAttribute(day.radioId)}"${day.isToday ? ' aria-current="date"' : ''}>`, `<span class="assistant-weather-widget__day-label">${host.escapeHtml(formatDayLabel(day.entry.date))}</span>`, `<span class="assistant-weather-widget__day-sky">${renderWeatherScene(host, day.scene, null)}${precipitation}</span>`, `<span class="assistant-weather-widget__day-temp"><strong>${host.escapeHtml(formatWeatherDegrees(day.entry.temperatureMax, unitSystem))}</strong><span>${host.escapeHtml(formatWeatherDegrees(day.entry.temperatureMin, unitSystem))}</span></span>`, range, '</label>'].join('');
};

const renderForecast = (host: ChatMessageRenderHost, days: readonly WeatherForecastDay[], unitSystem: UnitSystem): string => {
    const coldest = Math.min(...days.map((day) => day.entry.temperatureMin));
    const warmest = Math.max(...days.map((day) => day.entry.temperatureMax));
    const style = host.escapeAttribute(`--assistant-weather-day-count:${String(days.length)}`);
    return `<div class="assistant-weather-widget__forecast" aria-label="${host.escapeAttribute(i18n.t('chat.weather.forecast'))}" style="${style}">${days.map((day) => renderForecastDay(host, day, unitSystem, coldest, warmest)).join('')}</div>`;
};

const renderLocation = (host: ChatMessageRenderHost, payload: ToolResultWeatherPayload): string => {
    const region = [payload.admin1, payload.country].filter((value) => Boolean(value)).join(', ');
    return region === '' ? host.escapeHtml(payload.locationName) : `${host.escapeHtml(payload.locationName)}<span class="assistant-weather-widget__region">${host.escapeHtml(`, ${region}`)}</span>`;
};

const resolveForecastDays = (payload: ToolResultWeatherPayload, callId: string, todayIsoDate: string): readonly WeatherForecastDay[] => {
    const boltShapes = resolveWeatherBoltShapes(callId);
    const days = payload.daily.map((entry, index) => {
        const isToday = entry.date === todayIsoDate;
        const reading = resolveWeatherDayReading(payload, entry, isToday);
        const scene = composeWeatherScene({ conditionType: reading.conditionType, isDay: reading.isDay, precipitationProbability: entry.precipitationProbability, windKilometersPerHour: resolveWindKilometersPerHour(reading.windSpeed, payload.unitSystem), boltShapes });
        return { entry, reading, scene, radioId: `weather-day-${callId}-${String(index)}`, isToday };
    });
    const signatures = [...new Set(days.map((day) => day.scene.signature))];
    return days.map((day) => ({ ...day, sceneSlot: signatures.indexOf(day.scene.signature) }));
};

const renderWeatherWidget = (host: ChatMessageRenderHost, payload: ToolResultWeatherPayload, callId: string, startedAtMs: number | undefined): string => {
    const todayIsoDate = resolveLocalIsoDate();
    const days = resolveForecastDays(payload, callId, todayIsoDate);
    const selectedIndex = Math.max(
        days.findIndex((day) => day.isToday),
        0
    );
    const locationHtml = renderLocation(host, payload);
    const strongestWind = Math.max(...days.map((day) => day.reading.windSpeed));
    const panels = days.map((day, index) => {
        const chartHtml = renderWeatherHourlyChart(
            host,
            payload.hourly.filter((hourlyEntry) => hourlyEntry.time.startsWith(`${day.entry.date}T`)),
            day.isToday ? payload.current.time : '',
            payload.unitSystem
        );
        return renderWeatherDayPanel(host, { entry: day.entry, reading: day.reading, unitSystem: payload.unitSystem, locationHtml, radioId: day.radioId, radioGroupName: `weather-day-${callId}`, isSelected: index === selectedIndex, sceneSlot: day.sceneSlot, strongestWind, chartHtml });
    });
    const heroScenes = days.filter((day, index) => days.findIndex((candidate) => candidate.sceneSlot === day.sceneSlot) === index).map((day) => renderWeatherScene(host, day.scene, day.sceneSlot));
    const hasDayChoice = days.length > 1;
    const body = [...panels, `<div class="assistant-weather-widget__sky">${heroScenes.join('')}</div>`, hasDayChoice ? renderForecast(host, days, payload.unitSystem) : ''].join('');
    const ariaLabel = host.escapeAttribute(i18n.t('chat.weather.label'));
    return [`<section class="assistant-weather-widget" aria-label="${ariaLabel}" data-entry-layout="${hasDayChoice ? 'list' : 'single'}">`, renderWeatherHeader(host, payload), `<div class="assistant-weather-widget__body">${body}</div>`, renderAssistantActivityWidgetFooter(host, startedAtMs), '</section>'].join('');
};

const renderAssistantWeatherWidget = (host: ChatMessageRenderHost, segment: MessageSegment): string => {
    if (segment.type !== 'inline_tool_activity') {
        return '';
    }
    const toolLeafName = normalizeToolLeafName(segment.toolName);
    if (segment.status !== 'completed' || toolLeafName !== WEATHER_TOOL_NAME) {
        return '';
    }
    const payload = resolveToolResultWeatherPayload(segment.result);
    if (payload === null) {
        return '';
    }
    return renderWeatherWidget(host, payload, segment.callId, segment.startedAtMs);
};

export { renderAssistantWeatherWidget };
