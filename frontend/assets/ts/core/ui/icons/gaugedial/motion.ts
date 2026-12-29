/* SoAI - Shared gauge dial motion [frontend/assets/ts/core/ui/icons/gaugedial/motion.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { syncStyleProperty } from '@core/dom/patching.ts';
import { GAUGE_DIAL_SEGMENT_COUNT, GAUGE_DIAL_SWEEP_DEG } from '@core/ui/icons/gaugedial/markup.ts';
import { GAUGE_DIAL_SHEEN, clampUnit, paintGaugeDialRing, showGaugeDialValue } from '@core/ui/icons/gaugedial/painter.ts';
import type { GaugeDial, GaugeDialKnob, GaugeDialMotion } from '@core/ui/icons/gaugedial/types.ts';

interface SpringTuning {
    stiffness: number;
    dampingRatio: number;
}

const NEEDLE_SPRING: SpringTuning = { stiffness: 70, dampingRatio: 0.62 };
const RING_FLOW: SpringTuning = { stiffness: 42, dampingRatio: 1 };
const GAUGE_DIAL_END = { release: 0.97, arrive: 0.97, overTravel: 45 / GAUGE_DIAL_SWEEP_DEG };
const GAUGE_DIAL_KNOB = { min: -45 / GAUGE_DIAL_SWEEP_DEG, max: 1 + 45 / GAUGE_DIAL_SWEEP_DEG, moveDeg: 3 };
const KNOB_FOLLOW: SpringTuning = { stiffness: 320, dampingRatio: 1 };
const KNOB_RELEASE: SpringTuning = { stiffness: 95, dampingRatio: 0.38 };
const GLIDE_RATE = 5.5;
const MAX_FRAME_SECONDS = 0.05;
const PHYSICS_STEP_SECONDS = 1 / 120;
const REST_EPSILON = 1e-3;

const settle = (spring: SpringTuning, displacement: number, velocity: number, seconds: number): number => velocity + (-spring.stiffness * displacement - 2 * spring.dampingRatio * Math.sqrt(spring.stiffness) * velocity) * seconds;

const stepKnob = (knob: GaugeDialKnob, level: number, seconds: number): boolean => {
    const goal = knob.held ? knob.target - level : 0;
    knob.velocity = settle(knob.held ? KNOB_FOLLOW : KNOB_RELEASE, knob.offset - goal, knob.velocity, seconds);
    knob.offset += knob.velocity * seconds;
    if (Math.abs(knob.velocity) < REST_EPSILON && Math.abs(goal - knob.offset) < REST_EPSILON) {
        knob.offset = goal;
        knob.velocity = 0;
    }
    return knob.velocity === 0 && knob.offset === goal;
};

const stepNeedle = (motion: GaugeDialMotion, seconds: number): boolean => {
    motion.velocity = settle(NEEDLE_SPRING, motion.level - motion.goal, motion.velocity, seconds);
    motion.level += motion.velocity * seconds;
    if (motion.level < 0) {
        motion.level = 0;
        motion.velocity = 0;
    }
    if (Math.abs(motion.velocity) < REST_EPSILON && Math.abs(motion.goal - motion.level) < REST_EPSILON) {
        motion.level = motion.goal;
        motion.velocity = 0;
    }
    return motion.velocity === 0 && motion.level === motion.goal;
};

const stepFlow = (motion: GaugeDialMotion, seconds: number): boolean => {
    const goal = clampUnit(motion.goal);
    motion.fillVelocity = settle(RING_FLOW, motion.fill - goal, motion.fillVelocity, seconds);
    motion.fill = clampUnit(motion.fill + motion.fillVelocity * seconds);
    if (Math.abs(motion.fillVelocity) < REST_EPSILON && Math.abs(goal - motion.fill) < REST_EPSILON) {
        motion.fill = goal;
        motion.fillVelocity = 0;
    }
    return motion.fillVelocity === 0 && motion.fill === goal;
};

const glide = (shown: number, target: number, seconds: number): number => {
    const next = shown + (target - shown) * (1 - Math.exp(-seconds * GLIDE_RATE));
    return Math.abs(target - next) < 0.5 ? target : next;
};

const sheenAt = (elapsedMs: number): number => {
    const progress = elapsedMs / GAUGE_DIAL_SHEEN.durationMs;
    if (progress < 0 || progress >= 1) return -1;
    const eased = progress < 0.5 ? 2 * progress * progress : 1 - (2 - 2 * progress) ** 2 / 2;
    return -18 + eased * (GAUGE_DIAL_SEGMENT_COUNT + 36);
};

const resolveFrameSeconds = (timestamp: number, previousTimestamp: number): number => Math.min(MAX_FRAME_SECONDS, Math.max(0, (timestamp - previousTimestamp) / 1000));

const stepGaugeDial = (dial: GaugeDial, seconds: number, timestamp: number, still: boolean): boolean => {
    const motion = dial.state;
    const knob = dial.knob;
    let needleAtRest = true;
    let flowAtRest = true;
    let knobAtRest = true;
    if (still) {
        motion.level = motion.goal;
        motion.velocity = 0;
        motion.fill = clampUnit(motion.goal);
        motion.fillVelocity = 0;
        knob.offset = knob.held ? knob.target - motion.level : 0;
        knob.velocity = 0;
    } else {
        const steps = Math.max(1, Math.ceil(seconds / PHYSICS_STEP_SECONDS));
        const stepSeconds = seconds / steps;
        for (let index = 0; index < steps; index += 1) {
            needleAtRest = stepNeedle(motion, stepSeconds);
            flowAtRest = stepFlow(motion, stepSeconds);
            knobAtRest = stepKnob(knob, motion.level, stepSeconds);
        }
    }
    const knobLevel = knob.held ? Math.min(GAUGE_DIAL_KNOB.max, Math.max(GAUGE_DIAL_KNOB.min, motion.level + knob.offset)) : motion.level + knob.offset;
    if (knobLevel !== dial.paintedKnob) {
        dial.paintedKnob = knobLevel;
        syncStyleProperty(dial.rotor, '--ui-gauge-dial-angle', `${(GAUGE_DIAL_SWEEP_DEG * knobLevel - GAUGE_DIAL_SWEEP_DEG / 2).toFixed(2)}deg`);
    }
    if (motion.value !== null) motion.shown = still ? motion.value : glide(motion.shown, motion.value, seconds);
    showGaugeDialValue(dial, motion.value === null ? null : motion.shown);
    const atEnd = dial.endHeld && motion.fill >= GAUGE_DIAL_END.arrive;
    if (atEnd !== dial.atEnd) {
        dial.atEnd = atEnd;
        dial.element.classList.toggle('is-end', atEnd);
        if (atEnd) dial.sheenQueued = true;
    }
    if (dial.sheenQueued) {
        dial.sheenQueued = false;
        if (!still && timestamp - dial.sheenStart >= GAUGE_DIAL_SHEEN.minGapMs) dial.sheenStart = timestamp;
    }
    const sheen = still ? -1 : sheenAt(timestamp - dial.sheenStart);
    if (motion.fill !== dial.paintedLevel || sheen >= 0 || dial.paintedSheen >= 0) {
        paintGaugeDialRing(dial, motion.fill, sheen);
        dial.paintedLevel = motion.fill;
        dial.paintedSheen = sheen;
    }
    return sheen >= 0 || !needleAtRest || !flowAtRest || !knobAtRest || (motion.value !== null && motion.shown !== motion.value);
};

export { GAUGE_DIAL_END, GAUGE_DIAL_KNOB, resolveFrameSeconds, stepGaugeDial };
