/* SoAI - Measured chart legend readout layout [frontend/assets/ts/features/charts/rendering/legendLayout.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { hasRtlScriptLetters } from '@core/localization/public.ts';
import type { ChartRenderingScene } from '@features/charts/rendering/chartRenderingHost.ts';
import { fitCanvasText } from '@features/charts/rendering/primitives.ts';
import { getChartTextStyle } from '@features/charts/rendering/textStyle.ts';

const { max } = Math;
type LegendPart = { text: string; priority: number; color: string };

const wrapLegendText = (context: CanvasRenderingContext2D, text: string, width: number, maximumRows: number): string[] => {
    if (maximumRows === 1) return [fitCanvasText(context, text, width)];
    const segments = Array.from(new Intl.Segmenter(undefined, { granularity: 'grapheme' }).segment(text), ({ segment }) => segment);
    const rows = [''];
    for (const [index, segment] of segments.entries()) {
        const rowIndex = rows.length - 1;
        const row = rows[rowIndex] ?? '';
        if (context.measureText(row + segment).width > width && row) {
            if (rows.length === maximumRows) {
                rows[rowIndex] = fitCanvasText(context, row + segments.slice(index).join(''), width);
                return rows;
            }
            rows.push(segment);
        } else rows[rowIndex] = row + segment;
    }
    return rows;
};

const drawLegendReadout = (scene: ChartRenderingScene, context: CanvasRenderingContext2D, parts: LegendPart[], compact: boolean, legendColor: string): void => {
    const options = scene.state.chartOptions;
    const status = scene.state.legendData['status'];
    const colors = options.colors;
    const metricNameSeparator = i18n.t('charts.legend.metricNameSeparator');
    const partSeparator = i18n.t('charts.legend.partSeparator');
    const statusMarker = i18n.t('charts.legend.statusMarker');
    const statusMarkerSpacing = i18n.t('charts.legend.statusMarkerSpacing');
    const textStyle = getChartTextStyle(scene.state.element);
    let metricNamePrefix = options.metricName ? `${options.metricName}${metricNameSeparator}` : '';
    const chartDims = scene.geometry.getChartDimensions();
    const startX = chartDims.left;
    const endX = chartDims.right - 8;
    const legendMaxWidth = max(1, endX - startX);
    const rtl = textStyle.direction === 'rtl';
    const directionSign = rtl ? -1 : 1;
    const anchorX = rtl ? endX : startX;
    context.save();
    let fontSize = compact ? 11 : 12;
    Object.assign(context, { font: `${fontSize}px ${textStyle.fontFamily}`, direction: textStyle.direction, textAlign: rtl ? 'right' : 'left', textBaseline: 'top' });
    const statusKey = `status${String(status)[0]?.toUpperCase()}${String(status).slice(1)}`;
    const statusColor = status ? colors[statusKey] : undefined;
    const measureReadout = (): number => context.measureText(`${statusColor ? statusMarkerSpacing : ''}${metricNamePrefix}${parts.map((part) => part.text).join(partSeparator)}`).width;
    if (context.measureText(metricNamePrefix).width > legendMaxWidth / 3) {
        const name = fitCanvasText(context, options.metricName ?? '', max(0, legendMaxWidth / 3 - context.measureText(metricNameSeparator).width));
        metricNamePrefix = name ? `${name}${metricNameSeparator}` : '';
    }
    if (measureReadout() > legendMaxWidth && fontSize > 11) {
        fontSize = 11;
        context.font = `${fontSize}px ${textStyle.fontFamily}`;
    }
    while (measureReadout() > legendMaxWidth) {
        let removableIndex = -1;
        let priority = 0;
        for (const [index, part] of parts.entries()) {
            if (part.priority > 0 && part.priority >= priority) {
                removableIndex = index;
                priority = part.priority;
            }
        }
        if (removableIndex < 0) break;
        parts.splice(removableIndex, 1);
    }
    if (measureReadout() > legendMaxWidth) metricNamePrefix = '';
    if (measureReadout() > legendMaxWidth) {
        fontSize = 10;
        context.font = `${fontSize}px ${textStyle.fontFamily}`;
    }
    context.beginPath();
    context.rect(startX, 0, legendMaxWidth, scene.state.padding.top);
    context.clip();
    type LegendRun = { text: string; color: string; alpha: number; width: number };
    const runs: LegendRun[] = [];
    const statusRun: LegendRun | null = statusColor ? { text: statusMarker, color: statusColor, alpha: 1, width: context.measureText(statusMarkerSpacing).width } : null;
    if (statusRun) runs.push(statusRun);
    const separatorWidth = context.measureText(partSeparator).width;
    for (const [index, part] of parts.entries()) {
        if (index > 0) runs.push({ text: partSeparator, color: legendColor, alpha: 0.42, width: separatorWidth });
        const text = `${index === 0 ? metricNamePrefix : ''}${part.text}`;
        runs.push({ text, color: part.color, alpha: 1, width: context.measureText(text).width });
    }
    const lineHeight = fontSize + 3;
    const maximumRows = max(1, Math.floor((scene.state.padding.top - 4) / lineHeight));
    let rows = [runs];
    if (measureReadout() > legendMaxWidth) {
        const markerWidth = statusColor ? context.measureText(statusMarkerSpacing).width : 0;
        const freshness = parts[1];
        const freshnessRows = freshness ? wrapLegendText(context, freshness.text, legendMaxWidth, max(1, maximumRows - 1)) : [];
        const valuePart = parts[0];
        if (valuePart) {
            const availableWidth = legendMaxWidth - markerWidth - (maximumRows === 1 && freshness ? context.measureText(freshness.text).width + separatorWidth : 0);
            const valueRows = wrapLegendText(context, valuePart.text, max(0, availableWidth), max(1, maximumRows - freshnessRows.length));
            rows = valueRows.map((text) => [{ text, color: valuePart.color, alpha: 1, width: context.measureText(text).width }]);
            if (statusRun) rows[0]?.unshift(statusRun);
            if (freshness) {
                const trailingRows = freshnessRows.map((text) => [{ text, color: freshness.color, alpha: 1, width: context.measureText(text).width }]);
                if (maximumRows > 1) rows.push(...trailingRows);
                else rows[0]?.push({ text: partSeparator, color: legendColor, alpha: 0.42, width: separatorWidth }, ...(trailingRows[0] ?? []));
            }
        }
    }
    const baseAlpha = context.globalAlpha;
    const firstY = max(0, scene.state.padding.top - fontSize - (rows.length - 1) * lineHeight - 8);
    for (const [index, row] of rows.entries()) {
        let cursor = 0;
        for (const run of row) {
            context.direction = hasRtlScriptLetters(run.text) ? 'rtl' : 'ltr';
            context.fillStyle = run.color;
            context.globalAlpha = baseAlpha * run.alpha;
            context.fillText(run.text, anchorX + directionSign * cursor, firstY + index * lineHeight);
            cursor += run.width;
        }
    }
    context.restore();
};

export { drawLegendReadout };
export type { LegendPart };
