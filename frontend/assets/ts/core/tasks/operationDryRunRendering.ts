/* SoAI - Shared tasks operation dry run rendering [frontend/assets/ts/core/tasks/operationDryRunRendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { type OperationDryRunPayload } from '@core/tasks/operationPayloads.ts';

interface OperationDryRunDisplayLabels {
    unavailableLabel: string;
    noWarningsLabel: string;
}

interface OperationDryRunDisplayText {
    plan: string;
    effects: string;
    warnings: string;
}

interface OperationDryRunTextElements {
    plan: HTMLElement;
    effects: HTMLElement;
    warnings: HTMLElement;
}

const formatOperationDryRunDisplayText = (payload: OperationDryRunPayload, labels: OperationDryRunDisplayLabels): OperationDryRunDisplayText => ({
    plan: payload.plannedCommands.join('\n') || labels.unavailableLabel,
    effects: payload.predictedEffects.join('\n') || labels.unavailableLabel,
    warnings: payload.warnings.join('\n') || labels.noWarningsLabel
});

const renderOperationDryRunTextElements = (elements: OperationDryRunTextElements, displayText: OperationDryRunDisplayText): void => {
    elements.plan.textContent = displayText.plan;
    elements.effects.textContent = displayText.effects;
    elements.warnings.textContent = displayText.warnings;
};

export { formatOperationDryRunDisplayText, renderOperationDryRunTextElements };
export type { OperationDryRunDisplayLabels, OperationDryRunDisplayText, OperationDryRunTextElements };
