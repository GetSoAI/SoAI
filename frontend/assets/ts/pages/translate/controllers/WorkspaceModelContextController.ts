/* SoAI - Translate model eligibility and runtime context [frontend/assets/ts/pages/translate/controllers/WorkspaceModelContextController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { TranslationContext } from '@core/api/contracts/translationContracts.ts';
import { LatestRequestController } from '@core/concurrency/latestRequest.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import type { WorkspaceHost } from '@pages/translate/controllers/workspaceDomain.ts';

type ModelContextHost = Pick<WorkspaceHost, 'api' | 'current' | 'notify' | 'report' | 'render'>;

class WorkspaceModelContextController {
    readonly #host: ModelContextHost;
    readonly #request = new LatestRequestController();
    #value: TranslationContext | null = null;
    #unavailable = false;

    constructor(host: ModelContextHost) {
        this.#host = host;
    }

    get value(): TranslationContext | null {
        return this.#value;
    }

    get unavailable(): boolean {
        return this.#unavailable;
    }

    async refresh(): Promise<void> {
        if (!this.#host.current()) return;
        await this.#request.runLatest(async (request) => {
            try {
                const context = await this.#host.api.translation.context({ signal: request.signal });
                if (!request.isCurrent() || !this.#host.current()) return;
                this.#value = context;
                this.#unavailable = false;
            } catch (error) {
                const failure = ensureError(error);
                if (!request.isCurrent() || !this.#host.current() || isAbortError(failure)) return;
                if (!this.#unavailable) this.#host.notify(i18n.t('translation.page.modelsUnavailable'), 'error');
                this.#unavailable = true;
                this.#host.report(failure);
            }
            this.#host.render();
        });
    }

    dispose(): void {
        this.#request.invalidate();
    }
}

export { WorkspaceModelContextController };
