/* SoAI - Shared throughput recorder markup [frontend/assets/ts/core/ui/icons/throughputrecorder/markup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { createHtmlFragment } from '@core/dom/html.ts';
import { narrowHTMLElement } from '@core/dom/narrowElement.ts';
import { getDocument } from '@core/environment/public.ts';
import { renderLabelAttributes } from '@core/security/labelAttributes.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { joinUiHtml, repeatUiHtml, uiHtml } from '@core/security/uiHtml.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { RECORDER_HISTORY, RECORDER_LABELS, RECORDER_NEWEST, RECORDER_PAUSE_ICON, RECORDER_VIEW } from '@core/ui/icons/throughputrecorder/config.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';
import type { RecorderParts, ThroughputRecorderCopy, ThroughputRecorderMetric } from '@core/ui/icons/throughputrecorder/types.ts';

const LEVEL_GROUP_COUNT = 2;

const renderLevelGroup = (): TrustedHtml => uiHtml`<g class="ui-throughput-recorder-levels"><text x="${RECORDER_LABELS.middle[0]}" y="${RECORDER_LABELS.middle[1]}"></text><text x="${RECORDER_LABELS.top[0]}" y="${RECORDER_LABELS.top[1]}"></text></g>`;

const renderRecorderMarkup = (metrics: readonly ThroughputRecorderMetric[], copy: ThroughputRecorderCopy): TrustedHtml => uiHtml`<div class="ui-analog-clock-face ui-throughput-recorder">
    <div class="ui-analog-clock-inset ui-throughput-recorder-lip" aria-hidden="true"></div>
    <div class="ui-throughput-recorder-dial" role="slider" tabindex="0" ${renderLabelAttributes(copy.getInspectLabel())} aria-valuemin="${1 - RECORDER_HISTORY}" aria-valuemax="0" aria-valuenow="0">
        <canvas class="ui-throughput-recorder-ring" aria-hidden="true"></canvas>
        <svg class="ui-throughput-recorder-labels" viewBox="0 0 ${RECORDER_VIEW} ${RECORDER_VIEW}" aria-hidden="true" focusable="false">
            <text class="ui-throughput-recorder-edge" x="${RECORDER_LABELS.edge[0]}" y="${RECORDER_LABELS.edge[1]}">${copy.formatEdge(RECORDER_NEWEST)}</text>
            ${repeatUiHtml(LEVEL_GROUP_COUNT, renderLevelGroup)}
        </svg>
        <div class="ui-throughput-recorder-readout" aria-hidden="true">
            <div class="ui-throughput-recorder-heading">
                ${renderIconSlot(getIconSync('pause', { size: RECORDER_PAUSE_ICON.size, strokeWidth: RECORDER_PAUSE_ICON.stroke }), { className: 'ui-throughput-recorder-state' })}
                <div class="ui-throughput-recorder-unit">${joinUiHtml(metrics.map((metric) => uiHtml`<span>${metric.getUnit()}</span>`))}</div>
            </div>
            <div class="ui-throughput-recorder-value"></div>
            <div class="ui-throughput-recorder-age"></div>
        </div>
    </div>
    <button class="ui-throughput-recorder-knob" type="button" ${renderLabelAttributes(copy.getResetLabel())}><span class="ui-throughput-recorder-glow"></span><span class="ui-throughput-recorder-cap"></span></button>
</div>`;

const requireTypedPart = <T extends Element>(root: HTMLElement, name: string, guard: (element: Element | null) => element is T): T => {
    const part = dom.resolve(`.ui-throughput-recorder-${name}`, root);
    if (!guard(part)) throw new TypeError(`Throughput recorder requires its ${name} element`);
    return part;
};

const isHtml = (element: Element | null): element is HTMLElement => element instanceof HTMLElement;
const requirePart = (root: HTMLElement, name: string): HTMLElement => requireTypedPart(root, name, isHtml);
const isCanvas = (element: Element | null): element is HTMLCanvasElement => element instanceof HTMLCanvasElement;
const isButton = (element: Element | null): element is HTMLButtonElement => element instanceof HTMLButtonElement;
const isSvg = (element: Element | null): element is SVGElement => element instanceof SVGElement;

const createRecorderParts = (metrics: readonly ThroughputRecorderMetric[], copy: ThroughputRecorderCopy): RecorderParts => {
    const root = createHtmlFragment({ documentRef: getDocument(), html: renderRecorderMarkup(metrics, copy).html }).firstElementChild;
    if (!isHtml(root)) throw new Error('Throughput recorder markup requires a root element');
    const unit = requirePart(root, 'unit');
    return {
        root,
        dial: requirePart(root, 'dial'),
        canvas: requireTypedPart(root, 'ring', isCanvas),
        levels: dom.resolveAll('.ui-throughput-recorder-levels', root).filter(isSvg),
        units: Array.from(unit.children, (child) => narrowHTMLElement(child, 'throughput recorder unit')),
        value: requirePart(root, 'value'),
        age: requirePart(root, 'age'),
        knob: requireTypedPart(root, 'knob', isButton),
        cap: requirePart(root, 'cap'),
        glow: requirePart(root, 'glow')
    };
};

export { createRecorderParts };
