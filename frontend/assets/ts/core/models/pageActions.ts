/* SoAI - Shared models page actions [frontend/assets/ts/core/models/pageActions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const MODELS_ACTION_ADD_PROVIDER = 'add-provider';
const MODELS_ACTION_DELETE_PROVIDER = 'delete-provider';
const MODELS_ACTION_DOWNLOAD_MODEL = 'download-model';
const MODELS_ACTION_MANAGE_PROVIDERS = 'manage-providers';
const MODELS_ACTION_MANAGE_VIRTUAL_MODELS = 'manage-virtual-models';
const MODELS_ACTION_METRIC_BADGE = 'models.metricBadge';
const MODELS_ACTION_OPEN_METRICS = 'open-metrics';
const MODELS_ACTION_OPEN_PROVIDER_TAB = 'open-provider-tab';

const canConfigureModels = (actions: ReadonlySet<string>): boolean => actions.has('MODEL_READ') && (actions.has('MODEL_ADMIN') || (actions.has('PLUGIN_READ') && actions.has('PLUGIN_ADMIN')));

export { canConfigureModels, MODELS_ACTION_ADD_PROVIDER, MODELS_ACTION_DELETE_PROVIDER, MODELS_ACTION_DOWNLOAD_MODEL, MODELS_ACTION_MANAGE_PROVIDERS, MODELS_ACTION_MANAGE_VIRTUAL_MODELS, MODELS_ACTION_METRIC_BADGE, MODELS_ACTION_OPEN_METRICS, MODELS_ACTION_OPEN_PROVIDER_TAB };
