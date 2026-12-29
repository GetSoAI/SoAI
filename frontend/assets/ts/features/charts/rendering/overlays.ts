/* SoAI - Charts feature overlays [frontend/assets/ts/features/charts/rendering/overlays.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { hasRtlScriptLetters, isolateLtrText } from '@core/localization/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { measureUiViewport } from '@core/layout/elementGeometry.ts';
import { formatRelativeTime } from '@core/primitives/dateTime.ts';
import { MIDDLE_ELLIPSIS } from '@core/primitives/text.ts';
import { serverEpochMs } from '@core/time/clock.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { isFiniteNumber } from '@core/typeGuards.ts';
import type { ChartOptions, ColorPalette, CrosshairState } from '@features/charts/chartTypes.ts';
import { isOhlcChartType } from '@features/charts/chartTypeNormalization.ts';
import type { ChartRenderingScene } from '@features/charts/rendering/chartRenderingHost.ts';
import { drawCoordinateLabel, drawRoundedRect, fitCanvasText, requireThemeColor, resolveThemeColor } from '@features/charts/rendering/primitives.ts';
import { drawLegendReadout, type LegendPart } from '@features/charts/rendering/legendLayout.ts';
import { getChartTextStyle } from '@features/charts/rendering/textStyle.ts';

const { max, min, round } = Math;
const TOOLTIP_SECONDARY_ALPHA = 0.72;

const optionalFiniteNumber = (value: JsonValue | null | undefined): number | null => (isFiniteNumber(value) ? value : null);

const formatNumberDelta = (prefix: string, value: number, formatValue: (value: number) => string): string => `${prefix}${isolateLtrText(`${value >= 0 ? '+' : ''}${formatValue(value)}`)}`;

const getOhlcMetadata = (): { open: string; high: string; low: string; close: string } => ({
    open: i18n.t('charts.legend.openPrefix'),
    high: i18n.t('charts.legend.highPrefix'),
    low: i18n.t('charts.legend.lowPrefix'),
    close: i18n.t('charts.legend.closePrefix')
});

const isOhlcType = (scene: ChartRenderingScene, options: ChartOptions): boolean => scene.buffers.isOhlcRenderingType(options.chartType) ?? isOhlcChartType(options.chartType);

const drawTooltip = (scene: ChartRenderingScene, context: CanvasRenderingContext2D): void => {
    const crosshair: CrosshairState = scene.state.crosshair;
    const { x: xCoordinate, y: yCoordinate, value, timestamp, open, high, low, close, datasetValues, gap } = crosshair;
    const theme = scene.geometry.getThemeStyles();
    const options: ChartOptions = scene.state.chartOptions;
    const colors: ColorPalette = options.colors;
    const isCandle = isOhlcType(scene, options);
    const textStyle = getChartTextStyle(scene.state.element);

    const lines: { text: string; font?: string | undefined; color?: string | undefined; secondary?: boolean | undefined }[] = [];
    if (gap) {
        lines.push({ text: i18n.t('charts.legend.noDataLabel') });
    } else if (isCandle) {
        const meta = getOhlcMetadata();
        if (isFiniteNumber(open)) lines.push({ text: `${meta.open}${isolateLtrText(scene.format.formatValue(open))}` });
        if (isFiniteNumber(high)) lines.push({ text: `${meta.high}${isolateLtrText(scene.format.formatValue(high))}` });
        if (isFiniteNumber(low)) lines.push({ text: `${meta.low}${isolateLtrText(scene.format.formatValue(low))}` });
        const closeValue = isFiniteNumber(close) ? close : isFiniteNumber(value) ? value : null;
        if (closeValue !== null) lines.push({ text: `${meta.close}${isolateLtrText(scene.format.formatValue(closeValue))}` });
    } else if (isFiniteNumber(value)) {
        lines.push({ text: isolateLtrText(scene.format.formatValue(value)) });
    }

    if (isFiniteNumber(timestamp)) {
        lines.push({
            text: String(scene.format.formatDetailedTimestamp(timestamp, { includeSeconds: true, includeMilliseconds: (scene.geometry.getVisibleTimeSpan?.() ?? 0) <= 5000 })),
            font: `11px ${textStyle.fontFamily}`,
            secondary: true
        });
    }

    if (datasetValues && !gap) {
        const nameValueSeparator = i18n.t('charts.legend.nameValueSeparator');
        const dsCols = [colors['secondary'], colors['tertiary'], colors['quaternary'], colors['statusGreen'], colors['statusYellow'], colors['statusRed']].filter((item): item is string => Boolean(item));
        let colorIndex = 0;
        for (const [name, rawValue] of Object.entries(datasetValues)) {
            lines.push({
                text: `${name}${nameValueSeparator}${isolateLtrText(scene.format.formatValue(rawValue))}`,
                font: `11px ${textStyle.fontFamily}`,
                color: dsCols[colorIndex % dsCols.length]
            });
            colorIndex += 1;
        }
    }

    if (lines.length === 0) return;
    const tooltipBg = requireThemeColor(theme, 'crosshairValueBackground');
    const tooltipText = requireThemeColor(theme, 'crosshairValueTextColor');

    context.save();
    const baseAlpha = context.globalAlpha;
    context.font = `12px ${textStyle.fontFamily}`;
    context.direction = textStyle.direction;
    const lineHeight = 16;
    let maxWidth = 0;
    for (const line of lines) {
        context.font = line.font ?? `12px ${textStyle.fontFamily}`;
        maxWidth = max(maxWidth, context.measureText(line.text).width);
    }
    const boxPaddingX = 10;
    const boxPaddingY = 8;
    const chartDims = scene.geometry.getChartDimensions();
    const inset = 4;
    const boxWidth = min(maxWidth + boxPaddingX * 2, max(1, chartDims.chartWidth - inset * 2));
    let boxHeight = min(lines.length * lineHeight + boxPaddingY * 2, max(1, chartDims.chartHeight - inset * 2));
    const left = chartDims.left + inset;
    const right = chartDims.right - inset;
    const top = chartDims.top + inset;
    const bottom = chartDims.top + chartDims.chartHeight - inset;
    const anchorX = max(left, min(xCoordinate, right));
    const anchorY = max(top, min(yCoordinate, bottom));
    const pointerGap = 12;
    let boxX = anchorX + pointerGap;
    let boxY = max(top, min(anchorY - boxHeight / 2, bottom - boxHeight));
    if (boxX + boxWidth > right) {
        boxX = anchorX - pointerGap - boxWidth;
        if (boxX < left) {
            const above = max(0, anchorY - pointerGap - top);
            const below = max(0, bottom - anchorY - pointerGap);
            boxHeight = min(boxHeight, max(above, below));
            if (boxHeight <= 0) {
                context.restore();
                return;
            }
            boxX = max(left, min(anchorX - boxWidth / 2, right - boxWidth));
            boxY = above >= below ? anchorY - pointerGap - boxHeight : anchorY + pointerGap;
        }
    }

    context.fillStyle = tooltipBg;
    drawRoundedRect(context, boxX, boxY, boxWidth, boxHeight, 6);
    context.fill();

    const contentWidth = max(1, boxWidth - boxPaddingX * 2);
    const contentHeight = max(1, boxHeight - boxPaddingY * 2);
    context.beginPath();
    context.rect(boxX + boxPaddingX, boxY + boxPaddingY, contentWidth, contentHeight);
    context.clip();
    const visibleLines = max(1, Math.floor(contentHeight / lineHeight));
    for (let index = 0; index < min(lines.length, visibleLines); index++) {
        const line = lines[index];
        if (!line) continue;
        context.font = line.font ?? `12px ${textStyle.fontFamily}`;
        context.direction = hasRtlScriptLetters(line.text) ? 'rtl' : 'ltr';
        context.fillStyle = line.color ?? tooltipText;
        context.globalAlpha = line.secondary ? baseAlpha * TOOLTIP_SECONDARY_ALPHA : baseAlpha;
        context.textAlign = textStyle.direction === 'rtl' ? 'right' : 'left';
        context.textBaseline = 'middle';
        const text = lines.length > visibleLines && index === visibleLines - 1 ? `${line.text} ${MIDDLE_ELLIPSIS}` : line.text;
        context.fillText(fitCanvasText(context, text, contentWidth), textStyle.direction === 'rtl' ? boxX + boxWidth - boxPaddingX : boxX + boxPaddingX, boxY + boxPaddingY + lineHeight * (index + 0.5));
    }
    context.restore();
};

const drawCrosshair = (scene: ChartRenderingScene, context: CanvasRenderingContext2D): void => {
    const dims = scene.geometry.getChartDimensions();
    const crosshair: CrosshairState = scene.state.crosshair;
    const { x: xCoordinate, y: yCoordinate, value } = crosshair;
    const themeStyles = scene.geometry.getThemeStyles();
    const colors: ColorPalette = scene.state.chartOptions.colors;
    const baseCrosshair = resolveThemeColor(themeStyles, colors, ['crosshair', 'axisGuideColor', 'textSecondary', 'text', 'primary']);
    const crosshairColor = scene.geometry.applyAlphaToColor ? scene.geometry.applyAlphaToColor(baseCrosshair, themeStyles?.isDark ? 1 : 0.7) : baseCrosshair;

    context.save();
    context.setLineDash([5, 5]);
    context.strokeStyle = crosshairColor;
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(xCoordinate, dims.top);
    context.lineTo(xCoordinate, dims.top + dims.chartHeight);
    context.moveTo(dims.left, yCoordinate);
    context.lineTo(dims.right, yCoordinate);
    context.stroke();
    context.restore();

    if (scene.state.chartOptions.showAxisCoordinates && isFiniteNumber(value) && !crosshair.gap) {
        const label = isolateLtrText(scene.format.formatValue(value));
        context.save();
        context.font = '600 12px sans-serif';
        const labelWidth = context.measureText(label).width + 16;
        context.restore();
        const labelCenter = Math.max(labelWidth / 2 + 4, Math.min(dims.width - labelWidth / 2 - 4, dims.right + 4 + labelWidth / 2));
        drawCoordinateLabel(context, labelCenter, yCoordinate, label, {
            bgColor: requireThemeColor(themeStyles, 'crosshairValueBackground'),
            textColor: requireThemeColor(themeStyles, 'crosshairValueTextColor')
        });
    }
    drawTooltip(scene, context);
};

const drawLegend = (scene: ChartRenderingScene, context: CanvasRenderingContext2D): void => {
    const legend = scene.state.legendData;
    const { value, min: mn, max: mx, avg, baseline, delta, timestamp, open, high, low, close } = legend;
    const valueNumber = optionalFiniteNumber(value);
    const closeNumber = optionalFiniteNumber(close);
    if (valueNumber === null && closeNumber === null) return;
    const element = scene.state.element;
    if (element === null) throw new Error('Chart legend requires its surface element');

    const meta = getOhlcMetadata();
    const deltaPrefix = i18n.t('charts.legend.deltaPrefix');
    const minPrefix = i18n.t('charts.legend.minPrefix');
    const maxPrefix = i18n.t('charts.legend.maxPrefix');
    const baselinePrefix = i18n.t('charts.legend.baselinePrefix');
    const deviationPrefix = i18n.t('charts.legend.deviationPrefix');
    const avgPrefix = i18n.t('charts.legend.avgPrefix');
    const secondsAgoSuffix = i18n.t('charts.legend.secondsAgoSuffix');
    const partSeparator = i18n.t('charts.legend.partSeparator');
    const statusMarker = i18n.t('charts.legend.statusMarker');
    const viewportWidth = measureUiViewport(element).width;
    const compact = viewportWidth < 640;
    const minimal = viewportWidth < 480;
    const realtimeLabel = compact ? statusMarker : i18n.t('charts.legend.realtimeLabel');
    const options: ChartOptions = scene.state.chartOptions;
    const colors: ColorPalette = options.colors;
    const themeStyles = scene.geometry.getThemeStyles();
    const legendColor = resolveThemeColor(themeStyles, colors, ['legendTextColor', 'text', 'textSecondary', 'axisGuideColor', 'statusYellow']);
    const realtimeColor = resolveThemeColor(themeStyles, colors, ['statusRed', 'statusYellow', 'axisGuideColor', 'text', 'primary']);
    const parts: LegendPart[] = [];

    const crosshair: CrosshairState = scene.state.crosshair;
    const inGap = crosshair.visible && crosshair.gap;
    if (isOhlcType(scene, options)) {
        const openNumber = optionalFiniteNumber(open);
        const highNumber = optionalFiniteNumber(high);
        const lowNumber = optionalFiniteNumber(low);
        const closeValue = closeNumber ?? valueNumber;
        if (!compact && !inGap && openNumber !== null) parts.push({ text: `${meta.open}${isolateLtrText(scene.format.formatValue(openNumber))}`, priority: 2, color: legendColor });
        if (!compact && !inGap && highNumber !== null) parts.push({ text: `${meta.high}${isolateLtrText(scene.format.formatValue(highNumber))}`, priority: 2, color: legendColor });
        if (!compact && !inGap && lowNumber !== null) parts.push({ text: `${meta.low}${isolateLtrText(scene.format.formatValue(lowNumber))}`, priority: 2, color: legendColor });
        if (closeValue !== null) parts.push({ text: inGap ? i18n.t('charts.legend.noDataLabel') : `${meta.close}${isolateLtrText(scene.format.formatValue(closeValue))}`, priority: 0, color: legendColor });
    } else if (valueNumber !== null) {
        parts.push({ text: inGap ? i18n.t('charts.legend.noDataLabel') : isolateLtrText(scene.format.formatValue(valueNumber)), priority: 0, color: legendColor });
    }

    const deltaNumber = optionalFiniteNumber(delta);
    if (!compact && options.showDelta && deltaNumber !== null && !inGap) parts.push({ text: formatNumberDelta(deltaPrefix, deltaNumber, (value) => scene.format.formatValue(value)), priority: 3, color: legendColor });
    const minNumber = optionalFiniteNumber(mn);
    const maxNumber = optionalFiniteNumber(mx);
    const rangeParts: string[] = [];
    if (minNumber !== null) rangeParts.push(`${minPrefix}${isolateLtrText(scene.format.formatValue(minNumber))}`);
    if (maxNumber !== null) rangeParts.push(`${maxPrefix}${isolateLtrText(scene.format.formatValue(maxNumber))}`);
    if (!minimal && rangeParts.length) parts.push({ text: rangeParts.join(partSeparator), priority: 2, color: legendColor });

    const baselineNumber = optionalFiniteNumber(baseline);
    if (options.chartType === 'deviation' && baselineNumber !== null) {
        parts.push({ text: `${baselinePrefix}${isolateLtrText(scene.format.formatValue(baselineNumber))}`, priority: 1, color: legendColor });
        if (valueNumber !== null && !inGap) parts.push({ text: formatNumberDelta(deviationPrefix, valueNumber - baselineNumber, (value) => scene.format.formatValue(value)), priority: 1, color: legendColor });
    } else {
        const avgNumber = optionalFiniteNumber(avg);
        if (!compact && avgNumber !== null) parts.push({ text: `${avgPrefix}${isolateLtrText(scene.format.formatValue(avgNumber))}`, priority: 4, color: legendColor });
    }

    const timestampNumber = optionalFiniteNumber(timestamp);
    if (options.showLegendTimestamp && timestampNumber !== null && !crosshair.visible) {
        const now = serverEpochMs();
        const age = now - timestampNumber;
        if (age >= 5000 || !minimal) parts.push({ text: age < 5000 ? realtimeLabel : age < 60000 ? `${isolateLtrText(String(round(age / 1000)))}${secondsAgoSuffix}` : formatRelativeTime(timestampNumber, now), priority: 0, color: age < 5000 ? realtimeColor : legendColor });
    }

    drawLegendReadout(scene, context, parts, compact, legendColor);
};

export { drawCrosshair, drawTooltip, drawLegend };
