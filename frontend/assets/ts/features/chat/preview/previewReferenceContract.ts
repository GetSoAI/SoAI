/* SoAI - Canonical WebUI preview reference contract values [frontend/assets/ts/features/chat/preview/previewReferenceContract.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isAllowedStringValue } from '@core/types/payloadValueReaders.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import type { ContentPreviewReferenceType, PreviewContractReasonCode } from '@features/chat/contentPreviewContracts.ts';

const PREVIEW_REFERENCE_TYPES: readonly ContentPreviewReferenceType[] = ['absolute_path', 'virtual_path', 'remote_url'];
const PREVIEW_CONTRACT_REASON_CODES: readonly PreviewContractReasonCode[] = ['missing_preview_reference', 'noncanonical_reference_syntax', 'absolute_path_preview_scope_unavailable', 'invalid_remote_url', 'invalid_absolute_path_reference', 'invalid_virtual_path_reference'];

const isContentPreviewReferenceType = (value: JsonValue | null | undefined): value is ContentPreviewReferenceType => isAllowedStringValue(value, PREVIEW_REFERENCE_TYPES);

const isPreviewContractReasonCode = (value: JsonValue | null | undefined): value is PreviewContractReasonCode => isAllowedStringValue(value, PREVIEW_CONTRACT_REASON_CODES);

export { PREVIEW_CONTRACT_REASON_CODES, PREVIEW_REFERENCE_TYPES, isContentPreviewReferenceType, isPreviewContractReasonCode };
