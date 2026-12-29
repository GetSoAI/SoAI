/* SoAI - Studio removals that animate before their container commits [frontend/assets/ts/pages/studio/services/exitMotionDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { cancelReorderExit, playReorderExit } from '@core/animations/reorderMotion.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';

const exitsByContainer = new WeakMap<HTMLElement, readonly HTMLElement[]>();

const releaseExit = (element: HTMLElement): void => {
    cancelReorderExit(element);
    element.inert = false;
};

const commitAfterStudioExit = (host: Pick<StudioPageHost, 'run' | 'isCurrent'>, container: HTMLElement, departing: readonly HTMLElement[], commit: () => void): void => {
    const exits = [...departing];
    for (const element of exitsByContainer.get(container) ?? []) {
        if (departing.includes(element)) continue;
        if (departing.some((ancestor) => ancestor.contains(element))) exits.push(element);
        else releaseExit(element);
    }
    exitsByContainer.set(container, exits);
    const settle = (): void => {
        exitsByContainer.delete(container);
        commit();
        exits.forEach(releaseExit);
    };
    const exit = container.ownerDocument.visibilityState === 'hidden' ? null : playReorderExit(container, departing);
    if (exit === null) {
        settle();
        return;
    }
    for (const element of departing) element.inert = true;
    host.run('StudioExitMotion', async () => {
        await exit;
        if (exitsByContainer.get(container) === exits && host.isCurrent()) settle();
    });
};

export { commitAfterStudioExit };
