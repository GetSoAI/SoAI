/* SoAI - Document screen wake lock ownership [frontend/assets/ts/core/environment/screenWakeLock.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dispatchCustomEvent, getDocument, getWindow } from '@core/environment/public.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { SequenceToken } from '@core/concurrency/sequenceToken.ts';

export const screenWakeSupported = (): boolean => getWindow().isSecureContext && Boolean(getWindow().navigator.wakeLock);

let voiceDemand: (() => () => void) | null = null;
let blocked = false;
export const SCREEN_WAKE_AVAILABILITY_CHANGED = 'soai:screenWake:availability';
export const screenWakeBlocked = (): boolean => blocked;

const setBlocked = (value: boolean): void => {
    if (blocked === value) return;
    blocked = value;
    dispatchCustomEvent(SCREEN_WAKE_AVAILABILITY_CHANGED, null);
};

export class ScreenWakeLock {
    readonly #owners = new Set<symbol>();
    readonly #generation = new SequenceToken();
    #sentinel: WakeLockSentinel | null = null;
    #pending = false;
    #current: (() => boolean) | null = null;

    initialize(signal: AbortSignal, current: () => boolean): void {
        voiceDemand = () => this.demand();
        this.#current = current;
        const reconcile = (): void => this.#changed();
        getDocument().addEventListener('visibilitychange', reconcile, { signal });
        getWindow().addEventListener('pageshow', reconcile, { signal });
        signal.addEventListener(
            'abort',
            () => {
                voiceDemand = null;
                setBlocked(false);
                this.#owners.clear();
                this.#current = null;
                this.#changed();
            },
            { once: true }
        );
    }

    demand(): () => void {
        const owner = Symbol();
        this.#owners.add(owner);
        if (this.#owners.size === 1) this.#changed();
        return () => {
            if (this.#owners.delete(owner) && this.#owners.size === 0) this.#changed();
        };
    }

    #eligible(): boolean {
        return this.#owners.size > 0 && this.#current?.() === true && getDocument().visibilityState === 'visible' && screenWakeSupported();
    }

    #changed(): void {
        this.#generation.next();
        if (!this.#pending) terminateHandledPromise(this.#reconcile());
    }

    async #reconcile(): Promise<void> {
        const generation = this.#generation.value;
        this.#pending = true;
        try {
            if (!this.#eligible()) {
                const sentinel = this.#sentinel;
                this.#sentinel = null;
                if (sentinel && !sentinel.released) await this.#release(sentinel);
                return;
            }
            if (this.#sentinel && !this.#sentinel.released) return;
            const sentinel = await getWindow().navigator.wakeLock.request('screen');
            if (sentinel.released) {
                if (this.#eligible()) setBlocked(true);
                return;
            }
            if (!this.#generation.isActive(generation) || !this.#eligible()) {
                await this.#release(sentinel);
                return;
            }
            setBlocked(false);
            this.#sentinel = sentinel;
            sentinel.addEventListener(
                'release',
                () => {
                    if (this.#sentinel !== sentinel) return;
                    this.#sentinel = null;
                    if (this.#eligible()) setBlocked(true);
                },
                { once: true }
            );
        } catch (error) {
            if (!this.#generation.isActive(generation)) return;
            setBlocked(true);
            errorHandler.warn('ScreenWakeLock', 'Screen wake lock unavailable', ensureError(error));
        } finally {
            this.#pending = false;
            if (!this.#generation.isActive(generation)) this.#changed();
        }
    }

    async #release(sentinel: WakeLockSentinel): Promise<void> {
        try {
            await sentinel.release();
        } catch (error) {
            if (!sentinel.released) this.#sentinel = sentinel;
            errorHandler.warn('ScreenWakeLock', 'Screen wake lock release failed', ensureError(error));
        }
    }
}

export const acquireVoiceWakeLock = (): (() => void) | null => voiceDemand?.() ?? null;
