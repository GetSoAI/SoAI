/* SoAI - Manual plugin installation guidance [frontend/assets/ts/features/plugins/modals/downloadmanager/manualInstallation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { buildManualResourceMessage } from '@core/discovery/manualResourceMessage.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { toTrustedHtml } from '@core/security/public.ts';
import type { DownloadManagerHost, ManualPluginState } from '@features/plugins/modals/downloadmanager/contracts.ts';

interface ManualPluginRequestOptions {
    host: DownloadManagerHost;
    manualState: ManualPluginState;
    forceRefresh: boolean;
}

interface ManualPluginMessageOptions {
    host: DownloadManagerHost;
    descriptionElement: Element;
    sequence: number;
    isCurrentSequence: (sequence: number) => boolean;
    setCopyControlState: (pathValue: string) => void;
    setManualPluginPath: (details: ManualPluginState | null) => void;
    ensureManualPluginDetails: () => Promise<ManualPluginState | null>;
}

const ensureManualPluginDetails = async ({ host, manualState, forceRefresh = false }: ManualPluginRequestOptions): Promise<ManualPluginState | null> => {
    if (!host.session.isAdmin()) {
        return null;
    }
    if (manualState.loaded && !forceRefresh) {
        return manualState;
    }
    if (manualState.promise) {
        return manualState.promise;
    }

    manualState.loading = true;
    manualState.error = null;

    manualState.promise = (async (): Promise<ManualPluginState | null> => {
        try {
            const payload = await host.execution.api.plugins.manualInstall();
            if (!host.session.isAdmin()) {
                manualState.loaded = false;
                manualState.pluginsPath = '';
                manualState.resolvedPath = '';
                return null;
            }
            manualState.pluginsPath = payload.configuredPath;
            manualState.resolvedPath = payload.resolvedPath;
            manualState.loaded = true;
            manualState.error = null;
            return manualState;
        } catch (error) {
            const runtimeError = ensureError(error);
            errorHandler.error('DownloadManager', 'Failed to load manual plugin configuration', runtimeError);
            manualState.loaded = false;
            manualState.error = runtimeError;
            throw runtimeError;
        } finally {
            manualState.loading = false;
            manualState.promise = null;
        }
    })();

    return manualState.promise;
};

const updateManualPluginMessage = async ({ host, descriptionElement, sequence, isCurrentSequence, setCopyControlState, setManualPluginPath, ensureManualPluginDetails }: ManualPluginMessageOptions): Promise<void> => {
    host.view.updateText(descriptionElement, i18n.t('plugins.modal.addPlugin.manualLoading'));
    setCopyControlState('');
    setManualPluginPath(null);

    try {
        const details = await ensureManualPluginDetails();
        if (!isCurrentSequence(sequence)) {
            return;
        }
        if (details) {
            const message = buildManualResourceMessage({
                sanitizeHtml: host.session.sanitizeHtml,
                folderPath: details.pluginsPath,
                defaultFolderName: i18n.t('plugins.labels.defaultFolderName'),
                resolvedPath: details.resolvedPath,
                renderDescription: (pluginsFolder) => i18n.t('plugins.modal.addPlugin.manualDescription', { pluginsFolder }),
                renderDescriptionWithResolvedPath: ({ folder, resolvedPath }) =>
                    i18n.t('plugins.modal.addPlugin.manualDescriptionWithResolvedPath', {
                        pluginsFolder: folder,
                        resolvedPath
                    })
            });
            host.view.updateHTML(descriptionElement, toTrustedHtml(message));
            setManualPluginPath(details);
            return;
        }
        host.view.updateText(descriptionElement, i18n.t('plugins.modal.addPlugin.manualError'));
    } catch (error) {
        if (!isCurrentSequence(sequence)) {
            return;
        }
        const runtimeError = ensureError(error);
        errorHandler.error('DownloadManager', 'Failed to update manual plugin message', runtimeError);
        host.view.updateText(descriptionElement, i18n.t('plugins.modal.addPlugin.manualError'));
    }
};

export { ensureManualPluginDetails, updateManualPluginMessage };
