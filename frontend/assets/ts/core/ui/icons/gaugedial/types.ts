/* SoAI - Shared gauge dial types [frontend/assets/ts/core/ui/icons/gaugedial/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

interface GaugeDialOptions {
    label: string;
    format: (value: number | null) => string;
    endAt?: number;
    decimals?: number;
}

interface GaugeDialReading {
    percent: number;
    value: number | null;
    color: string;
    overflow?: number | null;
}

interface GaugeDialLitItem {
    element: SVGElement;
    light: number;
    dash: number;
}

interface GaugeDialTick extends GaugeDialLitItem {
    position: number;
}

interface GaugeDialFadeItem {
    element: SVGElement;
    fade: number;
}

interface GaugeDialSeam extends GaugeDialFadeItem {
    position: number;
}

interface GaugeDialMotion {
    goal: number;
    level: number;
    velocity: number;
    fill: number;
    fillVelocity: number;
    value: number | null;
    shown: number;
}

interface GaugeDialKnob {
    offset: number;
    velocity: number;
    target: number;
    held: boolean;
}

interface GaugeDial {
    readonly element: HTMLElement;
    readonly format: (value: number | null) => string;
    readonly endAt: number;
    readonly precision: number;
    readonly rotor: HTMLElement;
    readonly readout: HTMLElement;
    readonly glass: HTMLElement;
    readonly value: HTMLElement;
    readonly label: HTMLElement;
    readonly heads: readonly SVGElement[];
    readonly segments: readonly GaugeDialLitItem[];
    readonly ticks: readonly GaugeDialTick[];
    readonly seams: readonly GaugeDialSeam[];
    readonly overDots: readonly GaugeDialFadeItem[];
    readonly state: GaugeDialMotion;
    readonly knob: GaugeDialKnob;
    labelFitted: boolean;
    text: string | null;
    rounded: number | null;
    fittedShape: string | null;
    fittedSize: number;
    observed: boolean;
    endGrip: (() => void) | null;
    paintedLevel: number | null;
    paintedFill: number | null;
    paintedLead: number | null;
    paintedKnob: number | null;
    paintedSheen: number;
    hasFill: boolean;
    atEnd: boolean;
    endHeld: boolean;
    sheenQueued: boolean;
    sheenStart: number;
    lastReach: number | null;
    lastOverflow: number;
}

export type { GaugeDial, GaugeDialFadeItem, GaugeDialKnob, GaugeDialLitItem, GaugeDialMotion, GaugeDialOptions, GaugeDialReading, GaugeDialSeam, GaugeDialTick };
