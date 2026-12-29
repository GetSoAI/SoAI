/* SoAI - Logo source validation and bounded asset loading [frontend/assets/ts/core/branding/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { BrandingDescriptor, BrandVariant, LogoType, Theme } from '@core/branding/types.ts';
import { resolveAssetPath } from '@core/assetPaths.ts';
import type { DomApi } from '@core/dom/actions/types.ts';
import { createAbortError, runWithAbortSignalScope, throwIfAborted } from '@core/errors/abort.ts';
import { withAbortableTimeout } from '@core/primitives/withAbortableTimeout.ts';
import { getCoreTimeout } from '@core/runtime/runtimeContext.ts';

const resolveBrandVariantOverride = (variant: string | null): BrandVariant | null => {
    if (variant === null || variant === '') return null;
    if (variant === 'standard' || variant === 'product') return variant;
    throw new Error(`Branding received invalid variant: ${variant}`);
};

const resolveBrandTheme = (theme: string | undefined, getCurrentTheme: () => Theme): Theme => {
    if (theme === undefined) return getCurrentTheme();
    if (theme === 'dark' || theme === 'light') return theme;
    throw new Error(`Branding received invalid theme: ${theme}`);
};

const resolveBrandLogoType = (logoType: string): LogoType => {
    if (logoType === 'small' || logoType === 'ui') return logoType;
    throw new Error(`Branding received invalid logo type: ${logoType}`);
};

const preloadBrandImage = (source: string, signal: AbortSignal): Promise<HTMLImageElement> =>
    withAbortableTimeout(
        (deadlineSignal) =>
            runWithAbortSignalScope(
                [signal, deadlineSignal],
                (loadSignal) =>
                    new Promise<HTMLImageElement>((resolve, reject) => {
                        throwIfAborted(loadSignal);
                        const image = new Image();
                        const cleanup = (): void => {
                            image.onload = null;
                            image.onerror = null;
                            loadSignal.removeEventListener('abort', onAbort);
                        };
                        const onAbort = (): void => {
                            cleanup();
                            reject(createAbortError());
                        };
                        image.onload = (): void => {
                            cleanup();
                            resolve(image);
                        };
                        image.onerror = (): void => {
                            cleanup();
                            reject(new Error('Logo image could not be loaded'));
                        };
                        loadSignal.addEventListener('abort', onAbort, { once: true });
                        image.src = source;
                    })
            ),
        { timeoutMs: getCoreTimeout('CORE_MODULES'), timeoutMessage: 'Logo image loading timed out' }
    );

const detectCurrentBrandTheme = (domApi: DomApi): Theme => {
    const documentElement = domApi.getDocumentElement();
    if (domApi.hasClass(documentElement, 'theme-light')) return 'light';
    if (domApi.hasClass(documentElement, 'theme-dark')) return 'dark';
    if (domApi.hasClass(domApi.getBody(), 'theme-light')) return 'light';
    return 'dark';
};

const resolveBrandLogoPath = (descriptor: BrandingDescriptor, type: LogoType, theme: Theme, variant: BrandVariant): string => {
    const config = descriptor.logos[variant][type];
    const rawPath = theme === 'light' ? config.light : config.dark;
    const resolved = resolveAssetPath(rawPath);
    if (!resolved) throw new Error(`Branding logo path resolution failed: ${rawPath}`);
    return resolved;
};

export { detectCurrentBrandTheme, preloadBrandImage, resolveBrandLogoPath, resolveBrandLogoType, resolveBrandTheme, resolveBrandVariantOverride };
