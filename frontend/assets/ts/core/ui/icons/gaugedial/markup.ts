/* SoAI - Shared gauge dial markup [frontend/assets/ts/core/ui/icons/gaugedial/markup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createHtmlFragment } from '@core/dom/html.ts';
import { narrowHTMLElement } from '@core/dom/narrowElement.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { repeatUiHtml, uiHtml } from '@core/security/uiHtml.ts';

const GAUGE_DIAL_SWEEP_DEG = 270;
const GAUGE_DIAL_RING_RADIUS = 88;
const GAUGE_DIAL_SEGMENT_COUNT = 120;
const GAUGE_DIAL_TICK_COUNT = 10;
const GAUGE_DIAL_SEGMENT_PAD_DEG = 0.4;
const GAUGE_DIAL_OVER_DOT_COUNT = 4;
const SWEEP_START_DEG = 135;
const OVER_DOT_STOP_OFFSET_DEG = 8.5;
const OVER_DOT_END_DEG = 90;

const prototypes = new WeakMap<Document, HTMLElement>();

const resolveGaugeDialAngle = (position: number): number => SWEEP_START_DEG + GAUGE_DIAL_SWEEP_DEG * position;

const resolveGaugeDialPoint = (radius: number, degrees: number): readonly [string, string] => {
    const radians = (degrees * Math.PI) / 180;
    return [(100 + radius * Math.cos(radians)).toFixed(2), (100 + radius * Math.sin(radians)).toFixed(2)];
};

const arcPath = (radius: number, from: number, to: number, padDeg: number): string => {
    const startDeg = resolveGaugeDialAngle(from);
    const endDeg = resolveGaugeDialAngle(to) + padDeg;
    const [startX, startY] = resolveGaugeDialPoint(radius, startDeg);
    const [endX, endY] = resolveGaugeDialPoint(radius, endDeg);
    return `M${startX} ${startY}A${radius} ${radius} 0 ${endDeg - startDeg > 180 ? 1 : 0} 1 ${endX} ${endY}`;
};

const fullArcPath = (radius: number): string => arcPath(radius, 0, 1, 0);

const radialLine = (className: string, position: number, innerRadius: number, outerRadius: number): TrustedHtml => {
    const [x1, y1] = resolveGaugeDialPoint(innerRadius, resolveGaugeDialAngle(position));
    const [x2, y2] = resolveGaugeDialPoint(outerRadius, resolveGaugeDialAngle(position));
    return uiHtml`<line class="${className}" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" />`;
};

const renderRingMarkup = (): TrustedHtml => {
    const stopDeg = resolveGaugeDialAngle(1) + OVER_DOT_STOP_OFFSET_DEG;
    const [stopX, stopY] = resolveGaugeDialPoint(GAUGE_DIAL_RING_RADIUS, stopDeg);
    const overDot = (index: number): TrustedHtml => {
        const [dotX, dotY] = resolveGaugeDialPoint(GAUGE_DIAL_RING_RADIUS, stopDeg + ((OVER_DOT_END_DEG + 360 - stopDeg) * (index + 1)) / GAUGE_DIAL_OVER_DOT_COUNT);
        return uiHtml`<circle class="ui-gauge-dial-over-dot" cx="${dotX}" cy="${dotY}" r="1.9" />`;
    };
    return uiHtml`<svg class="ui-gauge-dial-ring" viewBox="0 0 200 200" aria-hidden="true" focusable="false">
        <defs>
            <radialGradient cx="0.36" cy="0.3" r="0.75">
                <stop class="ui-gauge-dial-lens-light" stop-opacity="0.2" />
                <stop class="ui-gauge-dial-lens-light" offset="0.45" stop-opacity="0" />
                <stop class="ui-gauge-dial-lens-shade" offset="0.78" stop-opacity="0" />
                <stop class="ui-gauge-dial-lens-shade" offset="1" stop-opacity="0.16" />
            </radialGradient>
        </defs>
        <path class="ui-gauge-dial-groove" d="${fullArcPath(GAUGE_DIAL_RING_RADIUS)}" />
        <path class="ui-gauge-dial-rim-inner" d="${fullArcPath(83.2)}" />
        <path class="ui-gauge-dial-rim-outer" d="${fullArcPath(93.1)}" />
        ${repeatUiHtml(GAUGE_DIAL_TICK_COUNT + 1, (index) => radialLine(index % 5 ? 'ui-gauge-dial-tick' : 'ui-gauge-dial-tick ui-gauge-dial-tick-major', index / GAUGE_DIAL_TICK_COUNT, 77.5, 80.5))}
        ${repeatUiHtml(GAUGE_DIAL_SEGMENT_COUNT, (index) => uiHtml`<path class="ui-gauge-dial-segment" pathLength="1" d="${arcPath(GAUGE_DIAL_RING_RADIUS, index / GAUGE_DIAL_SEGMENT_COUNT, (index + 1) / GAUGE_DIAL_SEGMENT_COUNT, GAUGE_DIAL_SEGMENT_PAD_DEG)}" />`)}
        <circle class="ui-gauge-dial-head" r="3.45" />
        ${repeatUiHtml(GAUGE_DIAL_SEGMENT_COUNT - 1, (index) => radialLine('ui-gauge-dial-seam', (index + 1) / GAUGE_DIAL_SEGMENT_COUNT, 84.7, 91.3))}
        <path class="ui-gauge-dial-tube-light" d="${fullArcPath(86)}" />
        <path class="ui-gauge-dial-tube-shade" d="${fullArcPath(90.6)}" />
        <circle class="ui-gauge-dial-head-lens" r="3.45" />
        <circle class="ui-gauge-dial-stop" cx="${stopX}" cy="${stopY}" r="1.9" />
        ${repeatUiHtml(GAUGE_DIAL_OVER_DOT_COUNT, overDot)}
    </svg>`;
};

const renderGaugeDialMarkup = (): TrustedHtml => uiHtml`<div class="ui-gauge-dial">
    <div class="ui-gauge-dial-case"></div>
    <div class="ui-gauge-dial-body">
        <div class="ui-gauge-dial-well"></div>
        ${renderRingMarkup()}
        <div class="ui-gauge-dial-knurl"></div>
        <div class="ui-gauge-dial-cap">
            <div class="ui-gauge-dial-rotor"><div class="ui-gauge-dial-pin"><div class="ui-gauge-dial-stud"></div></div></div>
            <div class="ui-gauge-dial-display">
                <div class="ui-gauge-dial-glass">
                    <div class="ui-gauge-dial-readout"><span class="ui-gauge-dial-label"></span><span class="ui-gauge-dial-value"></span></div>
                </div>
            </div>
        </div>
    </div>
</div>`;

const resolvePrototype = (documentRef: Document): HTMLElement => {
    const cached = prototypes.get(documentRef);
    if (cached) return cached;
    const root = createHtmlFragment({ documentRef, html: renderGaugeDialMarkup().html }).firstElementChild;
    if (!root) throw new Error('Gauge dial markup requires a root element');
    const prototype = narrowHTMLElement(root, 'gauge dial prototype');
    prototypes.set(documentRef, prototype);
    return prototype;
};

const cloneGaugeDialElement = (documentRef: Document): HTMLElement => {
    const clone = resolvePrototype(documentRef).cloneNode(true);
    if (!(clone instanceof HTMLElement)) throw new Error('Gauge dial prototype must clone to an HTMLElement');
    return clone;
};

export { GAUGE_DIAL_OVER_DOT_COUNT, GAUGE_DIAL_RING_RADIUS, GAUGE_DIAL_SEGMENT_COUNT, GAUGE_DIAL_SEGMENT_PAD_DEG, GAUGE_DIAL_SWEEP_DEG, GAUGE_DIAL_TICK_COUNT, cloneGaugeDialElement, resolveGaugeDialAngle, resolveGaugeDialPoint };
