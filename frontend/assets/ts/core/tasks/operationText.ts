/* SoAI - Shared tasks operation text [frontend/assets/ts/core/tasks/operationText.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { toTrimmedString } from '@core/normalize.ts';
import type { TaskOperationEntry, TaskOperationMeta } from '@core/tasks/protocols.ts';
import { readRequiredTrimmedStringMessageValue } from '@core/types/payloadValueReaders.ts';
import { resolveEditionTaskOperationLabel } from '@core/tasks/editionTaskCatalog.ts';

const resolveTaskOperationMeta = (operation: { meta?: TaskOperationMeta | undefined }): TaskOperationMeta => {
    return operation.meta ?? {};
};

const resolveTaskOperationTypeLabelText = (source: string): string => {
    const type = readRequiredTrimmedStringMessageValue(source, 'Task operation requires a type');
    switch (type) {
        case 'audio-transcription':
            return i18n.t('taskManager.badges.audioTranscription');
        case 'audio-translation':
            return i18n.t('taskManager.badges.audioTranslation');
        case 'backend-install':
            return i18n.t('taskManager.badges.backendInstall');
        case 'backend-remove':
            return i18n.t('taskManager.badges.backendRemove');
        case 'backend-update':
            return i18n.t('taskManager.badges.backendUpdate');
        case 'backend-update-all':
            return i18n.t('taskManager.badges.backendUpdateAll');
        case 'background-job':
            return i18n.t('taskManager.badges.backgroundJob');
        case 'backup-create':
            return i18n.t('taskManager.badges.backupCreate');
        case 'backup-delete':
            return i18n.t('taskManager.badges.backupDelete');
        case 'backup-restore':
            return i18n.t('taskManager.badges.backupRestore');
        case 'backup-verify':
            return i18n.t('taskManager.badges.backupVerify');
        case 'file-explorer-op':
            return i18n.t('taskManager.badges.fileExplorerUpload');
        case 'force-cleanup':
            return i18n.t('taskManager.badges.forceCleanup');
        case 'conversation-pdf-export':
            return i18n.t('chat.export.pdf.title');
        case 'chat-request':
            return i18n.t('taskManager.badges.chatRequest');
        case 'embedding':
            return i18n.t('taskManager.badges.embedding');
        case 'image-edit':
            return i18n.t('taskManager.badges.imageEdit');
        case 'image-generation':
            return i18n.t('taskManager.badges.imageGeneration');
        case 'image-variation':
            return i18n.t('taskManager.badges.imageVariation');
        case 'mcp-operation':
            return i18n.t('taskManager.badges.mcpOperation');
        case 'model-delete':
            return i18n.t('taskManager.badges.modelDelete');
        case 'model-discovery':
            return i18n.t('taskManager.badges.modelDiscovery');
        case 'model-download':
            return i18n.t('taskManager.badges.modelDownload');
        case 'plugin-clone':
            return i18n.t('taskManager.badges.pluginClone');
        case 'plugin-delete':
            return i18n.t('taskManager.badges.pluginDelete');
        case 'plugin-download':
            return i18n.t('taskManager.badges.pluginDownload');
        case 'plugin-upload':
            return i18n.t('taskManager.badges.pluginUpload');
        case 'rag-document-upload':
            return i18n.t('taskManager.badges.ragDocumentUpload');
        case 'rag-folder-scan':
            return i18n.t('taskManager.badges.ragFolderScan');
        case 'rag-search':
            return i18n.t('taskManager.badges.ragSearch');
        case 'rag-url-fetch':
            return i18n.t('taskManager.badges.ragUrlFetch');
        case 'soaibench':
            return i18n.t('hardware.modals.soaibenchRun.title');
        case 'software-update':
            return i18n.t('taskManager.badges.softwareUpdate');
        case 'text-translation':
            return i18n.t('taskManager.badges.textTranslation');
        case 'text-to-speech':
            return i18n.t('taskManager.badges.textToSpeech');
        case 'wallpaper-update':
            return i18n.t('taskManager.badges.wallpaperUpdate');
        case 'web-fetch':
            return i18n.t('taskManager.badges.webFetch');
        case 'web-search':
            return i18n.t('taskManager.badges.webSearch');
    }
    const label = resolveEditionTaskOperationLabel(type);
    if (!label) {
        throw new Error(`Task operation type is not mapped: ${type}`);
    }
    return label;
};

const resolveTaskOperationLabelText = (operation: TaskOperationEntry): string => {
    const meta = resolveTaskOperationMeta(operation);
    if (operation.type === 'soaibench') {
        const gpu = toTrimmedString(meta['gpuName']) || toTrimmedString(meta['deviceId']);
        const mode = meta['benchmarkMode'] === 'certified' ? i18n.t('hardware.modals.soaibenchHistory.certification.certified') : meta['benchmarkMode'] === 'quick' ? i18n.t('hardware.modals.soaibenchHistory.certification.quick') : '';
        const profile = meta['profile'] === 'stress' ? i18n.t('hardware.modals.soaibenchHistory.profiles.stress') : meta['profile'] === 'standard' ? i18n.t('hardware.modals.soaibenchHistory.profiles.standard') : '';
        return [resolveTaskOperationTypeLabelText(operation.type), gpu, mode, profile].filter(Boolean).join(' · ');
    }
    const displayName = toTrimmedString(meta['displayName']);
    if (displayName) {
        return displayName;
    }
    if (operation.type === 'image-edit' && meta['operation'] === 'image_upscale') {
        return i18n.t('taskManager.badges.imageUpscale');
    }
    if (operation.type === 'model-download') {
        const modelId = toTrimmedString(meta['modelId']);
        if (modelId) {
            return [modelId, toTrimmedString(meta['quantization'])].filter(Boolean).join(' · ');
        }
    }
    return resolveTaskOperationTypeLabelText(operation.type);
};

const resolveTaskOperationDetailText = (operation: TaskOperationEntry): string => {
    const meta = resolveTaskOperationMeta(operation);
    if (operation.type === 'software-update') {
        const message = toTrimmedString(meta['statusMessage']);
        const details = toTrimmedString(meta['details']);
        if (message || details) return [message, details].filter(Boolean).join(' · ');
    }
    const fields: readonly string[] = ['details', 'statusMessage', 'conversationTitle', 'model', 'universalId', 'url'];
    for (const field of fields) {
        const value = toTrimmedString(meta[field]);
        if (value) {
            return resolveTaskPhaseText(value);
        }
    }
    const pluginName = toTrimmedString(operation.pluginName);
    if (pluginName) {
        return pluginName;
    }
    return resolveTaskOperationLabelText(operation);
};

const resolveTaskPhaseText = (message: string): string => {
    switch (message) {
        case 'transfer.phase.hashing':
            return i18n.t('models.phases.transferHashing');
        case 'transfer.phase.replaying':
            return i18n.t('models.phases.transferReplaying');
        case 'transfer.phase.downloading':
            return i18n.t('models.phases.transferDownloading');
        case 'transfer.phase.verifying':
            return i18n.t('models.phases.transferVerifying');
        case 'ollama.phase.service_preparation':
            return i18n.t('models.phases.ollamaServicePreparation');
        case 'ollama.phase.pull_streaming':
            return i18n.t('models.phases.ollamaPullStreaming');
        case 'ollama.phase.terminal_confirmation':
            return i18n.t('models.phases.ollamaTerminalConfirmation');
        case 'ollama.phase.target_verification':
            return i18n.t('models.phases.ollamaTargetVerification');
        case 'ollama.phase.cache_publication':
            return i18n.t('models.phases.ollamaCachePublication');
        case 'ollama.phase.cleanup_failed':
            return i18n.t('models.errors.ollamaPullCleanupFailed');
        case 'ollama.phase.cleanup':
            return i18n.t('models.phases.ollamaCleanup');
        default:
            return message;
    }
};

const resolveTaskOperationFailureText = (operation: 'pluginTask' | 'pluginStop'): string => {
    switch (operation) {
        case 'pluginTask':
            return i18n.t('taskManager.errors.pluginTaskFailed');
        case 'pluginStop':
            return i18n.t('taskManager.errors.pluginStopFailed');
    }
};

export { resolveTaskPhaseText, resolveTaskOperationDetailText, resolveTaskOperationFailureText, resolveTaskOperationLabelText, resolveTaskOperationMeta, resolveTaskOperationTypeLabelText };
