/* SoAI - Studio generate bar labels and summary [frontend/assets/ts/pages/studio/rendering/generateBarWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import type { StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { formatDimensions } from '@pages/studio/mappers/geometryDomain.ts';
import { button, iconSlot } from '@pages/studio/rendering/studioMarkupDomain.ts';
import { outputPlan, selectedModel, upscaleTarget } from '@pages/studio/state/selectorsDomain.ts';
import { countError, outputError, validateCustomSize } from '@pages/studio/state/validationDomain.ts';

const NO_BREAK_SPACE = ' ';
const noBreak = (text: string): string => text.replaceAll(' ', NO_BREAK_SPACE);

const generateIconName = (state: StudioSessionState): IconName => (state.mode === 'upscale' ? 'fullscreen' : 'generate-image');

const generateLabel = (state: StudioSessionState): string => {
    if (state.mode === 'upscale') return state.draft.upscale.factor === null || state.draft.upscale.target !== null ? i18n.t('studio.bar.upscale') : i18n.t('studio.bar.upscaleFactor', { factor: state.draft.upscale.factor });
    const count = countError(state) === null ? state.draft.count : 1;
    if (state.mode === 'edit') return count > 1 ? i18n.t('studio.bar.editVersions', { count: i18n.formatNumber(count) }) : i18n.t('studio.bar.applyEdit');
    return count > 1 ? i18n.t('studio.bar.createImages', { count: i18n.formatNumber(count) }) : i18n.t('studio.bar.create');
};

const summaryParts = (state: StudioSessionState): readonly [string, string] => {
    const model = selectedModel(state);
    if (model === null) return [i18n.t('studio.bar.noModel'), ''];
    if (state.mode === 'upscale') {
        const source = state.draft.upscale.source;
        const target = upscaleTarget(state);
        return [source !== null && target !== null ? noBreak(`${formatDimensions(source.width, source.height)} → ${formatDimensions(target.width, target.height)}`) : noBreak(i18n.t('studio.bar.noSource')), noBreak(model.display.title)];
    }
    const output = outputPlan(state)?.output ?? null;
    const sizeText = output !== null && validateCustomSize(state) === null && outputError(state) === null ? noBreak(formatDimensions(output.width, output.height)) : i18n.t('studio.bar.sizeAttention');
    const countText = countError(state) === null ? noBreak(i18n.plural('studio.bar.imageCount', state.draft.count, { count: i18n.formatNumber(state.draft.count) })) : i18n.t('studio.bar.countAttention');
    const summary = output === null && state.mode === 'edit' && state.draft.references.length === 0 ? noBreak(i18n.t('studio.bar.noSource')) : `${sizeText} · ${countText}`;
    return [summary, model.type === 'pool' ? noBreak(i18n.t('studio.bar.poolPicked')) : noBreak(model.display.title)];
};

const shortcutLabel = (isMac: boolean, enterGenerates: boolean): string => (enterGenerates ? 'Enter' : isMac ? '⌘ Enter' : 'Ctrl+Enter');

const renderBarRow = (state: StudioSessionState): TrustedHtml => uiHtml`<div class="studio-generate-bar-row"><span class="studio-generate-summary" data-studio-ref="summary" dir="auto"><span class="studio-generate-summary-made" data-studio-ref="summary-made"></span><span class="studio-generate-summary-model" data-studio-ref="summary-model"></span></span><button type="button" class="ui-button ui-variant-accent studio-generate-button" data-action="${STUDIO_ACTIONS.generate}" data-studio-ref="generate" data-presence-morph ${renderLabelAttributes(generateLabel(state))}><span class="studio-generate-icon" data-studio-ref="generate-icon" data-icon="${generateIconName(state)}">${iconSlot(generateIconName(state))}</span><span data-studio-ref="generate-label"></span></button></div>`;

const renderPreparingStatus = (text: string): TrustedHtml => uiHtml`<div class="studio-generate-bar-status" data-presence data-presence-atomic><span class="inline-loading-status is-loading"><span class="inline-loading-status-text" data-studio-ref="preparing-text">${text}</span></span>${button(i18n.t('studio.bar.stop'), { action: STUDIO_ACTIONS.stopWaiting, icon: 'stop' })}</div>`;

export { generateIconName, generateLabel, renderBarRow, renderPreparingStatus, shortcutLabel, summaryParts };
