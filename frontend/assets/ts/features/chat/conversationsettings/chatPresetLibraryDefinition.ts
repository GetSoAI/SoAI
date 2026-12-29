/* SoAI - Chat preset library definition [frontend/assets/ts/features/chat/conversationsettings/chatPresetLibraryDefinition.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ChatPresetSectionId } from '@core/api/contracts/webuiChatPresetContracts.ts';
import { i18n } from '@core/i18n/index.ts';
import type { PresetLibraryDefinition, PresetSectionDefinition } from '@core/presets/library/contracts.ts';
import { CHAT_PRESET_SCOPE } from '@core/presets/scopes.ts';
import { CHAT_ACTIONS } from '@features/chat/chatActionIds.ts';
import { CHAT_CONFIGURATION_MODAL_ID } from '@features/chat/modals/constants.ts';

const CHAT_PRESET_SECTION_DEFINITIONS: readonly PresetSectionDefinition<ChatPresetSectionId>[] = Object.freeze([
    { id: 'general', label: () => i18n.t('chat.configuration.tabs.general'), description: () => i18n.t('chat.configuration.presetLibrary.editor.sectionDescriptions.general') },
    { id: 'appearance', label: () => i18n.t('chat.configuration.tabs.appearance'), description: () => i18n.t('chat.configuration.presetLibrary.editor.sectionDescriptions.appearance') },
    { id: 'completion', label: () => i18n.t('chat.configuration.tabs.completion'), description: () => i18n.t('chat.configuration.presetLibrary.editor.sectionDescriptions.completion') },
    { id: 'voice', label: () => i18n.t('chat.configuration.tabs.voice'), description: () => i18n.t('chat.configuration.presetLibrary.editor.sectionDescriptions.voice') },
    { id: 'files', label: () => i18n.t('chat.configuration.tabs.files'), description: () => i18n.t('chat.configuration.presetLibrary.editor.sectionDescriptions.files') },
    { id: 'knowledge', label: () => i18n.t('chat.configuration.tabs.knowledge'), description: () => i18n.t('chat.configuration.presetLibrary.editor.sectionDescriptions.knowledge') },
    { id: 'skills', label: () => i18n.t('chat.configuration.skills.title'), description: () => i18n.t('chat.configuration.skills.description') },
    { id: 'tools', label: () => i18n.t('chat.configuration.mcp.tools'), description: () => i18n.t('chat.configuration.presetLibrary.editor.sectionDescriptions.tools') }
]);

const CHAT_PRESET_LIBRARY_DEFINITION: PresetLibraryDefinition<ChatPresetSectionId> = Object.freeze({
    modalId: CHAT_CONFIGURATION_MODAL_ID,
    diagnosticsModule: 'ChatPresetLibrary',
    operationPrefix: 'chat:presetLibrary',
    scope: CHAT_PRESET_SCOPE,
    sections: CHAT_PRESET_SECTION_DEFINITIONS,
    actions: Object.freeze({
        newPreset: CHAT_ACTIONS.NEW_PRESET,
        apply: CHAT_ACTIONS.APPLY_PRESET,
        replace: CHAT_ACTIONS.REPLACE_PRESET,
        rename: CHAT_ACTIONS.RENAME_PRESET,
        remove: CHAT_ACTIONS.REMOVE_PRESET,
        submitEditor: CHAT_ACTIONS.SUBMIT_PRESET_EDITOR,
        cancelEditor: CHAT_ACTIONS.CANCEL_PRESET_EDITOR,
        reviewEditor: CHAT_ACTIONS.REVIEW_PRESET_EDITOR,
        reset: CHAT_ACTIONS.RESET_PRESETS
    }),
    messages: Object.freeze({
        resetMessage: () => i18n.t('chat.configuration.presetLibrary.resetMessage'),
        emptyDetail: () => i18n.t('chat.configuration.presetLibrary.status.emptyDetail'),
        createDescription: () => i18n.t('chat.configuration.presetLibrary.editor.createDescription'),
        replaceDescription: () => i18n.t('chat.configuration.presetLibrary.editor.replaceDescription'),
        applyConfirmMessage: (sections: string) => i18n.t('chat.configuration.presetLibrary.applyConfirmMessage', { sections }),
        appliedSummary: (sections: string) => i18n.t('chat.configuration.presetLibrary.appliedSummary', { sections }),
        appliedWithSkipped: (sections: string, count: number) => i18n.t('chat.configuration.presetLibrary.appliedWithSkipped', { sections, count }),
        skippedOnly: (count: number) => i18n.t('chat.configuration.presetLibrary.skippedOnly', { count }),
        noChanges: () => i18n.t('chat.configuration.presetLibrary.noChanges')
    })
});

export { CHAT_PRESET_LIBRARY_DEFINITION, CHAT_PRESET_SECTION_DEFINITIONS };
