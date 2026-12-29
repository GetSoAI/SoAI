/* SoAI - Document logo loading and theme ownership [frontend/assets/ts/core/branding/Branding.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { BRAND_VARIANTS, LOGO_TYPES } from '@core/branding/constants.ts';
import { detectCurrentBrandTheme, preloadBrandImage, resolveBrandLogoPath, resolveBrandLogoType, resolveBrandTheme, resolveBrandVariantOverride } from '@core/branding/service.ts';
import type { BrandingDescriptor } from '@core/branding/types.ts';
import { AsyncOnceGuard } from '@core/concurrency/AsyncOnce.ts';
import { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import { dom } from '@core/dom/dom.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { isAbortError, throwIfAborted } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { LifecycleScope } from '@core/lifecycle/lifecycleScope.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { isFunction, isRecordLike } from '@core/typeGuards.ts';
import { resolveKernelService } from '@core/runtime/runtimeContext.ts';

class Branding {
    readonly #descriptor: BrandingDescriptor;
    readonly #initialization = new AsyncOnceGuard<void>();
    readonly #scope = new LifecycleScope();
    readonly #lifetime = this.#scope.begin('branding-document');
    readonly #resources = new ResourceTracker();
    readonly #images = new Map<string, HTMLImageElement>();
    readonly #pending = new Map<string, Promise<HTMLImageElement | null>>();
    readonly #requests = new WeakMap<HTMLImageElement, SequenceToken>();

    constructor(descriptor: BrandingDescriptor) {
        this.#descriptor = descriptor;
    }

    initialize(): Promise<void> {
        return this.#initialization.run(async () => {
            const sources = new Set<string>();
            for (const variant of BRAND_VARIANTS) {
                for (const type of LOGO_TYPES) {
                    sources.add(resolveBrandLogoPath(this.#descriptor, type, 'dark', variant));
                    sources.add(resolveBrandLogoPath(this.#descriptor, type, 'light', variant));
                }
            }
            await Promise.all([...sources].map((source) => this.#load(source)));
            throwIfAborted(this.#lifetime.signal);
            this.updateAllLogos();
            const observer = new MutationObserver(() => {
                if (this.#scope.isCurrent(this.#lifetime)) this.updateAllLogos();
            });
            try {
                observer.observe(dom.getDocumentElement(), { attributes: true, attributeFilter: ['class'] });
                observer.observe(dom.getBody(), { attributes: true, attributeFilter: ['class'] });
                this.#resources.track(observer, (tracked) => tracked.disconnect());
            } catch (error) {
                observer.disconnect();
                throw error;
            }
        });
    }

    #load(source: string): Promise<HTMLImageElement | null> {
        throwIfAborted(this.#lifetime.signal);
        const existing = this.#pending.get(source);
        if (existing) return existing;
        const ready = this.#images.get(source);
        if (ready) return Promise.resolve(ready);
        const task = preloadBrandImage(source, this.#lifetime.signal)
            .then((image) => {
                throwIfAborted(this.#lifetime.signal);
                this.#images.set(source, image);
                return image;
            })
            .catch((error) => {
                if (isAbortError(error)) throw error;
                errorHandler.warn('Branding', 'Failed to load logo image', { src: source });
                return null;
            })
            .finally(() => {
                if (this.#pending.get(source) === task) this.#pending.delete(source);
            });
        this.#pending.set(source, task);
        return task;
    }

    updateAllLogos(): void {
        const theme = detectCurrentBrandTheme(dom);
        for (const element of dom.resolveAll('[data-logo-type], .sidebar-logo')) {
            if (element instanceof HTMLImageElement) this.updateLogoElement(element, dom.getData(element, 'logoType') || 'ui', theme);
        }
    }

    updateLogoElement(element: Element, logoType: string, theme?: string): void {
        if (element.closest('#page-preloader')) return;
        if (!(element instanceof HTMLImageElement)) throw new TypeError('Branding.updateLogoElement expects an HTMLImageElement');
        const currentTheme = resolveBrandTheme(theme, () => detectCurrentBrandTheme(dom));
        const variant = resolveBrandVariantOverride(dom.getData(element, 'logoVariant')) ?? this.#descriptor.defaultVariant;
        const resolvedType = resolveBrandLogoType(logoType);
        const source = resolveBrandLogoPath(this.#descriptor, resolvedType, currentTheme, variant);
        throwIfAborted(this.#lifetime.signal);
        const sequence = this.#requests.get(element) ?? new SequenceToken();
        this.#requests.set(element, sequence);
        const request = sequence.next();
        const commit = (): void => {
            if (element.src !== source) dom.setProperty(element, 'src', source);
            dom.setStyle(element, 'opacity', '');
        };
        if (this.#images.has(source)) {
            commit();
            return;
        }
        dom.setStyle(element, 'opacity', '0');
        void this.#load(source)
            .then((image) => {
                if (!this.#scope.isCurrent(this.#lifetime) || !sequence.isActive(request)) return;
                if (image) commit();
            })
            .catch((error) => {
                if (!isAbortError(error)) errorHandler.error('Branding', 'Logo presentation failed', ensureError(error));
            });
    }

    async dispose(): Promise<void> {
        this.#scope.abort('branding-disposed');
        this.#initialization.dispose();
        this.#images.clear();
        await this.#resources.dispose();
    }
}

const createBranding = (descriptor: BrandingDescriptor): Branding => new Branding(descriptor);
const isBrandingService = <T>(value: T): value is T & Branding => isRecordLike(value) && 'initialize' in value && isFunction(value.initialize) && 'updateAllLogos' in value && isFunction(value.updateAllLogos);
const getBranding = (): Branding => {
    const candidate = resolveKernelService('core.branding');
    if (!isBrandingService(candidate)) throw new Error('core.branding is not registered');
    return candidate;
};
export { Branding, createBranding, getBranding };
