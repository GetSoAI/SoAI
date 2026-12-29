/* SoAI - Translate workspace controls and incremental rendering [frontend/assets/ts/pages/translate/dom.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setPresenceHidden } from '@core/animations/presence/public.ts';
import { translationLanguages } from '@core/languageFlags.ts';
import { replaceSelectOptions, type SelectEntryDefinition, type SelectOptionDefinition } from '@core/dom/selectOptions.ts';
import { getSelectDefaultValue, setSelectValueAndSyncDefault } from '@core/dom/selectSelection.ts';
import { requireButtonElement, requireSelectElement, requireTextareaElement } from '@core/dom/typedElements.ts';
import { i18n } from '@core/i18n/index.ts';
import { getCollator, getLanguageDisplayNames } from '@core/localization/intlCache.ts';
import { resolveModelDisplayName, resolveModelProviderName, resolveModelSelectionId } from '@core/models/modelIdentity.ts';
import { arraysEqual } from '@core/primitives/equality.ts';
import { capitalize, unicodeCodePointLength } from '@core/primitives/text.ts';
import type { ModelData } from '@core/types/modelTypes.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import { syncFlagSelect } from '@core/ui/dropdown/flagSelect.ts';
import type { PageDom } from '@core/routing/pages/basepagecore/PageDom.ts';
import type { LanguageService } from '@core/routing/pages/pagetypes/public.ts';
import { sourceTextByteLength } from '@core/api/contracts/translationWorkspaceContracts.ts';
import { swappedWorkspaceDraft, workspaceEditorText, workspaceRecoveryNeeded } from '@pages/translate/controllers/workspaceDomain.ts';
import type { WorkspaceController } from '@pages/translate/controllers/WorkspaceController.ts';
import type { WorkspaceControls } from '@pages/translate/types.ts';

const requireWorkspaceControls = (pageDom: PageDom): WorkspaceControls => {
    const root = pageDom.requireHTMLElement('.translate-workspace');
    const select = (action: string): HTMLSelectElement => requireSelectElement(pageDom, `[data-action="${action}"]`, action, root);
    const button = (action: string): HTMLButtonElement => requireButtonElement(pageDom, `[data-action="${action}"]`, action, root);
    return {
        root,
        panes: pageDom.requireHTMLElement('.translate-panes', root),
        sourcePane: pageDom.requireHTMLElement('[data-translate-source-pane]', root),
        text: requireTextareaElement(pageDom, '[data-action="text"]', 'Translation editor', root),
        sourceCount: pageDom.requireHTMLElement('.translate-source-count', root),
        source: select('source'),
        target: select('target'),
        model: select('model'),
        submit: button('submit'),
        stop: button('stop'),
        swap: button('swap'),
        clear: button('clear'),
        copy: button('copy'),
        copyDraft: button('copyDraft'),
        reload: button('reload'),
        output: requireTextareaElement(pageDom, '.translate-output', 'Translation output', root),
        outputSpinner: pageDom.requireHTMLElement('.translate-output-spinner', root),
        status: pageDom.requireHTMLElement('[data-translate-status]', root)
    };
};

const optionalWorkspaceWindow = (ui: WorkspaceControls): Window | null => ui.root.ownerDocument.defaultView;

const syncSelection = (element: HTMLSelectElement, value: string, optionsChanged: boolean): boolean => {
    if (!optionsChanged && element.value === value && getSelectDefaultValue(element) === value) return false;
    setSelectValueAndSyncDefault(element, value);
    return true;
};

const modelOptions = (models: readonly ModelData[], eligibleModelIds: readonly string[]): SelectEntryDefinition[] => {
    const catalog = new Map(models.map((model) => [resolveModelSelectionId(model), model]));
    const groups = new Map<string, { label: string; options: SelectOptionDefinition[] }>();
    for (const value of eligibleModelIds) {
        const model = catalog.get(value);
        const provider = model === undefined ? '' : resolveModelProviderName(model);
        const virtual = model?.type === 'virtual';
        const key = virtual ? 'virtual' : `provider:${provider.toLowerCase()}`;
        let group = groups.get(key);
        if (group === undefined) {
            group = { label: virtual ? i18n.t('models.stats.virtualModels.plural') : capitalize(provider) || i18n.t('common.unknown'), options: [] };
            groups.set(key, group);
        }
        group.options.push({ value, label: (model === undefined ? '' : resolveModelDisplayName(model)) || value });
    }
    return [{ value: '', label: i18n.t('translation.page.chooseModel') }, ...groups.values()];
};

const workspaceStatus = (controller: WorkspaceController): string => {
    const { workspace } = controller;
    if ((controller.taskEnded || controller.cancellationRequested) && controller.retryNeeded) return i18n.t('translation.page.retry');
    if (controller.cancellationRequested) return i18n.t('translation.page.cancelling');
    if (controller.conflict) return i18n.t('translation.page.changed');
    if (controller.translating) return i18n.t('translation.page.running');
    if (controller.retryNeeded) return i18n.t('translation.page.retry');
    if (workspace === null) return i18n.t('common.processing');
    if (controller.needsLanguageSelection) return i18n.t('translation.page.chooseLanguage');
    if (controller.output !== null) return i18n.t('translation.page.complete');
    if (controller.draft !== workspace.draft) return '';
    if (workspace.outcome === 'failed' || workspace.outcome === 'partial') return i18n.t('translation.page.failed');
    if (workspace.outcome === 'cancelled') return i18n.t('translation.page.cancelled');
    return '';
};

const createWorkspaceRenderer = (ui: WorkspaceControls, languageService: Pick<LanguageService, 'getLanguage'>) => {
    let previousLocale = '';
    let previousSourceRetired = false;
    let previousTargetRetired = false;
    let previousCodes: readonly string[] = [];
    let previousModels: readonly ModelData[] | null = null;
    let previousEligibleIds: readonly string[] = [];
    let measuredText: string | null = null;
    let sourceCharacters = 0;
    let sourceBytes = 0;
    return (controller: WorkspaceController, models: readonly ModelData[], composing: boolean): void => {
        const { workspace, draft, output } = controller;
        const editControls = controller.canEdit && !composing;
        const locale = languageService.getLanguage();
        const localeChanged = previousLocale !== locale;
        const codes = workspace?.languageCodes ?? [];
        const sourceRetired = draft?.sourceLanguage === 'bh';
        const targetRetired = draft?.targetLanguage === 'bh';
        const languagesChanged = localeChanged || previousSourceRetired !== sourceRetired || previousTargetRetired !== targetRetired || (previousCodes !== codes && !arraysEqual(previousCodes, codes));
        if (languagesChanged) {
            const names = getLanguageDisplayNames(locale, { type: 'language' });
            const sort = getCollator(locale, { sensitivity: 'base' });
            const languages = codes.map((value) => ({ value, label: translationLanguages.get(value)?.label?.() ?? names.of(value) ?? value }));
            languages.sort((first, second) => sort.compare(first.label, second.label) || first.value.localeCompare(second.value, locale));
            const retired = { value: 'bh', label: i18n.t('translation.page.retiredBihari'), disabled: true };
            replaceSelectOptions(ui.source, [{ value: 'auto', label: i18n.t('translation.page.detect') }, ...(sourceRetired ? [retired] : []), ...languages]);
            replaceSelectOptions(ui.target, targetRetired ? [retired, ...languages] : languages);
            previousSourceRetired = sourceRetired;
            previousTargetRetired = targetRetired;
            const detect = ui.source.options.item(0);
            if (detect?.value === 'auto') detect.dataset['commandMenuIcon'] = 'automatic';
            for (const select of [ui.source, ui.target]) {
                for (const option of select.options) {
                    const language = translationLanguages.get(option.value);
                    if (!language) continue;
                    if ('countryCode' in language) option.dataset['countryCode'] = language.countryCode;
                    else option.dataset['flagLanguageCode'] = language.languageFlag;
                }
            }
        }
        previousCodes = codes;
        if (syncSelection(ui.source, draft?.sourceLanguage ?? 'auto', languagesChanged)) syncFlagSelect(ui.source);
        if (syncSelection(ui.target, draft?.targetLanguage ?? '', languagesChanged)) syncFlagSelect(ui.target);
        const model = draft?.model ?? '';
        const eligibleModelIds = controller.models.value?.eligibleModels ?? [];
        const modelsChanged = localeChanged || previousModels !== models || (previousEligibleIds !== eligibleModelIds && !arraysEqual(previousEligibleIds, eligibleModelIds));
        if (modelsChanged) {
            replaceSelectOptions(ui.model, modelOptions(models, eligibleModelIds));
            previousModels = models;
        }
        previousEligibleIds = eligibleModelIds;
        previousLocale = locale;
        const selectedModel = model !== '' && eligibleModelIds.includes(model) ? model : '';
        syncSelection(ui.model, selectedModel, modelsChanged);
        const editorText = workspaceEditorText(draft?.text ?? '');
        if (!composing && ui.text.value !== editorText) ui.text.value = editorText;
        const text = ui.text.value;
        if (measuredText !== text) {
            measuredText = text;
            sourceCharacters = unicodeCodePointLength(text);
            sourceBytes = sourceTextByteLength(text);
        }
        const maximumCharacters = Math.max(0, sourceCharacters + controller.limit - sourceBytes);
        const sourceCount = workspace === null ? '' : `${i18n.formatNumber(sourceCharacters)} / ${i18n.formatNumber(maximumCharacters)}`;
        if (ui.sourceCount.textContent !== sourceCount) ui.sourceCount.textContent = sourceCount;
        const visibleOutput = output ?? '';
        if (ui.output.defaultValue !== visibleOutput) ui.output.defaultValue = visibleOutput;
        const recoveryNeeded = workspaceRecoveryNeeded(controller);
        const hasTask = workspace?.taskId != null;
        setPresenceHidden(ui.outputSpinner, !controller.translating || (hasTask && recoveryNeeded), { visualOnly: true });
        ui.output.lang = draft?.targetLanguage ?? '';
        ui.text.lang = draft?.sourceLanguage === 'auto' ? '' : (draft?.sourceLanguage ?? '');
        ui.text.readOnly = !controller.canEdit;
        for (const control of [ui.source, ui.target]) setControlDisabledState(control, !editControls);
        setControlDisabledState(ui.model, !editControls || controller.models.unavailable || eligibleModelIds.length === 0);
        const showClear = draft !== null && (draft.text !== '' || draft.sourceLanguage !== 'auto');
        setPresenceHidden(ui.clear, !showClear);
        setControlDisabledState(ui.clear, !editControls || !showClear);
        setControlDisabledState(ui.swap, !editControls || controller.needsLanguageSelection || swappedWorkspaceDraft(draft, output, controller.limit) === null);
        const retry = recoveryNeeded || (!hasTask && controller.canRetrySubmission);
        const taskActionLabel = retry ? i18n.t('common.retry') : i18n.t('nav.translate');
        if (ui.submit.textContent !== taskActionLabel) {
            ui.submit.textContent = taskActionLabel;
            ui.submit.setAttribute('aria-label', taskActionLabel);
            ui.submit.dataset['tooltip'] = taskActionLabel;
        }
        setControlDisabledState(ui.submit, retry ? composing || (!hasTask && controller.translating) : hasTask || !controller.canSubmit);
        setControlDisabledState(ui.copy, output === null);
        const stopHidden = !hasTask || controller.cancellationRequested || controller.taskEnded;
        setPresenceHidden(ui.submit, !stopHidden);
        setPresenceHidden(ui.stop, stopHidden);
        setControlDisabledState(ui.stop, !controller.canStop);
        setPresenceHidden(ui.copyDraft, !controller.conflict);
        setPresenceHidden(ui.reload, !controller.conflict);
        const status = workspaceStatus(controller);
        if (ui.status.textContent !== status) ui.status.textContent = status;
        const showTerminalFailure = workspace !== null && controller.draft === workspace.draft && (workspace.outcome === 'failed' || workspace.outcome === 'partial');
        ui.status.classList.toggle('visually-hidden', !showTerminalFailure && !controller.needsLanguageSelection && !controller.retryNeeded && !controller.conflict);
    };
};

export { createWorkspaceRenderer, optionalWorkspaceWindow, requireWorkspaceControls };
