/* SoAI - Presented element demand from mount, document and viewport visibility [frontend/assets/ts/core/lifecycle/presentedElement.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { CleanupStack } from '@core/lifecycle/cleanupStack.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import type { PageMountScope } from '@core/routing/router/types.ts';

interface PresentedElementObserver {
    setEnabled(enabled: boolean): void;
    dispose(): void;
}

const observePresentedElement = (element: HTMLElement, mount: { presentation: Pick<PageMountScope['presentation'], 'isVisible' | 'subscribe'>; admission: Pick<PageMountScope['admission'], 'isActive'> } | null, onChange: (presented: boolean) => void, enabled = true): PresentedElementObserver => {
    const document = element.ownerDocument;
    const window = document.defaultView;
    if (!window) throw new Error('Presented element requires a document window');
    const cleanup = new CleanupStack({ logError: (message, error) => errorHandler.warn('PresentedElement', message, error) });
    const controller = new AbortController();
    let intersecting = false;
    let lifecycleActive = true;
    let presented = false;
    let disposed = false;
    const synchronize = (): void => {
        const next = !disposed && enabled && lifecycleActive && document.visibilityState === 'visible' && element.isConnected && (!mount || (mount.admission.isActive() && mount.presentation.isVisible())) && intersecting;
        if (next === presented) return;
        presented = next;
        onChange(next);
    };
    const observer = new window.IntersectionObserver(
        (entries) => {
            if (disposed) return;
            const entry = entries.findLast((candidate) => candidate.target === element);
            if (!entry) return;
            intersecting = entry.isIntersecting && entry.intersectionRect.width > 0 && entry.intersectionRect.height > 0;
            synchronize();
        },
        { threshold: [0, 0.001] }
    );
    try {
        cleanup.add(() => controller.abort());
        cleanup.add(() => observer.disconnect());
        if (mount) cleanup.add(mount.presentation.subscribe(synchronize));
        document.addEventListener('visibilitychange', synchronize, { signal: controller.signal });
        const withdraw = (): void => {
            lifecycleActive = false;
            synchronize();
        };
        const resume = (): void => {
            lifecycleActive = true;
            synchronize();
        };
        window.addEventListener('pagehide', withdraw, { signal: controller.signal });
        window.addEventListener('pageshow', resume, { signal: controller.signal });
        document.addEventListener('freeze', withdraw, { signal: controller.signal });
        document.addEventListener('resume', resume, { signal: controller.signal });
        observer.observe(element);
    } catch (error) {
        cleanup.dispose();
        throw error;
    }
    return {
        setEnabled: (value) => {
            enabled = value;
            synchronize();
        },
        dispose: () => {
            if (disposed) return;
            disposed = true;
            const failures: Error[] = [];
            runCleanupStepCollectingFailure(synchronize, failures);
            failures.push(...cleanup.dispose());
            throwCollectedCleanupFailures(failures);
        }
    };
};

export { observePresentedElement };
export type { PresentedElementObserver };
