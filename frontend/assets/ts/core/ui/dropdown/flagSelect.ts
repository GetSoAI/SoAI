/* SoAI - Native select flag presentation [frontend/assets/ts/core/ui/dropdown/flagSelect.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { flagAssetUrl, isFlagCountryCode } from '@core/countryFlags.ts';
import { isLanguageFlagCode, languageFlagAssetUrl } from '@core/languageFlags.ts';
import { setPresenceHidden } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { withTimeout } from '@core/primitives/withTimeout.ts';
import { renderDropdownSelectControl } from '@core/ui/dropdown/selectControl.ts';
import type { UiAttributeValue } from '@core/security/uiHtml.ts';

const FLAG_LOAD_TIMEOUT_MS = 5000;
const failedAssets = new Set<string>();
const pendingImages = new WeakMap<HTMLImageElement, Promise<void>>();
const optionFlags = new WeakMap<HTMLOptionElement, HTMLImageElement>();

const renderFlagSelectControl = (selectMarkup: string, shellAttributes: Readonly<Record<string, UiAttributeValue>> = {}): string =>
    renderDropdownSelectControl({
        selectMarkup,
        shellClassName: 'dropdown-select--flag',
        shellAttributes,
        prefixMarkup: '<img class="dropdown-select__flag" alt="" aria-hidden="true" width="24" height="18" hidden>'
    });

const syncOptionFlag = (option: HTMLOptionElement, button?: HTMLButtonElement): void => {
    const leading = button?.firstElementChild;
    const current = leading instanceof HTMLImageElement && leading.classList.contains('dropdown-select__flag') ? leading : null;
    const countryCode = option.dataset['countryCode'];
    const languageCode = option.dataset['flagLanguageCode'];
    let path: string | null = null;
    if (languageCode !== undefined) {
        if (isLanguageFlagCode(languageCode)) path = languageFlagAssetUrl(languageCode);
    } else if (countryCode && isFlagCountryCode(countryCode)) path = flagAssetUrl(countryCode);
    if (path === null) {
        current?.remove();
        optionFlags.delete(option);
        return;
    }
    const prepared = current instanceof HTMLImageElement ? current : optionFlags.get(option);
    const image = prepared && (!button || !prepared.isConnected || prepared === current) ? prepared : option.ownerDocument.createElement('img');
    if (image !== prepared) {
        image.className = 'dropdown-select__flag';
        image.alt = '';
        image.setAttribute('aria-hidden', 'true');
        image.hidden = true;
    }
    optionFlags.set(option, image);
    if (button && image.parentElement !== button) button.prepend(image);
    if (image.getAttribute('src') === path) return;
    image.hidden = true;
    image.src = path;
    const loading = withTimeout(image.decode(), { timeoutMs: FLAG_LOAD_TIMEOUT_MS, timeoutMessage: 'Flag image loading timed out' }).then(
        () => {
            if (pendingImages.get(image) !== loading) return;
            pendingImages.delete(image);
            failedAssets.delete(path);
            image.hidden = false;
        },
        () => {
            if (pendingImages.get(image) !== loading) return;
            pendingImages.delete(image);
            image.removeAttribute('src');
            if (failedAssets.has(path)) return;
            failedAssets.add(path);
            errorHandler.warn('FlagSelect', 'Flag asset failed to load', { countryCode, languageCode });
        }
    );
    pendingImages.set(image, loading);
};

const pendingFlagImages = (root: HTMLElement, options: { includeOptions?: boolean } = {}): Promise<void[]> | null => {
    const selector = options.includeOptions ? 'img.dropdown-select__flag, option' : 'img.dropdown-select__flag';
    const pending = dom.resolveAll(selector, root).flatMap((element) => {
        const image = element instanceof HTMLOptionElement ? optionFlags.get(element) : element;
        const loading = image instanceof HTMLImageElement ? pendingImages.get(image) : undefined;
        return loading ? [loading] : [];
    });
    return pending.length ? Promise.all(pending) : null;
};

const syncFlagSelect = (select: HTMLSelectElement): void => {
    const image = dom.resolve('.dropdown-select__flag', select.parentElement);
    if (!(image instanceof HTMLImageElement)) throw new Error('Flag select image is missing.');
    for (const option of select.options) syncOptionFlag(option);
    const selected = select.selectedOptions.item(0);
    const flag = selected ? optionFlags.get(selected) : undefined;
    pendingImages.delete(image);
    const reveal = (): void => {
        if (flag && !flag.hidden) image.src = flag.src;
        setPresenceHidden(image, !flag || flag.hidden, { visualOnly: true });
    };
    const loading = flag ? pendingImages.get(flag) : undefined;
    if (!loading) {
        reveal();
        return;
    }
    setPresenceHidden(image, true, { visualOnly: true });
    const selection = loading.then(() => {
        if (pendingImages.get(image) !== selection) return;
        pendingImages.delete(image);
        reveal();
    });
    pendingImages.set(image, selection);
};

export { pendingFlagImages, renderFlagSelectControl, syncFlagSelect, syncOptionFlag };
