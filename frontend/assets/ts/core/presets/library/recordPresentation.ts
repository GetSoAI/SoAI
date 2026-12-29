/* SoAI - Preset record cards and preset action controls [frontend/assets/ts/core/presets/library/recordPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { compactRoundActions } from '@core/roundActionMenu.ts';
import { i18n } from '@core/i18n/index.ts';
import type { PresetRecord } from '@core/presets/contracts.ts';
import type { PresetLibraryActions, PresetLibraryDefinition, PresetLibraryViewState } from '@core/presets/library/contracts.ts';
import { formatDateTime } from '@core/primitives/dateTime.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { createIconSlot } from '@core/ui/icons/view.ts';

type PresetRowActionPresentation = Readonly<{ className: string; icon: IconName; strokeWidth: number }>;

const presetRowActionPresentation = (actions: PresetLibraryActions, action: string): PresetRowActionPresentation | null => {
    if (action === actions.remove) return { className: 'ui-round-button ui-round-button--inline ui-round-button--delete', icon: 'close', strokeWidth: 1.5 };
    if (action === actions.replace) return { className: 'ui-round-button ui-round-button--inline ui-round-button--settings', icon: 'replace', strokeWidth: 1.5 };
    if (action === actions.rename) return { className: 'ui-round-button ui-round-button--inline ui-round-button--edit', icon: 'rename', strokeWidth: 1 };
    if (action === actions.apply) return { className: 'ui-round-button ui-round-button--inline ui-round-button--success preset-library-apply-action', icon: 'play', strokeWidth: 1.5 };
    return null;
};

const createPresetActionButton = (documentValue: Document, actions: PresetLibraryActions, action: string, label: string, presetId: string | null, disabled: boolean): HTMLButtonElement => {
    const button = documentValue.createElement('button');
    button.type = 'button';
    const rowPresentation = presetRowActionPresentation(actions, action);
    button.className = rowPresentation ? rowPresentation.className : action === actions.submitEditor ? 'ui-button ui-variant-accent' : action === actions.cancelEditor ? 'ui-button ui-variant-neutral' : 'ui-button ui-button--sm';
    button.dataset['action'] = action;
    if (rowPresentation) button.dataset['pageActionsMenuOrder'] = action === actions.apply ? '10' : action === actions.rename ? '20' : action === actions.replace ? '30' : '40';
    if (presetId) button.dataset['presetId'] = presetId;
    button.disabled = disabled;
    button.dataset['presetBaseDisabled'] = disabled ? 'true' : 'false';
    button.setAttribute('aria-label', label);
    button.dataset['tooltip'] = label;
    if (rowPresentation) button.append(createIconSlot(documentValue, getIconSync(rowPresentation.icon, { strokeWidth: rowPresentation.strokeWidth })));
    else button.textContent = label;
    return button;
};

const createHint = (documentValue: Document, text: string, warning: boolean): HTMLElement => {
    const hint = documentValue.createElement('div');
    hint.className = warning ? 'configuration-hint is-warning' : 'configuration-hint';
    hint.textContent = text;
    return hint;
};

const createPresetRow = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, record: PresetRecord<SectionId>, state: PresetLibraryViewState<SectionId>, documentValue: Document): HTMLElement => {
    const { actions } = definition;
    const row = documentValue.createElement('article');
    row.className = 'collection-list-item configuration-library-row preset-library-row glass-surface-interactive';
    row.setAttribute('role', 'listitem');
    if (!record.applicable) row.classList.add('is-unavailable');
    row.dataset['presetId'] = record.id;
    const info = documentValue.createElement('div');
    info.className = 'collection-list-item-main';
    const title = documentValue.createElement('h3');
    title.className = 'collection-list-item-title';
    title.textContent = record.name;
    const meta = documentValue.createElement('div');
    meta.className = 'collection-list-item-meta';
    meta.textContent = i18n.t('presets.library.modifiedAt', { value: formatDateTime(record.modifiedAtMs, false) });
    const badges = documentValue.createElement('div');
    badges.className = 'preset-library-badges';
    for (const section of definition.sections) {
        if (record.sections[section.id] === undefined) continue;
        const badge = documentValue.createElement('span');
        badge.className = 'settings-record-badge';
        badge.textContent = section.label();
        badges.append(badge);
    }
    info.append(title, meta, badges);
    if (record.omittedSettingsCount > 0) info.append(createHint(documentValue, i18n.t('presets.library.omittedSettings', { count: record.omittedSettingsCount }), true));
    if (!record.applicable) info.append(createHint(documentValue, i18n.t('presets.library.notApplicable'), false));
    const rowActions = documentValue.createElement('div');
    rowActions.className = 'ui-collection-list__actions configuration-library-row-actions preset-library-row-actions';
    const blocked = state.stale;
    rowActions.append(createPresetActionButton(documentValue, actions, actions.remove, i18n.t('common.delete'), record.id, blocked), createPresetActionButton(documentValue, actions, actions.replace, i18n.t('presets.library.replaceAction'), record.id, blocked), createPresetActionButton(documentValue, actions, actions.apply, i18n.t('presets.library.applyAction'), record.id, blocked || !record.applicable), createPresetActionButton(documentValue, actions, actions.rename, i18n.t('presets.library.renameAction'), record.id, blocked));
    compactRoundActions(rowActions);
    row.append(info, rowActions);
    return row;
};

export { createHint, createPresetActionButton, createPresetRow };
