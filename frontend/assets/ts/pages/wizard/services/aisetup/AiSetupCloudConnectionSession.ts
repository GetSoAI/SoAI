/* SoAI - Wizard AI setup cloud provider connection [frontend/assets/ts/pages/wizard/services/aisetup/AiSetupCloudConnectionSession.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getApiClient } from '@core/api/service.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { claimErrorReporting } from '@core/errors/reportingOwnership.ts';
import { resolveProviderSetupErrorMessage } from '@core/models/providerSetupErrors.ts';
import { showOperationFailureNotification } from '@core/ui/notifications/operationFailure.ts';
import { showNotification } from '@core/ui/notifications/notifications.ts';
import type { AiSetupState } from '@core/storage/aisetup/aiSetupTypes.ts';
import type { PluginRecord } from '@core/types/pluginTypes.ts';
import { requireCatalogStore } from '@features/catalog/public.ts';
import { resolvePluginUnavailableReason, submitProviderForm, validateProviderForm, waitForModelCatalogChange, type ProviderFormField, type ProviderFormValues } from '@features/models/public.ts';
import { withProvider } from '@pages/wizard/services/aisetup/state.ts';

const GENERIC_PROVIDER_PLUGIN_NAME = 'external';

type ProviderDraft = Omit<ProviderFormValues, 'apiKey'>;

interface CloudConnectionState {
    connecting: boolean;
    connectingName: string;
    editing: boolean;
    error: { field: ProviderFormField | null; message: string } | null;
    draft: ProviderDraft;
}

interface AiSetupCloudConnectionSessionHost {
    updateSetup(update: (setup: AiSetupState) => AiSetupState): void;
    refreshModels(): Promise<void>;
    onChange(): void;
}

interface ProviderPluginAvailability {
    operational: PluginRecord[];
    unavailableReason: string | null;
}

const readProviderPluginAvailability = (): ProviderPluginAvailability => {
    const store = requireCatalogStore();
    const capable = store.getProviderCapable();
    const operational = capable.filter((plugin) => store.isProviderPluginOperational(plugin)).sort((left, right) => Number(right.name === GENERIC_PROVIDER_PLUGIN_NAME) - Number(left.name === GENERIC_PROVIDER_PLUGIN_NAME));
    return { operational, unavailableReason: operational.length > 0 ? null : resolvePluginUnavailableReason(capable[0] ?? null, 'provider') };
};

class AiSetupCloudConnectionSession {
    readonly #host: AiSetupCloudConnectionSessionHost;
    readonly #abortController = new AbortController();
    readonly state: CloudConnectionState = { connecting: false, connectingName: '', editing: false, error: null, draft: { pluginName: '', name: '', apiUrl: '', modelsFilter: '' } };

    constructor(host: AiSetupCloudConnectionSessionHost) {
        this.#host = host;
    }

    dispose(): void {
        this.#abortController.abort();
    }

    rememberDraft(draft: ProviderDraft): void {
        this.state.draft = { pluginName: draft.pluginName, name: draft.name, apiUrl: draft.apiUrl, modelsFilter: draft.modelsFilter };
    }

    edit(): void {
        this.state.editing = true;
        this.state.error = null;
        this.#host.onChange();
    }

    async connect(values: ProviderFormValues, presentation: { signal: AbortSignal; isFormCurrent(): boolean }): Promise<boolean> {
        if (this.state.connecting || this.#abortController.signal.aborted || !presentation.isFormCurrent() || presentation.signal.aborted) return false;
        this.rememberDraft(values);
        const store = requireCatalogStore();
        const validation = validateProviderForm(values, { getPluginByName: (name) => store.getPlugin(name), isProviderPluginOperational: (plugin) => store.isProviderPluginOperational(plugin) });
        if (validation.status === 'invalid') {
            this.state.error = { field: validation.field, message: validation.message };
            showNotification(validation.message, 'error', 6000);
            this.#host.onChange();
            return false;
        }
        this.state.connecting = true;
        this.state.connectingName = validation.payload.name;
        this.state.error = null;
        let creationConfirmed = false;
        try {
            this.#host.onChange();
            const outcome = await submitProviderForm({
                pluginName: validation.pluginName,
                payload: validation.payload,
                signal: this.#abortController.signal,
                addProvider: (pluginName, payload) => getApiClient().plugins.providers.add(pluginName, payload),
                waitForModelCatalogChange,
                onAccepted: ({ provider }) => {
                    if (!this.#abortController.signal.aborted) this.#host.updateSetup((setup) => withProvider(setup, { providerId: provider.id, providerName: provider.name ?? validation.payload.name, pluginName: validation.pluginName }));
                }
            });
            creationConfirmed = outcome.status === 'created' || outcome.acceptedResponse !== null;
            if (this.#abortController.signal.aborted) return false;
            if (outcome.status === 'failed' && outcome.acceptedResponse === null) {
                if (!presentation.signal.aborted && presentation.isFormCurrent() && !isAbortError(outcome.error)) showOperationFailureNotification({ error: outcome.error, notificationMessage: resolveProviderSetupErrorMessage(outcome.error), showNotification: (message, type) => showNotification(message, type, 6000) });
                this.#host.onChange();
                return false;
            }
            if (outcome.status === 'failed' && !presentation.signal.aborted) showNotification(i18n.t('models.errors.providerRefreshFailed'), 'warning', 6000);
            this.state.editing = false;
            await this.#host.refreshModels();
            return true;
        } catch (error) {
            const failure = ensureError(error);
            if (!this.#abortController.signal.aborted && !isAbortError(failure)) {
                if (claimErrorReporting(failure)) errorHandler.error('WizardAiSetup', 'Provider setup completion failed', failure);
                if (creationConfirmed && !presentation.signal.aborted) showNotification(i18n.t('models.errors.providerRefreshFailed'), 'warning', 6000);
            }
            return creationConfirmed;
        } finally {
            this.state.connecting = false;
            if (!this.#abortController.signal.aborted) this.#host.onChange();
        }
    }
}

export { AiSetupCloudConnectionSession, readProviderPluginAvailability };
export type { CloudConnectionState, ProviderDraft, ProviderPluginAvailability };
