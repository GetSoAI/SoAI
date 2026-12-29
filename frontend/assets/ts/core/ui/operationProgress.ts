/* SoAI - Shared UI operation progress [frontend/assets/ts/core/ui/operationProgress.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { clampPercent } from '@core/primitives/clampNumber.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { PROGRESS_WIDTH_ATTRIBUTE } from '@core/ui/progressWidths.ts';

type OperationProgressState = 'idle' | 'pending' | 'running' | 'success' | 'error';

interface OperationProgressOptions {
    label: string;
    state: OperationProgressState;
    percent?: number;
    detail?: string;
    statusText?: string;
}

const renderOperationProgress = ({ label, state, percent, detail, statusText }: OperationProgressOptions): TrustedHtml => {
    const determinate = typeof percent === 'number';
    const percentageMarkup = determinate ? uiHtml`<div class="ui-operation-progress__percentage">${`${Math.round(clampPercent(percent))}%`}</div>` : uiHtml``;
    const barMarkup = determinate ? renderDeterminateProgress(label, clampPercent(percent)) : uiHtml``;
    const badgeMarkup = statusText ? uiHtml`<span class="ui-operation-progress__badge">${statusText}</span>` : uiHtml``;
    const infoMarkup = detail || statusText ? uiHtml`<div class="ui-operation-progress__info"><div dir="auto" class="ui-operation-progress__details">${detail ?? ''}</div>${badgeMarkup}</div>` : uiHtml``;

    return uiHtml`<div class="ui-operation-progress settings-operation-progress" data-state="${state}" data-presence data-presence-atomic><div class="ui-operation-progress__header"><span class="ui-operation-progress__message">${label}</span>${percentageMarkup}</div>${barMarkup}${infoMarkup}</div>`;
};

const renderDeterminateProgress = (label: string, percent: number): TrustedHtml => uiHtml`<div class="ui-operation-progress__bar progress-bar progress-bar--continuous" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(percent)}" aria-label="${label}"><div class="ui-operation-progress__fill progress-fill"${uiAttributes({ [PROGRESS_WIDTH_ATTRIBUTE]: percent })}></div></div>`;

export { renderOperationProgress };
export type { OperationProgressOptions, OperationProgressState };
