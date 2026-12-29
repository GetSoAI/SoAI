/* SoAI - Continuous progress color selection [frontend/assets/ts/core/ui/progressColors.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { clampPercent } from '@core/primitives/clampNumber.ts';

type ProgressColorDirection = 'completion' | 'usage';
type GradientColorSpace = 'srgb' | 'oklch';

interface GradientColorStop {
    position: number;
    token: string;
}

const PROGRESS_COLOR_STOPS: readonly GradientColorStop[] = [
    { position: 0, token: '--status-red' },
    { position: 1, token: '--status-orange' },
    { position: 2, token: '--status-yellow' },
    { position: 3, token: '--status-green' }
];

const resolveGradientColor = (stops: readonly GradientColorStop[], position: number, space: GradientColorSpace): string => {
    let index = 0;
    while (index < stops.length - 2 && position >= (stops[index + 1]?.position ?? Number.POSITIVE_INFINITY)) index += 1;
    const start = stops[index];
    const end = stops[index + 1];
    if (!start || !end) throw new Error('Gradient colors require at least two stops');
    const offset = Math.min(Math.max(position, start.position), end.position) - start.position;
    const weight = Number(((offset / (end.position - start.position)) * 100).toFixed(6));
    if (weight === 0 || start.token === end.token) return `var(${start.token})`;
    if (weight === 100) return `var(${end.token})`;
    const remaining = Number((100 - weight).toFixed(6));
    return `color-mix(in ${space}, var(${start.token}) ${remaining}%, var(${end.token}) ${weight}%)`;
};

const resolveProgressColor = (percent: number, direction: ProgressColorDirection = 'completion'): string => {
    const normalized = Math.round(clampPercent(percent) * 10) / 10;
    return resolveGradientColor(PROGRESS_COLOR_STOPS, ((direction === 'usage' ? 100 - normalized : normalized) * 3) / 100, 'srgb');
};

export { resolveGradientColor, resolveProgressColor };
export type { GradientColorSpace, GradientColorStop, ProgressColorDirection };
