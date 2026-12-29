/* SoAI - Shared throughput recorder types [frontend/assets/ts/core/ui/icons/throughputrecorder/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

type RecorderSpan = readonly [number, number];
type RecorderReading = number | null;
type RecorderMode = 'auto' | 'morph' | 'sweep';

interface RecorderMotion {
    from: number;
    to: number;
    value: number;
    start: number;
    duration: number;
}

interface ThroughputRecorderHistory {
    readonly series: Map<string, RecorderReading[]>;
    step: number | null;
    clearedBefore: number;
    dropped: number;
}

interface RecorderScene {
    history: ThroughputRecorderHistory;
    values: readonly RecorderReading[];
    trend: RecorderReading[];
    readonly position: RecorderMotion;
    readonly scale: RecorderMotion;
    readonly ghost: RecorderMotion;
    sweeping: boolean;
    drawnScale: number;
    readonly ghostLengths: Float32Array;
    readonly ghostTrend: Float32Array;
}

interface RecorderBar {
    index: number;
    value: RecorderReading;
    slot: number;
    length: number;
    factor: number;
}

interface RecorderTrendPoint {
    offset: number;
    ratio: number;
}

interface RecorderPaint {
    focus: number;
    peak: number;
    dim: number;
}

interface RecorderParts {
    readonly root: HTMLElement;
    readonly dial: HTMLElement;
    readonly canvas: HTMLCanvasElement;
    readonly levels: readonly SVGElement[];
    readonly units: readonly HTMLElement[];
    readonly value: HTMLElement;
    readonly age: HTMLElement;
    readonly knob: HTMLButtonElement;
    readonly cap: HTMLElement;
    readonly glow: HTMLElement;
}

interface ThroughputRecorderMetric {
    readonly key: string;
    readonly decimals: number;
    readonly floor: number;
    readonly getUnit: () => string;
}

interface ThroughputRecorderCopy {
    readonly getInspectLabel: () => string;
    readonly getResetLabel: () => string;
    readonly getNowLabel: () => string;
    readonly getMissingLabel: () => string;
    readonly getNoDataLabel: () => string;
    readonly formatAge: (seconds: number) => string;
    readonly formatEdge: (seconds: number) => string;
}

interface ThroughputRecorderOptions {
    readonly history: ThroughputRecorderHistory;
    readonly metrics: readonly ThroughputRecorderMetric[];
    readonly metric: string;
    readonly copy: ThroughputRecorderCopy;
}

interface ThroughputRecorder {
    readonly element: HTMLElement;
    advance(): void;
    setMetric(key: string): void;
    reset(): void;
    destroy(): void;
}

export type { RecorderBar, RecorderMode, RecorderMotion, RecorderPaint, RecorderParts, RecorderReading, RecorderScene, RecorderSpan, RecorderTrendPoint, ThroughputRecorder, ThroughputRecorderCopy, ThroughputRecorderHistory, ThroughputRecorderMetric, ThroughputRecorderOptions };
