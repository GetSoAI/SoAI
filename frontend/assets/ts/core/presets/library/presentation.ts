/* SoAI - Preset library collection and editor presentation [frontend/assets/ts/core/presets/library/presentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, isPresenceExiting, removeWithPresence } from '@core/animations/presence/public.ts';
import { CHECKERBOARD_CLASS_NAMES } from '@core/dom/checkerboardAssignment.ts';
import { reconcileChildNodes } from '@core/dom/childNodeReconciliation.ts';
import { checkerboardService, dom } from '@core/dom/dom.ts';
import { patchOrderedChildren } from '@core/dom/orderedChildPatching.ts';
import { syncElementShell } from '@core/dom/patching.ts';
import { i18n } from '@core/i18n/index.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import type { PresetRecord } from '@core/presets/contracts.ts';
import { findPresetSectionDefinition, type PresetEditorDraft, type PresetLibraryDefinition, type PresetLibraryViewState, type PresetSectionChoice } from '@core/presets/library/contracts.ts';
import { capturePresetLibraryFocus, focusPresetEditorTransition, PRESET_EDITOR_NAME_SELECTOR, PRESET_ROW_SELECTOR, readPresetEditorFocusTarget, restorePresetLibraryFocus } from '@core/presets/library/focus.ts';
import { createHint, createPresetActionButton, createPresetRow } from '@core/presets/library/recordPresentation.ts';
import { renderPresetLibraryStatus } from '@core/presets/library/statusPresentation.ts';
import { createSearchTextIndex, matchesSearchFilterQuery } from '@core/search/searchQuery.ts';
import { createSearchFieldActions } from '@core/ui/searchField.ts';

const PRESET_LIBRARY_SELECTOR = '.preset-library';
const PRESET_SECTION_SELECTOR = '[data-preset-section]';

type EditorNameState = Readonly<{ showError: boolean; hint: string; submitDisabled: boolean }>;

const resolveElement = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, root: Element, token: string): HTMLElement => {
    const element = dom.resolve(modalUiSelector(definition.modalId, token), root);
    if (!(element instanceof HTMLElement)) throw new Error(`Preset library is missing ${token}.`);
    return element;
};

const resolveStateSurface = (root: HTMLElement): HTMLElement => {
    const candidate = dom.resolve(PRESET_LIBRARY_SELECTOR, root);
    return candidate instanceof HTMLElement ? candidate : root;
};

const initializePresetLibraryPresentation = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, root: HTMLElement): void => {
    const search = resolveElement(definition, root, 'preset-search');
    const surface = search.parentElement;
    if (!surface?.classList.contains('searchbar-container')) throw new Error('Preset search requires its searchbar container.');
    surface.replaceChildren(search, ...createSearchFieldActions(root.ownerDocument));
};

const matchingRecords = <SectionId extends string>(state: PresetLibraryViewState<SectionId>): readonly PresetRecord<SectionId>[] => {
    if (!state.searchQuery) return state.records;
    return state.records.filter((record) => matchesSearchFilterQuery(createSearchTextIndex([record.name]), state.searchQuery));
};

const editorTitle = (mode: PresetEditorDraft<string>['mode']): string => {
    if (mode === 'create') return i18n.t('presets.library.editor.createTitle');
    if (mode === 'rename') return i18n.t('presets.library.editor.renameTitle');
    return i18n.t('presets.library.editor.replaceTitle');
};

const editorDescription = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, mode: PresetEditorDraft<SectionId>['mode']): string => {
    if (mode === 'create') return definition.messages.createDescription();
    if (mode === 'rename') return i18n.t('presets.library.editor.renameDescription');
    return definition.messages.replaceDescription();
};

const editorActionLabel = (mode: PresetEditorDraft<string>['mode']): string => {
    if (mode === 'create') return i18n.t('presets.library.editor.createAction');
    if (mode === 'rename') return i18n.t('presets.library.editor.renameAction');
    return i18n.t('presets.library.editor.replaceAction');
};

const resolveEditorNameState = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, state: PresetLibraryViewState<SectionId>): EditorNameState => {
    const draft = state.editor;
    if (!draft) throw new Error('Preset editor name state requires an editor draft.');
    const valid = definition.scope.contracts.isNameValid(draft.name);
    const showError = draft.nameConflict || (draft.name.length > 0 && !valid);
    const hint = draft.nameConflict ? i18n.t('presets.library.errors.name_conflict') : showError ? i18n.t('presets.library.editor.nameInvalid') : i18n.t('presets.library.editor.nameHint');
    return { showError, hint, submitDisabled: state.stale || draft.targetUnavailable || draft.reviewRequired || !valid || (draft.mode !== 'rename' && draft.selectedSections.size === 0) };
};

const renderSectionChoice = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, choice: PresetSectionChoice<SectionId>, draft: PresetEditorDraft<SectionId>, container: HTMLElement): void => {
    const section = findPresetSectionDefinition(definition, choice.id);
    if (!section) throw new Error(`Unknown preset section: ${choice.id}`);
    const label = container.ownerDocument.createElement('label');
    label.className = 'preset-library-section-choice setting-change-surface glass-surface-interactive';
    const input = container.ownerDocument.createElement('input');
    input.type = 'checkbox';
    input.className = 'visually-hidden';
    input.dataset['presetSection'] = choice.id;
    input.checked = draft.selectedSections.has(choice.id);
    input.disabled = !choice.eligible || !choice.hydrated;
    const copy = container.ownerDocument.createElement('span');
    copy.className = 'preset-library-section-choice-copy';
    const text = container.ownerDocument.createElement('strong');
    text.textContent = section.label();
    const description = container.ownerDocument.createElement('small');
    description.textContent = section.description();
    copy.append(text, description);
    label.append(input, copy);
    if (choice.reason) {
        const reason = container.ownerDocument.createElement('small');
        reason.textContent = choice.reason;
        reason.className = 'preset-library-section-unavailable';
        copy.append(reason);
    }
    container.append(label);
};

const renderEditorChoices = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, state: PresetLibraryViewState<SectionId>, draft: PresetEditorDraft<SectionId>, documentValue: Document): HTMLElement => {
    const choices = documentValue.createElement('fieldset');
    choices.className = 'preset-library-section-choices ui-modal-grid';
    const legend = documentValue.createElement('legend');
    legend.textContent = i18n.t('presets.library.editor.sectionsLabel');
    choices.append(legend);
    state.sectionChoices.forEach((choice) => renderSectionChoice(definition, choice, draft, choices));
    const count = documentValue.createElement('p');
    count.className = 'ui-chip preset-library-selection-summary';
    count.textContent = i18n.t('presets.library.editor.selectedCount', { count: draft.selectedSections.size });
    choices.append(count);
    return choices;
};

const renderEditorName = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, state: PresetLibraryViewState<SectionId>, draft: PresetEditorDraft<SectionId>, documentValue: Document): HTMLElement => {
    const nameState = resolveEditorNameState(definition, state);
    const surface = documentValue.createElement('div');
    surface.className = `form-group setting-change-surface${nameState.showError ? ' is-invalid' : ''}`;
    const nameLabel = documentValue.createElement('label');
    nameLabel.htmlFor = `${definition.modalId}-preset-editor-name`;
    nameLabel.textContent = i18n.t('presets.library.editor.nameLabel');
    const nameInput = documentValue.createElement('input');
    nameInput.id = `${definition.modalId}-preset-editor-name`;
    nameInput.type = 'text';
    nameInput.className = 'form-input';
    nameInput.autocomplete = 'off';
    nameInput.spellcheck = false;
    nameInput.value = draft.name;
    nameInput.dataset['presetEditorName'] = 'true';
    const nameHint = documentValue.createElement('small');
    nameHint.id = `${nameInput.id}-hint`;
    nameHint.textContent = nameState.hint;
    nameInput.setAttribute('aria-describedby', nameHint.id);
    nameInput.setAttribute('aria-invalid', nameState.showError ? 'true' : 'false');
    surface.append(nameLabel, nameInput, nameHint);
    return surface;
};

const renderEditor = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, state: PresetLibraryViewState<SectionId>, editor: HTMLElement): void => {
    const draft = state.editor;
    const { actions } = definition;
    editor.classList.toggle('u-hidden', draft === null);
    if (!draft) {
        editor.replaceChildren();
        delete editor.dataset['presetEditorMode'];
        delete editor.dataset['presetEditorTargetId'];
        return;
    }
    editor.dataset['presetEditorMode'] = draft.mode;
    if (draft.targetId) editor.dataset['presetEditorTargetId'] = draft.targetId;
    else delete editor.dataset['presetEditorTargetId'];
    const documentValue = editor.ownerDocument;
    const content = documentValue.createElement('div');
    const title = documentValue.createElement('h3');
    title.textContent = editorTitle(draft.mode);
    const description = documentValue.createElement('p');
    description.className = 'preset-library-editor-description';
    description.textContent = editorDescription(definition, draft.mode);
    content.append(title, description, renderEditorName(definition, state, draft, documentValue));
    if (draft.mode !== 'rename') content.append(renderEditorChoices(definition, state, draft, documentValue));
    if (draft.targetUnavailable || draft.reviewRequired) {
        content.append(createHint(documentValue, draft.targetUnavailable ? i18n.t('presets.library.editor.targetUnavailable') : i18n.t('presets.library.editor.revisionChanged'), true));
        if (draft.reviewRequired && !draft.targetUnavailable) content.append(createPresetActionButton(documentValue, actions, actions.reviewEditor, i18n.t('presets.library.editor.reviewAction'), null, false));
    }
    const nameState = resolveEditorNameState(definition, state);
    const buttons = documentValue.createElement('div');
    buttons.className = 'configuration-actions';
    buttons.append(createPresetActionButton(documentValue, actions, actions.submitEditor, editorActionLabel(draft.mode), null, nameState.submitDisabled), createPresetActionButton(documentValue, actions, actions.cancelEditor, i18n.t('common.cancel'), null, false));
    content.append(buttons);
    reconcileChildNodes(editor, Array.from(content.childNodes));
    syncPresetEditorNamePresentation(definition, editor, state);
    for (const input of dom.resolveAll(PRESET_SECTION_SELECTOR, editor)) {
        if (!(input instanceof HTMLInputElement)) throw new Error('Preset section choice must be an input.');
        const section = findPresetSectionDefinition(definition, input.dataset['presetSection']);
        if (section === null) throw new Error('Preset section choice is unavailable.');
        input.checked = draft.selectedSections.has(section.id);
    }
};

const syncPresetEditorNamePresentation = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, root: HTMLElement, state: PresetLibraryViewState<SectionId>): void => {
    if (!state.editor) return;
    const input = dom.resolve(PRESET_EDITOR_NAME_SELECTOR, root);
    const submit = dom.resolve(`[data-action="${definition.actions.submitEditor}"]`, root);
    if (!(input instanceof HTMLInputElement) || !(submit instanceof HTMLButtonElement)) throw new Error('Preset editor name controls are unavailable.');
    const hint = dom.resolve(`#${input.id}-hint`, root);
    const surface = input.closest('.setting-change-surface');
    if (!(hint instanceof HTMLElement) || !(surface instanceof HTMLElement)) throw new Error('Preset editor name presentation is incomplete.');
    const nameState = resolveEditorNameState(definition, state);
    if (input.value !== state.editor.name) input.value = state.editor.name;
    input.setAttribute('aria-invalid', nameState.showError ? 'true' : 'false');
    hint.textContent = nameState.hint;
    surface.classList.toggle('is-invalid', nameState.showError);
    submit.disabled = state.operationPending || nameState.submitDisabled;
    submit.dataset['presetBaseDisabled'] = nameState.submitDisabled ? 'true' : 'false';
};

const applyPresetLibraryOperationState = (root: HTMLElement, operationPending: boolean): void => {
    root.toggleAttribute('inert', operationPending);
    const stateSurface = resolveStateSurface(root);
    const loading = stateSurface.dataset['presetLibraryState'] === 'loading';
    const blockingLoad = stateSurface.dataset['libraryLoading'] === 'true';
    stateSurface.setAttribute('aria-busy', operationPending || loading ? 'true' : 'false');
    for (const element of dom.resolveAll('[data-preset-base-disabled]', root)) {
        if (element instanceof HTMLButtonElement) element.disabled = operationPending || blockingLoad || element.dataset['presetBaseDisabled'] === 'true';
    }
};

const patchPresetList = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, list: HTMLElement, records: readonly PresetRecord<SectionId>[], state: PresetLibraryViewState<SectionId>): void => {
    const createdParent = list.ownerDocument.createElement('div');
    createdParent.append(...records.map((record) => createPresetRow(definition, record, state, list.ownerDocument)));
    patchOrderedChildren({
        existingParent: list,
        createdParent,
        resolveChildKey: (child) => child.dataset['presetId'] ?? null,
        insertChild: (parent, child, anchor) => {
            insertWithPresence(parent, child, anchor);
            return child;
        },
        patchChild: (existing, created) => {
            const changed = syncElementShell({ target: existing, source: created, preservedClassNames: CHECKERBOARD_CLASS_NAMES });
            if (existing.innerHTML === created.innerHTML) return changed;
            reconcileChildNodes(existing, Array.from(created.childNodes));
            return true;
        },
        removeChild: removeWithPresence,
        isChildDetaching: isPresenceExiting,
        replaceUnsupportedChildren: () => {
            list.replaceChildren(...Array.from(createdParent.children));
            return true;
        }
    });
    checkerboardService.applyCheckerboard(list, PRESET_ROW_SELECTOR);
};

const renderPresetLibrary = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, root: HTMLElement, state: PresetLibraryViewState<SectionId>): void => {
    const focus = capturePresetLibraryFocus(root);
    const editor = resolveElement(definition, root, 'preset-editor');
    const previousEditor = readPresetEditorFocusTarget(editor);
    resolveElement(definition, root, 'preset-toolbar').classList.toggle('u-hidden', state.editor !== null);
    const stateSurface = resolveStateSurface(root);
    stateSurface.dataset['libraryLoading'] = String(state.phase === 'loading' && state.lastSuccessAtMs === null);
    stateSurface.dataset['presetLibraryState'] = state.phase === 'loading' ? 'loading' : state.stale ? 'stale' : state.phase;
    const search = resolveElement(definition, root, 'preset-search');
    if (search instanceof HTMLInputElement && search.value !== state.searchQuery) search.value = state.searchQuery;
    const records = matchingRecords(state);
    renderPresetLibraryStatus(definition, state, records.length, resolveElement(definition, root, 'preset-status'), resolveElement(definition, root, 'preset-empty'));
    if (state.phase !== 'loading' || !editor.hasChildNodes()) renderEditor(definition, state, editor);
    const list = resolveElement(definition, root, 'preset-list');
    list.classList.toggle('u-hidden', records.length === 0);
    patchPresetList(definition, list, records, state);
    applyPresetLibraryOperationState(root, state.operationPending);
    if (!focusPresetEditorTransition(root, previousEditor, state.editor, definition.actions)) restorePresetLibraryFocus(root, focus, definition.actions);
};

const disconnectPresetLibraryPresentation = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, root: HTMLElement): void => {
    checkerboardService.disconnect(checkerboardService.getContainerId(resolveElement(definition, root, 'preset-list')));
};

const readPresetId = (actionElement: HTMLElement): string | null => {
    const value = actionElement.dataset['presetId'];
    return value && value.trim() ? value.trim() : null;
};

export { applyPresetLibraryOperationState, disconnectPresetLibraryPresentation, initializePresetLibraryPresentation, readPresetId, renderPresetLibrary, syncPresetEditorNamePresentation };
