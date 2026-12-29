/* SoAI - Localized image request and runtime failure causes [frontend/assets/ts/core/models/imageErrorPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { readApiErrorField } from '@core/apiError.ts';
import { readApiErrorDetail, readApiErrorParameter } from '@core/api/errorPayloads.ts';
import { i18n } from '@core/i18n/index.ts';
import { formatBytes } from '@core/primitives/byteSize.ts';
import { isArray, isFiniteInteger, isFiniteNumber } from '@core/typeGuards.ts';

const formatCount = <T>(value: T): string | null => (isFiniteInteger(value) && Number.isSafeInteger(value) && value >= 0 ? i18n.formatNumber(value) : null);

const formatValue = <T>(value: T): string | null => {
    if (isFiniteNumber(value)) return i18n.formatNumber(value);
    return typeof value === 'string' || typeof value === 'boolean' ? String(value) : null;
};

const formatSize = (width: string | null, height: string | null): string | null => (width === null || height === null ? null : `${width}×${height}`);

const formatSizes = <T>(value: T): string | null => {
    if (!isArray(value) || value.length === 0) return null;
    const sizes: string[] = [];
    for (const entry of value) {
        const size = formatSize(formatCount(readApiErrorField(entry, 'width')), formatCount(readApiErrorField(entry, 'height')));
        if (size === null) return null;
        sizes.push(size);
    }
    return sizes.join(', ');
};

const resolveParameterMessage = <T>(failure: T, field: string): string => {
    const choices = readApiErrorDetail(failure, 'allowed_values');
    if (isArray(choices) && choices.length > 0) {
        const values = choices.map(formatValue);
        if (values.every((value) => value !== null)) return i18n.t('models.imageErrors.parameterChoices', { field, values: values.join(', ') });
    }
    const minimum = formatValue(readApiErrorDetail(failure, 'minimum'));
    const maximum = formatValue(readApiErrorDetail(failure, 'maximum'));
    if (minimum !== null && maximum !== null) return i18n.t('models.imageErrors.parameterRange', { field, minimum, maximum });
    return i18n.t('models.imageErrors.fieldInvalid', { field });
};

const formatMaskedSize = <T>(failure: T): string | null => formatSize(formatCount(readApiErrorDetail(failure, 'width')), formatCount(readApiErrorDetail(failure, 'height')));

const resolveSizeMessage = <T>(failure: T): string | null => {
    const sizes = formatSizes(readApiErrorDetail(failure, 'allowed_sizes'));
    if (sizes !== null) return i18n.t('models.imageErrors.sizesAllowed', { sizes });
    const minimumWidth = formatCount(readApiErrorDetail(failure, 'minimum_width'));
    const maximumWidth = formatCount(readApiErrorDetail(failure, 'maximum_width'));
    const minimumHeight = formatCount(readApiErrorDetail(failure, 'minimum_height'));
    const maximumHeight = formatCount(readApiErrorDetail(failure, 'maximum_height'));
    if (minimumWidth !== null && maximumWidth !== null && minimumHeight !== null && maximumHeight !== null) return i18n.t('models.imageErrors.sizeGrid', { minimumWidth, maximumWidth, minimumHeight, maximumHeight });
    const size = formatMaskedSize(failure);
    return size === null ? null : i18n.t('models.imageErrors.maskSize', { size });
};

const resolveInputLimitMessage = <T>(failure: T): string => {
    const type = readApiErrorDetail(failure, 'limit_type');
    if (type === 'source_pixels') {
        const limit = formatCount(readApiErrorDetail(failure, 'maximum_source_pixels'));
        if (limit !== null) return i18n.t('models.imageErrors.sourcePixelLimit', { limit });
    }
    if (type === 'source_bytes' || type === 'execution_bytes') {
        const bytes = readApiErrorDetail(failure, 'maximum_bytes');
        if (isFiniteInteger(bytes) && Number.isSafeInteger(bytes) && bytes > 0) {
            const limit = formatBytes(bytes);
            return type === 'source_bytes' ? i18n.t('models.imageErrors.sourceByteLimit', { limit }) : i18n.t('models.imageErrors.preparedByteLimit', { limit });
        }
    }
    if (type === 'execution_pixels') {
        const limit = formatCount(readApiErrorDetail(failure, 'maximum_pixels'));
        if (limit !== null) return i18n.t('models.imageErrors.preparedPixelLimit', { limit });
    }
    return i18n.t('models.imageErrors.inputTooLarge');
};

const resolveImageErrorMessage = <T>(failure: T): string | null => {
    const reason = readApiErrorDetail(failure, 'reason');
    if (typeof reason !== 'string') return null;
    const field = readApiErrorParameter(failure) ?? '';
    const index = formatCount(readApiErrorDetail(failure, 'index')) ?? '';
    switch (reason) {
        case 'image_admission_busy':
            return i18n.t('models.imageErrors.admissionBusy');
        case 'image_capacity_timeout':
            return i18n.t('models.imageErrors.capacityTimeout');
        case 'image_backend_unavailable':
            return i18n.t('models.imageErrors.backendUnavailable');
        case 'image_backend_not_installed':
            return i18n.t('models.imageErrors.backendNotInstalled');
        case 'image_backend_unqualified':
            return i18n.t('models.imageErrors.backendUnqualified');
        case 'image_contract_changed':
            return i18n.t('models.imageErrors.contractChanged');
        case 'image_contract_invalid':
            return i18n.t('models.imageErrors.contractInvalid');
        case 'image_execution_failed':
            return i18n.t('models.imageErrors.executionFailed');
        case 'image_response_invalid':
            return i18n.t('models.imageErrors.responseInvalid');
        case 'image_backend_disconnected':
            return i18n.t('models.imageErrors.backendDisconnected');
        case 'image_output_too_large':
            return i18n.t('models.imageErrors.outputTooLarge');
        case 'image_tokenizer_cleanup_incomplete':
            return i18n.t('plugins.errors.backendCancellationCleanupFailed');
        case 'image_tokenizer_unavailable':
            return i18n.t('models.imageErrors.tokenizerUnavailable');
        case 'image_deadline_expired':
            return i18n.t('models.imageErrors.deadlineExpired');
        case 'model_output_retention_exceeded':
            return i18n.t('models.imageErrors.streamSizeLimit');
        case 'image_request_field_missing':
            return i18n.t('models.imageErrors.fieldMissing', { field });
        case 'image_request_field_unexpected':
            return i18n.t('models.imageErrors.fieldUnexpected', { field });
        case 'image_request_field_null':
        case 'image_request_field_invalid':
            return i18n.t('models.imageErrors.fieldInvalid', { field });
        case 'image_parameter_unknown':
            return i18n.t('models.imageErrors.parameterUnsupported', { field });
        case 'image_parameter_invalid':
            return resolveParameterMessage(failure, field);
        case 'image_prompt_invalid':
            return i18n.t('models.imageErrors.promptInvalid');
        case 'image_prompt_too_long': {
            const actual = formatCount(readApiErrorDetail(failure, 'actual_tokens'));
            const limit = formatCount(readApiErrorDetail(failure, 'token_limit'));
            return actual !== null && limit !== null ? i18n.t('models.imageErrors.promptTooLong', { actual, limit }) : null;
        }
        case 'image_size_unsupported':
            return resolveSizeMessage(failure);
        case 'image_reference_count_unsupported': {
            const minimum = formatCount(readApiErrorDetail(failure, 'minimum_count'));
            const maximum = formatCount(readApiErrorDetail(failure, 'maximum_count'));
            return minimum !== null && maximum !== null ? i18n.t('models.imageErrors.referenceCount', { minimum, maximum }) : null;
        }
        case 'image_mask_size_unsupported': {
            const size = formatMaskedSize(failure);
            return size === null ? null : i18n.t('models.imageErrors.maskSizeUnsupported', { size });
        }
        case 'image_mask_unsupported':
            return i18n.t('models.imageErrors.maskUnsupported');
        case 'image_mask_required':
            return i18n.t('models.imageErrors.maskRequired');
        case 'image_alpha_unsupported':
            return i18n.t('models.imageErrors.inputAlpha', { index });
        case 'image_format_unsupported':
            return i18n.t('models.imageErrors.inputFormat', { index });
        case 'image_input_too_large':
            return resolveInputLimitMessage(failure);
        case 'image_input_preparation_unavailable':
            return i18n.t('models.imageErrors.preparationUnavailable');
        case 'image_input_not_found':
            return i18n.t('models.imageErrors.inputNotFound');
        case 'request_id_expired':
            return i18n.t('models.imageErrors.requestIdentityExpired');
        case 'request_id_clock_skew':
            return i18n.t('models.imageErrors.requestClockSkew');
        case 'stale_runtime_context':
            return i18n.t('models.imageErrors.staleRuntime');
        case 'history_cursor_invalid':
            return i18n.t('models.imageErrors.historyCursor');
        case 'source_output_unsupported':
        case 'source_output_unavailable':
        case 'source_output_not_saved':
            return i18n.t('models.imageErrors.sourceOutputUnavailable');
        case 'source_output_mismatch':
            return i18n.t('models.imageErrors.sourceOutputMismatch');
        case 'translation_unavailable':
        case 'translation_incomplete':
        case 'translation_not_english':
        case 'translation_item_unavailable':
            return i18n.t('models.imageErrors.translationUnavailable');
        case 'translation_prompt_mismatch':
            return i18n.t('models.imageErrors.translationPromptMismatch');
        case 'translation_unsupported':
            return i18n.t('models.imageErrors.translationUnsupported');
        case 'image_model_not_local':
        case 'image_model_unavailable':
            return i18n.t('models.imageErrors.modelNotLocal');
        case 'model_assets_incomplete':
            return i18n.t('models.imageErrors.modelAssetsIncomplete');
        case 'backend_port_in_use':
            return i18n.t('models.imageErrors.backendPortInUse');
        case 'provider_stream_idle':
            return i18n.t('models.imageErrors.providerStreamStopped');
        case 'provider_stream_timeout':
            return i18n.t('chat.stream.errors.providerStreamTimeout');
        case 'response_delivery_timeout':
            return i18n.t('chat.stream.errors.responseDeliveryTimeout');
        default:
            return null;
    }
};

export { resolveImageErrorMessage };
