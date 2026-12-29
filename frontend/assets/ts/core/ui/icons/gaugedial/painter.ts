/* SoAI - Shared gauge dial painting [frontend/assets/ts/core/ui/icons/gaugedial/painter.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { syncStyleProperty } from '@core/dom/patching.ts';
import { applyTextContent } from '@core/dom/textContent.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { GAUGE_DIAL_OVER_DOT_COUNT, GAUGE_DIAL_RING_RADIUS, GAUGE_DIAL_SEGMENT_COUNT, GAUGE_DIAL_SEGMENT_PAD_DEG, GAUGE_DIAL_SWEEP_DEG, resolveGaugeDialAngle, resolveGaugeDialPoint } from '@core/ui/icons/gaugedial/markup.ts';
import type { GaugeDial, GaugeDialLitItem, GaugeDialSeam } from '@core/ui/icons/gaugedial/types.ts';

const GAUGE_DIAL_SHEEN = { durationMs: 900, sigma: 12, lighten: 58, maxLighten: 70, jump: 0.2, overflowJump: 0.25, minGapMs: 1500 };
const HEAD_SEGMENTS = 17;
const HEAD_LIGHTEN = 16;
const SEAM_FADE_SEGMENTS = 17;
const SEAM_FADE_MIN = 0.4;
const MIN_FILL = 0.004;
const CHANGE_REACH = Math.max(HEAD_SEGMENTS, SEAM_FADE_SEGMENTS) + 1;
const SEGMENT_DEG = GAUGE_DIAL_SWEEP_DEG / GAUGE_DIAL_SEGMENT_COUNT;
const LABEL_ROOM = 0.76;
const DIGIT_PATTERN = /\d/g;

const clampUnit = (value: number): number => clampNumber(value, 0, 1);

const segmentLight = (index: number, behind: number, sheen: number): number => {
    const head = behind < HEAD_SEGMENTS ? HEAD_LIGHTEN * (1 - behind / HEAD_SEGMENTS) ** 1.6 : 0;
    const pass = sheen >= 0 ? GAUGE_DIAL_SHEEN.lighten * Math.exp(-((index - sheen) ** 2) / (2 * GAUGE_DIAL_SHEEN.sigma ** 2)) : 0;
    return Math.round(Math.min(GAUGE_DIAL_SHEEN.maxLighten, head + pass));
};

const segmentDash = (behind: number): number => Math.round(Math.min(1, (behind * SEGMENT_DEG) / (SEGMENT_DEG + GAUGE_DIAL_SEGMENT_PAD_DEG)) * 1000) / 1000;

const paintItem = (item: GaugeDialLitItem, light: number, dash: number): void => {
    if (light === item.light && dash === item.dash) return;
    const lit = light >= 0;
    const wasLit = item.light >= 0;
    const dashed = lit && dash < 1;
    const wasDashed = wasLit && item.dash < 1;
    if (lit !== wasLit) item.element.classList.toggle('is-lit', lit);
    if (Math.max(0, light) !== Math.max(0, item.light)) syncStyleProperty(item.element, '--ui-gauge-dial-light', light > 0 ? String(light) : '');
    if (dashed !== wasDashed || (dashed && dash !== item.dash)) syncStyleProperty(item.element, '--ui-gauge-dial-dash', dashed ? `${dash} 1` : '');
    item.light = light;
    item.dash = dash;
};

const paintSeam = (item: GaugeDialSeam, behind: number): void => {
    const fade = behind <= 0.1 ? 0 : behind >= SEAM_FADE_SEGMENTS ? 1 : Math.round((SEAM_FADE_MIN + ((1 - SEAM_FADE_MIN) * behind) / SEAM_FADE_SEGMENTS) * 10) / 10;
    if (fade === item.fade) return;
    if (fade > 0 !== item.fade > 0) item.element.classList.toggle('is-lit', fade > 0);
    item.fade = fade;
    syncStyleProperty(item.element, '--ui-gauge-dial-seam-fade', fade > 0 && fade < 1 ? String(fade) : '');
};

const paintGaugeDialRing = (dial: GaugeDial, level: number, sheen: number): void => {
    const fill = clampUnit(level);
    const lead = fill * GAUGE_DIAL_SEGMENT_COUNT;
    if (fill === dial.paintedFill && sheen < 0 && dial.paintedSheen < 0) return;
    const paintedLead = dial.paintedLead;
    const full = paintedLead === null || sheen >= 0 || dial.paintedSheen >= 0;
    const from = paintedLead === null || full ? 0 : Math.max(0, Math.floor(Math.min(lead, paintedLead)) - CHANGE_REACH);
    const to = paintedLead === null || full ? GAUGE_DIAL_SEGMENT_COUNT : Math.min(GAUGE_DIAL_SEGMENT_COUNT, Math.ceil(Math.max(lead, paintedLead)) + 1);
    dial.paintedFill = fill;
    dial.paintedLead = lead;
    for (let index = from; index < to; index += 1) {
        const segment = dial.segments[index];
        if (!segment) continue;
        const behind = lead - index;
        paintItem(segment, behind > 0.01 ? segmentLight(index, behind, sheen) : -1, behind > 0.01 ? segmentDash(behind) : 1);
    }
    for (const tick of dial.ticks) {
        const index = Math.round(tick.position * (GAUGE_DIAL_SEGMENT_COUNT - 1));
        const behind = lead - index;
        paintItem(tick, tick.position <= fill + 0.002 && behind > 0.01 ? segmentLight(index, behind, sheen) : -1, 1);
    }
    for (let index = Math.max(0, from - 1), end = Math.min(dial.seams.length, to); index < end; index += 1) {
        const seam = dial.seams[index];
        if (seam) paintSeam(seam, lead - seam.position * GAUGE_DIAL_SEGMENT_COUNT);
    }
    const hasFill = fill > MIN_FILL;
    if (hasFill !== dial.hasFill) {
        dial.hasFill = hasFill;
        dial.element.classList.toggle('has-fill', hasFill);
    }
    if (!hasFill) return;
    const [headX, headY] = resolveGaugeDialPoint(GAUGE_DIAL_RING_RADIUS, resolveGaugeDialAngle(fill));
    for (const head of dial.heads) head.setAttribute('transform', `translate(${headX} ${headY})`);
};

const paintGaugeDialOverDots = (dial: GaugeDial, over: number): void => {
    dial.overDots.forEach((item, index) => {
        const fade = Math.round(clampUnit(over * GAUGE_DIAL_OVER_DOT_COUNT - index) * 10) / 10;
        if (fade === item.fade) return;
        item.fade = fade;
        syncStyleProperty(item.element, '--ui-gauge-dial-over-dot-fade', fade > 0 ? String(fade) : '');
    });
};

const fitLabel = (dial: GaugeDial): void => {
    const width = dial.label.offsetWidth;
    if (!width) return;
    dial.labelFitted = true;
    const fit = Math.min(1, (dial.glass.clientWidth * LABEL_ROOM) / width);
    syncStyleProperty(dial.label, '--ui-gauge-dial-label-fit', fit < 1 ? fit.toFixed(3) : '');
};

const showGaugeDialValue = (dial: GaugeDial, value: number | null): void => {
    const rounded = value === null ? null : Math.round(value * dial.precision) / dial.precision;
    if (rounded === dial.rounded && dial.text !== null) return;
    dial.rounded = rounded;
    const text = dial.format(rounded);
    if (text === dial.text) return;
    dial.text = text;
    applyTextContent(dial.value, text);
    if (!dial.labelFitted) fitLabel(dial);
    const shape = text.replace(DIGIT_PATTERN, '0');
    if (shape === dial.fittedShape) return;
    syncStyleProperty(dial.value, '--ui-gauge-dial-value-fit', '');
    const width = dial.value.offsetWidth;
    if (!width) return;
    dial.fittedShape = shape;
    const fit = Math.min(1, dial.readout.clientWidth / width);
    syncStyleProperty(dial.value, '--ui-gauge-dial-value-fit', fit < 1 ? fit.toFixed(3) : '');
};

const refitGaugeDialReadout = (dial: GaugeDial): void => {
    dial.labelFitted = false;
    dial.fittedShape = null;
    syncStyleProperty(dial.label, '--ui-gauge-dial-label-fit', '');
    const text = dial.text;
    dial.text = null;
    if (text !== null) showGaugeDialValue(dial, dial.state.value === null ? null : dial.state.shown);
};

export { GAUGE_DIAL_SHEEN, clampUnit, paintGaugeDialOverDots, paintGaugeDialRing, refitGaugeDialReadout, showGaugeDialValue };
