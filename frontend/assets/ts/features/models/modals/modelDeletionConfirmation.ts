/* SoAI - Model deletion confirmation copy [frontend/assets/ts/features/models/modals/modelDeletionConfirmation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { formatLocalizedNumber } from '@core/localization/public.ts';
import { isFiniteNumber } from '@core/typeGuards.ts';

const LARGE_MODEL_DELETE_WARNING_BYTES = 50 * 1024 ** 3;

const localModelDeletionMessage = (model: string, sizeBytes: number | null | undefined): string => {
    if (isFiniteNumber(sizeBytes) && sizeBytes > LARGE_MODEL_DELETE_WARNING_BYTES) {
        const sizeGb = formatLocalizedNumber(sizeBytes / 1024 ** 3, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
        return i18n.t('models.confirmations.deleteLargeModelMessage', { model, sizeGb });
    }
    return i18n.t('models.confirmations.deleteModelMessage', { model });
};

export { localModelDeletionMessage };
