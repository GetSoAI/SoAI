/* SoAI - Shared gauge dial [frontend/assets/ts/core/ui/icons/gaugedial/dial.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { narrowHTMLElement } from '@core/dom/narrowElement.ts';
import { syncStyleProperty } from '@core/dom/patching.ts';
import { applyTextContent } from '@core/dom/textContent.ts';
import { getDocument } from '@core/environment/public.ts';
import { GAUGE_DIAL_SEGMENT_COUNT, GAUGE_DIAL_TICK_COUNT, cloneGaugeDialElement } from '@core/ui/icons/gaugedial/markup.ts';
import { GAUGE_DIAL_END } from '@core/ui/icons/gaugedial/motion.ts';
import { GAUGE_DIAL_SHEEN, clampUnit, paintGaugeDialOverDots } from '@core/ui/icons/gaugedial/painter.ts';
import { observeGaugeDialSize, registerGaugeDial, wakeGaugeDial } from '@core/ui/icons/gaugedial/runtime.ts';
import type { GaugeDial, GaugeDialOptions, GaugeDialReading } from '@core/ui/icons/gaugedial/types.ts';

const OVERFLOW_TINT_MIN = 12;
const OVERFLOW_TINT_MAX = 35;
let lensSequence = 0;

const requirePart = (root: HTMLElement, selector: string): Element => {
    const part = dom.resolve(selector, root);
    if (!part) throw new Error(`Gauge dial requires ${selector}`);
    return part;
};

const requireSvgPart = (root: HTMLElement, selector: string): SVGElement => {
    const part = requirePart(root, selector);
    if (!(part instanceof SVGElement)) throw new TypeError(`${selector} must be an SVGElement`);
    return part;
};

const resolveSvgParts = (root: HTMLElement, selector: string): SVGElement[] => dom.resolveAll(selector, root).filter((part): part is SVGElement => part instanceof SVGElement);

const createGaugeDial = ({ label, format, endAt = 100, decimals = 0 }: GaugeDialOptions): GaugeDial => {
    const element = cloneGaugeDialElement(getDocument());
    lensSequence += 1;
    const lensId = `ui-gauge-dial-lens-${lensSequence}`;
    const lens = requireSvgPart(element, 'radialGradient');
    lens.id = lensId;
    requireSvgPart(element, '.ui-gauge-dial-head-lens').setAttribute('fill', `url(#${lensId})`);
    const labelElement = narrowHTMLElement(requirePart(element, '.ui-gauge-dial-label'), 'gauge dial label');
    applyTextContent(labelElement, label);
    const dial: GaugeDial = {
        element,
        format,
        endAt,
        precision: 10 ** decimals,
        rotor: narrowHTMLElement(requirePart(element, '.ui-gauge-dial-rotor'), 'gauge dial rotor'),
        readout: narrowHTMLElement(requirePart(element, '.ui-gauge-dial-readout'), 'gauge dial readout'),
        glass: narrowHTMLElement(requirePart(element, '.ui-gauge-dial-glass'), 'gauge dial glass'),
        value: narrowHTMLElement(requirePart(element, '.ui-gauge-dial-value'), 'gauge dial value'),
        label: labelElement,
        heads: [requireSvgPart(element, '.ui-gauge-dial-head'), requireSvgPart(element, '.ui-gauge-dial-head-lens')],
        segments: resolveSvgParts(element, '.ui-gauge-dial-segment').map((part) => ({ element: part, light: -1, dash: 1 })),
        ticks: resolveSvgParts(element, '.ui-gauge-dial-tick').map((part, index) => ({ element: part, light: -1, dash: 1, position: index / GAUGE_DIAL_TICK_COUNT })),
        seams: resolveSvgParts(element, '.ui-gauge-dial-seam').map((part, index) => ({ element: part, fade: 0, position: (index + 1) / GAUGE_DIAL_SEGMENT_COUNT })),
        overDots: resolveSvgParts(element, '.ui-gauge-dial-over-dot').map((part) => ({ element: part, fade: 0 })),
        state: { goal: 0, level: 0, velocity: 0, fill: 0, fillVelocity: 0, value: 0, shown: 0 },
        knob: { offset: 0, velocity: 0, target: 0, held: false },
        labelFitted: false,
        text: null,
        rounded: null,
        fittedShape: null,
        fittedSize: 0,
        observed: false,
        endGrip: null,
        paintedLevel: null,
        paintedFill: null,
        paintedLead: null,
        paintedKnob: null,
        paintedSheen: -1,
        hasFill: false,
        atEnd: false,
        endHeld: false,
        sheenQueued: false,
        sheenStart: Number.NEGATIVE_INFINITY,
        lastReach: null,
        lastOverflow: 0
    };
    registerGaugeDial(dial);
    return dial;
};

const updateGaugeDial = (dial: GaugeDial, reading: GaugeDialReading): void => {
    const value = reading.value !== null && Number.isFinite(reading.value) ? reading.value : null;
    const overflow = reading.overflow === undefined || reading.overflow === null || Number.isNaN(reading.overflow) ? null : reading.overflow;
    const motion = dial.state;
    const raw = Number.isNaN(reading.percent) ? 0 : clampUnit(reading.percent / dial.endAt);
    dial.endHeld = raw >= 1 || (dial.endHeld && raw >= GAUGE_DIAL_END.release);
    const reach = dial.endHeld ? 1 : raw;
    const over = dial.endHeld ? Math.min(1, overflow ?? 0) : 0;
    const goal = reach + GAUGE_DIAL_END.overTravel * over;
    if (dial.lastReach !== null && (reach - dial.lastReach >= GAUGE_DIAL_SHEEN.jump || (dial.endHeld && over - dial.lastOverflow >= GAUGE_DIAL_SHEEN.overflowJump))) dial.sheenQueued = true;
    dial.lastReach = reach;
    dial.lastOverflow = over;
    if (value !== null && motion.value === null) motion.shown = value;
    const moved = dial.text === null || goal !== motion.goal || value !== motion.value || dial.sheenQueued;
    motion.goal = goal;
    motion.value = value;
    const overflowing = dial.endHeld && overflow !== null;
    syncStyleProperty(dial.element, '--soai-progress-color', reading.color);
    syncStyleProperty(dial.element, '--ui-gauge-dial-overflow', overflowing ? `${(OVERFLOW_TINT_MIN + (OVERFLOW_TINT_MAX - OVERFLOW_TINT_MIN) * over).toFixed(1)}%` : '');
    dial.element.classList.toggle('has-overflow', overflow !== null);
    dial.element.classList.toggle('is-over', overflowing);
    paintGaugeDialOverDots(dial, overflowing ? over : 0);
    dial.element.classList.toggle('is-idle', value === 0);
    dial.element.classList.toggle('is-unavailable', value === null);
    if (!dial.observed && dial.element.isConnected) observeGaugeDialSize(dial);
    if (moved) wakeGaugeDial(dial);
};

export { createGaugeDial, updateGaugeDial };
