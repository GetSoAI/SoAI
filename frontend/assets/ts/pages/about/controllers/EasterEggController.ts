/* SoAI - About page easter egg controller [frontend/assets/ts/pages/about/controllers/EasterEggController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PresentationOwner } from '@core/routing/router/types.ts';
import { scaleAnimationDurationMs } from '@core/animations/speed.ts';
import { dom } from '@core/dom/dom.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { openNeonRun } from '@features/about/public.ts';

const CLICK_THRESHOLD = 5;
const RESET_TIMEOUT_MS = 2000;
const LOGO_FLASH_CLASS = 'logo-easter-activated';
const LOGO_FLASH_DURATION_MS = 1000;
const MODAL_OPEN_DELAY_MS = 450;

export class EasterEggController {
    readonly #resources = new ResourceTracker();
    readonly #owner: PresentationOwner;
    #clickCount = 0;
    #resetTimer: number | null = null;
    #logoSection: HTMLElement | null = null;

    constructor(owner: PresentationOwner) {
        this.#owner = owner;
    }

    attach(logoSection: HTMLElement): void {
        this.#logoSection = logoSection;
        this.#resources.addEventListener(logoSection, 'click', () => this.#handleClick());
    }

    cleanup(): void {
        this.#resources.cleanup();
        this.#clickCount = 0;
        this.#logoSection = null;
    }

    #handleClick(): void {
        this.#clickCount += 1;
        if (this.#resetTimer !== null) {
            this.#resources.clearTimeout(this.#resetTimer);
        }
        if (this.#clickCount >= CLICK_THRESHOLD) {
            this.#resetTimer = null;
            this.#clickCount = 0;
            this.#triggerEasterEgg();
            return;
        }
        this.#resetTimer = this.#resources.setTimeout(() => {
            this.#clickCount = 0;
            this.#resetTimer = null;
        }, RESET_TIMEOUT_MS);
    }

    #triggerEasterEgg(): void {
        this.#flashLogo();
        this.#resources.setTimeout(
            () => {
                openNeonRun(this.#owner);
            },
            scaleAnimationDurationMs(MODAL_OPEN_DELAY_MS, this.#logoSection)
        );
    }

    #flashLogo(): void {
        const logoSection = this.#logoSection;
        if (!logoSection) {
            return;
        }
        const logo = dom.resolve('.logo-ui-about', logoSection);
        if (!(logo instanceof HTMLElement) || logo.classList.contains(LOGO_FLASH_CLASS)) {
            return;
        }
        logo.classList.add(LOGO_FLASH_CLASS);
        this.#resources.setTimeout(
            () => {
                logo.classList.remove(LOGO_FLASH_CLASS);
            },
            scaleAnimationDurationMs(LOGO_FLASH_DURATION_MS, logo)
        );
    }
}
