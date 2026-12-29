/* SoAI - Prompts page render [frontend/assets/ts/pages/prompts/controllers/promptenhancer/render.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { getCurrentLocale } from '@core/languageservice/service.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import { dom } from '@core/dom/dom.ts';
import { replaceSelectOptions, type SelectOptionDefinition } from '@core/dom/selectOptions.ts';
import { setSelectValueAndSyncDefault } from '@core/dom/selectSelection.ts';
import { setStatusSurface } from '@core/ui/statusSurface.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { resolvePromptEnhancerDisabledReason } from '@pages/prompts/controllers/promptenhancer/catalog.ts';
import type { PromptEnhancerHost, PromptEnhancerModelCatalogState, PromptEnhancerModelLabels, PromptEnhancerRunState } from '@pages/prompts/controllers/promptenhancer/types.ts';

const syncTextContent = (element: HTMLElement, text: string): void => {
    if (element.textContent !== text) element.textContent = text;
};

const setButtonState = (host: PromptEnhancerHost, modalRoot: HTMLElement, selector: string, enabled: boolean, title: string | null = null): void => {
    const candidate = host.pageDom.requireHTMLElement(selector, modalRoot);
    if (!(candidate instanceof HTMLButtonElement)) {
        throw new TypeError(`Prompt enhancer button '${selector}' is missing`);
    }
    candidate.disabled = !enabled;
    setTooltipText(candidate, title || '');
};

const renderRunButton = (host: PromptEnhancerHost, modalRoot: HTMLElement, state: PromptEnhancerRunState, enabledWhenIdle: boolean): void => {
    const modalId = modalRoot.id;
    const candidate = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'run'), modalRoot);
    if (!(candidate instanceof HTMLButtonElement)) {
        throw new TypeError('Prompt enhancer run button is missing');
    }
    const isStreaming = state.status === 'streaming';
    const label = isStreaming ? i18n.t('prompts.enhancer.actions.stop') : i18n.t('prompts.enhancer.actions.run');
    syncTextContent(candidate, label);
    candidate.setAttribute('aria-label', label);
    candidate.classList.toggle('ui-variant-danger', isStreaming);
    candidate.classList.toggle('ui-variant-warning', false);
    candidate.classList.toggle('ui-variant-violet', !isStreaming);
    candidate.classList.toggle('ui-variant-primary', false);
    candidate.disabled = !(isStreaming || enabledWhenIdle);
    setTooltipText(candidate, '');
};

const updateStatusBadge = (host: PromptEnhancerHost, modalRoot: HTMLElement, state: PromptEnhancerRunState): void => {
    const modalId = modalRoot.id;
    const badge = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'status-badge'), modalRoot);
    const tones: Record<PromptEnhancerRunState['status'], string> = { idle: 'neutral', streaming: 'status-blue', success: 'success', error: 'error', aborted: 'neutral' };
    for (const tone of Object.values(tones)) badge.classList.remove(tone);
    badge.classList.add(tones[state.status]);
    setTooltipText(badge, state.status === 'aborted' ? i18n.t('prompts.enhancer.errors.aborted') : state.statusMessage);
};

const renderModelSelect = (host: PromptEnhancerHost, modelLabels: PromptEnhancerModelLabels, modalRoot: HTMLElement, state: PromptEnhancerRunState, catalog: PromptEnhancerModelCatalogState): void => {
    const modalId = modalRoot.id;
    const selectCandidate = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'model-select'), modalRoot);
    if (!(selectCandidate instanceof HTMLSelectElement)) {
        throw new TypeError('Prompt enhancer model select must be an HTMLSelectElement');
    }
    const select = selectCandidate;
    const addOption = (value: string, label: string, disabled: boolean = false): void => {
        replaceSelectOptions(select, [{ value, label, disabled }]);
        setSelectValueAndSyncDefault(select, value);
    };

    if (catalog.status === 'idle') {
        addOption('', i18n.t('common.loading'), true);
        select.disabled = true;
        return;
    }
    if (catalog.status === 'error') {
        addOption('', i18n.t('prompts.enhancer.modelHelp.catalogErrorOption'), true);
        select.disabled = true;
        return;
    }
    if (catalog.status === 'unavailable') {
        addOption('', i18n.t('prompts.enhancer.modelHelp.unavailableAccessOption'), true);
        select.disabled = true;
        return;
    }
    const sorted = Array.from(catalog.availableModelIds).sort((firstValue, secondValue) => firstValue.localeCompare(secondValue, getCurrentLocale()));
    if (sorted.length === 0 && !state.modelId) {
        addOption('', i18n.t('prompts.enhancer.modelHelp.noneAvailableOption'), true);
        select.disabled = true;
        return;
    }
    const entries: SelectOptionDefinition[] = sorted.map((modelId) => ({ value: modelId, label: modelLabels.resolve(modelId) }));
    if (!state.modelId || !catalog.availableModelIds.has(state.modelId)) entries.unshift({ value: state.modelId ?? '', label: state.modelId ? i18n.t('prompts.enhancer.disabled.unavailable', { model: state.modelId }) : i18n.t('prompts.enhancer.disabled.noModel'), disabled: true });
    replaceSelectOptions(select, entries);
    select.disabled = state.status === 'streaming' || sorted.length === 0;
    setSelectValueAndSyncDefault(select, state.modelId ?? '');
};

const renderPromptEnhancerOutput = (host: PromptEnhancerHost, modalRoot: HTMLElement, state: PromptEnhancerRunState, _syntaxHighlighter: { detectLanguage(content: string): string; highlight(content: string, language: string): DocumentFragment | Node | string }): void => {
    const modalId = modalRoot.id;
    const output = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'output'), modalRoot);
    const spinner = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'output-spinner'), modalRoot);
    const waitMessage = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'wait-message'), modalRoot);
    const showSpinner = state.status === 'streaming' && state.output.length === 0;
    spinner.classList.toggle('u-hidden', !showSpinner);
    spinner.setAttribute('aria-hidden', showSpinner ? 'false' : 'true');
    waitMessage.classList.toggle('u-hidden', !state.showWaitMessage);
    output.classList.toggle('u-hidden', showSpinner);

    output.classList.toggle('prompt-enhancer-output--plain', state.output.length > 0);
    if (!state.output) {
        if (state.status === 'idle') {
            const hint = i18n.t('prompts.enhancer.outputHint');
            const action = i18n.t('prompts.enhancer.actions.run');
            const index = hint.indexOf(action);
            if (output.textContent === hint && (index === -1 || dom.resolve('.prompt-enhancer-output-hint-action', output) !== null)) return;
            output.textContent = '';
            if (index === -1) {
                output.textContent = hint;
            } else {
                const before = hint.slice(0, index);
                const after = hint.slice(index + action.length);
                if (before.length) {
                    output.append(document.createTextNode(before));
                }
                const actionNode = document.createElement('span');
                actionNode.className = 'prompt-enhancer-output-hint-action';
                actionNode.textContent = action;
                output.append(actionNode);
                if (after.length) {
                    output.append(document.createTextNode(after));
                }
            }
        } else {
            syncTextContent(output, '');
        }
        return;
    }
    syncTextContent(output, state.output);
};

const renderPromptEnhancerState = (host: PromptEnhancerHost, modalRoot: HTMLElement, state: PromptEnhancerRunState, catalog: PromptEnhancerModelCatalogState, syntaxHighlighter: { detectLanguage(content: string): string; highlight(content: string, language: string): DocumentFragment | Node | string }, modelLabels: PromptEnhancerModelLabels): void => {
    const modalId = modalRoot.id;
    const status = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'status-value'), modalRoot);
    const error = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'error'), modalRoot);
    syncTextContent(status, state.statusMessage);
    setStatusSurface({
        surface: error,
        message: state.errorMessage || null
    });

    const doneLed = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'enhanced-done-led'), modalRoot);
    const isStreaming = state.status === 'streaming';
    const isDone = state.status === 'success';
    const ledVisible = isStreaming || isDone;
    doneLed.classList.toggle('u-hidden', !ledVisible);
    doneLed.setAttribute('aria-hidden', ledVisible ? 'false' : 'true');
    doneLed.classList.toggle('prompt-enhancer-done-led--streaming', isStreaming);

    updateStatusBadge(host, modalRoot, state);
    renderModelSelect(host, modelLabels, modalRoot, state, catalog);
    const modelHelp = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'model-help'), modalRoot);
    setStatusSurface({
        surface: modelHelp,
        message: state.modelHelpMessage || null
    });

    const originalPane = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'original-pane'), modalRoot);
    const original = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'original'), modalRoot);
    syncTextContent(original, state.source?.content || '');
    const showOriginal = state.showOriginal;
    originalPane.classList.toggle('u-hidden', !showOriginal);
    originalPane.setAttribute('aria-hidden', showOriginal ? 'false' : 'true');

    const originalCharCount = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'original-char-count'), modalRoot);
    const originalCount = state.source?.content.length ?? 0;
    syncTextContent(originalCharCount, originalCount > 0 ? i18n.t('prompts.enhancer.panes.charCount', { count: i18n.formatNumber(originalCount) }) : '');
    originalCharCount.classList.toggle('u-hidden', originalCount === 0);

    const enhancedCharCount = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'enhanced-char-count'), modalRoot);
    const enhancedCount = state.output.length;
    syncTextContent(enhancedCharCount, enhancedCount > 0 ? i18n.t('prompts.enhancer.panes.charCount', { count: i18n.formatNumber(enhancedCount) }) : '');
    enhancedCharCount.classList.toggle('u-hidden', enhancedCount === 0);

    const panes = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'panes'), modalRoot);
    panes.classList.toggle('prompt-enhancer-panes--split', state.compareSideBySide);

    renderPromptEnhancerOutput(host, modalRoot, state, syntaxHighlighter);
    const hasOutput = state.output.length > 0;
    const canSave = state.status === 'success' && hasOutput;
    const canRun = (() => {
        if (state.status === 'streaming') {
            return false;
        }
        if (!state.source) {
            return false;
        }
        return resolvePromptEnhancerDisabledReason(state.source.content, state.modelId, catalog) === null;
    })();
    renderRunButton(host, modalRoot, state, canRun);
    setButtonState(host, modalRoot, modalUiSelector(modalId, 'copy'), canSave);
    const copyButton = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'copy'), modalRoot);
    copyButton.classList.toggle('u-hidden', !canSave);
    const saveButton = host.pageDom.requireHTMLElement(modalUiSelector(modalId, 'save-new'), modalRoot);
    saveButton.classList.toggle('u-hidden', !canSave);
};

export { renderPromptEnhancerState };
