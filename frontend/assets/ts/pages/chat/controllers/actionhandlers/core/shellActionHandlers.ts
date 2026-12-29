/* SoAI - Chat page shell action handlers [frontend/assets/ts/pages/chat/controllers/actionhandlers/core/shellActionHandlers.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { buildModelDetailRoute } from '@core/models/modelDetailRoute.ts';
import { MODELS_ACTION_DOWNLOAD_MODEL } from '@core/models/pageActions.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { CHAT_ACTIONS } from '@features/chat/public.ts';
import { createMappedActionHandlers } from '@pages/chat/controllers/actionhandlers/core/effects.ts';
import type { ChatActionHandler, ChatComposerActionPort, ChatConfigurationActionPort, ChatConversationActionPort, ChatExecutionActionPort, ChatNavigationActionPort, ChatPresentationActionPort, ChatToolbarActionPort } from '@pages/chat/controllers/actionhandlers/core/contracts.ts';

interface ChatShellActionsHost {
    composer: ChatComposerActionPort;
    configuration: ChatConfigurationActionPort;
    conversation: ChatConversationActionPort;
    execution: ChatExecutionActionPort;
    navigation: ChatNavigationActionPort;
    presentation: ChatPresentationActionPort;
    toolbar: ChatToolbarActionPort;
}

type ChatShellActionId =
    | typeof CHAT_ACTIONS.ADD_MEMORY
    | typeof CHAT_ACTIONS.VIEW_MEMORY
    | typeof CHAT_ACTIONS.EDIT_MEMORY
    | typeof CHAT_ACTIONS.MANAGE_MEMORY
    | typeof CHAT_ACTIONS.DELETE_MEMORY
    | typeof CHAT_ACTIONS.EDIT_MEMORY_OBSERVATION
    | typeof CHAT_ACTIONS.DELETE_MEMORY_OBSERVATION
    | typeof CHAT_ACTIONS.EDIT_MEMORY_RELATION
    | typeof CHAT_ACTIONS.DELETE_MEMORY_RELATION
    | typeof CHAT_ACTIONS.NEW_CONVERSATION
    | typeof CHAT_ACTIONS.TOGGLE_SIDEBAR
    | typeof CHAT_ACTIONS.TOGGLE_FAVORITES_AT_TOP
    | typeof CHAT_ACTIONS.TOGGLE_CONFIGURATION
    | typeof CHAT_ACTIONS.OPEN_FILES_FOLDER_SETTINGS
    | typeof CHAT_ACTIONS.OPEN_MEMORY_PROFILE
    | typeof CHAT_ACTIONS.EXPORT_CONVERSATION
    | typeof CHAT_ACTIONS.GOTO_PROMPTS
    | typeof CHAT_ACTIONS.GOTO_SETTINGS_MCP
    | typeof CHAT_ACTIONS.GOTO_MODEL_SETTINGS
    | typeof CHAT_ACTIONS.GOTO_MODELS_DOWNLOAD
    | typeof CHAT_ACTIONS.RESET_PRESETS
    | typeof CHAT_ACTIONS.NEW_PRESET
    | typeof CHAT_ACTIONS.APPLY_PRESET
    | typeof CHAT_ACTIONS.REPLACE_PRESET
    | typeof CHAT_ACTIONS.RENAME_PRESET
    | typeof CHAT_ACTIONS.REMOVE_PRESET
    | typeof CHAT_ACTIONS.SUBMIT_PRESET_EDITOR
    | typeof CHAT_ACTIONS.CANCEL_PRESET_EDITOR
    | typeof CHAT_ACTIONS.REVIEW_PRESET_EDITOR
    | typeof CHAT_ACTIONS.RESTORE_PARAMETER_DEFAULTS
    | typeof CHAT_ACTIONS.OPEN_MODEL_DETAIL;

const exportCurrentConversationIfIdle = (host: ChatShellActionsHost): void => {
    const conversationId = host.conversation.currentId();
    if (conversationId !== null && host.conversation.isExecuting(conversationId)) {
        return;
    }
    host.conversation.export(null);
};

const createChatShellActionHandlers = (host: ChatShellActionsHost): Record<ChatShellActionId, ChatActionHandler> => {
    return {
        [CHAT_ACTIONS.NEW_CONVERSATION]: (actionElement) => {
            host.conversation.actions.handleNewConversationClick(actionElement);
            host.composer.requireInput().focus({ preventScroll: true });
        },
        ...createMappedActionHandlers<Extract<ChatShellActionId, typeof CHAT_ACTIONS.TOGGLE_SIDEBAR | typeof CHAT_ACTIONS.TOGGLE_FAVORITES_AT_TOP | typeof CHAT_ACTIONS.TOGGLE_CONFIGURATION | typeof CHAT_ACTIONS.OPEN_FILES_FOLDER_SETTINGS | typeof CHAT_ACTIONS.OPEN_MEMORY_PROFILE | typeof CHAT_ACTIONS.EXPORT_CONVERSATION | typeof CHAT_ACTIONS.GOTO_PROMPTS | typeof CHAT_ACTIONS.GOTO_SETTINGS_MCP | typeof CHAT_ACTIONS.GOTO_MODELS_DOWNLOAD | typeof CHAT_ACTIONS.RESTORE_PARAMETER_DEFAULTS>>({
            [CHAT_ACTIONS.TOGGLE_SIDEBAR]: () => host.presentation.toggleSidebar(),
            [CHAT_ACTIONS.TOGGLE_FAVORITES_AT_TOP]: () => host.presentation.toggleFavoritesAtTop(),
            [CHAT_ACTIONS.TOGGLE_CONFIGURATION]: () => host.configuration.toggle(),
            [CHAT_ACTIONS.OPEN_FILES_FOLDER_SETTINGS]: () => host.configuration.openTab('files'),
            [CHAT_ACTIONS.OPEN_MEMORY_PROFILE]: () => host.configuration.openMemoryProfile(),
            [CHAT_ACTIONS.EXPORT_CONVERSATION]: () => exportCurrentConversationIfIdle(host),
            [CHAT_ACTIONS.GOTO_PROMPTS]: () => host.toolbar.openPrompts(),
            [CHAT_ACTIONS.GOTO_SETTINGS_MCP]: () => host.navigation.navigateWithQuery('settings', { tab: 'mcp' }),
            [CHAT_ACTIONS.GOTO_MODELS_DOWNLOAD]: () => host.navigation.navigateWithQuery('models', { action: MODELS_ACTION_DOWNLOAD_MODEL }),
            [CHAT_ACTIONS.RESTORE_PARAMETER_DEFAULTS]: () => host.execution.run('chat:restoreParameterDefaultsAction', () => host.configuration.restoreDefaults())
        }),
        [CHAT_ACTIONS.ADD_MEMORY]: (element) => host.configuration.memoryAction(element),
        [CHAT_ACTIONS.VIEW_MEMORY]: (element) => host.configuration.memoryAction(element),
        [CHAT_ACTIONS.EDIT_MEMORY]: (element) => host.configuration.memoryAction(element),
        [CHAT_ACTIONS.MANAGE_MEMORY]: (element) => host.configuration.memoryAction(element),
        [CHAT_ACTIONS.DELETE_MEMORY]: (element) => host.configuration.memoryAction(element),
        [CHAT_ACTIONS.EDIT_MEMORY_OBSERVATION]: (element) => host.configuration.memoryAction(element),
        [CHAT_ACTIONS.DELETE_MEMORY_OBSERVATION]: (element) => host.configuration.memoryAction(element),
        [CHAT_ACTIONS.EDIT_MEMORY_RELATION]: (element) => host.configuration.memoryAction(element),
        [CHAT_ACTIONS.DELETE_MEMORY_RELATION]: (element) => host.configuration.memoryAction(element),
        [CHAT_ACTIONS.RESET_PRESETS]: () => host.configuration.resetPresets(),
        [CHAT_ACTIONS.NEW_PRESET]: () => host.configuration.newPreset(),
        [CHAT_ACTIONS.APPLY_PRESET]: (actionElement) => host.configuration.applyPreset(actionElement),
        [CHAT_ACTIONS.REPLACE_PRESET]: (actionElement) => host.configuration.replacePreset(actionElement),
        [CHAT_ACTIONS.RENAME_PRESET]: (actionElement) => host.configuration.renamePreset(actionElement),
        [CHAT_ACTIONS.REMOVE_PRESET]: (actionElement) => host.configuration.removePreset(actionElement),
        [CHAT_ACTIONS.SUBMIT_PRESET_EDITOR]: () => host.configuration.submitPresetEditor(),
        [CHAT_ACTIONS.CANCEL_PRESET_EDITOR]: () => host.configuration.cancelPresetEditor(),
        [CHAT_ACTIONS.REVIEW_PRESET_EDITOR]: () => host.configuration.reviewPresetEditor(),
        [CHAT_ACTIONS.GOTO_MODEL_SETTINGS]: () => {
            const modelId = host.configuration.modelDetailId();
            if (modelId) host.navigation.navigate(buildModelDetailRoute(modelId, { tab: 'parameters' }));
        },
        [CHAT_ACTIONS.OPEN_MODEL_DETAIL]: (actionElement) => {
            const modelId = toTrimmedString(host.presentation.actionData(actionElement, 'model-id'));
            if (modelId) host.navigation.navigate(buildModelDetailRoute(modelId));
        }
    };
};

export { createChatShellActionHandlers };
