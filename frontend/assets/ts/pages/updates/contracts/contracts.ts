/* SoAI - Updates page boundary contracts [frontend/assets/ts/pages/updates/contracts/contracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { UpdatesEditionContribution } from '@core/edition/updatesContribution.ts';
import type { CatalogStore } from '@features/catalog/public.ts';
import type { OperationType, RestartOverlayShowOptions } from '@features/overlays/public.ts';

interface RestartOverlayService {
    show(value: OperationType, options?: RestartOverlayShowOptions): void;
}

interface UpdatesPageDependencies {
    catalogStore: CatalogStore;
    restartOverlay: RestartOverlayService;
    product: UpdatesEditionContribution | null;
}

export { type UpdatesPageDependencies, type RestartOverlayService };
