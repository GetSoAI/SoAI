/* SoAI - Preset library status presentation [frontend/assets/ts/core/presets/library/statusPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import type { PresetLibraryDefinition, PresetLibraryViewState } from '@core/presets/library/contracts.ts';
import { createCollectionNoticeAction, renderCollectionEmptyState, renderCollectionNotice, type CollectionNotice } from '@core/ui/collectionFeedback.ts';

const createStatusAction = (status: HTMLElement, action: string, label: string): HTMLButtonElement => {
    const button = createCollectionNoticeAction(status.ownerDocument, action, label);
    button.dataset['presetBaseDisabled'] = 'false';
    return button;
};

const resolveStatusPresentation = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, state: PresetLibraryViewState<SectionId>, status: HTMLElement): CollectionNotice | null => {
    if (state.phase === 'error' && state.lastSuccessAtMs === null) return { tone: 'error', title: i18n.t('presets.library.status.errorTitle'), detail: i18n.t('presets.library.loadFailed'), actions: [] };
    if (state.structurallyInvalidCount > 0) return { tone: 'warning', title: i18n.t('presets.library.status.recoveryTitle'), detail: i18n.t('presets.library.structurallyInvalid', { count: state.structurallyInvalidCount }), actions: [createStatusAction(status, definition.actions.reset, i18n.t('presets.library.resetAction'))] };
    return null;
};

const renderPresetLibraryStatus = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, state: PresetLibraryViewState<SectionId>, visibleRecordCount: number, status: HTMLElement, empty: HTMLElement): void => {
    const knownSnapshot = state.phase === 'ready' || state.lastSuccessAtMs !== null;
    const emptyLibrary = state.records.length === 0;
    renderCollectionEmptyState(
        empty,
        knownSnapshot && !state.editor && visibleRecordCount === 0
            ? {
                  icon: emptyLibrary ? 'save' : 'search',
                  title: emptyLibrary ? i18n.t('presets.library.status.emptyTitle') : i18n.t('presets.library.status.noMatchesTitle'),
                  message: emptyLibrary ? definition.messages.emptyDetail() : i18n.t('presets.library.noMatches')
              }
            : null
    );
    renderCollectionNotice(status, resolveStatusPresentation(definition, state, status));
};

export { renderPresetLibraryStatus };
