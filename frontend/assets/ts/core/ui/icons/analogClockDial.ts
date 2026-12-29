/* SoAI - Shared analog clock dial [frontend/assets/ts/core/ui/icons/analogClockDial.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { TrustedHtml } from '@core/security/public.ts';
import { joinUiHtml, uiHtml } from '@core/security/uiHtml.ts';

interface AnalogClockTime {
    hours: number;
    minutes: number;
    seconds: number;
}

const clockHandAngles = ({ hours, minutes, seconds }: AnalogClockTime): AnalogClockTime => ({
    hours: ((hours % 12) + minutes / 60 + seconds / 3600) * 30,
    minutes: (minutes + seconds / 60) * 6,
    seconds: seconds * 6
});

const CLOCK_TICK_BESIDE_LABEL = new Set([1, 14]);

const ticks = joinUiHtml(
    Array.from(new Array(60).keys(), (tickIndex) => {
        if (tickIndex % 15 === 0) return uiHtml``;
        return tickIndex % 5 === 0 ? uiHtml`<path class="ui-analog-clock-tick-major" d="M118.5 28.5 Q118.5 28 119 28 L121 28 Q121.5 28 121.5 28.5 L120.55 35.9 Q120 38.1 119.45 35.9 Z" transform="rotate(${tickIndex * 6} 120 120)" />` : uiHtml`<line class="ui-analog-clock-tick" x1="120" y1="28" x2="120" y2="${CLOCK_TICK_BESIDE_LABEL.has(tickIndex % 15) ? 29.2 : 31}" transform="rotate(${tickIndex * 6} 120 120)" />`;
    })
);

const renderAnalogClockDial = (time: AnalogClockTime = { hours: 0, minutes: 0, seconds: 0 }): TrustedHtml => {
    const angles = clockHandAngles(time);
    return uiHtml`<div class="ui-analog-clock-inset" aria-hidden="true"></div>
        <svg class="ui-analog-clock-dial ui-analog-clock-indices" viewBox="0 0 240 240" aria-hidden="true" focusable="false">${ticks}</svg>
        <svg class="ui-analog-clock-dial" viewBox="0 0 240 240" aria-hidden="true" focusable="false">
            <g class="ui-analog-clock-labels">
                <text x="120" y="39.5">12</text><text x="203" y="120">3</text>
                <text x="120" y="203">6</text><text x="37" y="120">9</text>
            </g>
            <text class="ui-analog-clock-brand" x="120" y="79">SoAI</text>
            <g class="ui-analog-clock-hands">
                <g class="ui-analog-clock-hand-hour" transform="rotate(${angles.hours} 120 120)">
                    <path d="M117.4 128 L116.9 70 Q120 66.5 123.1 70 L122.6 128 Z" />
                    <path class="ui-analog-clock-hand-ridge" d="M117.4 127 L116.9 70 Q118 68 120 68" />
                </g>
                <g class="ui-analog-clock-hand-minute" transform="rotate(${angles.minutes} 120 120)">
                    <path d="M118.5 131 L118.2 45 Q120 42.8 121.8 45 L121.5 131 Z" />
                    <path class="ui-analog-clock-hand-ridge" d="M118.5 130 L118.2 45 Q119 44 120 44" />
                </g>
                <g class="ui-analog-clock-hand-second" transform="rotate(${angles.seconds} 120 120)">
                    <line x1="120" y1="142" x2="120" y2="38" />
                    <circle class="ui-analog-clock-signal" cx="120" cy="48" r="2.8" />
                    <circle class="ui-analog-clock-signal-highlight" cx="119.3" cy="47.3" r="1.1" />
                </g>
                <circle class="ui-analog-clock-cap" cx="120" cy="120" r="3.8" />
                <circle class="ui-analog-clock-pin" cx="120" cy="120" r="1.15" />
            </g>
        </svg>`;
};

export { clockHandAngles, renderAnalogClockDial };
